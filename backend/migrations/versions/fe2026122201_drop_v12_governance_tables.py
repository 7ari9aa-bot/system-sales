"""Drop the V12 governance tables.

Revision ID: fe2026122201
Revises: fe2026122101
Create Date: 2026-12-22

The V12 governance layer (``authority``, ``decisions``, ``evidence``,
``financial``) was removed from the code in the cleanup campaign: 36
endpoints with zero callers in the frontend, cashier, desktop, mobile,
AI tools, workers, webhooks or scripts, and a financial ledger no sale
or expense ever posted to. Its eleven tables were checked read-only
against production on 2026-12-22: every table held zero rows, and the
only foreign keys into them were their own. The upgrade still refuses
to run if any table has gained a row since — data that appeared after
the check must be settled by a human decision, never dropped silently.

The guarded offboarding function loses its ``financial_entries``
delete before the tables go (that table was one of the DELETE-revoked
guarded tables); ``scripts/provision.py`` loses the matching re-freeze
in the same change. Downgrade recreates the exact pre-drop schema
(empty tables, indexes, RLS policies), re-grants the app role, and
restores the guarded function with its ``financial_entries`` delete.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.versions import fe2026122002_customer_value_ledgers as _guarded
from migrations.versions.fe2026122002_customer_value_ledgers import (
    _apply_guarded_function,
    _guarded_function_sql,
)

# The helpers above close over fe2026122002's own ``op``; each entry
# point below points it at this module's ``op`` so the migration test
# harness (which swaps in a recording op after import) captures their
# SQL too. Under real Alembic both are the same proxy.

revision: str = "fe2026122201"
down_revision: str | None = "fe2026122101"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Child-first, so no drop needs CASCADE.
_TABLES = (
    "financial_entries",
    "decision_dependencies",
    "authority_leases",
    "budget_reservations",
    "evidence_facts",
    "evidence_sets",
    "financial_transactions",
    "chart_of_accounts",
    "decisions",
    "autonomy_budgets",
    "capability_grants",
)

#: Exact pre-drop DDL (pg_dump of a database migrated to fe2026122101,
#: comments and session SETs stripped), replayed by the downgrade.
_RECREATE_DDL: tuple[str, ...] = (
    "CREATE TABLE public.authority_leases (\n    lease_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    grant_id uuid NOT NULL,\n    decision_id uuid NOT NULL,\n    lease_token_hash character varying(64) NOT NULL,\n    command_hash character varying(71) NOT NULL,\n    expected_versions jsonb DEFAULT '{}'::jsonb NOT NULL,\n    nonce character varying(64) NOT NULL,\n    state character varying(31) DEFAULT 'MINTED'::character varying NOT NULL,\n    ttl_seconds integer DEFAULT 60 NOT NULL,\n    expires_at timestamp with time zone NOT NULL,\n    reserved_budget numeric(14,2),\n    redeemed_at timestamp with time zone,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    updated_at timestamp with time zone DEFAULT now() NOT NULL\n)",
    'ALTER TABLE ONLY public.authority_leases FORCE ROW LEVEL SECURITY',
    "CREATE TABLE public.autonomy_budgets (\n    budget_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    actor_id uuid,\n    parent_budget_id uuid,\n    name character varying(127) NOT NULL,\n    period character varying(31) DEFAULT 'DAILY'::character varying NOT NULL,\n    currency character varying(15) DEFAULT 'USD'::character varying NOT NULL,\n    total_limit numeric(14,2) NOT NULL,\n    spent_amount numeric(14,2) DEFAULT '0'::numeric NOT NULL,\n    reserved_amount numeric(14,2) DEFAULT '0'::numeric NOT NULL,\n    reset_at timestamp with time zone,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    updated_at timestamp with time zone DEFAULT now() NOT NULL\n)",
    'ALTER TABLE ONLY public.autonomy_budgets FORCE ROW LEVEL SECURITY',
    "CREATE TABLE public.budget_reservations (\n    reservation_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    budget_id uuid NOT NULL,\n    lease_id uuid,\n    amount numeric(14,2) NOT NULL,\n    status character varying(31) DEFAULT 'RESERVED'::character varying NOT NULL,\n    expires_at timestamp with time zone NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    updated_at timestamp with time zone DEFAULT now() NOT NULL\n)",
    'ALTER TABLE ONLY public.budget_reservations FORCE ROW LEVEL SECURITY',
    "CREATE TABLE public.capability_grants (\n    grant_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    decision_id uuid,\n    actor_id uuid,\n    actor_type character varying(31),\n    tool_name text NOT NULL,\n    scope jsonb DEFAULT '{}'::jsonb NOT NULL,\n    max_budget numeric(14,2),\n    currency character varying(15) DEFAULT 'USD'::character varying NOT NULL,\n    status character varying(31) DEFAULT 'ACTIVE'::character varying NOT NULL,\n    expires_at timestamp with time zone NOT NULL,\n    revoked_at timestamp with time zone,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    updated_at timestamp with time zone DEFAULT now() NOT NULL\n)",
    'ALTER TABLE ONLY public.capability_grants FORCE ROW LEVEL SECURITY',
    "CREATE TABLE public.chart_of_accounts (\n    account_id uuid DEFAULT gen_random_uuid() NOT NULL,\n    tenant_id uuid NOT NULL,\n    code character varying(32) NOT NULL,\n    name character varying(128) NOT NULL,\n    account_type character varying(32) NOT NULL,\n    currency character varying(3) DEFAULT 'SAR'::character varying NOT NULL,\n    is_active boolean DEFAULT true NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    updated_at timestamp with time zone DEFAULT now() NOT NULL\n)",
    'ALTER TABLE ONLY public.chart_of_accounts FORCE ROW LEVEL SECURITY',
    'CREATE TABLE public.decision_dependencies (\n    dependency_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    decision_id uuid NOT NULL,\n    resource_type text NOT NULL,\n    resource_id uuid NOT NULL,\n    resource_version bigint NOT NULL,\n    value_digest character varying(64),\n    source text,\n    source_version text,\n    observed_at timestamp with time zone NOT NULL,\n    valid_from timestamp with time zone NOT NULL,\n    valid_until timestamp with time zone,\n    freshness_sla_seconds integer,\n    classification text NOT NULL,\n    content_hash character varying(64) NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL\n)',
    'ALTER TABLE ONLY public.decision_dependencies FORCE ROW LEVEL SECURITY',
    "CREATE TABLE public.decisions (\n    decision_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    actor_id uuid,\n    actor_type character varying(31),\n    agent_id uuid,\n    agent_version_id uuid,\n    run_id uuid,\n    intent text,\n    action text NOT NULL,\n    normalized_arguments jsonb DEFAULT '{}'::jsonb NOT NULL,\n    policy_version integer,\n    risk_level character varying(15) NOT NULL,\n    approval_state character varying(15) DEFAULT 'NOT_REQUIRED'::character varying NOT NULL,\n    evidence_set_id uuid,\n    evidence_set_hash character varying(64),\n    dependency_snapshot_hash character varying(64),\n    resource_versions jsonb DEFAULT '{}'::jsonb NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    expires_at timestamp with time zone,\n    decision_status character varying(31) DEFAULT 'PROPOSED'::character varying NOT NULL,\n    request_id text,\n    trace_id text,\n    conversation_id uuid,\n    customer_id uuid,\n    content_hash character varying(64) NOT NULL,\n    command_hash character varying(64)\n)",
    'ALTER TABLE ONLY public.decisions FORCE ROW LEVEL SECURITY',
    "CREATE TABLE public.evidence_facts (\n    fact_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    subject_type text,\n    subject_id uuid,\n    claim text NOT NULL,\n    claim_type text,\n    source text,\n    source_type character varying(31),\n    source_id text,\n    observed_at timestamp with time zone,\n    valid_from timestamp with time zone,\n    valid_until timestamp with time zone,\n    source_version bigint,\n    resource_version bigint,\n    freshness_sla_seconds integer,\n    confidence double precision,\n    provenance jsonb DEFAULT '{}'::jsonb NOT NULL,\n    classification character varying(31) DEFAULT 'INTERNAL'::character varying NOT NULL,\n    content_hash character varying(64) NOT NULL,\n    trust character varying(31) DEFAULT 'UNVERIFIED'::character varying NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL\n)",
    'ALTER TABLE ONLY public.evidence_facts FORCE ROW LEVEL SECURITY',
    'CREATE TABLE public.evidence_sets (\n    evidence_set_id uuid NOT NULL,\n    tenant_id uuid NOT NULL,\n    fact_ids uuid[] NOT NULL,\n    fact_count integer NOT NULL,\n    evidence_set_hash character varying(64) NOT NULL,\n    decision_id uuid,\n    created_at timestamp with time zone DEFAULT now() NOT NULL\n)',
    'ALTER TABLE ONLY public.evidence_sets FORCE ROW LEVEL SECURITY',
    'CREATE TABLE public.financial_entries (\n    entry_id uuid DEFAULT gen_random_uuid() NOT NULL,\n    tenant_id uuid NOT NULL,\n    transaction_id uuid NOT NULL,\n    account_id uuid NOT NULL,\n    entry_type character varying(8) NOT NULL,\n    amount numeric(14,4) NOT NULL,\n    memo character varying(255),\n    created_at timestamp with time zone DEFAULT now() NOT NULL\n)',
    'ALTER TABLE ONLY public.financial_entries FORCE ROW LEVEL SECURITY',
    "CREATE TABLE public.financial_transactions (\n    transaction_id uuid DEFAULT gen_random_uuid() NOT NULL,\n    tenant_id uuid NOT NULL,\n    reference_type character varying(64) NOT NULL,\n    reference_id uuid,\n    decision_id uuid,\n    effect_id uuid,\n    currency character varying(3) DEFAULT 'SAR'::character varying NOT NULL,\n    status character varying(32) DEFAULT 'POSTED'::character varying NOT NULL,\n    description text,\n    posted_at timestamp with time zone DEFAULT now() NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    updated_at timestamp with time zone DEFAULT now() NOT NULL\n)",
    'ALTER TABLE ONLY public.financial_transactions FORCE ROW LEVEL SECURITY',
    'ALTER TABLE ONLY public.authority_leases\n    ADD CONSTRAINT authority_leases_lease_token_hash_key UNIQUE (lease_token_hash)',
    'ALTER TABLE ONLY public.authority_leases\n    ADD CONSTRAINT authority_leases_pkey PRIMARY KEY (lease_id)',
    'ALTER TABLE ONLY public.autonomy_budgets\n    ADD CONSTRAINT autonomy_budgets_pkey PRIMARY KEY (budget_id)',
    'ALTER TABLE ONLY public.budget_reservations\n    ADD CONSTRAINT budget_reservations_pkey PRIMARY KEY (reservation_id)',
    'ALTER TABLE ONLY public.capability_grants\n    ADD CONSTRAINT capability_grants_pkey PRIMARY KEY (grant_id)',
    'ALTER TABLE ONLY public.chart_of_accounts\n    ADD CONSTRAINT chart_of_accounts_pkey PRIMARY KEY (account_id)',
    'ALTER TABLE ONLY public.decision_dependencies\n    ADD CONSTRAINT decision_dependencies_pkey PRIMARY KEY (dependency_id)',
    'ALTER TABLE ONLY public.decisions\n    ADD CONSTRAINT decisions_pkey PRIMARY KEY (decision_id)',
    'ALTER TABLE ONLY public.evidence_facts\n    ADD CONSTRAINT evidence_facts_pkey PRIMARY KEY (fact_id)',
    'ALTER TABLE ONLY public.evidence_sets\n    ADD CONSTRAINT evidence_sets_pkey PRIMARY KEY (evidence_set_id)',
    'ALTER TABLE ONLY public.financial_entries\n    ADD CONSTRAINT financial_entries_pkey PRIMARY KEY (entry_id)',
    'ALTER TABLE ONLY public.financial_transactions\n    ADD CONSTRAINT financial_transactions_pkey PRIMARY KEY (transaction_id)',
    'ALTER TABLE ONLY public.chart_of_accounts\n    ADD CONSTRAINT uq_chart_of_accounts_tenant_code UNIQUE (tenant_id, code)',
    'CREATE INDEX ix_authority_leases_grant_id ON public.authority_leases USING btree (grant_id)',
    'CREATE INDEX ix_authority_leases_tenant_decision ON public.authority_leases USING btree (tenant_id, decision_id)',
    'CREATE UNIQUE INDEX ix_authority_leases_tenant_nonce ON public.authority_leases USING btree (tenant_id, nonce)',
    'CREATE INDEX ix_authority_leases_tenant_state ON public.authority_leases USING btree (tenant_id, state)',
    'CREATE INDEX ix_authority_leases_token_hash ON public.authority_leases USING btree (lease_token_hash)',
    'CREATE INDEX ix_autonomy_budgets_parent ON public.autonomy_budgets USING btree (parent_budget_id)',
    'CREATE INDEX ix_autonomy_budgets_tenant ON public.autonomy_budgets USING btree (tenant_id)',
    'CREATE INDEX ix_budget_reservations_budget_id ON public.budget_reservations USING btree (budget_id)',
    'CREATE INDEX ix_budget_reservations_lease ON public.budget_reservations USING btree (lease_id)',
    'CREATE INDEX ix_budget_reservations_tenant_budget ON public.budget_reservations USING btree (tenant_id, budget_id)',
    'CREATE INDEX ix_capability_grants_decision ON public.capability_grants USING btree (decision_id)',
    'CREATE INDEX ix_capability_grants_tenant_status ON public.capability_grants USING btree (tenant_id, status)',
    'CREATE INDEX ix_capability_grants_tenant_tool ON public.capability_grants USING btree (tenant_id, tool_name)',
    'CREATE INDEX ix_chart_of_accounts_tenant_type ON public.chart_of_accounts USING btree (tenant_id, account_type)',
    'CREATE INDEX ix_decision_dependencies_decision ON public.decision_dependencies USING btree (decision_id)',
    'CREATE INDEX ix_decision_deps_tenant_id ON public.decision_dependencies USING btree (tenant_id)',
    'CREATE INDEX ix_decisions_tenant_expires ON public.decisions USING btree (tenant_id, expires_at)',
    'CREATE INDEX ix_decisions_tenant_status ON public.decisions USING btree (tenant_id, decision_status)',
    'CREATE INDEX ix_evidence_facts_tenant_content ON public.evidence_facts USING btree (tenant_id, content_hash)',
    'CREATE INDEX ix_evidence_facts_tenant_subject ON public.evidence_facts USING btree (tenant_id, subject_type, subject_id)',
    'CREATE INDEX ix_evidence_sets_tenant_created ON public.evidence_sets USING btree (tenant_id, created_at)',
    'CREATE INDEX ix_financial_entries_account_id ON public.financial_entries USING btree (account_id)',
    'CREATE INDEX ix_financial_entries_tenant_account ON public.financial_entries USING btree (tenant_id, account_id)',
    'CREATE INDEX ix_financial_entries_tenant_tx ON public.financial_entries USING btree (tenant_id, transaction_id)',
    'CREATE INDEX ix_financial_entries_transaction_id ON public.financial_entries USING btree (transaction_id)',
    'CREATE INDEX ix_financial_transactions_tenant_decision ON public.financial_transactions USING btree (tenant_id, decision_id)',
    'CREATE INDEX ix_financial_transactions_tenant_posted ON public.financial_transactions USING btree (tenant_id, posted_at)',
    'CREATE INDEX ix_financial_transactions_tenant_ref ON public.financial_transactions USING btree (tenant_id, reference_type, reference_id)',
    'ALTER TABLE ONLY public.authority_leases\n    ADD CONSTRAINT authority_leases_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.autonomy_budgets\n    ADD CONSTRAINT autonomy_budgets_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.budget_reservations\n    ADD CONSTRAINT budget_reservations_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.capability_grants\n    ADD CONSTRAINT capability_grants_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.chart_of_accounts\n    ADD CONSTRAINT chart_of_accounts_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE RESTRICT',
    'ALTER TABLE ONLY public.financial_entries\n    ADD CONSTRAINT financial_entries_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.chart_of_accounts(account_id)',
    'ALTER TABLE ONLY public.financial_entries\n    ADD CONSTRAINT financial_entries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE RESTRICT',
    'ALTER TABLE ONLY public.financial_entries\n    ADD CONSTRAINT financial_entries_transaction_id_fkey FOREIGN KEY (transaction_id) REFERENCES public.financial_transactions(transaction_id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.financial_transactions\n    ADD CONSTRAINT financial_transactions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE RESTRICT',
    'ALTER TABLE ONLY public.authority_leases\n    ADD CONSTRAINT fk_authority_leases_grant FOREIGN KEY (grant_id) REFERENCES public.capability_grants(grant_id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.autonomy_budgets\n    ADD CONSTRAINT fk_autonomy_budgets_parent FOREIGN KEY (parent_budget_id) REFERENCES public.autonomy_budgets(budget_id) ON DELETE SET NULL',
    'ALTER TABLE ONLY public.budget_reservations\n    ADD CONSTRAINT fk_budget_reservations_budget FOREIGN KEY (budget_id) REFERENCES public.autonomy_budgets(budget_id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.decision_dependencies\n    ADD CONSTRAINT fk_decision_dependencies_decision_id_decisions FOREIGN KEY (decision_id) REFERENCES public.decisions(decision_id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.decision_dependencies\n    ADD CONSTRAINT fk_decision_dependencies_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.decisions\n    ADD CONSTRAINT fk_decisions_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.evidence_facts\n    ADD CONSTRAINT fk_evidence_facts_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE ONLY public.evidence_sets\n    ADD CONSTRAINT fk_evidence_sets_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE',
    'ALTER TABLE public.authority_leases ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.autonomy_budgets ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.budget_reservations ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.capability_grants ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.chart_of_accounts ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.decision_dependencies ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.decisions ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.evidence_facts ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.evidence_sets ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.financial_entries ENABLE ROW LEVEL SECURITY',
    'ALTER TABLE public.financial_transactions ENABLE ROW LEVEL SECURITY',
    "CREATE POLICY tenant_isolation ON public.authority_leases USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.autonomy_budgets USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.budget_reservations USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.capability_grants USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.chart_of_accounts USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.decision_dependencies USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.decisions USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.evidence_facts USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.evidence_sets USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.financial_entries USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid))",
    "CREATE POLICY tenant_isolation ON public.financial_transactions USING ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid)) WITH CHECK ((tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid));",
)


def _apply_guarded_without_financial() -> None:
    """Replace the guarded function, minus its financial_entries delete."""
    sql = _guarded_function_sql(extended=False)
    stripped, count = re.subn(
        r"\s*DELETE FROM (?:public|apparel)\.financial_entries\s+"
        r"WHERE tenant_id = p_tenant_id;",
        "",
        sql,
    )
    assert count == 1, "fe2026122201: guarded financial_entries delete drifted"
    stripped = stripped.replace(
        "-- The five tables provision.py revokes DELETE on",
        "-- The four tables provision.py revokes DELETE on",
    )
    op.execute(stripped)
    op.execute("REVOKE ALL ON FUNCTION public.offboarding_delete_guarded_rows(uuid) FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public.offboarding_delete_guarded_rows(uuid) TO sales_app;
            END IF;
        END $$;
        """
    )


