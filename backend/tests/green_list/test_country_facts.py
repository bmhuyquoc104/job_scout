import pytest
from httpx import AsyncClient

from job_scout.core.countries import COUNTRIES


@pytest.mark.parametrize("code", list(COUNTRIES))
async def test_the_list_says_how_to_read_itself(green_api: AsyncClient, code: str) -> None:
    body = (await green_api.get(f"/api/green-list?country={code}")).json()

    assert COUNTRIES[code].name in body["labels"]["intro"]
    assert body["labels"]["code_label"] and body["labels"]["pathway_label"]
    if code not in ("NZ", "AU"):  # the other two use ANZSCO codes; nobody else does
        assert "ANZSCO" not in body["labels"]["code_label"] + body["labels"]["intro"]
        assert "CSOL roles" not in body["labels"]["intro"]
