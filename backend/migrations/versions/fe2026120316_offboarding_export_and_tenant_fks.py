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

   Pre-flight orphan census (round 5, Data-H2) — run BEFORE deploying
   this migration against a non-empty database, because the first orphan
   in any table rolls the whole migration back (it is transactional) and
   the deploy is stuck until someone dispositions the orphans. Do NOT
   auto-delete orphans inside the migration: deleting orphan
   ``security_events`` / ``customer_ledger`` rows is deleting audit /
   ledger history, a conscious decision, not deploy-time improvisation.
   One SELECT per table (the 30 tables are the ``_TENANT_FKS`` list
   below):

       SELECT '<table>' AS table_name, count(*) AS orphan_count
         FROM public.<table>
        WHERE tenant_id NOT IN (SELECT id FROM public.tenants);

   Generate the 30 statements from the catalog so no table is
   forgotten (a table the list misses still fails VALIDATE the same
   way — this only keeps the census honest):

       SELECT format(
           'SELECT %L AS table_name, count(*)::bigint AS orphan_count '
           'FROM public.%I WHERE tenant_id NOT IN '
           '(SELECT id FROM public.tenants);',
           table_name, table_name)
         FROM information_schema.columns
        WHERE table_schema = 'public' AND column_name = 'tenant_id'
          AND table_name = ANY(ARRAY['agent_versions', ... 30 tables ...])
        ORDER BY table_name;

   Live-DB census, 2026-12-05 (read-only SELECTs against the production
   Supabase project ``sales`` via the Management API query endpoint):
   3 tenants; 0 orphan rows in all 27 of the 30 tables that exist there
   (``customer_accounts``, ``customer_ledger`` and
   ``source_of_truth_policies`` do not exist on the live schema yet —
   they arrive with a later branch — so there was nothing to count in
   them). Disposition: none needed; VALIDATE is expected to pass on the
   live database. If a future census finds orphans, the merge must wait
   for the owner's per-table disposition (delete vs. re-attribute)
   before this migration deploys.

   Deploy guard (Dec 6): production never ran the migrations that
   create customer_accounts / customer_ledger (fe2026112005) and
   source_of_truth_policies (f9b0c1d2e3f4) — they were added behind
   production's version — so the first ALTER TABLE below crashed the
   deploy with UndefinedTableError and the new pod crash-looped.
   upgrade() now asks information_schema which of the 30 tables exist
   and skips the rest; downgrade() drops only constraints that exist.
   The missing tables are NOT created here: that is pre-existing
   schema divergence, a separate decision. Regression test:
   test_0316_upgrade_skips_tables_missing_on_production in
   tests/test_migration_downgrade_roundtrip.py.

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


def _existing_tenant_tables() -> set[str]:
    """Tables from _TENANT_FKS that exist in schema public right now.

    Production never ran the migrations that create customer_accounts /
    customer_ledger (fe2026112005) and source_of_truth_policies
    (f9b0c1d2e3f4) — they were added behind production's version, so
    alembic considers them applied and the tables do not exist there.
    The unguarded ADD CONSTRAINT died on the first of them with
    UndefinedTableError and crash-looped the Dec 6 deploy. Skipping a
    table that does not exist keeps the deploy moving; its FK lands if
    and when the table arrives (a later migration — creating the tables
    is a separate schema-divergence decision, not this fix).

    Returns every table when the migration runs under a fake `op`
    (the static checks in tests/test_migrations.py replace `op` with a
    recorder whose get_bind() is None): there is no live catalog to
    ask, and the recorded SQL must stay the full set.
    """
    bind = op.get_bind()
    if bind is None:
        return {table for table, _ in _TENANT_FKS}
    rows = bind.execute(
        sa.text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
        ),
        {"tables": [table for table, _ in _TENANT_FKS]},
    )
    return {row[0] for row in rows}


def _existing_tenant_constraints() -> set[str]:
    """Constraint names from _TENANT_FKS that exist right now.

    The downgrade's mirror of the upgrade guard: after a guarded
    upgrade the FKs for missing tables were never created, so dropping
    them unconditionally would fail the same way. Checked against
    pg_constraint (not just the table) so the downgrade also stays
    correct if the tables arrive later without their FKs.
    """
    bind = op.get_bind()
    if bind is None:
        return {f"{table}_tenant_id_fkey" for table, _ in _TENANT_FKS}
    rows = bind.execute(
        sa.text(
            "SELECT conname FROM pg_constraint "
            "WHERE connamespace = 'public'::regnamespace "
            "AND conname = ANY(:names)"
        ),
        {"names": [f"{table}_tenant_id_fkey" for table, _ in _TENANT_FKS]},
    )
    return {row[0] for row in rows}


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
    existing = _existing_tenant_tables()
    for table, action in _TENANT_FKS:
        if table not in existing:
            continue
        constraint = f"{table}_tenant_id_fkey"
        op.execute(
            sa.text(
                f"ALTER TABLE public.{table} ADD CONSTRAINT {constraint} "
                f"FOREIGN KEY (tenant_id) REFERENCES public.tenants (id) "
                f"ON DELETE {action} NOT VALID"
            )
        )
    for table, _action in _TENANT_FKS:
        if table not in existing:
            continue
        constraint = f"{table}_tenant_id_fkey"
        op.execute(sa.text(f"ALTER TABLE public.{table} VALIDATE CONSTRAINT {constraint}"))


def downgrade() -> None:
    existing = _existing_tenant_constraints()
    for table, _action in _TENANT_FKS:
        constraint = f"{table}_tenant_id_fkey"
        if constraint not in existing:
            continue
        op.drop_constraint(constraint, table, type_="foreignkey")
    op.drop_column("tenants", "data_export_waived_at")
    op.drop_column("tenants", "data_export_waived")
    op.drop_column("tenants", "data_exported_at")
    op.drop_column("tenants", "data_export_path")
