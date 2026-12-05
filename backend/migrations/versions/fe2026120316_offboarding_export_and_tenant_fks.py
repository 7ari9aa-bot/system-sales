"""Offboarding retention export record + FK for every tenant_id table.

Revision ID: fe2026120316
Revises: fe2026120315
Create Date: 2026-12-05

Two changes, one migration (platform-validation §5 and §6):

1. The pre-delete export record (§5). ``tenants`` gains four columns so
   the `deleted` transition can prove an export happened before the purge:
   ``data_export_path`` / ``data_exported_at`` (the §49 export written to
   disk by ``identity.services.offboarding.record_data_export``) and
   ``data_export_waived`` / ``data_export_waived_at`` (the explicit,
   audited waive). The gate itself lives in
   ``TenantLifecycleService.transition`` — the columns are only the record
   it reads.

2. The missing tenant FKs (§6). The live-schema census (229 tables carry a
   ``tenant_id`` column) found 30 without any FK to ``tenants`` — the
   tables the runtime census in ``offboarding.tenant_scoped_tables`` used
   to "cover by construction". The database now enforces the invariant
   for every writer, not just the offboarding path:

   * ON DELETE RESTRICT — ledger / financial / audit-adjacent. A plain
     DELETE FROM tenants must be refused while these rows exist, so no
     purge path can silently drop money or audit history; the ordered
     offboarding delete removes them first (the guarded ones via the
     SECURITY DEFINER function):
     agent_versions (published-version immutability), chart_of_accounts
     (accounts anchor financial_entries), customer_accounts (customer
     balances), customer_ledger (append-only ledger), effect_ledger
     (idempotency ledger), financial_entries (double-entry ledger),
     financial_transactions (parent of financial_entries),
     security_events and security_notices (audit-adjacent).
   * ON DELETE CASCADE — strictly owned children with no independent
     retention value, matching the ``TenantMixin`` model declaration
     (``ondelete="CASCADE"``) and the 197 existing tenant FKs that
     already cascade: agent_deployments, authority_leases,
     autonomy_budgets, budget_reservations, call_legs, call_recordings,
     call_sessions, calls, campaign_runs, capability_grants,
     inbound_message_dedupe, ivr_sessions, journey_runs, journeys,
     notification_digests, notification_preferences, phone_numbers,
     sagas, source_of_truth_policies, tenant_restore_jobs,
     webhook_events.

   Each FK is added NOT VALID and then VALIDATEd: on a populated
   database the add takes no long scan lock, and the validate fails
   loudly if orphan rows exist instead of silently leaving them. On an
   empty database both steps are trivial.

   Consequence the code accounts for: with RESTRICT FKs in place, the
   hourly sweep (``OffboardingWorker.run_once``) can no longer purge via
   a bare ORM ``session.delete(tenant)`` — it would be refused while
   ledger rows exist. It now goes through the ordered
   ``delete_tenant`` instead (same change, same round).

Merge-time note: this extends the identity chain, so marketing's 0511
re-points to 0316 at merge time (not 0315 as the intake-reconciliation
report assumed when the identity head was 0315).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120316"
down_revision: str | None = "fe2026120315"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: (table, ON DELETE action). RESTRICT first, then CASCADE — see the
#: module docstring for the per-table justification.
_TENANT_FKS: tuple[tuple[str, str], ...] = (
    # Ledger / financial / audit-adjacent: refuse a plain tenant delete.
    ("agent_versions", "RESTRICT"),
    ("chart_of_accounts", "RESTRICT"),
    ("customer_accounts", "RESTRICT"),
    ("customer_ledger", "RESTRICT"),
    ("effect_ledger", "RESTRICT"),
    ("financial_entries", "RESTRICT"),
    ("financial_transactions", "RESTRICT"),
    ("security_events", "RESTRICT"),
    ("security_notices", "RESTRICT"),
    # Strictly owned children: no independent retention value.
    ("agent_deployments", "CASCADE"),
    ("authority_leases", "CASCADE"),
    ("autonomy_budgets", "CASCADE"),
    ("budget_reservations", "CASCADE"),
    ("call_legs", "CASCADE"),
    ("call_recordings", "CASCADE"),
    ("call_sessions", "CASCADE"),
    ("calls", "CASCADE"),
    ("campaign_runs", "CASCADE"),
    ("capability_grants", "CASCADE"),
    ("inbound_message_dedupe", "CASCADE"),
    ("ivr_sessions", "CASCADE"),
    ("journey_runs", "CASCADE"),
    ("journeys", "CASCADE"),
    ("notification_digests", "CASCADE"),
    ("notification_preferences", "CASCADE"),
    ("phone_numbers", "CASCADE"),
    ("sagas", "CASCADE"),
    ("source_of_truth_policies", "CASCADE"),
    ("tenant_restore_jobs", "CASCADE"),
    ("webhook_events", "CASCADE"),
)


def upgrade() -> None:
    op.add_column("tenants", sa.Column("data_export_path", sa.Text(), nullable=True))
    op.add_column(
        "tenants", sa.Column("data_exported_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "tenants",
        sa.Column("data_export_waived", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "tenants",
        sa.Column("data_export_waived_at", sa.DateTime(timezone=True), nullable=True),
    )
    for table, action in _TENANT_FKS:
        constraint = f"{table}_tenant_id_fkey"
        op.execute(
            sa.text(
                f"ALTER TABLE public.{table} ADD CONSTRAINT {constraint} "
                f"FOREIGN KEY (tenant_id) REFERENCES public.tenants (id) "
                f"ON DELETE {action} NOT VALID"
            )
        )
    for table, _action in _TENANT_FKS:
        constraint = f"{table}_tenant_id_fkey"
        op.execute(sa.text(f"ALTER TABLE public.{table} VALIDATE CONSTRAINT {constraint}"))


def downgrade() -> None:
    for table, _action in _TENANT_FKS:
        op.drop_constraint(f"{table}_tenant_id_fkey", table, type_="foreignkey")
    op.drop_column("tenants", "data_export_waived_at")
    op.drop_column("tenants", "data_export_waived")
    op.drop_column("tenants", "data_exported_at")
    op.drop_column("tenants", "data_export_path")
