"""give salary thresholds their own amount column

Revision ID: c5a1f8d3e692
Revises: b3e9d1f7a524
Create Date: 2026-12-27 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5a1f8d3e692"
down_revision: str | Sequence[str] | None = "b3e9d1f7a524"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("green_list_role", sa.Column("amount", sa.String(32)))
    # Until now the amount sat in the occupation code, marked by the industry's prefix.
    op.execute(
        "UPDATE green_list_role SET amount = anzsco_code, anzsco_code = '' "
        "WHERE industry LIKE 'Salary threshold%'"
    )


def downgrade() -> None:
    op.execute("UPDATE green_list_role SET anzsco_code = amount WHERE amount IS NOT NULL")
    op.drop_column("green_list_role", "amount")
