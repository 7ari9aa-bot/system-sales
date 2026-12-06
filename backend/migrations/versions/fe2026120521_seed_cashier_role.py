"""Seed the cashier role for existing databases (UX round 2, N7 / BUG-C).

Revision ID: fe2026120521
Revises: fe2026120520
Create Date: 2026-12-06 14:00:00.000000

``team.default_role`` defaults to ``"cashier"`` in the settings registry, but
no cashier role was ever seeded: ``scripts/provision.py`` planted
owner/manager/staff only, and nothing else writes the ``roles`` table. Every
invite without an explicit role therefore died in
``TenantService.invite`` with ``ValidationError("unknown role: cashier")`` —
the default new member could never be invited.

``scripts/provision.py`` now seeds cashier for new databases; this brings
existing databases to the same matrix, following the precedent of
fe2026120312 (``pii:read``): provision seeds new tenants, the migration
seeds the ones already there. The cashier holds exactly the staff
permission set — the till runs on orders/customers, and ``pos:override``
stays manager-only — copied from staff's live grants rather than
re-listed, so the two frontline roles cannot drift apart.

Idempotent: safe to re-run. A database provisioned after the seed change
already has the row; the ``ON CONFLICT`` guards make the upgrade a no-op
there, and the grant copy inserts nothing twice.

Downgrade removes exactly what the upgrade added: the cashier grants,
then the role row. Memberships and invitations that reference the role
survive — both FKs are ``ON DELETE SET NULL`` — they simply lose the
role, the same as a member removal.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120521"
down_revision: str | None = "fe2026120520"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO roles (id, code, name, description)
        VALUES (
            gen_random_uuid(),
            'cashier',
            'Cashier',
            'Frontline: point of sale — sells, takes payments, works a shift'
        )
        ON CONFLICT (code) DO NOTHING
        """
    )
    # The cashier holds exactly the staff set, copied from staff's live
    # grants — not re-listed — so the two frontline roles cannot drift.
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT c.id, rp.permission_id
        FROM roles c, role_permissions rp
        WHERE c.code = 'cashier'
          AND rp.role_id = (SELECT id FROM roles WHERE code = 'staff')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE role_id IN (SELECT id FROM roles WHERE code = 'cashier')
        """
    )
    op.execute("DELETE FROM roles WHERE code = 'cashier'")
