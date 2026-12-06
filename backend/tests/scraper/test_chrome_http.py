from types import SimpleNamespace

from job_scout.scraper import chrome_http


async def test_a_rate_limited_request_waits_long_enough_before_retrying(monkeypatch) -> None:
    statuses = iter([429, 429, 200])
    waits: list[float] = []

    class Http:
        async def request(self, method, url):
            return SimpleNamespace(status_code=next(statuses))

    async def fake_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(chrome_http.asyncio, "sleep", fake_sleep)

    await chrome_http.request(Http(), "GET", "https://example.test")

    assert waits == [30, 60]
