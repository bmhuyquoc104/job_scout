from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.categories.models import Category
from job_scout.jobs.models import JobEvent
from job_scout.notifications.service import event_counts, run_results
from tests.scraper.helpers import make_job

SINCE = datetime(2026, 11, 17, 10, 0, tzinfo=UTC)


@pytest.fixture
async def db(db_factory: async_sessionmaker[AsyncSession]) -> async_sessionmaker[AsyncSession]:
    async with db_factory() as session:
        category = await session.scalar(select(Category).where(Category.slug == "ict"))
        assert category is not None
        for external_id, source, event, when in [
            ("a", "seek", "new", SINCE + timedelta(minutes=5)),
            ("b", "seek", "new", SINCE + timedelta(minutes=6)),  # sponsors a visa
            ("c", "seek", "closed", SINCE + timedelta(minutes=7)),
            ("d", "seek", "new", SINCE - timedelta(hours=1)),  # before this run
            ("e", "indeed", "updated", SINCE + timedelta(minutes=8)),  # not counted
            ("f", "indeed", "new", SINCE + timedelta(minutes=9)),
        ]:
            job = make_job(category.id, external_id)
            job.source = source
            job.visa_sponsor = external_id == "b"
            session.add(job)
            await session.flush()
            session.add(
                JobEvent(job_id=job.id, category_id=category.id, event_type=event, occurred_at=when)
            )
        await session.commit()
    return db_factory


async def test_event_counts_are_per_source_since_the_run_started(
    db: async_sessionmaker[AsyncSession],
) -> None:
    assert await event_counts(SINCE, db) == {"seek": (2, 1, 1), "indeed": (1, 0, 0)}


async def test_run_results_attach_counts_to_each_dag(
    db: async_sessionmaker[AsyncSession],
) -> None:
    results = await run_results(
        ["job_scout_seek_daily", "job_scout_iamexpat_daily"], int(SINCE.timestamp()), db
    )
    assert [(r.dag, r.state, r.new, r.closed, r.visa) for r in results] == [
        ("job_scout_seek_daily", "success", 2, 1, 1),
        ("job_scout_iamexpat_daily", "success", 0, 0, 0),
    ]
