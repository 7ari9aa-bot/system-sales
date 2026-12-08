"""§6 — the deletion manifest covers every tenant_id table, in FK order.

Round 4: delete_tenant is driven by DELETION_MANIFEST (offboarding.py) —
the reviewed order — not by the live graph. A table added after the
manifest was generated must fail loudly (coverage test + the runtime
check inside delete_tenant) instead of being silently skipped.
"""

import json
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.modules.identity.service import AuthService, TenantLifecycleService
from app.modules.identity.services import offboarding
from app.modules.identity.services.offboarding import (
    DELETION_MANIFEST,
    delete_order,
    delete_tenant,
    tenant_scoped_tables,
    verify_no_orphans,
)

MANIFEST_TABLES = {qualified for qualified, _ in DELETION_MANIFEST}
ORDERED_HANDLINGS = ("delete", "guarded")
MANIFEST_ORDER = {qualified: idx for idx, (qualified, _) in enumerate(DELETION_MANIFEST)}
SPECIALS = {
    "public.refresh_tokens": "revoke_then_delete runs first, before the passes",
    "public.outbox_events": "no tenant_id column — envelope match, not a pass",
    "public.audit_logs": "anonymised by the guarded function, never deleted",
    "public.workspaces": "shared-workspace rule, deleted separately",
    "public.tenants": "the tenant row itself, deleted last",
}


async def _register(db: AsyncSession):
    email = f"manifest-{uuid.uuid4().hex[:8]}@test.local"
    user, tenant = await AuthService.register(
        db,
        tenant_name="Manifest Tenant",
        tenant_slug=f"manifest-{uuid.uuid4().hex[:8]}",
        email=email,
        password="Manifest-Test-99",
        full_name="Manifest Owner",
    )
    return user, tenant


async def test_manifest_covers_every_tenant_id_table(db: AsyncSession) -> None:
    """A new tenant_id table must fail this test until added to the manifest."""
    census = {
        f"{schema}.{table}"
        for schema, table in await tenant_scoped_tables(db)
        # Future ai_usage month partitions are covered by the parent entry.
        if not offboarding._AI_USAGE_PARTITION.match(table)
    }
    missing = sorted(census - MANIFEST_TABLES)
    assert missing == [], f"tables missing from DELETION_MANIFEST: {missing}"
    # The two non-census entries are the only ones without a tenant_id column.
    assert "public.outbox_events" in MANIFEST_TABLES
    assert "public.tenants" in MANIFEST_TABLES


async def test_manifest_has_no_duplicates_or_unknown_tables(db: AsyncSession) -> None:
    qualified = [entry[0] for entry in DELETION_MANIFEST]
    assert len(qualified) == len(set(qualified)), "duplicate entries in DELETION_MANIFEST"
    existing = {f"{schema}.{table}" for schema, table in await tenant_scoped_tables(db)} | {
        "public.outbox_events",
        "public.tenants",
        # Production-only tenant tables: in the manifest so production
        # offboarding deletes them, absent from a fresh database.
        *(f"public.{name}" for name in offboarding.PRODUCTION_ONLY_TABLES),
    }
    unknown = sorted(set(qualified) - existing)
    assert unknown == [], f"manifest entries with no such table: {unknown}"
    handlings = {handling for _, handling in DELETION_MANIFEST}
    assert handlings <= {
        "delete",
        "guarded",
        "revoke_then_delete",
        "indirect",
        "anonymise",
        "shared_workspace",
        "tenant_row",
    }, f"unknown handling in DELETION_MANIFEST: {handlings}"
    # Tests-M4 (round 5): the hardcoded count (was `== 231`) is deleted
    # on purpose — the coverage test above already pins the invariant
    # (every tenant_id table is in the manifest), and a bare count broke
    # on every legitimate manifest change without saying why.


