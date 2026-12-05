"""Tenant offboarding delete — remove a tenant and ALL of its data.

A plain ``DELETE FROM tenants`` does not work: intra-apparel foreign keys are
``ON DELETE RESTRICT`` (``customer_accounts``, ``customer_ledger``,
``pos_receipts``, ``pos_return_lines``, ``goods_receipt_lines``, ...), so the
cascade stops at the first child. The delete therefore walks the tenant-scoped
tables child-first, in a topological order derived LIVE from the FK graph
(the same algorithm the one-off wipe used), retries tables that were blocked
by a cycle, and only then deletes the tenant row.

Seven tables refuse DELETE outright and are handled by the SECURITY DEFINER
function ``public.offboarding_delete_guarded_rows`` (migration
fe2026120314): ``public.customer_ledger`` (append-only trigger) and
``public.agent_versions`` (published-version immutability) — plus the five
tables ``provision.py`` revokes DELETE on from the app role
(``inventory_movements``, ``financial_entries``, ``effect_ledger``,
``security_events``, ``setting_migration_log``). A direct DELETE on any of
them raises even when it would match zero rows (the privilege check comes
first), so the generic passes skip them entirely. The function is the ONLY
place the triggers are ever disabled, it re-enables them even on failure,
and normal operations never call it — the triggers stay fully enforced for
every other write.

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

import re
import uuid
from collections import defaultdict, deque

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

#: Tables the generic topological delete must not touch directly: their rows
#: are removed by the guarded function (trigger override / DELETE revoked
#: from the app role), and the audit table is anonymised rather than deleted.
_GUARDED_TABLES: frozenset[tuple[str, str]] = frozenset(
    {
        ("public", "customer_ledger"),
        ("public", "agent_versions"),
        ("public", "inventory_movements"),
        ("public", "financial_entries"),
        ("public", "effect_ledger"),
        ("public", "security_events"),
        ("public", "setting_migration_log"),
    }
)
_SKIPPED_TABLES: frozenset[tuple[str, str]] = frozenset(
    {
        ("public", "audit_logs"),  # anonymised by the guarded function, not deleted
        ("public", "workspaces"),  # shared-workspace rule below; deleted separately
        ("public", "refresh_tokens"),  # revoked-then-deleted up front (see below)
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
#: DEFINER function instead (migration fe2026120314).
_SELF_REF_COLUMNS: dict[tuple[str, str], str] = {
    ("public", "customer_ledger"): "reverses_entry_id",
    ("public", "pos_receipts"): "exchange_return_receipt_id",
    ("public", "supplier_payments"): "reverses_payment_id",
}

_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _qualified(schema: str, table: str) -> str:
    """A schema-qualified name from catalog data — never from user input."""
    if not _NAME.match(schema) or not _NAME.match(table):
        raise ValueError(f"unexpected table name: {schema}.{table}")
    return f"{schema}.{table}"


async def tenant_scoped_tables(session: AsyncSession) -> list[tuple[str, str]]:
    """Every base table in ``public`` with a ``tenant_id`` column.

    This is the orphan census too: a table with a ``tenant_id`` column but no
    FK to ``tenants`` (``agent_versions``, ``chart_of_accounts``,
    ``financial_entries``, ``webhook_events``, ...) is found here, not by
    remembering its name — so a table added later is cleaned up, not missed.
    """
    rows = (
        await session.execute(
            sa.text(
                """
                SELECT table_schema, table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'BASE TABLE'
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


async def delete_order(session: AsyncSession) -> list[tuple[str, str]]:
    """Tenant-scoped tables, children before parents (Kahn on the FK graph).

    An edge child → parent exists for every FK between two scoped tables;
    self-loops are ignored here because the delete passes handle them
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
                  AND n.nspname = 'public'
                  AND rn.nspname = 'public'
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
    if (schema, table) in _SELF_REF_COLUMNS:
        return await _delete_self_ref_leaf_first(
            session, schema, table, _SELF_REF_COLUMNS[(schema, table)], tenant_id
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

    deleted: dict[str, int] = {}
    # Refresh tokens first: a live token must be gone before the tenant row
    # (ON DELETE SET NULL would orphan it) and before the generic passes
    # (their DELETE would be refused by the purge policy for a live token).
    deleted["public.refresh_tokens"] = await _revoke_and_delete_refresh_tokens(session, tenant_id)

    order = [
        node
        for node in await delete_order(session)
        if node not in _GUARDED_TABLES and node not in _SKIPPED_TABLES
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


async def verify_no_orphans(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, int]:
    """Rows still pointing at ``tenant_id`` after a delete, per table.

    ``audit_logs`` is excluded by design: its rows survive anonymised
    (``tenant_id`` NULL, legal retention), so they never point at the tenant.
    An empty dict is a clean delete; anything else is a bug in the delete
    path, and ``delete_tenant`` raises on it.
    """
    remaining: dict[str, int] = {}
    for schema, table in await tenant_scoped_tables(session):
        if (schema, table) == ("public", "audit_logs"):
            continue
        count = (
            await session.execute(
                sa.text(f"SELECT count(*) FROM {_qualified(schema, table)} WHERE tenant_id = :tid"),
                {"tid": tenant_id},
            )
        ).scalar_one()
        if count:
            remaining[f"{schema}.{table}"] = int(count)
    tenant_left = (
        await session.execute(
            sa.text("SELECT 1 FROM public.tenants WHERE id = :tid"), {"tid": tenant_id}
        )
    ).scalar_one_or_none()
    if tenant_left is not None:
        remaining["public.tenants"] = 1
    return remaining


__all__ = ["delete_order", "delete_tenant", "tenant_scoped_tables", "verify_no_orphans"]
