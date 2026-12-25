"""Tenant offboarding delete — remove a tenant and ALL of its data.

A plain ``DELETE FROM tenants`` does not work: intra-apparel foreign keys are
``ON DELETE RESTRICT`` (``customer_accounts``, ``customer_ledger``,
``pos_receipts``, ``pos_return_lines``, ``goods_receipt_lines``, ...), so the
cascade stops at the first child. The delete therefore walks the tenant-scoped
tables child-first, in a topological order derived LIVE from the FK graph
(the same algorithm the one-off wipe used), retries tables that were blocked
by a cycle, and only then deletes the tenant row.

Six tables refuse DELETE outright and are handled by the SECURITY DEFINER
function ``public.offboarding_delete_guarded_rows`` (migration
fe2026120314): ``customer_ledger`` (append-only trigger) and
``agent_versions`` (published-version immutability) — plus the four
tables ``provision.py`` revokes DELETE on from the app role
(``inventory_movements``, ``effect_ledger``,
``security_events``, ``setting_migration_log``). A direct DELETE on any of
them raises even when it would match zero rows (the privilege check comes
first), so the generic passes skip them entirely. The function is the ONLY
place the triggers are ever disabled, it re-enables them even on failure,
and normal operations never call it — the triggers stay fully enforced for
every other write.

Two schemas: on production the commerce tables live in ``apparel`` and the
identity/platform tables in ``public`` (the app's search_path is
``apparel, platform, public``); on a fresh database every table is in
``public``. The manifest below lists each table with the schema it was
reviewed in, but that schema is only the FALLBACK: at delete time every
entry resolves to its LIVE schema from the tenant census
(``tenant_scoped_tables``), so the generic passes DELETE FROM the schema
the table actually lives in. Guardedness, skipping and self-reference are
properties of the TABLE NAME, not its schema, so those sets are keyed by
name. On a fresh single-schema database the resolved manifest is
identical to the written one.

Deliberate exceptions to "delete everything":

* ``audit_logs`` is legal retention (§56 — "never hard-delete"): its rows
  are ANONYMISED (``tenant_id`` → NULL, inside the guarded function), never
  deleted, so the trail survives without pointing at the tenant.
* ``refresh_tokens`` ARE revoked and then deleted (a deleted tenant must
  have no live session). They are removed while the tenant row still
  exists: their FK is ``ON DELETE SET NULL``, so deleting the tenant first
  would strand them as NULL-tenant orphans no query could attribute. The
  two steps are both needed: the RLS purge policy
  (``refresh_tokens_purge_delete``) only admits deleting DEAD tokens, so a
  live token cannot be deleted outright — and merely revoking is not
  enough either, because ``AuthService.refresh`` tolerates a just-revoked
  token inside the 45s reuse grace and would still mint a pair for it.
  Revoke-then-delete leaves no row for ``refresh()`` to find at all.
  (Tokens with ``tenant_id`` NULL — issued before any tenant was bound —
  cannot be attributed to a tenant and are left alone; the person is
  global and may belong to other tenants.)
* A workspace shared with another live tenant is NOT deleted: it is
  detached from this tenant (``tenant_id`` → NULL, inside the guarded
  function — an UPDATE may not move a row out of RLS visibility) and
  survives for the other store. Only workspaces no other tenant points at
  are removed.
* ``users`` are global and are never deleted by a tenant offboarding — a
  person may belong to other tenants. Removing a person is account closure,
  not tenant offboarding.

Services never commit: the caller owns the transaction, and this function
only flushes. A failure anywhere raises, and the caller's rollback undoes
every row (and any trigger disable, which is transactional).
"""

from __future__ import annotations

import json
import re
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

#: Tables the generic topological delete must not touch directly: their rows
#: are removed by the guarded function (trigger override / DELETE revoked
#: from the app role), and the audit table is anonymised rather than deleted.
#: Keyed by TABLE NAME, not (schema, table): guardedness is a property of
#: the table, and the same table lives in ``apparel`` on production and in
#: ``public`` on a fresh database (see the two-schema note above).
_GUARDED_TABLES: frozenset[str] = frozenset(
    {
        "customer_ledger",
        "agent_versions",
        "inventory_movements",
        "effect_ledger",
        "security_events",
        "setting_migration_log",
        # Production grant hardening (read-only census 2026-12-08): DELETE
        # is revoked from sales_app on these eight apparel tables (UPDATE
        # too on the four history/ledger-shaped ones), but no repo
        # migration/provision statement owned that hardening, so the
        # generic passes died on privilege even for zero rows and tenant
        # deletion could never complete on production. They are guarded
        # like the tables above; migration fe2026120803 teaches the
        # guarded function to remove them and codifies the revokes so a
        # fresh database converges to the same state.
        "order_status_history",
        "purchase_order_lines",
        "stocktake_lines",
        "stocktakes",
        "supplier_payments",
        "supplier_return_lines",
        "variant_cost_history",
        "variant_stock_settings",
    }
)
_SKIPPED_TABLES: frozenset[str] = frozenset(
    {
        "audit_logs",  # anonymised by the guarded function, not deleted
        "workspaces",  # shared-workspace rule below; deleted separately
        "refresh_tokens",  # revoked-then-deleted up front (see below)
    }
)

