from uuid import uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.categories.models import Category
from job_scout.jobs import compare
from job_scout.jobs.models import Job
from job_scout.scraper.discovery import reconcile_active_jobs
from job_scout.scraper.models import JobDraft
from job_scout.scraper.persistence import save_drafts
from tests.scraper.helpers import make_job

Factory = async_sessionmaker[AsyncSession]


@pytest.mark.parametrize(
    ("asked", "expected"),
    [("c#", 1), ("c++", 1), (".net", 1), ("data engineer", 1), ("senior data engineers", 1)],
)
async def test_a_compared_title_counts_only_jobs_with_its_words(
    scrape_db: tuple[Factory, object], asked: str, expected: int
) -> None:
    factory, category_id = scrape_db
    async with factory() as session, session.begin():
        for title in ("C# Developer", "C++ Developer", "ASP.NET Developer", "Data Engineer",
                      "Data Analyst", "Cloud Architect"):  # fmt: skip
            session.add(make_job(category_id, str(uuid4()), title))

    async with factory() as session:
        rows = (await compare.compare_job(session, asked)).countries

    assert next(row for row in rows if row.country == "NZ").open_jobs == expected


async def test_disabled_categories_are_not_counted(scrape_db: tuple[Factory, object]) -> None:
    factory, _ = scrape_db
    async with factory() as session, session.begin():
        disabled = await session.scalar(select(Category).where(Category.slug == "sales"))
        session.add(make_job(disabled.id, "hidden", "Zebra Keeper"))

    async with factory() as session:
        compared = (await compare.compare_job(session, "zebra keeper")).countries
        visas = await compare.visa_by_country(session)

    assert sum(row.open_jobs for row in compared) == 0
    assert sum(row.open_jobs for row in visas) == 0


async def test_a_draft_that_left_the_board_is_not_retried_until_it_returns(
    scrape_db: tuple[Factory, object],
) -> None:
    factory, category_id = scrape_db
    await save_drafts(factory, category_id, [("gone", {"id": "gone"})])
    async with factory() as session, session.begin():
        await session.execute(update(JobDraft).values(status="failed", attempts=1))
        scan_started_at = await session.scalar(select(func.clock_timestamp()))

    async def status() -> str:
        async with factory() as session:
            return (await session.scalars(select(JobDraft.status))).one()

    await reconcile_active_jobs(factory, category_id, scan_started_at, "seek")
    assert await status() == "delisted"

    await save_drafts(factory, category_id, [("gone", {"id": "gone"})])
    assert await status() == "pending"
    async with factory() as session:
        assert (await session.scalars(select(Job))).all() == []
