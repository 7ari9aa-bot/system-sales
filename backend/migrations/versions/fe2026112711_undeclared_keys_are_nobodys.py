"""An undeclared application key is nobody's right, subscribed today or later.

2710 reconciled the accounts that are subscribed. The rows that stayed behind belong to
accounts with no live subscription, and they are not inert: starting a subscription adds
only the keys the account is missing, so the leftover `apparel.*` rows — a sector name,
not an application any manifest declares — would be read by the gate the moment that
account subscribes, and the paid plans' applications would come along with them.

So the purge is unconditional. It is the same statement ``reconcile_statements`` now
runs first, which keeps the migration and the code from drifting apart again.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.modules.applications.inclusions import reconcile_statements

revision = "fe2026112711"
down_revision = "fe2026112710"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Static harness (tests/test_migrations.py) calls upgrade() with no live
        # connection: there is nothing to purge, same guard as 0316/0515.
        return
    purge, params = reconcile_statements()[0]
    bind.execute(sa.text(purge), params)


def downgrade() -> None:
    """Not reversible: the deleted rows name applications that do not exist."""
    pass
