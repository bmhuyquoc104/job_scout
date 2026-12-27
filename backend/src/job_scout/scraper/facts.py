"""Everything derived from a job ad's text, so a new fact is added in one place.

After changing a rule, `python -m job_scout.scraper.facts` rereads the stored ads.
"""

import asyncio
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.core.logging import configure_logging
from job_scout.jobs.models import Job
from job_scout.matching.fit import analyze_job
from job_scout.scraper.normalization import classify_seniority, parse_salary, pay_period

logger = logging.getLogger(__name__)


def job_facts(position: str, description: str, salary_label: str) -> dict[str, Any]:
    salary_min, salary_max = parse_salary(salary_label)
    return {
        "pay_period": pay_period(salary_label),
        "annual_salary_min": salary_min,
        "annual_salary_max": salary_max,
        "seniority": classify_seniority(position),
        **analyze_job(position, description),
    }


async def recompute(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """Bring every stored job's facts up to date with the current rules; how many changed."""
    changed = 0
    async with session_factory() as session, session.begin():
        # shortcut: loads every job at once; batch it if the table outgrows memory.
        for job in await session.scalars(select(Job)):
            facts = job_facts(job.position, job.job_description, job.salary_label)
            stale = {k: v for k, v in facts.items() if getattr(job, k) != v}
            for key, value in stale.items():
                setattr(job, key, value)
            changed += bool(stale)
    return changed


def main() -> None:
    from job_scout.database import session_factory

    configure_logging()
    logger.info("Recomputed facts: %d job(s) changed", asyncio.run(recompute(session_factory)))


if __name__ == "__main__":
    main()
