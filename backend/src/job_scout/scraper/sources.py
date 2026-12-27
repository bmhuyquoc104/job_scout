"""Every job source behind one interface: what it covers, how it lists jobs, how it reads them.

Adding a source = add it to jobs/sources.py and here, with a migration for the check constraint.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from curl_cffi.requests import AsyncSession as HttpSession
from sqlalchemy import ColumnElement

from job_scout.categories.models import Category
from job_scout.core.countries import COUNTRIES
from job_scout.scraper import (
    arbeitnow,
    employmenthero,
    glassdoor,
    iamexpat,
    indeed,
    jobbank,
    seek_client,
)
from job_scout.scraper.normalization import (
    NormalizedListing,
    Page,
    build_description,
    normalize_listing,
)

# The job boards are searched for "IT", so each country's ICT category is where that search lands.
BOARD_CLASSIFICATION = "6281"
JOB_BOARD_DELAY = 1.0  # seconds between pages


@dataclass(frozen=True)
class Source:
    covers: tuple[ColumnElement[bool], ...]  # which categories a run of this source scrapes
    # Takes the category and the descriptions already saved; raises rather than stop early.
    listing: Callable[[Category, dict[str, str]], AsyncIterator[Page]]
    normalize: Callable[[dict[str, Any], str], NormalizedListing]  # (payload, country)
    describe: Callable[[dict[str, Any]], str]
    empty_is_complete: bool = False  # otherwise a scan that saw no job at all has failed
    wants_saved: bool = False  # lists faster when told which jobs are already saved
    # A fuller ad fetched while enriching: (client, external_id, country); None keeps `describe`.
    full_description: Callable[[HttpSession, str, str], Awaitable[str | None]] | None = None


def _board(module: ModuleType, *covers: ColumnElement[bool], wants_saved: bool = False) -> Source:
    async def listing(category: Category, saved: dict[str, str]) -> AsyncIterator[Page]:
        extra = {"known": saved} if wants_saved else {}
        async with module.client(category.country) as http:
            async for page in module.pages(http, category.country, **extra):
                yield [(p["id"], None if p.get("unreadable") else p) for p in page]
                await asyncio.sleep(JOB_BOARD_DELAY)

    return Source(
        covers=(Category.seek_classification_id == BOARD_CLASSIFICATION, *covers),
        listing=listing,
        normalize=lambda payload, _: module.normalize_listing(payload),
        describe=module.build_description,
        wants_saved=wants_saved,
    )


SOURCES: dict[str, Source] = {
    "seek": Source(
        covers=(Category.country.in_([c for c, v in COUNTRIES.items() if v.seek_host]),),
        listing=lambda category, _: seek_client.listing(category),
        normalize=normalize_listing,
        describe=build_description,
        empty_is_complete=True,
        full_description=lambda http, job_id, country: seek_client.fetch_description(
            http, job_id, country
        ),
    ),
    "employmenthero": Source(
        covers=(
            Category.employmenthero_sector_id.is_not(None),
            Category.country.in_(employmenthero.COUNTRIES_COVERED),
        ),
        listing=lambda category, _: employmenthero.listing(category),
        normalize=lambda payload, _: employmenthero.normalize_listing(payload),
        describe=employmenthero.build_description,
    ),
    "indeed": _board(indeed),
    "glassdoor": _board(glassdoor),
    "jobbank": _board(jobbank, Category.country.in_(jobbank.COUNTRIES_COVERED), wants_saved=True),
    "arbeitnow": _board(arbeitnow, Category.country.in_(list(arbeitnow.IN_COUNTRY))),
    "iamexpat": _board(iamexpat, Category.country.in_(iamexpat.COUNTRIES_COVERED)),
}
