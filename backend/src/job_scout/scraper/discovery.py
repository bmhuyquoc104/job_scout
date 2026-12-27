import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.core.errors import AppError, ErrorCode
from job_scout.jobs.models import Job, JobEvent, JobEventType
from job_scout.scraper.models import JobDraft
from job_scout.scraper.persistence import get_enabled_category, save_drafts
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
    session_factory: async_sessionmaker[AsyncSession], category_id: UUID, source: str = "seek"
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
            rows = []
            for external_id, payload in page:
                if external_id not in seen:
                    seen.add(external_id)
                    rows.append((external_id, payload))
            await save_drafts(session_factory, category_id, rows, source=source)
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


async def reconcile_active_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    category_id: UUID,
    scan_started_at: datetime,
    source: str = "seek",
) -> None:
    """Open/close this source's jobs by whether the scan saw them; other sources are untouched.

    An ad that failed the employer check counts as not seen. Only an eligible ad reopens a job
    here: one waiting to be checked again reopens when it is promoted.
    """
    seen_ids = select(JobDraft.external_id).where(
        JobDraft.category_id == category_id,
        JobDraft.source == source,
        JobDraft.last_seen_at >= scan_started_at,
        JobDraft.status != "ineligible",
    )
    eligible_ids = seen_ids.where(JobDraft.status == "eligible")
    async with session_factory() as session, session.begin():
        # A draft still waiting to be enriched whose ad has gone must not surface as a new job.
        await session.execute(
            update(JobDraft)
            .where(
                JobDraft.category_id == category_id,
                JobDraft.source == source,
                JobDraft.status.in_(["pending", "failed"]),
                JobDraft.last_seen_at < scan_started_at,
            )
            .values(status="delisted")
        )
        reopened = await session.scalars(
            update(Job)
            .where(
                Job.category_id == category_id,
                Job.source == source,
                Job.external_id.in_(eligible_ids),
                Job.is_active.is_(False),
            )
            .values(is_active=True, last_seen_at=func.now(), updated_at=func.now())
            .returning(Job.id)
        )
        reopened_ids = list(reopened)
        await session.execute(
            update(Job)
            .where(
                Job.category_id == category_id,
                Job.source == source,
                Job.external_id.in_(seen_ids),
                Job.is_active.is_(True),
            )
            .values(last_seen_at=func.now(), updated_at=func.now())
        )
        closed = await session.scalars(
            update(Job)
            .where(
                Job.category_id == category_id,
                Job.source == source,
                Job.external_id.not_in(seen_ids),
                Job.is_active.is_(True),
            )
            .values(is_active=False, updated_at=func.now())
            .returning(Job.id)
        )
        closed_ids = list(closed)
        session.add_all(
            [
                JobEvent(job_id=job_id, category_id=category_id, event_type=event_type)
                for event_type, job_ids in (
                    (JobEventType.REOPENED, reopened_ids),
                    (JobEventType.CLOSED, closed_ids),
                )
                for job_id in job_ids
            ]
        )