#: Self-referencing ON DELETE RESTRICT FKs: a row that another row of the
#: same table points at cannot be deleted while the pointer survives. The
#: delete therefore removes leaves first — rows no remaining row points
#: at — and repeats until the table is empty for this tenant. (A single
#: DELETE of the whole chain happens to succeed on PostgreSQL 17, where the
#: RI checks run at statement end, but the code must not lean on that
#: firing order: leaf-first is correct by construction on any version.)
#: customer_ledger is guarded, so its leaf loop lives inside the SECURITY
#: DEFINER function instead (migration fe2026120314). Keyed by table name,
#: like _GUARDED_TABLES above.
_SELF_REF_COLUMNS: dict[str, str] = {
    "customer_ledger": "reverses_entry_id",
    "pos_receipts": "exchange_return_receipt_id",
    "supplier_payments": "reverses_payment_id",
}

#: Explicit deletion manifest (platform-validation §6) — the delete
#: order for every tenant-scoped table, reviewed as code. Generated from
#: the live FK graph (``offboarding.delete_order``) on sales_consol at head
#: fe2026120316, 2026-12-05; regenerate the same way after a schema change
#: (a new table fails ``test_offboarding_manifest`` until it is added here
#: — the coverage guarantee, but loud instead of silent).
#:
#: Each step is (table, handling):
#:   "delete" — generic ``DELETE WHERE tenant_id`` in the manifest's order.
#:   "guarded" — removed only by the SECURITY DEFINER function
#:     (trigger override / DELETE revoked from the app role).
#:   "anonymise" — audit_logs: ``tenant_id`` → NULL, never deleted (§56).
#:   "revoke_then_delete" — refresh_tokens: revoked, then deleted, FIRST.
#:   "shared_workspace" — workspaces: shared ones are detached, exclusive
#:     ones go with the tenant (via the tenant-row CASCADE + backstop).
#:   "indirect" — outbox_events has no tenant_id column; its rows are
#:     identified by the §19 envelope (``meta->>'tenant_id'``) and deleted
#:     so the relay can never publish a stale event post-delete.
#:   "tenant_row" — public.tenants itself: deleted by the explicit
#:     statement at the end of ``delete_tenant``, never by the generic
#:     passes (it has no tenant_id column to match on).
#: The manifest's order is the FK-topological order for the "delete" and
#: "guarded" tables (a child always precedes its parent); the specials
#: run at their documented points in ``delete_tenant``. ``public.tenants``
#: itself is last: it has no tenant_id column, but the row is the final
#: step of the same delete.
#:
#: EXEMPTION (round 5, Data-L2): the manifest lists ``public.workspaces``
#: BEFORE ``public.tenants``, but execution deletes the tenant row FIRST
#: and only then removes the workspaces the cascade missed (the
#: backstop at the end of ``delete_tenant``). That order is required,
#: not a bug: ``tenants.workspace_id`` is ON DELETE RESTRICT, so the
#: tenant row must go before any workspace it points at can be removed,
#: and the guarded function detaches shared workspaces (``tenant_id`` →
#: NULL) rather than deleting them. Do not "fix" the manifest order to
#: match execution — the manifest order is the FK order for the
#: tenant-scoped tables, and the tenant row / workspace backstop are
#: the two documented exceptions to it.

#: Manifest tables that exist only on the production database (legacy
#: tables no repo migration creates: agent_profiles et al., verified by
#: read-only census 2026-12-08). These six entries are OPTIONAL: resolved_manifest
#: skips them when the live census cannot see them (fresh/CI databases),
#: and deletes them child-first where they do exist (production), instead
#: of delete_tenant refusing outright. Their tenant FKs are ON DELETE
#: CASCADE and their other parents (agents, users) sit later in the
#: manifest, so the early placement is FK-safe. Removing the tables
#: themselves (vs covering them here) remains the owner's decision.
OPTIONAL_MANIFEST_TABLES: frozenset[str] = frozenset(
    {
        "agent_profile_versions",
        "agent_profiles",
        "eval_cases",
        "onboarding_steps",
        "sales_targets",
        "seasonal_events",
    }
)

