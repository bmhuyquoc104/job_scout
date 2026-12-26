from dataclasses import dataclass
from uuid import UUID


@dataclass
class ScrapeSummary:
    category_id: UUID
    fetched: int = 0
    eligible: int = 0
    ineligible: int = 0
    failed: int = 0
    attempted: int = 0  # drafts enriched this run; `fetched` may count every listing

    @property
    def systemic_failure(self) -> bool:
        """Whether a run failed. Some bad listings are skipped (each is retried next run, up to
        3 times); only a run where every listing failed means something systemic."""
        return 0 < self.failed == self.attempted
