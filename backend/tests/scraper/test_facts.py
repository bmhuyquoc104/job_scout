from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.jobs.models import Job
from job_scout.scraper.facts import recompute
from tests.scraper.helpers import make_job


async def test_recompute_rereads_every_fact_from_the_stored_ad(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
) -> None:
    factory, category_id = scrape_db
    async with factory() as session, session.begin():
        job = make_job(category_id, "stale", "Senior Python Developer")
        job.salary_label = "$120,000 per year"
        job.job_description = "5+ years of Python. Visa sponsorship available."
        session.add(job)

    assert await recompute(factory) == 1
    assert await recompute(factory) == 0  # already up to date

    async with factory() as session:
        stored = (await session.scalars(select(Job))).one()
    assert (stored.annual_salary_min, stored.seniority) == (120_000, "senior")
    assert (stored.required_years, stored.visa_sponsor) == (5, True)
    assert "python" in [skill.lower() for skill in stored.skills]