DELETION_MANIFEST: tuple[tuple[str, str], ...] = (
    ("public.refresh_tokens", "revoke_then_delete"),
    ("public.outbox_events", "indirect"),
    ("public.addresses", "delete"),
    ("public.agent_profile_versions", "delete"),
    ("public.agent_profiles", "delete"),
    ("public.eval_cases", "delete"),
    ("public.manager_pins", "delete"),
    ("public.onboarding_steps", "delete"),
    ("public.sales_targets", "delete"),
    ("public.seasonal_events", "delete"),
    ("public.size_charts", "delete"),
    ("public.agent_deployments", "delete"),
    ("public.ai_kernel_audit_events", "delete"),
    ("public.ai_shadow_comparisons", "delete"),
    ("public.ai_approval_requests", "delete"),
    ("public.ai_execution_records", "delete"),
    ("public.ai_plan_approvals", "delete"),
    ("public.ai_plans", "delete"),
    ("public.ai_budget_policies", "delete"),
    ("public.ai_budget_reservations", "delete"),
    ("public.ai_evaluations", "delete"),
    ("public.ai_handovers", "delete"),
    ("public.ai_provider_policies", "delete"),
    ("public.ai_reply_feedback", "delete"),
    ("public.ai_sessions", "delete"),
    ("public.ai_usage", "delete"),
    ("public.ai_usage_pre_partition", "delete"),
    ("public.analysis_findings", "delete"),
    ("public.analytics_daily_sales", "delete"),
    ("public.analytics_daily_variant", "delete"),
    ("public.analytics_inventory_snapshot_daily", "delete"),
    ("public.analytics_rollup_watermarks", "delete"),
    ("public.approval_requests", "delete"),
    ("public.assignments", "delete"),
    ("public.assignment_rules", "delete"),
    ("public.attachments", "delete"),
    ("public.attributions", "delete"),
    ("public.audit_logs", "anonymise"),
    ("public.automations", "delete"),
    ("public.business_calendars", "delete"),
    ("public.business_profiles", "delete"),
    ("public.call_legs", "delete"),
    ("public.call_recordings", "delete"),
    ("public.campaign_runs", "delete"),
    ("public.channel_user_access", "delete"),
    ("public.consents", "delete"),
    ("public.conversation_agent_states", "delete"),
    ("public.conversation_notes", "delete"),
    ("public.customer_installment_allocations", "delete"),
    ("public.customer_installment_reminders", "delete"),
    ("public.customer_installments", "delete"),
    ("public.customer_installment_plans", "delete"),
    ("public.customer_accounts", "delete"),
    ("public.customer_events", "delete"),
    ("public.customer_identities", "delete"),
    ("public.customer_ledger", "guarded"),
    ("public.data_subject_requests", "delete"),
    ("public.delivery_attempts", "delete"),
    ("public.deposit_policies", "delete"),
    ("public.discount_redemptions", "delete"),
    ("public.discount_rules", "delete"),
    ("public.draft_carts", "delete"),
    ("public.document_counters", "delete"),
    ("public.effect_ledger", "guarded"),
    ("public.einvoice_documents", "delete"),
    ("public.einvoice_notifications", "delete"),
    ("public.entitlements", "delete"),
    ("public.event_log", "delete"),
    ("public.expenses", "delete"),
    ("public.feature_flags", "delete"),
    ("public.goods_receipt_lines", "delete"),
    ("public.identity_merge_candidates", "delete"),
    ("public.identity_merge_events", "delete"),
    ("public.import_rows", "delete"),
    ("public.inbound_message_dedupe", "delete"),
    ("public.inbox_automation_settings", "delete"),
    ("public.incoming_stock", "delete"),
    ("public.integrations", "delete"),
    ("public.inventory_balances", "delete"),
    ("public.inventory_cost_layers", "delete"),
    ("public.inventory_inspection_results", "delete"),
    ("public.inventory_landed_cost_lines", "delete"),
    ("public.inventory_location_balances", "delete"),
    ("public.inventory_location_movements", "delete"),
    ("public.inventory_movements", "guarded"),
    ("public.inventory_policies", "delete"),
    ("public.inventory_reconciliation_findings", "delete"),
    ("public.inventory_reservations", "delete"),
    ("public.inventory_serials", "delete"),
    ("public.inventory_transfer_lines", "delete"),
    ("public.inventory_transfer_receipt_lines", "delete"),
    ("public.inventory_transfer_shipment_lines", "delete"),
    ("public.invitations", "delete"),
    ("public.invoices", "delete"),
    ("public.ivr_sessions", "delete"),
    ("public.journey_runs", "delete"),
    ("public.knowledge_items", "delete"),
    ("public.leads", "delete"),
    ("public.memories", "delete"),
    ("public.metric_definitions", "delete"),
    ("public.model_calls", "delete"),
    ("public.model_configs", "delete"),
    ("public.notes", "delete"),
    ("public.notification_digests", "delete"),
    ("public.notification_preferences", "delete"),
    ("public.notifications", "delete"),
    ("public.order_items", "delete"),
    ("public.order_status_history", "guarded"),
    ("public.owner_memories", "delete"),
    ("public.owner_memory_settings", "delete"),
    ("public.page_activity", "delete"),
    ("public.plan_application_inclusions", "delete"),
    ("public.pos_cash_movements", "delete"),
    ("public.pos_daily_sales", "delete"),
    ("public.pos_held_carts", "delete"),
    ("public.pos_profile_users", "delete"),
    ("public.pos_return_lines", "delete"),
    ("public.pos_session_floats", "delete"),
    ("public.pos_session_handovers", "delete"),
    ("public.pos_session_reconciliations", "delete"),
    ("public.price_list_items", "delete"),
    ("public.product_attributes", "delete"),
    ("public.product_bundle_lines", "delete"),
    ("public.product_embeddings", "delete"),
    ("public.product_identifiers", "delete"),
    ("public.product_prices", "delete"),
    ("public.product_variant_option_values", "delete"),
    ("public.prompts", "delete"),
    ("public.refunds", "delete"),
    ("public.reorder_suggestions", "delete"),
    ("public.retention_policies", "delete"),
    ("public.sagas", "delete"),
    ("public.saved_replies", "delete"),
    ("public.saved_views", "delete"),
    ("public.scheduled_jobs", "delete"),
    ("public.secret_references", "delete"),
    ("public.secret_values", "delete"),
    ("public.security_events", "guarded"),
    ("public.security_notices", "delete"),
    ("public.segments", "delete"),
    ("public.setting_change_requests", "delete"),
    ("public.setting_migration_log", "guarded"),
    ("public.shipments", "delete"),
    ("public.shop_colours", "delete"),
    ("public.shop_size_sets", "delete"),
    ("public.collections", "delete"),
    ("public.seasons", "delete"),
    ("public.sku_counters", "delete"),
    ("public.sla_events", "delete"),
    ("public.social_comments", "delete"),
    ("public.social_posts", "delete"),
    ("public.source_of_truth_policies", "delete"),
    # Child of warehouses/product_variants (both later in the manifest);
    # fe2026122001.
    ("public.stockout_episodes", "delete"),
    ("public.stocktake_assignments", "delete"),
    ("public.stocktake_lines", "guarded"),
    ("public.subscription_items", "delete"),
    ("public.supplier_payments", "guarded"),
    ("public.supplier_return_lines", "guarded"),
    ("public.support_playbooks", "delete"),
    ("public.tags", "delete"),
    ("public.tasks", "delete"),
    ("public.tax_classes", "delete"),
    ("public.team_members", "delete"),
    ("public.template_approvals", "delete"),
    ("public.tenant_restore_jobs", "delete"),
    ("public.tenant_settings_history", "delete"),
    ("public.tenant_users", "delete"),
    ("public.tool_calls", "delete"),
    ("public.usage_records", "delete"),
    ("public.variant_cost_history", "guarded"),
    ("public.variant_costs", "delete"),
    ("public.variant_stock_settings", "guarded"),
    ("public.variant_tracking_policies", "delete"),
    ("public.voice_turns", "delete"),
    ("public.webhook_events", "delete"),
    ("public.whatsapp_contact_tombstones", "delete"),
    ("public.whatsapp_sync_runs", "delete"),
    ("public.workflow_failures", "delete"),
    ("public.workflow_versions", "delete"),
    ("public.workspace_app_installations", "delete"),
    ("public.workspace_memberships", "delete"),
    ("public.analysis_evidence", "delete"),
    ("public.conversions", "delete"),
    ("public.call_sessions", "delete"),
    ("public.webhook_deliveries", "delete"),
    ("public.messages", "delete"),
    ("public.einvoice_devices", "delete"),
    ("public.expense_categories", "delete"),
    ("public.purchase_order_lines", "guarded"),
    ("public.goods_receipts", "delete"),
    ("public.import_sessions", "delete"),
    ("public.inventory_quality_inspections", "delete"),
    ("public.inventory_landed_costs", "delete"),
    ("public.inventory_lots", "delete"),
    ("public.inventory_transfer_receipts", "delete"),
    ("public.journeys", "delete"),
    ("public.pos_receipts", "delete"),
    ("public.price_lists", "delete"),
    ("public.product_bundles", "delete"),
    ("public.marketing_media_metadata", "delete"),
    ("public.product_images", "delete"),
    ("public.product_option_values", "delete"),
    ("public.order_payments", "delete"),
    ("public.sla_policies", "delete"),
    ("public.warehouse_locations", "delete"),
    ("public.stocktakes", "guarded"),
    ("public.subscriptions", "delete"),
    ("public.supplier_returns", "delete"),
    ("public.teams", "delete"),
    ("public.message_templates", "delete"),
    ("public.tenant_settings", "delete"),
    ("public.agent_tools", "delete"),
    ("public.ai_chat_messages", "delete"),
    ("public.voice_sessions", "delete"),
    ("public.workflow_executions", "delete"),
    # Brand Marketing catalog-event batches (fe2026121203): events child-first,
    # both before workspaces (workspace FK is SET NULL) and tenants.
    ("public.marketing_catalog_batch_events", "delete"),
    ("public.marketing_catalog_batches", "delete"),
    ("public.touchpoints", "delete"),
    ("public.calls", "delete"),
    ("public.webhooks", "delete"),
    # Brand Marketing studio (fe2026121205): children before specs.
    # Brand Marketing workspace (fe2026121207): children before plans.
    # Brand Marketing screens (fe2026121213).
    ("public.marketing_feedback_events", "delete"),
    ("public.marketing_cost_events", "delete"),
    ("public.marketing_assistant_grants", "delete"),
    ("public.marketing_experiments", "delete"),
    ("public.marketing_brand_constitutions", "delete"),
    ("public.marketing_library_assets", "delete"),
    ("public.marketing_chat_messages", "delete"),
    ("public.marketing_chat_threads", "delete"),
    ("public.marketing_control_events", "delete"),
    ("public.marketing_plan_items", "delete"),
    ("public.marketing_week_plans", "delete"),
    ("public.marketing_brand_profiles", "delete"),
    ("public.marketing_studio_approvals", "delete"),
    ("public.marketing_studio_artifacts", "delete"),
    ("public.marketing_studio_revisions", "delete"),
    ("public.marketing_studio_specs", "delete"),
    ("public.marketing_publish_events", "delete"),
    ("public.marketing_publish_records", "delete"),
    ("public.assistant_task_events", "delete"),
    ("public.assistant_task_steps", "delete"),
    ("public.assistant_tasks", "delete"),
    ("public.jobs", "delete"),
    ("public.inventory_transfer_shipments", "delete"),
    ("public.product_variants", "delete"),
    ("public.product_options", "delete"),
    ("public.orders", "delete"),
    ("public.pos_sessions", "delete"),
    ("public.purchase_orders", "delete"),
    ("public.agent_runs", "delete"),
    ("public.ai_chat_threads", "delete"),
    ("public.workflows", "delete"),
    ("public.ads", "delete"),
    ("public.phone_numbers", "delete"),
    ("public.inventory_transfers", "delete"),
    ("public.products", "delete"),
    ("public.pos_registers", "delete"),
    ("public.suppliers", "delete"),
    ("public.conversations", "delete"),
    ("public.agent_versions", "guarded"),
    ("public.agents", "delete"),
    ("public.ad_sets", "delete"),
    ("public.brands", "delete"),
    ("public.categories", "delete"),
    ("public.pos_profiles", "delete"),
    ("public.campaigns", "delete"),
    ("public.customers", "delete"),
    ("public.warehouses", "delete"),
    ("public.locations", "delete"),
    ("public.workspaces", "shared_workspace"),
    ("public.tenants", "tenant_row"),  # the row itself, last
)

