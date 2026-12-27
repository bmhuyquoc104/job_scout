import asyncio
import logging
from typing import Any
from uuid import UUID

from curl_cffi.requests import AsyncSession as HttpSession
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.core.errors import AppError, ErrorCode
from job_scout.scraper import http_client
from job_scout.scraper.employer_check import Check, CheckLost, employer_check
from job_scout.scraper.lifecycle import (
    MAX_ENRICH_ATTEMPTS,
    drafts_to_enrich,
    get_enabled_category,
    save_outcome,
)
from job_scout.scraper.normalization import normalize_text
from job_scout.scraper.sources import SOURCES
from job_scout.scraper.summary import ScrapeSummary

logger = logging.getLogger(__name__)


async def _full_description(
    source: str, http: HttpSession, external_id: str, country: str
) -> str | None:
    """The full ad, or None to keep the listing's (a missing full ad never fails a job)."""
    fetch = SOURCES[source].full_description
    assert fetch is not None  # `http` is only opened for sources that have one
    try:
        return await fetch(http, external_id, country)
    except AppError as exc:
        logger.warning(
            "%s %s: full description unavailable, using the listing's own: %s",
            source,
            external_id,
            exc,
        )
        return None


async def process_listing(
    session_factory: async_sessionmaker[AsyncSession],
    category_id: UUID,
    external_id: str,
    payload: dict[str, Any],
    check: Check,
    source: str,
    full_http: HttpSession | None,
    country: str,
) -> str:
    """Enrich one draft. `check` is the country's employer check."""
    spec = SOURCES[source]
    if payload.get("id") is None or str(payload.get("id")) == "":
        await save_outcome(
            session_factory,
            category_id,
            external_id,
            status="failed",
            error=ErrorCode.SCRAPE_SOURCE_ERROR,
            source=source,
        )
        return "failed"

    immigration_result: dict[str, Any] | None = None
    try:
        listing = spec.normalize(payload, country)
        verdict = await check(listing.company_name)
        immigration_result, eligible = verdict.result, verdict.eligible
        description = ""
        fields = verdict.job_fields()
        if eligible:
            description = spec.describe(payload)
            if full_http is not None:
                description = (
                    await _full_description(source, full_http, external_id, country) or description
                )
            if not description:
                raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, "Listing has no description")
            if verdict.note:
                description = f"{description}\n\n{verdict.note}"
        enriched_data = {
            **listing.model_dump(mode="json"),
            "job_description": description,
            **fields,
        }
    except CheckLost:
        raise  # not this listing's fault: it keeps its retries
    except AppError as exc:
        logger.error("Failed to enrich %s listing %s: %s", source, external_id, exc)
        error = exc.code
    except ValidationError:
        logger.exception("Malformed %s listing %s", source, external_id)
        error = ErrorCode.SCRAPE_SOURCE_ERROR
    except Exception:
        logger.exception("Failed to enrich %s listing %s", source, external_id)
        error = ErrorCode.INTERNAL_ERROR
    else:
        error = None

    if error is not None:
        await save_outcome(
            session_factory,
            category_id,
            external_id,
            status="failed",
            immigration_result=immigration_result,
            error=error,
            source=source,
        )
        return "failed"

    await save_outcome(
        session_factory,
        category_id,
        external_id,
        status="eligible" if eligible else "ineligible",
        enriched_data=enriched_data,
        immigration_result=immigration_result,
        source=source,
    )
    return "eligible" if eligible else "ineligible"


async def enrich(
    session_factory: async_sessionmaker[AsyncSession], category_id: UUID, source: str
) -> ScrapeSummary:
    category = await get_enabled_category(session_factory, category_id)
    summary = ScrapeSummary(category_id=category_id)
    drafts, exhausted = await drafts_to_enrich(session_factory, category_id, source)
    if exhausted:
        logger.warning(
            "%d draft(s) for %s failed %d times; not retried until the source changes them",
            exhausted,
            category.slug,
            MAX_ENRICH_ATTEMPTS,
        )
    if not drafts:
        logger.info("No pending drafts to enrich for %s", category.slug)
        return summary

    logger.info("Starting enrichment for %s: %d pending draft(s)", category.slug, len(drafts))
    full_http = http_client.client() if SOURCES[source].full_description else None

    async def process_all(check: Check) -> None:
        for external_id, payload in drafts:
            summary.fetched += 1
            summary.attempted += 1
            logger.info(
                "Enriching listing %d/%d (%s): %s",
                summary.fetched,
                len(drafts),
                external_id,
                normalize_text(str(payload.get("title") or external_id)),
            )
            outcome = await process_listing(
                session_factory,
                category_id,
                external_id,
                payload,
                check,
                source,
                full_http,
                category.country,
            )
            if outcome == "eligible":
                summary.eligible += 1
            elif outcome == "ineligible":
                summary.ineligible += 1
            else:
                summary.failed += 1
            logger.info(
                "Finished listing %d/%d (%s): %s",
                summary.fetched,
                len(drafts),
                external_id,
                outcome.replace("_", " "),
            )
            await asyncio.sleep(2)

    try:
        async with employer_check(category.country) as check:
            await process_all(check)
    except AppError:
        raise
    except Exception as exc:
        logger.exception("%s enrichment failed for category %s", source, category_id)
        raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR) from exc
    finally:
        if full_http is not None:
            await full_http.close()
    return summary