async def test_manifest_order_matches_the_live_fk_graph(db: AsyncSession) -> None:
    """The manifest's delete+guarded set is the live graph's set, in FK order.

    The SET is pinned here; the ORDER is pinned by
    test_manifest_order_is_child_before_parent. Exact order equality
    would be over-fitting: delete_order() walks Python sets, so two
    equally valid topological orders can differ run to run.
    """
    live_with_guarded = {
        f"{schema}.{table}"
        for schema, table in await delete_order(db)
        if table not in offboarding._SKIPPED_TABLES
    }
    manifest_ordered = {
        qualified
        for qualified, handling in DELETION_MANIFEST
        if handling in ORDERED_HANDLINGS
        and qualified.split(".", 1)[1] not in offboarding.PRODUCTION_ONLY_TABLES
    }
    assert manifest_ordered == live_with_guarded
    live_delete = {
        f"{schema}.{table}"
        for schema, table in await delete_order(db)
        if table not in offboarding._GUARDED_TABLES and table not in offboarding._SKIPPED_TABLES
    }
    assert {
        qualified
        for qualified, handling in DELETION_MANIFEST
        if handling == "delete"
        and qualified.split(".", 1)[1] not in offboarding.PRODUCTION_ONLY_TABLES
    } == live_delete


async def test_manifest_order_is_child_before_parent(db: AsyncSession) -> None:
    """Every FK edge between two ordered tables runs child-first in the manifest.

    Cyclic edges are exempt — delete_order appends cyclic tables at the
    end and the delete passes retry them, which is what resolves a cycle.
    """
    edges = (
        await db.execute(
            text(
                """
                SELECT n.nspname AS cs, c.relname AS child,
                       rn.nspname AS ps, rc.relname AS parent
                FROM pg_constraint k
                JOIN pg_class c ON c.oid = k.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_class rc ON rc.oid = k.confrelid
                JOIN pg_namespace rn ON rn.oid = rc.relnamespace
                WHERE k.contype = 'f'
                  AND n.nspname IN ('apparel', 'public')
                  AND rn.nspname IN ('apparel', 'public')
                  AND c.relname <> rc.relname
                """
            )
        )
    ).all()
    # Cyclic tables: nodes left over after Kahn's algorithm. The check is
    # by TABLE NAME: on a two-schema database the same table lives in
    # apparel, but the manifest states it as public.<table> — the name is
    # what the manifest orders, the live schema is resolved at delete time.
    manifest_names = {qualified.split(".", 1)[1] for qualified in MANIFEST_TABLES}
    name_order = {qualified.split(".", 1)[1]: idx for qualified, idx in MANIFEST_ORDER.items()}
    indeg: dict[str, int] = {t: 0 for t in manifest_names}
    children: dict[str, set[str]] = {t: set() for t in manifest_names}
    for _cs, child, _ps, parent in edges:
        if child in indeg and parent in indeg and child != parent:
            if parent not in children[child]:
                children[child].add(parent)
                indeg[parent] += 1
    queue = [t for t, d in indeg.items() if d == 0]
    seen = set()
    while queue:
        node = queue.pop()
        seen.add(node)
        for parent in children[node]:
            indeg[parent] -= 1
            if indeg[parent] == 0:
                queue.append(parent)
    cyclic = set(manifest_names) - seen

    handling = {qualified.split(".", 1)[1]: h for qualified, h in DELETION_MANIFEST}
    violations = []
    for _cs, child, _ps, parent in edges:
        if handling.get(child) not in ORDERED_HANDLINGS:
            continue
        if handling.get(parent) not in ORDERED_HANDLINGS:
            continue
        if child in cyclic and parent in cyclic:
            continue
        if name_order[child] > name_order[parent]:
            violations.append(f"{child} after its parent {parent}")
    assert violations == [], violations


