from types import SimpleNamespace

import pytest
from pypdf.errors import DependencyError

from job_scout.core.errors import AppError, ErrorCode, SourceRequestError
from job_scout.matching import service
from job_scout.scraper import iamexpat


async def test_a_taken_down_iamexpat_job_does_not_stop_the_scrape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def request(_: object, __: str, url: str, **___: object) -> SimpleNamespace:
        if url.endswith("/gone"):
            raise SourceRequestError(f"{url} failed: status 404", 404)
        return SimpleNamespace(text="")

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(iamexpat.http_client, "request", request)
    monkeypatch.setattr(iamexpat.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(iamexpat, "parse_list_page", lambda _: ["/gone", "/open"])
    monkeypatch.setattr(iamexpat, "parse_job_page", lambda _, href: {"id": href})

    assert await anext(iamexpat.pages(object(), "NL")) == [{"id": "/open"}]


def test_a_pdf_that_cannot_be_decrypted_is_an_invalid_cv(monkeypatch: pytest.MonkeyPatch) -> None:
    def encrypted(*_: object) -> None:
        raise DependencyError("cryptography>=3.1 is required for AES algorithm")

    monkeypatch.setattr(service, "PdfReader", encrypted)

    with pytest.raises(AppError) as error:
        service.read_cv(b"%PDF-1.7")

    assert error.value.code is ErrorCode.INVALID_CV_FILE
