"""pii:read — who may see a customer's phone and email (§146).

Revision ID: fe2026120312
Revises: fe2026120311
Create Date: 2026-12-03 21:20:00.000000

§146 redacts a customer's PII for any caller without ``pii:read``. The permission was
never created, so it was never granted, so ``_customer_summary`` nulled ``phone`` and
``email`` for EVERY caller — the owner included. The observable damage: ``POST
/customers`` echoed ``phone: null`` for the number the counter had just typed, and
``GET /customers/lookup`` matched the stored number while reporting none, so the
customer screen showed an empty field for a saved phone.

Owner-only, matching ``finance:read`` / ``purchasing:read``: a manager does not receive
PII by being a manager, and staff stay redacted by design. ``scripts/provision.py``
seeds new tenants; this brings existing databases to the same matrix.
Idempotent: safe to re-run.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120312"
down_revision: str | None = "fe2026120311"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO permissions (id, code, resource, action)
        VALUES (gen_random_uuid(), 'pii:read', 'pii', 'read')
        ON CONFLICT (code) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r, permissions p
        WHERE r.code = 'owner' AND p.code = 'pii:read'
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT id FROM permissions WHERE code = 'pii:read')
        """
    )
    op.execute("DELETE FROM permissions WHERE code = 'pii:read'")
