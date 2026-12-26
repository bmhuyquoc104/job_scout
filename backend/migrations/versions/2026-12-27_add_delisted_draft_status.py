"""let a draft that left its board be marked delisted

Revision ID: a7d2c9e4b816
Revises: f4c8e2a6b013
Create Date: 2026-12-27 10:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7d2c9e4b816"
down_revision: str | Sequence[str] | None = "f4c8e2a6b013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "status IN ('pending', 'eligible', 'ineligible', 'failed')"
NEW = "status IN ('pending', 'eligible', 'ineligible', 'failed', 'delisted')"
NAME = op.f("job_draft_valid_status_check")  # op.f: the name is already final


def _swap(condition: str) -> None:
    op.drop_constraint(NAME, "job_draft", type_="check")
    op.create_check_constraint(NAME, "job_draft", condition)


def upgrade() -> None:
    _swap(NEW)


def downgrade() -> None:
    # Exhausted, not pending: the older code would publish a departed ad it retried.
    op.execute("UPDATE job_draft SET status = 'failed', attempts = 3 WHERE status = 'delisted'")
    _swap(OLD)