def upgrade() -> None:
    _guarded.op = op
    bind = op.get_bind()
    for table in _TABLES if bind is not None else ():
        rows = bind.execute(sa.text(f"SELECT count(*) FROM public.{table}")).scalar_one()
        if rows:
            raise RuntimeError(
                f"refusing to drop {table}: {rows} row(s) present. "
                "V12 governance data must be settled by an explicit "
                "decision before these tables can go."
            )
    _apply_guarded_without_financial()
    # Production's platform schema carries two views over
    # capability_grants (v_capability_grants, v_data_access_grants;
    # census 2026-12-22) that no repo migration owns — the first
    # deploy of this migration crash-looped on them
    # (DependentObjectsStillExistError). They read a table this
    # migration drops, so they go first; fresh databases have no
    # platform schema and skip this. Downgrade recreates them.
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('platform.v_capability_grants') IS NOT NULL THEN
                DROP VIEW platform.v_capability_grants;
            END IF;
            IF to_regclass('platform.v_data_access_grants') IS NOT NULL THEN
                DROP VIEW platform.v_data_access_grants;
            END IF;
        END $$;
        """
    )
    for table in _TABLES:
        op.drop_table(table, schema="public")


def downgrade() -> None:
    _guarded.op = op
    for statement in _RECREATE_DDL:
        op.execute(statement)
    # App-role grants as provision.py's blanket grant + re-freeze left
    # them: full DML everywhere, financial_entries append-only.
    op.execute(
        """
        DO $$
        DECLARE t text;
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                FOREACH t IN ARRAY ARRAY[
                    'authority_leases', 'autonomy_budgets', 'budget_reservations',
                    'capability_grants', 'decisions', 'decision_dependencies',
                    'evidence_facts', 'evidence_sets', 'chart_of_accounts',
                    'financial_entries', 'financial_transactions'
                ] LOOP
                    EXECUTE format(
                        'GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO sales_app', t);
                END LOOP;
                REVOKE UPDATE, DELETE ON public.financial_entries FROM sales_app;
            END IF;
        END $$;
        """
    )
    # Restore the platform views the upgrade dropped, where the
    # platform schema exists (production); fresh databases never had
    # them. Definitions are the production census verbatim.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'platform') THEN
                EXECUTE 'CREATE OR REPLACE VIEW platform.v_capability_grants AS '
                    'SELECT grant_id, tenant_id, actor_type, tool_name, '
                    'max_budget, currency, status, expires_at, revoked_at, '
                    'created_at FROM public.capability_grants';
                EXECUTE 'CREATE OR REPLACE VIEW platform.v_data_access_grants AS '
                    'SELECT grant_id AS id, tenant_id, actor_type, tool_name, '
                    'status, created_at, expires_at, revoked_at '
                    'FROM public.capability_grants';
            END IF;
        END $$;
        """
    )
    _apply_guarded_function(extended=False)
