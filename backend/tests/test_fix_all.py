from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.chat import service as chat
from job_scout.jobs import compare
from job_scout.jobs.models import Job
from job_scout.jobs.schemas import JobQuery
from job_scout.jobs.service import job_filters
from job_scout.jobs.titles import core_words
from tests.scraper.helpers import make_job


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ("front-end developer", "Frontend Developer"),
        ("frontend developer", "Front End Developer"),
        ("full stack developer", "Fullstack Developer"),
        ("developer java", "Senior Java Developer"),
        ("eng", "Data Engineer"),
    ],
)
async def test_the_table_and_the_comparison_match_a_title_the_same_way(
    scrape_db: tuple[async_sessionmaker[AsyncSession], object], asked: str, found: str
) -> None:
    factory, category_id = scrape_db
    async with factory() as session, session.begin():
        session.add(make_job(category_id, str(uuid4()), found))

    async with factory() as session:
        filters = job_filters(JobQuery(position=asked), category_id)
        listed = (await session.scalars(select(Job).where(*filters))).all()
        compared = (await compare.compare_job(session, asked)).countries

    assert len(listed) == 1
    assert sum(row.open_jobs for row in compared) == 1


@pytest.mark.parametrize(
    ("asked", "title", "count"),
    [
        ("devops", "Dev Ops Engineer", 1),
        ("devops engineer", "Dev-Ops Engineer", 1),
        ("R&D", "React Developer", 0),
        ("R&D", "R&D Engineer", 1),
        ("c developer", "Cloud Developer", 0),
        ("c developer", "C# Developer", 0),
        ("c developer", "C Developer", 1),
    ],
)
async def test_compound_and_short_words(
    scrape_db: tuple[async_sessionmaker[AsyncSession], object], asked: str, title: str, count: int
) -> None:
    factory, category_id = scrape_db
    async with factory() as session, session.begin():
        session.add(make_job(category_id, str(uuid4()), title))

    async with factory() as session:
        filters = job_filters(JobQuery(position=asked), category_id)
        listed = (await session.scalars(select(Job).where(*filters))).all()

    assert len(listed) == count


@pytest.mark.parametrize(
    ("asked", "title"),
    [
        ("entwickler", "Softwareentwickler"),
        ("ontwikkelaar", "Softwareontwikkelaar"),
        ("sql", "PostgreSQL Administrator"),
        ("trainee developer", "Trainee Developer"),
    ],
)
async def test_longer_words_match_inside_compound_titles(
    scrape_db: tuple[async_sessionmaker[AsyncSession], object], asked: str, title: str
) -> None:
    factory, category_id = scrape_db
    async with factory() as session, session.begin():
        session.add(make_job(category_id, str(uuid4()), title))
        session.add(make_job(category_id, str(uuid4()), "Developer"))

    async with factory() as session:
        filters = job_filters(JobQuery(position=" ".join(core_words(asked))), category_id)
        listed = (await session.scalars(select(Job.position).where(*filters))).all()

    assert title in listed
    if asked == "trainee developer":
        assert listed == [title]


async def test_a_level_word_is_not_corrected_as_a_typo(monkeypatch: pytest.MonkeyPatch) -> None:
    async def known(_: object) -> set[str]:
        return {"trainer", "developer"}

    monkeypatch.setattr(chat, "_known_title_words", known)

    assert await chat._fix_title(None, "trainee developer") == "trainee developer"
