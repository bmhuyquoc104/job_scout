import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import delete, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from job_scout.categories.models import Category
from job_scout.config import settings
from job_scout.green_list.models import GreenListRole
from job_scout.jobs.models import Job, JobEvent
from job_scout.scraper.models import JobDraft

os.environ.setdefault("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", "/var/run/docker.sock")

from testcontainers.community.postgres import PostgresContainer

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def postgres_url() -> str:
    with PostgresContainer(
        "postgres:18-alpine",
        username="job_scout_test",
        password="job_scout_test",
        dbname="job_scout_test",
    ) as postgres:
        database_url = make_url(postgres.get_connection_url()).set(drivername="postgresql+asyncpg")
        env = {**os.environ, "DATABASE_URL": database_url.render_as_string(hide_password=False)}
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        if result.returncode:
            raise RuntimeError(f"Test database migration failed:\n{result.stderr}")
        yield database_url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def async_test_database_url(postgres_url: str) -> str:
    return postgres_url


@pytest.fixture(scope="session")
def sync_test_database_url(postgres_url: str) -> str:
    return make_url(postgres_url).set(drivername="postgresql").render_as_string(hide_password=False)


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever .env holds, no test can use the real chat model key; tests use a fake server."""
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "llm_model", "")
    monkeypatch.setattr(settings, "llm_min_interval", 0)
    monkeypatch.setattr(settings, "chat_vocab_ttl", 0)


@pytest.fixture
async def db_engine(async_test_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(async_test_database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_factory(db_engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Real commits (the code under test compares transaction times), cleared before and after."""
    factory = async_sessionmaker(db_engine, expire_on_commit=False)

    async def clear() -> None:
        async with factory() as session, session.begin():
            for table in (JobEvent, JobDraft, Job, GreenListRole):  # role events cascade
                await session.execute(delete(table))

    await clear()
    try:
        yield factory
    finally:
        await clear()


@pytest.fixture
async def scrape_db(
    db_factory: async_sessionmaker[AsyncSession],
) -> tuple[async_sessionmaker[AsyncSession], UUID]:
    async with db_factory() as session:
        category = await session.scalar(select(Category).where(Category.slug == "ict"))
    assert category is not None
    return db_factory, category.id
