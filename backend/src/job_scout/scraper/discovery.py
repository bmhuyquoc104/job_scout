import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.core.errors import AppError, ErrorCode
from job_scout.scraper.lifecycle import get_enabled_category, mark_seen, save_drafts
from job_scout.scraper.models import JobDraft
from job_scout.scraper.sources import SOURCES

logger = logging.getLogger(__name__)


@dataclass
class DiscoverySummary:
    category_id: UUID
    scan_started_at: datetime
    fetched: int = 0


async def _saved_descriptions(
    session_factory: async_sessionmaker[AsyncSession], category_id: UUID, source: str
) -> dict[str, str]:
    description = JobDraft.raw_payload["description"].as_string()
    async with session_factory() as session:
        rows = await session.execute(
            select(JobDraft.external_id, description).where(
                JobDraft.category_id == category_id,
                JobDraft.source == source,
                description.is_not(None),
                description != "",
            )
        )
    return {external_id: text for external_id, text in rows}


async def discover(
    session_factory: async_sessionmaker[AsyncSession], category_id: UUID, source: str
) -> DiscoverySummary:
    """Save every job the source lists as a draft.

    Returning means the scan was complete, which is what makes it safe to reconcile: it raises if
    any page cannot be read, or (except where the source allows it) no job was seen at all.
    """
    spec = SOURCES[source]
    category = await get_enabled_category(session_factory, category_id)
    async with session_factory() as session:
        scan_started_at = await session.scalar(select(func.now()))
    if scan_started_at is None:
        raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, "Could not read the DB clock")

    logger.info("Starting %s discovery for %s", source, category.slug)
    summary = DiscoverySummary(category_id=category_id, scan_started_at=scan_started_at)
    seen: set[str] = set()
    try:
        saved = (
            await _saved_descriptions(session_factory, category_id, source)
            if spec.wants_saved
            else {}
        )
        page_number = 0
        async for page in spec.listing(category, saved):
            page_number += 1
            rows, unreadable = [], []
            for external_id, payload in page:
                if external_id in seen:
                    continue
                seen.add(external_id)
                if payload is None:
                    unreadable.append(external_id)
                else:
                    rows.append((external_id, payload))
            if page_number == 1 and unreadable and not rows:  # a broken parser, not one ad
                raise AppError(
                    ErrorCode.SCRAPE_SOURCE_ERROR, f"{source}: nothing readable on the first page"
                )
            await save_drafts(session_factory, category_id, rows, source=source)
            await mark_seen(session_factory, category_id, unreadable, source=source)
            if unreadable:
                logger.warning(
                    "%s page %d: %d job(s) listed but unreadable",
                    source,
                    page_number,
                    len(unreadable),
                )
            summary.fetched += len(rows)
            logger.info(
                "%s page %d: %d jobs, %d new, %d total",
                source,
                page_number,
                len(rows),
                sum(1 for external_id, _ in rows if external_id not in saved),
                summary.fetched,
            )
        if not seen and not spec.empty_is_complete:
            raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR, f"{source} listed no jobs")
    except AppError as exc:
        logger.error("%s discovery failed for %s: %s", source, category.slug, exc)
        raise
    except Exception as exc:
        logger.exception("%s discovery failed for category %s", source, category_id)
        raise AppError(ErrorCode.SCRAPE_SOURCE_ERROR) from exc
    logger.info("%s discovery complete: %d job(s) seen", source, summary.fetched)
    return summary
