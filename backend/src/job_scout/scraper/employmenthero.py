"""Employment Hero's public job boards (NZ under /nz/, Australia unprefixed).

Plain HTML pages with schema.org `JobPosting` data.

Only the job pages are read (never the site's /wp-json API, which robots.txt disallows).
"""

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx

from job_scout.categories.models import Category
from job_scout.core.errors import AppError, ErrorCode, SourceRequestError
from job_scout.scraper import http_client
from job_scout.scraper.normalization import (
    NormalizedListing,
    Page,
    get_pay_period,
    html_description,
)

logger = logging.getLogger(__name__)
MAX_PAGES = 50  # shortcut: a safety cap; the board is a few pages per sector.
MAX_BROKEN_PAGES = 3  # job pages one scan may skip for answering 500
DELAY = 1.0  # seconds between requests to their site
BASE_URL = "https://employmenthero.com"
USER_AGENT = "job-scout-personal/0.1"
# New Zealand's board lives under /nz/; Australia's is at the root, so the "/jobs/" must follow
# the host directly or an NZ link would be picked up as an Australian one.
_SLUGS = {
    "NZ": re.compile(r'href="(?:https://employmenthero\.com)?/nz/jobs/position/([^"#?/]+)'),
    "AU": re.compile(r'href="(?:https://employmenthero\.com)?/jobs/position/([^"#?/]+)'),
}
_BOARD_PATHS = {"NZ": "/nz/jobs/", "AU": "/jobs/"}
_JSON_LD = re.compile(r"application/ld\+json[^>]*>(.*?)</script>", re.DOTALL)
_WORK_TYPES = {
    "FULL_TIME": "Full time",
    "PART_TIME": "Part time",
    "CONTRACTOR": "Contract/Temp",
    "TEMPORARY": "Contract/Temp",
    "CASUAL": "Casual/Vacation",
}
_PERIODS = {"YEAR": "year", "MONTH": "month", "WEEK": "week", "DAY": "day", "HOUR": "hour"}


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


async def _get(http: httpx.AsyncClient, url: str, params: dict[str, str] | None = None) -> str:
    return (await http_client.request(http, "GET", url, params=params)).text


async def fetch_list_page(
    http: httpx.AsyncClient, sector_id: int, page: int, country: str = "NZ"
) -> str:
    params = {"country_code": country, "job_sector_ids": str(sector_id), "page": str(page)}
    return await _get(http, f"{BASE_URL}{_BOARD_PATHS[country]}", params)


async def fetch_job_page(http: httpx.AsyncClient, slug: str, country: str = "NZ") -> str | None:
    """The job page, or None if it 404s (taken down since it was listed)."""
    try:
        return await _get(http, job_url(slug, country))
    except SourceRequestError as exc:
        if exc.status == 404:
            return None
        raise


def job_url(slug: str, country: str = "NZ") -> str:
    return f"{BASE_URL}{_BOARD_PATHS[country]}position/{slug}/"


def parse_job_slugs(page_html: str, country: str = "NZ") -> list[str]:
    return list(dict.fromkeys(_SLUGS[country].findall(page_html)))


def parse_job_posting(page_html: str, slug: str, country: str = "NZ") -> dict[str, Any]:
    """The page's JobPosting, plus our `id` (the URL slug) and `url`."""
    for block in _JSON_LD.findall(page_html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return {**item, "id": slug, "url": job_url(slug, country)}
    raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, f"No JobPosting on Employment Hero page {slug}")


def build_description(payload: dict[str, Any]) -> str:
    return html_description(str(payload.get("description") or ""))


def _salary_label(payload: dict[str, Any]) -> str:
    value = (payload.get("baseSalary") or {}).get("value") or {}
    low, high = value.get("minValue"), value.get("maxValue")
    amounts = [f"${amount:,.0f}" for amount in (low, high) if isinstance(amount, int | float)]
    if not amounts:
        return ""
    period = _PERIODS.get(str(value.get("unitText") or "").upper(), "year")
    return f"{' - '.join(dict.fromkeys(amounts))} per {period}"


def normalize_listing(payload: dict[str, Any]) -> NormalizedListing:
    address = ((payload.get("jobLocation") or {}).get("address")) or {}
    place = ", ".join(
        part for part in (address.get("addressLocality"), address.get("addressRegion")) if part
    )
    employment = payload.get("employmentType") or []
    employment = [employment] if isinstance(employment, str) else employment
    try:
        listed_at = datetime.fromisoformat(str(payload.get("datePosted"))).replace(tzinfo=UTC)
    except ValueError:
        listed_at = None
    salary_label = _salary_label(payload)
    return NormalizedListing(
        source="employmenthero",
        external_id=str(payload.get("id") or ""),
        company_name=str((payload.get("hiringOrganization") or {}).get("name") or ""),
        position=str(payload.get("title") or ""),
        listed_at=listed_at,
        location=place,
        work_arrangements=["Remote"] if payload.get("jobLocationType") == "TELECOMMUTE" else [],
        work_types=[_WORK_TYPES[kind] for kind in employment if kind in _WORK_TYPES],
        salary_label=salary_label,
        pay_period=get_pay_period(salary_label),
        url=str(payload.get("url") or ""),
    )


async def listing(category: Category) -> AsyncIterator[Page]:
    """Every job on the board for the category's sector, ending at a page with nothing new."""
    if category.employmenthero_sector_id is None:
        raise AppError(ErrorCode.CATEGORY_NOT_FOUND)
    seen: set[str] = set()
    broken = 0
    async with client() as http:
        for number in range(1, MAX_PAGES + 1):
            page_html = await fetch_list_page(
                http, category.employmenthero_sector_id, number, category.country
            )
            slugs = [s for s in parse_job_slugs(page_html, category.country) if s not in seen]
            if not slugs:
                return
            rows: Page = []
            for slug in slugs:
                await asyncio.sleep(DELAY)
                try:
                    job_html = await fetch_job_page(http, slug, category.country)
                except SourceRequestError as exc:
                    # Some listings answer 500 for good; many of them would be an outage, and
                    # finishing the scan then would close live jobs.
                    broken += 1
                    if exc.status != 500 or broken > MAX_BROKEN_PAGES:
                        raise
                    logger.warning("Skipping Employment Hero job %s: %s", slug, exc)
                    continue
                if job_html is None:
                    logger.info("Employment Hero job %s is gone; skipping", slug)
                    continue
                rows.append((slug, parse_job_posting(job_html, slug, category.country)))
            seen.update(slugs)
            yield rows
            await asyncio.sleep(DELAY)
    raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, f"Exceeded {MAX_PAGES} Employment Hero pages")
