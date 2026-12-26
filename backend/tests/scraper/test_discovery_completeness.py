import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.scraper import arbeitnow, discovery


class _NoClient:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *_: object) -> None:
        return None


async def test_an_empty_filtered_first_page_does_not_fail_the_scan(
    scrape_db: tuple[async_sessionmaker[AsyncSession], UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    factory, category_id = scrape_db

    async def pages(*_: object) -> AsyncIterator[list[dict[str, Any]]]:
        yield []  # a page of Europe with no job for this country
        yield [{"id": "a", "title": "A"}]

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(arbeitnow, "client", lambda _: _NoClient())
    monkeypatch.setattr(arbeitnow, "pages", pages)
    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    summary = await discovery.discover(factory, category_id, "arbeitnow")

    assert summary.fetched == 1
