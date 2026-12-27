from __future__ import annotations

import pytest

from job_scout.scraper import employer_check, http_client, seek_client


@pytest.fixture
def fake_browser(monkeypatch: pytest.MonkeyPatch) -> None:

    class Page:
        async def close(self) -> None:
            return None

    class Browser:
        async def new_page(self) -> object:
            return Page()

        async def close(self) -> None:
            return None

    class Chromium:
        async def launch(self, *, headless: bool) -> Browser:
            assert headless is True
            return Browser()

    class Playwright:
        chromium = Chromium()

        async def __aenter__(self) -> Playwright:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

    class Http:
        async def close(self) -> None:
            return None

    async def no_description(*_: object) -> None:  # keep the search teaser; no network
        return None

    monkeypatch.setattr(employer_check, "async_playwright", Playwright, raising=False)
    monkeypatch.setattr(http_client, "client", Http)
    monkeypatch.setattr(seek_client, "fetch_description", no_description)
