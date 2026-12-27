"""record salary threshold amount changes

Revision ID: b3e9d1f7a524
Revises: a7d2c9e4b816
Create Date: 2026-12-27 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3e9d1f7a524"
down_revision: str | Sequence[str] | None = "a7d2c9e4b816"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "event_type IN ('new', 'tier_changed', 'removed', 'restored')"
NEW = "event_type IN ('new', 'tier_changed', 'removed', 'restored', 'amount_changed')"
NAME = op.f("green_list_event_valid_event_type_check")  # op.f: the name is already final


def _swap(condition: str) -> None:
    op.drop_constraint(NAME, "green_list_event", type_="check")
    op.create_check_constraint(NAME, "green_list_event", condition)


def upgrade() -> None:
    _swap(NEW)


def downgrade() -> None:
    op.execute("DELETE FROM green_list_event WHERE event_type = 'amount_changed'")
    _swap(OLD)
