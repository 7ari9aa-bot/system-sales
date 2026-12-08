"""Live rights equal the plan's promise: no undeclared application, nothing missing.

The rows that decide what a screen may open were written before the promise lived in
code, and the production table shows the drift: every plan carried fourteen keys for
every account, seven of them ``apparel.*`` — a sector name, not an application any
manifest declares, so the gate could never grant them — and every plan carried the same
set, so a free account held the paid plans' applications. Meanwhile ``growth.marketing``
was missing from plans that promise it, and the applications screen showed a paying
account refused an application it had bought.

The statements come from ``reconcile_statements`` so the migration and the tests run the
same SQL instead of a one-off session nobody can repeat.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.modules.applications.inclusions import reconcile_statements

revision = "fe2026112710"
down_revision = "fe2026112709"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Static harness (tests/test_migrations.py) calls upgrade() with no live
        # connection: there is nothing to reconcile, same guard as 0316/0515.
        return
    for statement, params in reconcile_statements():
        bind.execute(sa.text(statement), params)


def downgrade() -> None:
    """Not reversible: re-inserting rows for applications that do not exist is worse."""
    pass
