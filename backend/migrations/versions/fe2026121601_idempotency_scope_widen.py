"""Widen ``idempotency_keys.scope`` to fit the ingest dedupe scope.

Revision ID: fe2026121601
Revises: fe2026121501
Create Date: 2026-12-16

The column was varchar(63), sized for the old ``webhook:<channel>`` scope.
Ingest now scopes dedupe by tenant AND customer identity
(``webhook:<channel>:<tenant uuid>:<channel>:<customer_ref>``, so one
customer's provider id cannot dedupe away another's), which is ~74 chars
for WhatsApp and up to ~311 when the customer_ref is an email address.
Every such insert died with StringDataRightTruncationError, rolling back
the whole webhook batch. 512 covers the longest customer_ref any channel
carries; existing rows are untouched and keep matching their scope.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121601"
down_revision: str | None = "fe2026121501"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "idempotency_keys",
        "scope",
        existing_type=sa.String(length=63),
        type_=sa.String(length=512),
        existing_nullable=False,
    )


def downgrade() -> None:
    # Scopes longer than 63 chars cannot be shortened without colliding
    # distinct customers' dedupe units. Refuse loudly while such rows
    # exist instead of truncating them into each other.
    bind = op.get_bind()
    long_scopes = bind.execute(
        sa.text("SELECT count(*) FROM idempotency_keys WHERE length(scope) > 63")
    ).scalar_one()
    if long_scopes:
        raise RuntimeError(
            f"cannot downgrade fe2026121601: {long_scopes} idempotency scope(s) "
            "exceed 63 characters; let them expire or remove them first — "
            "truncating a scope would merge distinct dedupe units"
        )
    op.alter_column(
        "idempotency_keys",
        "scope",
        existing_type=sa.String(length=512),
        type_=sa.String(length=63),
        existing_nullable=False,
    )