_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _qualified(schema: str, table: str) -> str:
    """A schema-qualified name from catalog data — never from user input."""
    if not _NAME.match(schema) or not _NAME.match(table):
        raise ValueError(f"unexpected table name: {schema}.{table}")
    return f"{schema}.{table}"


async def tenant_scoped_tables(session: AsyncSession) -> list[tuple[str, str]]:
    """Every base table in ``apparel`` or ``public`` with a ``tenant_id`` column.

    Both schemas: on production the commerce tables live in ``apparel`` and
    the identity/platform tables in ``public``; on a fresh database every
    table is in ``public``. ``platform`` is deliberately NOT enumerated —
    it holds owner-console/admin objects, not tenant data.

    This is the orphan census too: a table with a ``tenant_id`` column but no
    FK to ``tenants`` (``agent_versions``, ``webhook_events``, ...) is found here, not by
    remembering its name — so a table added later is cleaned up, not missed.
    """
    rows = (
        await session.execute(
            sa.text(
                """
                SELECT tables.table_schema, tables.table_name
                FROM information_schema.tables
                JOIN pg_namespace n ON n.nspname = tables.table_schema
                JOIN pg_class c
                  ON c.relnamespace = n.oid AND c.relname = tables.table_name
                WHERE tables.table_schema IN ('apparel', 'public')
                  AND tables.table_type = 'BASE TABLE'
                  -- Partition CHILDREN are not separate tenant tables:
                  -- DELETE on the partitioned parent (ai_usage) removes
                  -- rows from every monthly child, present and future.
                  -- Listing children here made delete_tenant refuse on
                  -- production (2026_09/10/11 partitions predated the
                  -- manifest) and would refuse again every month the
                  -- partition-maintenance job pre-creates a new one.
                  AND NOT c.relispartition
                  AND EXISTS (
                      SELECT 1 FROM information_schema.columns c
                      WHERE c.table_schema = tables.table_schema
                        AND c.table_name = tables.table_name
                        AND c.column_name = 'tenant_id')
                ORDER BY table_schema, table_name
                """
            )
        )
    ).all()
    return [(row[0], row[1]) for row in rows]


