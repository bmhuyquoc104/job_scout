"""Every change to a draft's status and to whether a job is open, with the events each makes.

Drafts: pending -> eligible | ineligible | failed (retried) | delisted (left the board).
Discovery and enrichment only report what they saw.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.categories.models import Category
from job_scout.categories.service import require_enabled_category
from job_scout.core.errors import ERROR_CATALOG, ErrorCode
from job_scout.jobs.models import Job, JobEvent, JobEventType
from job_scout.scraper.facts import job_facts
from job_scout.scraper.models import JobDraft
from job_scout.scraper.normalization import NormalizedListing

MAX_ENRICH_ATTEMPTS = 3  # a failed draft is retried this often, then left until it changes


async def save_drafts(
    session_factory: async_sessionmaker[AsyncSession],
    category_id: UUID,
    rows: list[tuple[str, dict[str, Any]]],
    source: str,
) -> None:
    """Upsert one page of drafts in a single transaction. Keys must be unique."""
    if not rows:
        return
    statement = insert(JobDraft).values(
        [
            {
                "category_id": category_id,
                "source": source,
                "external_id": external_id,
                "raw_payload": payload,
            }
            for external_id, payload in rows
        ]
    )
    payload_changed = JobDraft.raw_payload.is_distinct_from(statement.excluded.raw_payload)
    async with session_factory() as session, session.begin():
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=["category_id", "source", "external_id"],
                set_={
                    "raw_payload": statement.excluded.raw_payload,
                    "last_seen_at": func.now(),
                    "status": case(
                        (payload_changed | (JobDraft.status == "delisted"), "pending"),
                        else_=JobDraft.status,
                    ),
                    "attempts": case((payload_changed, 0), else_=JobDraft.attempts),
                    "enriched_data": case((payload_changed, None), else_=JobDraft.enriched_data),
                    "immigration_result": case(
                        (payload_changed, None), else_=JobDraft.immigration_result
                    ),
                    "error_code": case((payload_changed, None), else_=JobDraft.error_code),
                    "error_message": case((payload_changed, None), else_=JobDraft.error_message),
                    "processed_at": case((payload_changed, None), else_=JobDraft.processed_at),
                },
            )
        )


async def mark_seen(
    session_factory: async_sessionmaker[AsyncSession],
    category_id: UUID,
    external_ids: list[str],
    source: str,
) -> None:
    """The source still lists these ads but they could not be read: only record the sighting."""
    if not external_ids:
        return
    async with session_factory() as session, session.begin():
        await session.execute(
            update(JobDraft)
            .where(
                JobDraft.category_id == category_id,
                JobDraft.source == source,
                JobDraft.external_id.in_(external_ids),
            )
            .values(last_seen_at=func.now())
        )


# Content fields whose change counts as an "updated" job event.
TRACKED_JOB_FIELDS = (
    "company_name",
    "location",
    "work_arrangements",
    "work_types",
    "salary_label",
    "position",
    "job_description",
    "nzbn",
    "trading_name",
    "listed_at",
)


async def drafts_to_enrich(
    session_factory: async_sessionmaker[AsyncSession], category_id: UUID, source: str
) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    """The drafts waiting for enrichment, and how many are out of retries."""
    own = (JobDraft.category_id == category_id, JobDraft.source == source)
    async with session_factory() as session:
        rows = await session.execute(
            select(JobDraft.external_id, JobDraft.raw_payload)
            .where(
                *own,
                or_(
                    JobDraft.status == "pending",
                    (JobDraft.status == "failed") & (JobDraft.attempts < MAX_ENRICH_ATTEMPTS),
                ),
            )
            .order_by(JobDraft.first_seen_at)
        )
        exhausted = await session.scalar(
            select(func.count()).where(
                *own, JobDraft.status == "failed", JobDraft.attempts >= MAX_ENRICH_ATTEMPTS
            )
        )
    return [(external_id, payload) for external_id, payload in rows], exhausted or 0


async def save_outcome(
    session_factory: async_sessionmaker[AsyncSession],
    category_id: UUID,
    external_id: str,
    *,
    status: str,
    enriched_data: dict[str, Any] | None = None,
    immigration_result: dict[str, Any] | None = None,
    error: ErrorCode | None = None,
    source: str,
) -> None:
    async with session_factory() as session, session.begin():
        await session.execute(
            update(JobDraft)
            .where(
                JobDraft.category_id == category_id,
                JobDraft.source == source,
                JobDraft.external_id == external_id,
            )
            .values(
                status=status,
                enriched_data=enriched_data,
                immigration_result=immigration_result,
                error_code=error.value if error else None,
                error_message=ERROR_CATALOG[error].message if error else None,
                attempts=JobDraft.attempts + 1 if status == "failed" else JobDraft.attempts,
                processed_at=func.now(),
            )
        )
        if status == "ineligible":  # an ad that was published before must not stay open
            closed_id = await session.scalar(
                update(Job)
                .where(
                    Job.category_id == category_id,
                    Job.source == source,
                    Job.external_id == external_id,
                    Job.is_active.is_(True),
                )
                .values(is_active=False, updated_at=func.now())
                .returning(Job.id)
            )
            if closed_id is not None:
                session.add(
                    JobEvent(
                        job_id=closed_id, category_id=category_id, event_type=JobEventType.CLOSED
                    )
                )
        if status != "eligible" or enriched_data is None:
            return

        listing = NormalizedListing.model_validate(enriched_data)
        job_values = {
            "category_id": category_id,
            **listing.model_dump(),
            **job_facts(listing.position, enriched_data["job_description"], listing.salary_label),
            "job_description": enriched_data["job_description"],
            "nzbn": enriched_data["nzbn"],
            "trading_name": enriched_data["trading_name"],
            "is_active": True,
            "last_seen_at": func.now(),
            "updated_at": func.now(),
        }
        existing = await session.scalar(
            select(Job).where(
                Job.category_id == category_id,
                Job.source == listing.source,
                Job.external_id == listing.external_id,
            )
        )
        statement = insert(Job).values(**job_values)
        identity = ["category_id", "source", "external_id"]
        update_values = {
            key: getattr(statement.excluded, key) for key in job_values if key not in identity
        }
        job_id = await session.scalar(
            statement.on_conflict_do_update(
                index_elements=identity,
                set_=update_values,
            ).returning(Job.id)
        )
        for event_type, details in _promotion_events(existing, job_values):
            session.add(
                JobEvent(
                    job_id=job_id, category_id=category_id, event_type=event_type, details=details
                )
            )


def _promotion_events(
    existing: Job | None, new_values: dict[str, Any]
) -> list[tuple[JobEventType, dict[str, Any] | None]]:
    """What a promotion means for history: a new job, a reopened one, and/or changed fields."""
    if existing is None:
        return [(JobEventType.NEW, None)]
    events: list[tuple[JobEventType, dict[str, Any] | None]] = []
    if not existing.is_active:
        events.append((JobEventType.REOPENED, None))
    changes = {
        field: {"old": _json_value(getattr(existing, field)), "new": _json_value(new_values[field])}
        for field in TRACKED_JOB_FIELDS
        if getattr(existing, field) != new_values[field]
    }
    if changes:
        events.append((JobEventType.UPDATED, changes))
    return events


def _json_value(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


async def reconcile_active_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    category_id: UUID,
    scan_started_at: datetime,
    source: str,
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


async def get_enabled_category(
    session_factory: async_sessionmaker[AsyncSession], category_id: UUID
) -> Category:
    async with session_factory() as session:
        return await require_enabled_category(session, category_id)
