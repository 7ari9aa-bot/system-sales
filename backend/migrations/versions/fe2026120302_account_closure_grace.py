"""Account closure gets a grace period it can be cancelled inside.

The request existed but nothing ever executed it: it sat `pending` until a human
decided, so "close my account" was a note, not a promise. This adds the deadline
the person is told about: ``effective_at`` = now + 14 days at request time, and a
partial index for the sweep that runs the request when the deadline passes.

Rows written before this column are treated as due by the sweep (null sorts
first in the predicate), because their owners already waited without a date.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120302"
down_revision: str | None = "fe2026120301"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "account_closure_requests",
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_account_closure_due",
        "account_closure_requests",
        ["effective_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("ix_account_closure_due", table_name="account_closure_requests")
    op.drop_column("account_closure_requests", "effective_at")
