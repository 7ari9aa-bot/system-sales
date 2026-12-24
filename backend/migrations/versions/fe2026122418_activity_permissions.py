"""activity:read / activity:export — who may read the operations log.

Revision ID: fe2026122418
Revises: fe2026122417
Create Date: 2026-12-24

The operations log (سجل العمليات) is an audit surface: voids, discounts, price
changes, drawer movements, settings and role changes, logins. It used to answer
to ``orders:read``, which every cashier holds — the whole shop's exception
history readable from the till. It now needs its own permissions, granted to
owner and admin only (HAMED's default, 2026-12-24; a manager reviews exceptions
with the owner, a cashier never reads the log). Export is a separate code so
reading the screen does not automatically mean taking the file away; both
start owner/admin.

No new table: the log is a UNION over the real tables plus the existing
append-only ``audit_logs`` / ``tenant_settings_history``.

``scripts/provision.py`` seeds new tenants; this brings existing databases to
the same matrix. Idempotent: safe to re-run. Resequenced to fe2026122418 on merge (after
fe2026122417 shift cash custody).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026122418"
down_revision: str | None = "fe2026122417"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODES = (("activity", "read", "activity:read"), ("activity", "export", "activity:export"))


def upgrade() -> None:
    for resource, action, code in _CODES:
        op.execute(
            f"""
            INSERT INTO permissions (id, code, resource, action)
            VALUES (gen_random_uuid(), '{code}', '{resource}', '{action}')
            ON CONFLICT (code) DO NOTHING
            """
        )
        op.execute(
            f"""
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT r.id, p.id FROM roles r, permissions p
            WHERE r.code IN ('owner', 'admin') AND p.code = '{code}'
            ON CONFLICT DO NOTHING
            """
        )


def downgrade() -> None:
    for _resource, _action, code in _CODES:
        op.execute(
            f"""
            DELETE FROM role_permissions
            WHERE permission_id IN (SELECT id FROM permissions WHERE code = '{code}')
            """
        )
        op.execute(f"DELETE FROM permissions WHERE code = '{code}'")
