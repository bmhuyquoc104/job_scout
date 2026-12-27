import httpx
import pytest

from job_scout.green_list import client as green_list_client
from job_scout.scraper import employmenthero, http_client


async def test_every_client_waits_out_a_rate_limit_the_same_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(http_client.asyncio, "sleep", fake_sleep)
    transport = httpx.MockTransport(lambda _: httpx.Response(429))

    async with httpx.AsyncClient(transport=transport) as http:
        for fetch in (
            lambda: employmenthero.fetch_list_page(http, 1, 1, country="NZ"),
            lambda: green_list_client.fetch_green_list(http),
        ):
            with pytest.raises(Exception, match="429"):
                await fetch()

    assert waits == [30, 60, 30, 60]
