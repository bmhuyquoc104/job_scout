from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.scraper.models import JobDraft
from job_scout.scraper.seek_client import stable_payload
from tests.scraper.helpers import source_listing


async def _status(factory: async_sessionmaker[AsyncSession]) -> str:
    async with factory() as session:
        return (await session.scalars(select(JobDraft.status))).one()


def test_seek_drops_its_per_request_noise() -> None:
    payload = {
        **source_listing("noisy"),
        "tracking": "a",
        "solMetadata": "x",
        "listingDateDisplay": "1d ago",
    }

    # Left in, every re-seen listing would look changed and be enriched again.
    assert stable_payload(payload) == source_listing("noisy")
