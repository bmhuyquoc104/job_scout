from types import SimpleNamespace

from job_scout.scraper import http_client


async def test_a_rate_limited_request_waits_long_enough_before_retrying(monkeypatch) -> None:
    statuses = iter([429, 429, 200])
    waits: list[float] = []

    class Http:
        async def request(self, method, url):
            return SimpleNamespace(status_code=next(statuses))

    async def fake_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(http_client.asyncio, "sleep", fake_sleep)

    await http_client.request(Http(), "GET", "https://example.test")

    assert waits == [30, 60]


async def test_a_retry_is_logged_with_its_status_and_wait(monkeypatch, caplog) -> None:
    statuses = iter([429, 200])

    class Http:
        async def request(self, method, url):
            return SimpleNamespace(status_code=next(statuses))

    async def fake_sleep(seconds):
        pass

    monkeypatch.setattr(http_client.asyncio, "sleep", fake_sleep)

    with caplog.at_level("WARNING", logger=http_client.logger.name):
        await http_client.request(Http(), "GET", "https://example.test/page")

    assert "https://example.test/page" in caplog.text
    assert "status 429" in caplog.text
    assert "30" in caplog.text


def test_job_bank_client_uses_http_1_1_to_avoid_http_2_stream_resets() -> None:
    from job_scout.scraper import jobbank

    assert jobbank.client(country="CA").http_version == "v1"
