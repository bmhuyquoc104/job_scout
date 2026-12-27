import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
from curl_cffi.requests import AsyncSession
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

from job_scout.categories.models import Category
from job_scout.core.countries import COUNTRIES
from job_scout.core.errors import AppError, ErrorCode
from job_scout.scraper import http_client
from job_scout.scraper.normalization import Page, draft_key, html_description, normalize_text

DETAIL_QUERY = "query($id: ID!){ jobDetails(id:$id){ job{ content(platform: WEB) } } }"
DETAIL_HEADERS = {"seek-request-brand": "seek", "x-seek-site": "chalice"}


logger = logging.getLogger(__name__)
MAX_SEEK_PAGES = 1000  # shortcut: cap is 1,000 pages; raise if SEEK categories exceed it.


class SearchPage(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    total_count: StrictInt = Field(alias="totalCount", ge=0)
    data: list[dict[str, Any]]

    @model_validator(mode="after")
    def _count_matches_data(self) -> SearchPage:
        # SEEK signals the end with totalCount 0 and no data; anything else must have rows.
        if (self.total_count == 0) != (not self.data):
            raise ValueError("totalCount and data disagree")
        return self


def parse_search_page(payload: dict[str, Any]) -> SearchPage:
    try:
        return SearchPage.model_validate(payload)
    except ValidationError as exc:
        raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, f"Bad SEEK search response: {exc}") from exc


async def fetch_search_page(
    client: httpx.AsyncClient, category: Category, page: int
) -> dict[str, Any]:
    site = COUNTRIES[category.country]
    response = await http_client.request(
        client,
        "GET",
        f"https://{site.seek_host}/api/jobsearch/v5/search",
        params={
            "siteKey": site.seek_site_key,
            "sourcesystem": "houston",
            "page": str(page),
            "pageSize": "22",
            "classification": category.seek_classification_id,
            "locale": site.seek_locale,
        },
        follow_redirects=True,
    )
    payload = response.json()
    if not isinstance(payload, dict):
        raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, "SEEK search response is not an object")
    return payload


async def fetch_description(http: AsyncSession, external_id: str, country: str) -> str | None:
    """Plain-text description, or None when SEEK has no content for the job (taken down)."""
    response = await http_client.request(
        http,
        "POST",
        f"https://{COUNTRIES[country].seek_host}/graphql",
        json={"query": DETAIL_QUERY, "variables": {"id": external_id}},
        headers={**DETAIL_HEADERS, "seek-request-country": country},
    )
    payload: Any = response.json()
    job = ((payload.get("data") or {}).get("jobDetails") or {}).get("job") or {}
    return html_description(str(job.get("content") or "")) or None


# Per-request noise (tracking token, A/B tags, "3d ago" text).
_NOISE = frozenset({"tracking", "solMetadata", "listingDateDisplay"})


def stable_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in _NOISE}


async def listing(category: Category) -> AsyncIterator[Page]:
    """The category's search, a page at a time. No results at all is a complete (empty) scan."""
    seen: set[str] = set()
    async with httpx.AsyncClient(timeout=30) as http:
        for number in range(1, MAX_SEEK_PAGES + 1):
            page = parse_search_page(await fetch_search_page(http, category, number))
            if page.total_count == 0:
                return
            rows: Page = []
            for payload in page.data:
                key = draft_key(payload)
                if key not in seen:
                    seen.add(key)
                    rows.append((key, stable_payload(payload)))
                    title = normalize_text(str(payload.get("title") or key))
                    logger.info("Discovered listing %d (%s): %s", len(seen), key, title)
            if not rows:
                raise AppError(
                    ErrorCode.SCRAPE_SOURCE_ERROR, f"Page {number} repeated known listings"
                )
            yield rows
    raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, f"Exceeded {MAX_SEEK_PAGES} SEEK pages")
