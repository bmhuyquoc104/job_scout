from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.categories.models import Category
from job_scout.core.errors import AppError
from job_scout.jobs.models import Job, JobEvent, JobEventType
from job_scout.scraper import discovery, lifecycle, runner, seek_client
from job_scout.scraper.models import JobDraft
from tests.scraper.helpers import make_job, source_listing


async def test_reconcile_reactivates_seen_jobs_and_inactivates_absent_jobs(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
) -> None:
    from datetime import timedelta

    factory, category_id = scrape_db
    scan_started_at = datetime(2026, 11, 1, tzinfo=UTC)
    async with factory() as session:
        seen_job = make_job(category_id, "seen-again")
        seen_job.is_active = False
        absent_job = make_job(category_id, "not-seen")
        session.add_all(
            [
                seen_job,
                absent_job,
                JobDraft(
                    category_id=category_id,
                    external_id="seen-again",
                    raw_payload=source_listing("seen-again"),
                    status="eligible",
                    last_seen_at=scan_started_at + timedelta(seconds=1),
                ),
                JobDraft(
                    category_id=category_id,
                    external_id="not-seen",
                    raw_payload=source_listing("not-seen"),
                    last_seen_at=scan_started_at - timedelta(days=1),
                ),
            ]
        )
        await session.commit()

    await lifecycle.reconcile_active_jobs(factory, category_id, scan_started_at, source="seek")

    async with factory() as session:
        seen_job = await session.scalar(select(Job).where(Job.external_id == "seen-again"))
        absent_job = await session.scalar(select(Job).where(Job.external_id == "not-seen"))
        assert seen_job is not None and seen_job.is_active is True
        assert absent_job is not None and absent_job.is_active is False


async def test_empty_complete_scrape_marks_jobs_inactive_without_deleting_them(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
    fake_browser: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    run = getattr(runner, "run", None)
    assert callable(run), "run must exist"
    factory, category_id = scrape_db
    async with factory() as session:
        session.add_all([make_job(category_id, "old-1"), make_job(category_id, "old-2")])
        await session.commit()

    async def empty_page(_: object, __: Category, page: int) -> dict[str, Any]:
        assert page == 1
        return {"data": [], "totalCount": 0}

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(seek_client, "fetch_search_page", empty_page)
    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    summary = await run(factory, category_id, source="seek")

    async with factory() as session:
        jobs = (await session.scalars(select(Job).order_by(Job.external_id))).all()
        assert [job.external_id for job in jobs] == ["old-1", "old-2"]
        assert all(not job.is_active for job in jobs)
    assert summary.fetched == 0


async def test_reconcile_closes_ineligible_jobs_and_keeps_them_closed(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
) -> None:
    factory, category_id = scrape_db
    scan_started_at = datetime(2026, 11, 1, tzinfo=UTC)
    # external_id: (job is open before the run, draft status)
    cases = {
        "lost-accreditation": (True, "ineligible"),
        "stays-closed": (False, "ineligible"),
        "awaiting-check": (False, "pending"),
        "check-failed": (False, "failed"),
        "being-rechecked": (True, "pending"),
    }
    async with factory() as session:
        for external_id, (is_open, status) in cases.items():
            job = make_job(category_id, external_id)
            job.is_active = is_open
            draft = JobDraft(
                category_id=category_id,
                external_id=external_id,
                raw_payload=source_listing(external_id),
                status=status,
                last_seen_at=datetime(2026, 11, 2, tzinfo=UTC),
            )
            session.add_all([job, draft])
        await session.commit()

    await lifecycle.reconcile_active_jobs(factory, category_id, scan_started_at, source="seek")

    async with factory() as session:
        active = {job.external_id: job.is_active for job in await session.scalars(select(Job))}
    assert active == {
        "lost-accreditation": False,
        "stays-closed": False,
        "awaiting-check": False,
        "check-failed": False,
        "being-rechecked": True,
    }


async def test_a_job_closes_as_soon_as_its_ad_is_found_ineligible(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
) -> None:
    factory, category_id = scrape_db
    async with factory() as session:
        session.add(make_job(category_id, "rechecked"))
        await session.commit()

    for _ in range(2):  # a repeat result must not record a second closing
        await lifecycle.save_outcome(
            factory, category_id, "rechecked", status="ineligible", source="seek"
        )

    async with factory() as session:
        job = await session.scalar(select(Job))
        events = list(await session.scalars(select(JobEvent.event_type)))
    assert job is not None and job.is_active is False
    assert events == [JobEventType.CLOSED]


async def test_a_listed_but_unreadable_job_is_not_closed(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, category_id = scrape_db
    async with factory() as session, session.begin():
        session.add(
            JobDraft(
                category_id=category_id,
                source="employmenthero",
                external_id="broken",
                raw_payload={"title": "kept"},
                status="eligible",
            )
        )

    async def listing(*_: object) -> AsyncIterator[list[tuple[str, None]]]:
        yield [("broken", None), ("never-seen", None), ("fine", {"title": "ok"})]

    spec = replace(discovery.SOURCES["employmenthero"], listing=listing)
    monkeypatch.setitem(discovery.SOURCES, "employmenthero", spec)

    summary = await discovery.discover(factory, category_id, "employmenthero")

    async with factory() as session:
        draft = (
            await session.scalars(select(JobDraft).where(JobDraft.external_id == "broken"))
        ).one()
    assert draft.last_seen_at >= summary.scan_started_at
    assert (draft.status, draft.raw_payload) == ("eligible", {"title": "kept"})


async def test_unreadable_jobs_are_reported_in_the_log(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    factory, category_id = scrape_db

    async def listing(*_: object) -> AsyncIterator[list[tuple[str, None]]]:
        yield [("a", None), ("b", None), ("c", {"title": "readable"})]

    spec = replace(discovery.SOURCES["employmenthero"], listing=listing)
    monkeypatch.setitem(discovery.SOURCES, "employmenthero", spec)

    await discovery.discover(factory, category_id, "employmenthero")

    assert "2 job(s) listed but unreadable" in caplog.text


async def test_a_scan_that_opens_with_nothing_readable_fails(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, category_id = scrape_db

    async def listing(*_: object) -> AsyncIterator[list[tuple[str, None]]]:
        yield [("a", None), ("b", None)]

    spec = replace(discovery.SOURCES["employmenthero"], listing=listing)
    monkeypatch.setitem(discovery.SOURCES, "employmenthero", spec)

    # A broken parser must fail loudly, whichever board it is.
    with pytest.raises(AppError, match="nothing readable"):
        await discovery.discover(factory, category_id, "employmenthero")
