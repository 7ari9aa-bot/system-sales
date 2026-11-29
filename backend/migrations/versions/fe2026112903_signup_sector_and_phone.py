"""The two facts a signup now carries: who to call, and which application it opens on.

`tenants.application_key` is not decoration. It is what provisioning reads to decide which
inclusion keys the account gets, and it is what the dashboard, the settings and the feature
list are built from, so it has to be stored at the moment the choice is made. Existing rows
are backfilled to `apparel`: every account that predates the choice is a clothing store,
because that is the platform's only live sector.

`users.phone` is the number support calls when a store cannot sell. It is nullable because
provider signups never asked for it, and it is deliberately NOT unique: two staff members at
one shop can share the shop's landline, and a shared number is not a duplicate account.

Revision ID: fe2026112903
Revises: fe2026112902
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "fe2026112903"
down_revision = "fe2026112902"
branch_labels = None
depends_on = None

TENANTS = "tenants"
USERS = "users"


def upgrade() -> None:
    op.add_column(
        USERS,
        sa.Column("phone", sa.String(length=32), nullable=True),
    )
    op.add_column(
        TENANTS,
        sa.Column(
            "application_key",
            sa.String(length=64),
            nullable=False,
            server_default="apparel",
        ),
    )
    # The server default stays: a row inserted by an older writer (a script, a fixture, an
    # admin tool that predates the column) must still land on a sector rather than fail.
    op.execute(
        sa.text(
            f"UPDATE {TENANTS} SET application_key = 'apparel' "
            "WHERE application_key IS NULL OR application_key = ''"
        )
    )


def downgrade() -> None:
    op.drop_column(TENANTS, "application_key")
    op.drop_column(USERS, "phone")