async def resolved_manifest(
    session: AsyncSession,
) -> list[tuple[str, str, str]]:
    """DELETION_MANIFEST with each entry resolved to its LIVE schema.

    Returns ``(schema, table, handling)`` in the manifest's reviewed order.
    The schema comes from the tenant census at delete time — a table that
    lives in ``apparel`` on production resolves to ``apparel``, the same
    table on a fresh database resolves to ``public`` — and falls back to
    the schema the manifest states for the entries the census cannot see:
    ``outbox_events`` and ``tenants`` have no ``tenant_id`` column.

    Fails closed if a table name exists in both schemas: the manifest
    matches by name, so an ambiguous name has no single live schema to
    resolve to (the production census of 2026-12-06 found no such name).
    """
    census = await tenant_scoped_tables(session)
    live_schema: dict[str, str] = {}
    for schema, table in census:
        if table in live_schema and live_schema[table] != schema:
            raise RuntimeError(
                "offboarding delete refused: table "
                f"{table} exists in both {live_schema[table]} and {schema} "
                "— resolve the duplicate before deleting"
            )
        live_schema[table] = schema
    resolved: list[tuple[str, str, str]] = []
    for qualified, handling in DELETION_MANIFEST:
        declared_schema, table = qualified.split(".", 1)
        if table not in live_schema and table in OPTIONAL_MANIFEST_TABLES:
            continue  # production-only legacy table, absent here
        resolved.append((live_schema.get(table, declared_schema), table, handling))
    return resolved


async def delete_order(session: AsyncSession) -> list[tuple[str, str]]:
    """Tenant-scoped tables, children before parents (Kahn on the FK graph).

    An edge child → parent exists for every FK between two scoped tables,
    in either schema — a cross-schema edge (an ``apparel`` child pointing
    at a ``public`` parent) is an edge like any other, or the topological
    order is wrong on production; self-loops are ignored here because the delete passes handle them
    leaf-first (``_SELF_REF_COLUMNS``) — a single-statement delete of a
    self-referencing chain is not something the ordering can express — and
    cycles are appended at the end in catalog order — the delete passes
    retry those tables, which is what resolves a cycle one row at a time.
    """
    nodes = await tenant_scoped_tables(session)
    node_set = set(nodes)
    edges = (
        await session.execute(
            sa.text(
                """
                SELECT n.nspname AS cs, c.relname AS ct,
                       rn.nspname AS ps, rc.relname AS pt
                FROM pg_constraint k
                JOIN pg_class c ON c.oid = k.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_class rc ON rc.oid = k.confrelid
                JOIN pg_namespace rn ON rn.oid = rc.relnamespace
                WHERE k.contype = 'f'
                  AND n.nspname IN ('apparel', 'public')
                  AND rn.nspname IN ('apparel', 'public')
                """
            )
        )
    ).all()
    children: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    indeg: dict[tuple[str, str], int] = {node: 0 for node in nodes}
    for edge in edges:
        child = (edge[0], edge[1])
        parent = (edge[2], edge[3])
        if child in node_set and parent in node_set and child != parent:
            if parent not in children[child]:
                children[child].add(parent)
                indeg[parent] += 1
    queue: deque[tuple[str, str]] = deque(n for n in nodes if indeg[n] == 0)
    order: list[tuple[str, str]] = []
    remaining_indeg = dict(indeg)
    while queue:
        node = queue.popleft()
        order.append(node)
        for parent in children[node]:
            remaining_indeg[parent] -= 1
            if remaining_indeg[parent] == 0:
                queue.append(parent)
    order.extend(n for n in nodes if n not in order)
    return order


