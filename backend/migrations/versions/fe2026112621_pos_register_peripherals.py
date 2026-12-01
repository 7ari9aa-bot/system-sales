"""The hardware attached to a till.

Revision ID: fe2026112621
Revises: fe2026112620

Section 08's Peripherals row was pending for an honest reason: nothing stored which
printer or drawer a register actually talks to. The ``print.*`` keys decided what a
receipt SAID and the browser's own dialog decided where it went, so a shop with two
tills and a network printer on each counter had nowhere to write that down, and a
page would have been a form writing rows nothing read.

Deliberate decisions:

- The row hangs off the REGISTER, not the profile. Two tills can share a profile and
  still sit on different counters with different printers.
- ``connection`` and ``address`` are constrained TOGETHER. ``browser`` is the till's
  own print dialog and therefore stores no address; every other connection must have
  one. A row claiming a device it cannot reach is worse than no row, and the check
  keeps that true for a writer that bypasses the service.
- At most one default per (register, kind) is a partial unique index, not a
  convention: the receipt path asks "the printer for this till" and must get one
  answer. ``is_default`` also cannot be true on a disabled row, because handing the
  till a device the shop switched off is a contradiction the page would
  have to untangle later.
- ``kind`` is a closed vocabulary in a CHECK, so a typo cannot create a device the
  receipt path silently ignores.
- RLS is FORCE plus the canonical ``tenant_isolation`` policy. A table with a
  ``tenant_id`` and no policy is readable by every shop.
- Grants are wrapped in a ``pg_roles`` guard because CI runs migrations BEFORE
  ``scripts/provision.py`` creates ``sales_app``.

No backfill: the table starts empty. A shop that configures nothing keeps printing
through the browser dialog exactly as before, which is what ``print_targets``
reports as ``source: browser``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026112621"
down_revision: str | None = "fe2026112620"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

_GRANT_SALES_APP = """DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
        {grant};
    END IF;
END
$$;"""


def _grant_sales_app(grant: str) -> str:
    return _GRANT_SALES_APP.format(grant=grant)


def _canonical_rls(table: str) -> None:
    """FORCE RLS plus exactly one policy, the shape the schema-wide gate expects."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )


def upgrade() -> None:
    op.create_table(
        "pos_register_peripherals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "register_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pos_registers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=31), nullable=False),
        sa.Column("name", sa.String(length=63), nullable=False),
        sa.Column("connection", sa.String(length=15), server_default="browser", nullable=False),
        sa.Column("address", sa.String(length=127), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ("
            "'receipt_printer', 'cash_drawer', 'barcode_scanner', "
            "'customer_display', 'scale', 'card_terminal'"
            ")",
            name="ck_pos_peripherals_kind",
        ),
        sa.CheckConstraint(
            "connection IN ('browser', 'network', 'usb', 'serial', 'bluetooth')",
            name="ck_pos_peripherals_connection",
        ),
        sa.CheckConstraint(
            "(connection = 'browser' AND address IS NULL) OR "
            "(connection <> 'browser' AND address IS NOT NULL)",
            name="ck_pos_peripherals_address",
        ),
        sa.CheckConstraint(
            "is_default = false OR is_active = true",
            name="ck_pos_peripherals_default_active",
        ),
        sa.UniqueConstraint(
            "tenant_id", "register_id", "kind", "name", name="uq_pos_peripherals_name"
        ),
    )
    # One default per (register, kind). The WHERE clause is what makes this a rule about
    # defaults instead of a rule about rows.
    op.create_index(
        "uq_pos_peripherals_default",
        "pos_register_peripherals",
        ["tenant_id", "register_id", "kind"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_index(
        "ix_pos_peripherals_tenant_register",
        "pos_register_peripherals",
        ["tenant_id", "register_id"],
    )

    _canonical_rls("pos_register_peripherals")
    op.execute(
        _grant_sales_app(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON pos_register_peripherals TO sales_app"
        )
    )


def downgrade() -> None:
    op.drop_table("pos_register_peripherals")
