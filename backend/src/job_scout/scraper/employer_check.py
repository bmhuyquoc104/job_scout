"""What a country does with a listing's employer before the listing becomes a job.

`employer_check(country)` owns everything that needs (browser, cache, register), so enrichment
never asks which country it is in. A country with a gate also sets `employer_check` in COUNTRIES.
"""

import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any

from playwright.async_api import async_playwright

from job_scout.core.errors import AppError
from job_scout.scraper import immigration_client, ind_register
from job_scout.scraper.normalization import normalize_text

logger = logging.getLogger(__name__)


class CheckLost(Exception):
    """The check cannot run for any further listing, so the run must stop."""


@dataclass(frozen=True)
class Verdict:
    eligible: bool = True
    note: str = ""  # added to the description of a job that is kept
    result: dict[str, Any] | None = None  # the register's full answer, stored for audit

    def job_fields(self) -> dict[str, str]:
        if self.eligible and self.result is not None:
            return immigration_client.extract_immigration_fields(self.result)
        return {"nzbn": "", "trading_name": ""}


Check = Callable[[str], Awaitable[Verdict]]  # takes the company name


@contextlib.asynccontextmanager
async def _nz_accreditation() -> AsyncIterator[Check]:
    """Only employers on Immigration NZ's accredited list are kept."""
    cache: dict[str, dict[str, Any]] = {}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page()

            async def check(company: str) -> Verdict:
                nonlocal page
                key = normalize_text(company).casefold()
                result = cache.get(key)
                if result is None:
                    try:
                        result = await immigration_client.check_accreditation(page, company)
                    except Exception as exc:
                        if "page crashed" in f"{exc} {exc.__cause__}".lower():
                            # A crashed Chromium page fails every later lookup; start a new one.
                            logger.warning("Browser page crashed; opening a new one")
                            with contextlib.suppress(Exception):  # the dead page may not close
                                await page.close()
                            try:
                                page = await browser.new_page()
                            except Exception as lost:
                                raise CheckLost("The browser cannot open a new page") from lost
                        raise
                    cache[key] = result
                return Verdict(eligible=immigration_client.is_accredited(result), result=result)

            yield check
        finally:
            await browser.close()


@contextlib.asynccontextmanager
async def _nl_sponsor_note() -> AsyncIterator[Check]:
    """Every employer is kept; recognised visa sponsors are pointed out."""
    try:
        sponsors = await ind_register.fetch_register()
    except AppError as exc:  # a missing note never fails a job
        logger.warning("IND register unavailable; Dutch jobs get no sponsor note: %s", exc)
        sponsors = set()

    async def check(company: str) -> Verdict:
        found = ind_register.is_recognised_sponsor(company, sponsors)
        return Verdict(note=ind_register.NOTE if found else "")

    yield check


@contextlib.asynccontextmanager
async def _no_check() -> AsyncIterator[Check]:
    async def check(_: str) -> Verdict:
        return Verdict()

    yield check


CHECKS: dict[str, Callable[[], AbstractAsyncContextManager[Check]]] = {
    "NZ": _nz_accreditation,
    "NL": _nl_sponsor_note,
}


def employer_check(country: str) -> AbstractAsyncContextManager[Check]:
    return CHECKS.get(country, _no_check)()