async def _revoke_and_delete_refresh_tokens(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    """Revoke, then delete, every refresh token of the tenant (H2).

    Runs BEFORE the tenant row is deleted (the FK is ON DELETE SET NULL)
    and before the generic passes: the generic DELETE would be refused by
    the RLS purge policy for a live token, and a merely-revoked token still
    mints inside the 45s reuse grace. After this, no row exists for
    ``AuthService.refresh`` to find. Returns the number of rows removed.
    """
    await session.execute(
        sa.text(
            "UPDATE public.refresh_tokens SET revoked_at = now() "
            "WHERE tenant_id = :tid AND revoked_at IS NULL"
        ),
        {"tid": tenant_id},
    )
    result = await session.execute(
        sa.text("DELETE FROM public.refresh_tokens WHERE tenant_id = :tid"),
        {"tid": tenant_id},
    )
    return int(result.rowcount or 0)


async def _suppress_stale_outbox_events(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    """Delete the tenant's staged outbox rows so the relay can never publish them.

    Runs early in the delete (manifest step 2, right after the refresh
    tokens): a publish that lands after the tenant is gone would carry a
    tenant nobody can resolve. outbox_events has no tenant_id column —
    tenancy lives in the §19 envelope ``meta`` — so rows are identified
    by ``meta->>'tenant_id'``, plus the aggregate identity for rows that
    carry it (``aggregate_type='tenant'``). Every status goes: pending,
    publishing, published and failed are all queue residue, not a log —
    the audit trail is ``event_log``, which has a tenant_id and is
    covered by the manifest. Returns the number of rows removed.
    """
    result = await session.execute(
        sa.text(
            "DELETE FROM public.outbox_events "
            "WHERE meta->>'tenant_id' = :tid_text "
            "OR (aggregate_type = 'tenant' AND aggregate_id = :tid_uuid)"
        ),
        {"tid_text": str(tenant_id), "tid_uuid": tenant_id},
    )
    return int(result.rowcount or 0)


async def _assert_manifest_covers_tenant_tables(session: AsyncSession) -> None:
    """Fail closed if a tenant_id-bearing table is missing from the manifest.

    A table added after the manifest was generated would otherwise be
    silently skipped by the delete (its rows would survive, orphaned, or
    refuse the tenant-row delete via RESTRICT). The coverage test pins
    this too, but the check at delete time is the production backstop.

    The comparison is by TABLE NAME: the manifest states each table with
    the schema it was reviewed in, but the table may live in the other
    schema on this database — the schema comes from the live census, not
    the manifest text.
    """
    census = await tenant_scoped_tables(session)
    census_names = {table for _schema, table in census}
    manifest_names = {qualified.split(".", 1)[1] for qualified, _ in DELETION_MANIFEST}
    missing = sorted(census_names - manifest_names)
    if missing:
        missing_set = set(missing)
        qualified = sorted(f"{schema}.{table}" for schema, table in census if table in missing_set)
        raise RuntimeError(
            "offboarding delete refused: DELETION_MANIFEST does not cover "
            + ", ".join(qualified)
            + " — add the table to the manifest first"
        )


async def _delete_self_ref_leaf_first(
    session: AsyncSession, schema: str, table: str, column: str, tenant_id: uuid.UUID
) -> int:
    """Delete a self-referencing table's rows for a tenant, leaves first.

    Each pass removes only rows no remaining row points at, so an
    ON DELETE RESTRICT self-FK can never refuse the statement. The
    reference check is deliberately unscoped by tenant: a row another
    tenant's row still points at is not a leaf, and deleting it would
    break that tenant's data. If a pass removes nothing while rows remain,
    the chain is blocked from outside the tenant (corrupt cross-tenant
    reference) and the delete fails loudly instead of spinning.
    """
    if not _NAME.match(column):
        raise ValueError(f"unexpected column name: {column}")
    qualified = _qualified(schema, table)
    total = 0
    for _ in range(100):
        result = await session.execute(
            sa.text(
                f"DELETE FROM {qualified} t WHERE t.tenant_id = :tid AND NOT EXISTS ("
                f"SELECT 1 FROM {qualified} r WHERE r.{column} = t.id)"
            ),
            {"tid": tenant_id},
        )
        removed = int(result.rowcount or 0)
        total += removed
        if removed == 0:
            break
    remaining = (
        await session.execute(
            sa.text(f"SELECT count(*) FROM {qualified} WHERE tenant_id = :tid"),
            {"tid": tenant_id},
        )
    ).scalar_one()
    if remaining:
        raise RuntimeError(
            f"offboarding delete refused: {qualified} still holds {remaining} rows "
            f"for tenant {tenant_id} after 100 leaf passes"
        )
    return total


async def _delete_where_tenant(
    session: AsyncSession, schema: str, table: str, tenant_id: uuid.UUID
) -> int:
    if table in _SELF_REF_COLUMNS:
        return await _delete_self_ref_leaf_first(
            session, schema, table, _SELF_REF_COLUMNS[table], tenant_id
        )
    result = await session.execute(
        sa.text(f"DELETE FROM {_qualified(schema, table)} WHERE tenant_id = :tid"),
        {"tid": tenant_id},
    )
    return int(result.rowcount or 0)


async def delete_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    """Delete a tenant and all of its data. Returns a per-table summary.

    Raises on the first table that still refuses after three passes — the
    caller rolls back, so a half-deleted tenant cannot exist. Callers must
    hold the tenant row locked (``TenantLifecycleService.get(for_update=True)``
    does) so no writer lands rows for it mid-delete — and the session must
    be bound to the tenant being deleted (``bind_tenant``): the final
    tenant-row DELETE is RLS-bound to the bound tenant, so deleting from
    another tenant's session would silently match zero rows.
    """
    exists = (
        await session.execute(
            sa.text("SELECT 1 FROM public.tenants WHERE id = :tid"), {"tid": tenant_id}
        )
    ).scalar_one_or_none()
    if exists is None:
        raise ValueError(f"tenant not found: {tenant_id}")

    # Fail closed on an incomplete manifest before anything is removed.
    await _assert_manifest_covers_tenant_tables(session)

    deleted: dict[str, int] = {}
    # Refresh tokens first: a live token must be gone before the tenant row
    # (ON DELETE SET NULL would orphan it) and before the generic passes
    # (their DELETE would be refused by the purge policy for a live token).
    deleted["public.refresh_tokens"] = await _revoke_and_delete_refresh_tokens(session, tenant_id)
    # Outbox rows next, so no stale event can be published mid-delete.
    deleted["public.outbox_events"] = await _suppress_stale_outbox_events(session, tenant_id)

    # Driven by DELETION_MANIFEST — the reviewed order — not by the live
    # graph: delete_order() is the manifest's generator (kept for
    # regeneration and for the coverage test), and the manifest is what
    # code review signs off. "delete" is the only handling that reaches
    # the generic passes; guarded/skipped rows are handled below. Each
    # entry resolves to its LIVE schema (resolved_manifest): on production
    # the commerce tables resolve to apparel, on a fresh database to
    # public — the generic passes DELETE FROM the resolved schema.
    order = [
        (schema, table)
        for schema, table, handling in await resolved_manifest(session)
        if handling == "delete"
    ]

    # Passes 1–3: child-first deletes; a table blocked by a cycle (or by a
    # guarded row) is retried, and only a table that still refuses after the
    # third pass fails the offboarding. Each table deletes inside a SAVEPOINT:
    # a refused DELETE aborts its own statement, and without the savepoint
    # the whole transaction would be unusable for the next table.
    failed: list[tuple[str, str]] = list(order)
    for _attempt in range(1, 4):
        still_failed: list[tuple[str, str]] = []
        for schema, table in failed:
            try:
                async with session.begin_nested():
                    count = await _delete_where_tenant(session, schema, table, tenant_id)
                deleted[f"{schema}.{table}"] = deleted.get(f"{schema}.{table}", 0) + count
            except sa.exc.SQLAlchemyError:
                still_failed.append((schema, table))
        failed = still_failed
        if not failed:
            break
        if _attempt == 1:
            # The guarded rows may be what blocks a table: remove them, then
            # retry the failures before giving up.
            await _delete_guarded_rows(session, tenant_id)
    if failed:
        raise RuntimeError(
            "offboarding delete refused by: "
            + ", ".join(f"{schema}.{table}" for schema, table in failed)
        )

    # The guarded rows, if the passes never needed them (a tenant with no
    # ledger rows still has its audit rows to anonymise).
    await _delete_guarded_rows(session, tenant_id)

    # Workspaces: delete only the ones no other tenant points at. A workspace
    # shared with a live tenant was already detached (tenant_id → NULL) by
    # the guarded function — the detach cannot run here because an UPDATE may
    # not move a row out of RLS visibility (the new NULL-tenant row would
    # fail the workspaces USING policy for this session) — so by this point
    # the only rows left with this tenant_id are the exclusive ones.
    shared = (
        (
            await session.execute(
                sa.text(
                    """
                SELECT DISTINCT workspace_id FROM public.tenants
                WHERE id != :tid AND workspace_id IS NOT NULL
                """
                ),
                {"tid": tenant_id},
            )
        )
        .scalars()
        .all()
    )
    shared_ids = {str(w) for w in shared}
    workspace_rows = (
        (
            await session.execute(
                sa.text("SELECT id FROM public.workspaces WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        )
        .scalars()
        .all()
    )
    for ws_id in workspace_rows:
        if str(ws_id) in shared_ids:
            # Belt and braces: the guarded function already detached this
            # one; if it is still here, refuse rather than delete a live
            # tenant's workspace.
            raise RuntimeError(
                f"offboarding delete refused: workspace {ws_id} is still shared with a live tenant"
            )

    # fe2026120315 — the tenant row goes FIRST now. tenants.workspace_id is
    # NOT NULL and its FK action is RESTRICT, so deleting the store's
    # workspace while the store still points at it is refused; deleting the
    # tenant first lets workspaces.tenant_id ON DELETE CASCADE take the
    # born-here workspaces with it (shared ones were already detached by
    # the guarded function and survive). The explicit DELETE below is the
    # backstop for a workspace the cascade somehow missed — by then no
    # tenant points at it, so the delete cannot trip the RESTRICT.
    await session.execute(sa.text("DELETE FROM public.tenants WHERE id = :tid"), {"tid": tenant_id})
    await session.flush()
    for ws_id in workspace_rows:
        still_there = (
            await session.execute(
                sa.text("SELECT 1 FROM public.workspaces WHERE id = :wid"),
                {"wid": ws_id},
            )
        ).scalar_one_or_none()
        if still_there is not None:
            await session.execute(
                sa.text("DELETE FROM public.workspaces WHERE id = :wid"), {"wid": ws_id}
            )
        deleted["public.workspaces"] = deleted.get("public.workspaces", 0) + 1

    leftovers = await verify_no_orphans(session, tenant_id)
    if leftovers:
        raise RuntimeError(f"offboarding delete left orphan rows: {leftovers}")
    return {"tenant_id": str(tenant_id), "deleted": deleted}


async def _delete_guarded_rows(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """The trigger-override step, and the audit anonymisation (one call)."""
    await session.execute(
        sa.text("SELECT public.offboarding_delete_guarded_rows(:tid)"), {"tid": tenant_id}
    )


def _export_storage_dir(storage_dir: str | Path | None) -> Path:
    """Where pre-delete exports live: the caller's dir, else the setting.

    A relative setting resolves against the backend directory (not the
    process working directory, which differs between uvicorn, pytest and
    the workers). Tests pass an explicit tmp dir.
    """
    if storage_dir is not None:
        return Path(storage_dir)
    from app.core.config import get_settings

    raw = Path(get_settings().tenant_export_dir)
    if raw.is_absolute():
        return raw
    return Path(__file__).resolve().parents[4] / raw


async def record_data_export(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    export: dict | None = None,
    *,
    storage_dir: str | Path | None = None,
) -> str:
    """Generate the §49 pre-delete export, write it to disk, record it.

    Reuses ``OffboardingWorker.export_data`` — the existing JSON export
    (every tenant-scoped table incl. orders, customers and products,
    credential material redacted) — rather than building a second
    exporter. Pass an already-built export to avoid generating it twice
    (the export route does); otherwise it is generated here. The file is
    the durable copy; the tenant row carries its path + time, which is
    what the `deleted` gate in ``TenantLifecycleService.transition``
    reads. The export route only serves tenants in `offboarding`, so a
    recorded export is in-window by construction; the gate checks
    existence, not freshness.

    Local disk is the deliberately simple storage for this round (the
    task's call): the file lives on the app server, so the operator owns
    backup/retention of the export dir, and Supabase Storage integration
    is the flagged follow-up. Services never commit — the caller owns
    the transaction; this only flushes.
    """
    from app.modules.identity.models import Tenant
    from app.workers.retention_worker import OffboardingWorker

    tenant = (
        await session.execute(sa.select(Tenant).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    if tenant is None:
        raise ValueError(f"tenant not found: {tenant_id}")
    if export is None:
        export = await OffboardingWorker.export_data(session, tenant_id)
    directory = _export_storage_dir(storage_dir)
    directory.mkdir(parents=True, exist_ok=True)
    # Exports are full-tenant PII dumps: owner-only permissions, an
    # expiry the sweep enforces (EXPORT_RETENTION_DAYS), and an audit
    # row — previously the file sat plaintext forever, unrecorded.
    try:
        directory.chmod(0o700)
    except OSError:
        pass
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"tenant-{tenant_id}_{stamp}_{uuid.uuid4().hex[:8]}.json"
    path.write_text(json.dumps(export, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    now = datetime.now(UTC)
    tenant.data_export_path = str(path)
    tenant.data_exported_at = now
    await session.flush()
    from app.core.audit import write_audit_row

    await write_audit_row(
        session,
        tenant_id,
        None,
        action="tenant.data_export_recorded",
        resource_type="tenant",
        resource_id=str(tenant_id),
        after={
            "export_path": str(path),
            "expires_after_days": EXPORT_RETENTION_DAYS,
            "counts": export.get("counts") if isinstance(export, dict) else None,
        },
    )
    return str(path)


#: A recorded export is a download copy, not an archive: the sweep
#: deletes export files older than this (the offboarding window is 30d).
EXPORT_RETENTION_DAYS = 30


def sweep_expired_export_files(storage_dir=None, *, now=None) -> list[str]:
    """Delete tenant export files past EXPORT_RETENTION_DAYS. Returns removed paths."""
    from datetime import timedelta

    directory = _export_storage_dir(storage_dir)
    if not directory.is_dir():
        return []
    cutoff = (now or datetime.now(UTC)) - timedelta(days=EXPORT_RETENTION_DAYS)
    removed: list[str] = []
    for path in directory.glob("tenant-*.json"):
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            if modified < cutoff:
                path.unlink()
                removed.append(str(path))
        except OSError:
            continue
    return removed


async def verify_no_orphans(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, int]:
    """Rows still pointing at ``tenant_id`` after a delete, per table.

    ``audit_logs`` is excluded by design: its rows survive anonymised
    (``tenant_id`` NULL, legal retention), so they never point at the tenant.
    An empty dict is a clean delete; anything else is a bug in the delete
    path, and ``delete_tenant`` raises on it.
    """
    remaining: dict[str, int] = {}
    for schema, table in await tenant_scoped_tables(session):
        if table == "audit_logs":
            continue
        count = (
            await session.execute(
                sa.text(f"SELECT count(*) FROM {_qualified(schema, table)} WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        ).scalar_one()
        if count:
            remaining[f"{schema}.{table}"] = int(count)
    # outbox_events has no tenant_id column: the envelope match from
    # _suppress_stale_outbox_events is the check here too.
    outbox = (
        await session.execute(
            sa.text(
                "SELECT count(*) FROM public.outbox_events "
                "WHERE meta->>'tenant_id' = :tid_text "
                "OR (aggregate_type = 'tenant' AND aggregate_id = :tid_uuid)"
            ),
            {"tid_text": str(tenant_id), "tid_uuid": tenant_id},
        )
    ).scalar_one()
    if outbox:
        remaining["public.outbox_events"] = int(outbox)
    tenant_left = (
        await session.execute(
            sa.text("SELECT 1 FROM public.tenants WHERE id = :tid"), {"tid": tenant_id}
        )
    ).scalar_one_or_none()
    if tenant_left is not None:
        remaining["public.tenants"] = 1
    return remaining


__all__ = [
    "DELETION_MANIFEST",
    "OPTIONAL_MANIFEST_TABLES",
    "delete_order",
    "delete_tenant",
    "record_data_export",
    "sweep_expired_export_files",
    "EXPORT_RETENTION_DAYS",
    "resolved_manifest",
    "tenant_scoped_tables",
    "verify_no_orphans",
]