async def test_delete_tenant_removes_rows_in_newly_fk_tables(db: AsyncSession) -> None:
    """Rows in tables that only got their tenant FK in fe2026120316 are gone."""
    user, tenant = await _register(db)
    await bind_tenant(db, tenant.id)
    tid = tenant.id
    await db.execute(
        text(
            "INSERT INTO public.webhook_events (id, tenant_id, provider, payload) "
            "VALUES (:id, :tid, 'whatsapp', '{}'::jsonb)"
        ),
        {"id": uuid.uuid4(), "tid": tid},
    )
    await db.execute(
        text("INSERT INTO public.calls (id, tenant_id, direction) VALUES (:id, :tid, 'inbound')"),
        {"id": uuid.uuid4(), "tid": tid},
    )
    await db.execute(
        text("INSERT INTO public.journeys (id, tenant_id, name) VALUES (:id, :tid, 'welcome')"),
        {"id": uuid.uuid4(), "tid": tid},
    )
    await db.execute(
        text(
            "INSERT INTO public.notification_preferences (id, tenant_id, user_id) "
            "VALUES (:id, :tid, :uid)"
        ),
        {"id": uuid.uuid4(), "tid": tid, "uid": user.id},
    )
    await db.execute(
        text(
            "INSERT INTO public.outbox_events "
            "(id, aggregate_type, aggregate_id, stream, payload, meta) "
            "VALUES (:id, 'order', :agg, 'orders', '{}'::jsonb, CAST(:meta AS jsonb))"
        ),
        {
            "id": uuid.uuid4(),
            "agg": uuid.uuid4(),
            "meta": json.dumps({"tenant_id": str(tid)}),
        },
    )
    await db.flush()

    # Sec-M3 (round 5): the guarded delete refuses an active tenant —
    # move it to offboarding first, the way the lifecycle transition does.
    await TenantLifecycleService.transition(db, tid, "offboarding", reason="test offboarding")
    summary = await delete_tenant(db, tid)

    assert summary["deleted"]["public.webhook_events"] == 1
    assert summary["deleted"]["public.calls"] == 1
    assert summary["deleted"]["public.journeys"] == 1
    assert summary["deleted"]["public.notification_preferences"] == 1
    assert summary["deleted"]["public.outbox_events"] == 1
    assert await verify_no_orphans(db, tid) == {}


async def test_fk_rejects_an_orphan_insert(db: AsyncSession) -> None:
    """A row pointing at a tenant that does not exist is refused at the DB."""
    # Bind to the same (non-existent) tenant being inserted, so RLS lets
    # the row through and the FK is the thing that refuses it.
    tid = uuid.uuid4()
    await bind_tenant(db, tid)
    with pytest.raises(sa.exc.IntegrityError):
        await db.execute(
            text(
                "INSERT INTO public.webhook_events (id, tenant_id, provider, payload) "
                "VALUES (:id, :tid, 'whatsapp', '{}'::jsonb)"
            ),
            {"id": uuid.uuid4(), "tid": tid},
        )
        await db.flush()


async def test_delete_tenant_refuses_when_the_manifest_is_incomplete(
    db: AsyncSession, monkeypatch
) -> None:
    """The runtime coverage check is the production backstop for the test above."""
    _user, tenant = await _register(db)
    monkeypatch.setattr(
        offboarding,
        "DELETION_MANIFEST",
        tuple(entry for entry in DELETION_MANIFEST if entry[0] != "public.webhook_events"),
    )
    with pytest.raises(RuntimeError, match="webhook_events"):
        await delete_tenant(db, tenant.id)


def test_production_only_tables_are_in_manifest_as_delete() -> None:
    """Prod-only tenant tables must be deleted where they exist (2026-12-08 census)."""
    handling = {q.split(".", 1)[1]: h for q, h in DELETION_MANIFEST}
    for name in offboarding.PRODUCTION_ONLY_TABLES:
        assert handling.get(name) == "delete", name
    # Repo-owned tables that were missing from the manifest entirely.
    assert handling.get("manager_pins") == "delete"
    assert handling.get("size_charts") == "delete"


def test_grant_hardened_tables_are_guarded_not_generic_delete() -> None:
    """DELETE is revoked from sales_app on these eight (prod census 2026-12-08).

    A generic DELETE dies on privilege even for zero rows, so they must
    route through the SECURITY DEFINER guarded function (fe2026120801).
    """
    handling = {q.split(".", 1)[1]: h for q, h in DELETION_MANIFEST}
    for name in (
        "order_status_history",
        "purchase_order_lines",
        "stocktake_lines",
        "stocktakes",
        "supplier_payments",
        "supplier_return_lines",
        "variant_cost_history",
        "variant_stock_settings",
    ):
        assert handling.get(name) == "guarded", name
        assert name in offboarding._GUARDED_TABLES, name
