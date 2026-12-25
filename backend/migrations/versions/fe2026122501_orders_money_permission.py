"""orders:money — recording/returning order money is its own permission.

Revision ID: fe2026122501
Revises: fe2026122419
Create Date: 2026-12-25

`orders:write` is the fulfilment pen (confirm, prepare, ship, deliver).
It also used to authorise every money act on an order — manual payments,
COD collection/settlement, refunds, cancelling, recording a return — so
any picker login held the whole till. Those routes now need
`orders:money`, granted to owner/admin/manager (the roles that already
hold `pos:override`); staff/cashier keep picking only. The owner can
grant it on to a trusted role afterwards.

`scripts/provision.py` seeds new tenants; this brings existing databases
to the same matrix. Idempotent: safe to re-run.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026122501"
down_revision: str | None = "fe2026122419"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO permissions (id, code, resource, action)
        VALUES (gen_random_uuid(), 'orders:money', 'orders', 'money')
        ON CONFLICT (code) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r, permissions p
        WHERE r.code IN ('owner', 'admin', 'manager') AND p.code = 'orders:money'
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT id FROM permissions WHERE code = 'orders:money')
        """
    )
    op.execute("DELETE FROM permissions WHERE code = 'orders:money'")
