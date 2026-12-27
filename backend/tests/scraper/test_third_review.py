from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.core.errors import AppError, SourceRequestError
from job_scout.scraper import iamexpat, runner
from job_scout.scraper.summary import ScrapeSummary


async def test_a_full_run_fails_when_every_attempted_listing_failed(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    factory, category_id = scrape_db

    async def discover(*_: object) -> SimpleNamespace:
        async with factory() as session:
            started = await session.scalar(runner.select(runner.func.now()))
        return SimpleNamespace(fetched=200, scan_started_at=started)

    async def enrich(*_: object) -> ScrapeSummary:
        return ScrapeSummary(category_id=category_id, fetched=10, attempted=10, failed=10)

    async def reconcile(*_: object) -> None:
        return None

    monkeypatch.setattr(runner, "discover", discover)
    monkeypatch.setattr(runner, "reconcile_active_jobs", reconcile)
    monkeypatch.setattr(runner, "enrich", enrich)

    summary = await runner.run(factory, category_id, source="seek")

    assert summary.fetched == 200
    assert summary.systemic_failure


async def test_iamexpat_fails_when_no_job_on_the_first_page_can_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def request(*_: object, **__: object) -> SimpleNamespace:
        return SimpleNamespace(text="")

    async def no_sleep(_: float) -> None:
        return None

    def unreadable(*_: object) -> None:
        raise SourceRequestError("gone", 404)

    monkeypatch.setattr(iamexpat.http_client, "request", request)
    monkeypatch.setattr(iamexpat.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(iamexpat, "parse_list_page", lambda _: ["/job/1", "/job/2"])
    monkeypatch.setattr(iamexpat, "parse_job_page", unreadable)

    with pytest.raises(AppError, match="first page"):
        await anext(iamexpat.pages(object(), "NL"))
