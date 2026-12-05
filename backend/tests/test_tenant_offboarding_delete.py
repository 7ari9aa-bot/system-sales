"""Tenant offboarding delete — the path that actually removes a tenant.

A plain DELETE FROM tenants fails: intra-apparel FKs are ON DELETE RESTRICT,
the ledger trigger forbids DELETE, and published agent versions are
immutable. These tests drive the real service (and the lifecycle transition
that calls it) against the test database, on a tenant built by the real
registration path so it carries the seeded defaults a production tenant has.

DB-backed: they skip silently without DATABASE_URL_APP_ADMIN.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.modules.identity.models import Location, Tenant, TenantUser, Workspace, WorkspaceMembership
from app.modules.identity.service import AuthService, TenantLifecycleService
from app.modules.identity.services.offboarding import delete_tenant, verify_no_orphans


async def _register(db: AsyncSession, slug_prefix: str = "offboard"):
    email = f"{slug_prefix}-{uuid.uuid4().hex[:8]}@test.local"
    user, tenant = await AuthService.register(
        db,
        tenant_name=f"{slug_prefix} Tenant",
        tenant_slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
        email=email,
        password="Offboard-Test-99",
        full_name="Offboard Owner",
    )
    return user, tenant


async def test_deleted_transition_removes_tenant_and_all_its_data(db: AsyncSession) -> None:
    """offboarding → deleted removes the tenant row, its workspace, its
    memberships, its branch and its seeded defaults — and leaves no row
    anywhere pointing at it (verify_no_orphans is empty)."""
    user, tenant = await _register(db)
    tenant_id = tenant.id

    await TenantLifecycleService.transition(db, tenant_id, "offboarding", reason="closing shop")
    deleted = await TenantLifecycleService.transition(
        db, tenant_id, "deleted", reason="retention window over"
    )
    assert deleted.lifecycle_state == "deleted"

    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    ).scalar_one_or_none() is None
    assert (
        await db.execute(select(Workspace).where(Workspace.tenant_id == tenant_id))
    ).scalars().all() == []
    assert (
        await db.execute(
            select(WorkspaceMembership).where(WorkspaceMembership.tenant_id == tenant_id)
        )
    ).scalars().all() == []
    assert (
        await db.execute(select(Location).where(Location.tenant_id == tenant_id))
    ).scalars().all() == []
    assert (
        await db.execute(select(TenantUser).where(TenantUser.tenant_id == tenant_id))
    ).scalars().all() == []
    # The person is global: the offboarding deletes the tenant, not the user.
    assert (await db.get(type(user), user.id)) is not None
    assert await verify_no_orphans(db, tenant_id) == {}


async def test_offboarding_delete_keeps_a_workspace_shared_with_another_tenant(
    db: AsyncSession,
) -> None:
    """A workspace shared with another live tenant survives the deletion of
    one of its stores — and a workspace the deleted store owned is detached
    (tenant_id NULL) instead of deleted, so the other store keeps working."""
    _user_a, tenant_a = await _register(db, "offboard-a")
    _user_b, tenant_b = await _register(db, "offboard-b")
    # Each store's workspace is only visible bound to that store (or its
    # owner/member), so bind each in turn for the lookup.
    workspace_b = (
        await db.execute(select(Workspace).where(Workspace.tenant_id == tenant_b.id))
    ).scalar_one()
    await bind_tenant(db, tenant_a.id)
    workspace_a = (
        await db.execute(select(Workspace).where(Workspace.tenant_id == tenant_a.id))
    ).scalar_one()
    # Cross-adoption (the multi-store case): A adopts B's workspace, and B
    # adopts A's workspace. The tenants UPDATE policy only lets a bound
    # tenant mutate itself, so bind each store before pointing it elsewhere.
    # (Each store already points at its own workspace: provisioning sets
    # tenants.workspace_id at register.)
    await bind_tenant(db, tenant_a.id)
    tenant_a.workspace_id = workspace_b.id
    await db.flush()
    await bind_tenant(db, tenant_b.id)
    tenant_b.workspace_id = workspace_a.id
    await db.flush()

    # The offboarding runs in the deleted store's own scope (as the
    # lifecycle transition does): the final tenant-row DELETE is RLS-bound
    # to the bound tenant, so deleting from another tenant's session would
    # silently match zero rows.
    await bind_tenant(db, tenant_a.id)
    await delete_tenant(db, tenant_a.id)

    # The check must run bound to the SURVIVING tenant: the session is still
    # bound to the deleted tenant A, and a workspace is only visible from
    # a tenant it owns (or a member's session) — not from a deleted one.
    await bind_tenant(db, tenant_b.id)
    surviving_b = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_b.id))
    ).scalar_one_or_none()
    # B's own workspace is untouched: it still belongs to B.
    assert surviving_b is not None
    await db.refresh(surviving_b)
    assert surviving_b.tenant_id == tenant_b.id
    # A's workspace survives for B, detached from the deleted store.
    surviving_a = (
        await db.execute(select(Workspace).where(Workspace.id == workspace_a.id))
    ).scalar_one_or_none()
    assert surviving_a is not None
    # The detach ran inside the guarded function (raw SQL), so the ORM
    # instance is stale — refresh before reading its columns.
    await db.refresh(surviving_a)
    assert surviving_a.tenant_id is None
    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant_b.id))
    ).scalar_one_or_none() is not None
    # Orphan verification must run bound to the DELETED tenant: bound to B,
    # rows that still point at A are invisible to RLS and the check would
    # pass vacuously.
    await bind_tenant(db, tenant_a.id)
    assert await verify_no_orphans(db, tenant_a.id) == {}


async def test_offboarding_delete_removes_a_published_agent_version(
    db: AsyncSession,
) -> None:
    """The guarded function is the only path past the immutability trigger:
    a published agent version — undeletable by an ordinary DELETE — is gone
    after the offboarding, and the trigger still guards other tenants."""
    _user, tenant = await _register(db)
    await db.execute(
        text(
            """
            INSERT INTO public.agent_versions
                (id, tenant_id, agent_id, version, system_prompt, model,
                 temperature, max_output_tokens, run_limits, tool_policy,
                 status, published_at)
            VALUES (:id, :tid, :agent, 1, 'prompt', 'model', 0.7, 1000,
                    '{}'::jsonb, '{}'::jsonb, 'published', now())
            """
        ),
        {"id": uuid.uuid4(), "tid": tenant.id, "agent": uuid.uuid4()},
    )
    await db.flush()

    # The trigger really does refuse an ordinary delete of a published row.
    with pytest.raises(sa.exc.SQLAlchemyError):
        async with db.begin_nested():
            await db.execute(
                text("DELETE FROM public.agent_versions WHERE tenant_id = :tid"),
                {"tid": tenant.id},
            )

    await delete_tenant(db, tenant.id)
    remaining = (
        await db.execute(
            text("SELECT count(*) FROM public.agent_versions WHERE tenant_id = :tid"),
            {"tid": tenant.id},
        )
    ).scalar_one()
    assert remaining == 0


async def test_offboarding_delete_anonymises_audit_logs_instead_of_deleting_them(
    db: AsyncSession,
) -> None:
    """audit_logs is legal retention (§56 — never hard-delete): its rows
    survive the offboarding with tenant_id NULL, so the trail remains
    without pointing at the deleted tenant."""
    _user, tenant = await _register(db)
    await db.execute(
        text(
            """
            INSERT INTO audit_logs
                (id, tenant_id, actor_user_id, action, resource_type,
                 resource_id, before, after, ip, user_agent, source,
                 request_id, correlation_id)
            VALUES (:id, :tid, NULL, 'test.action', 'tenant', :rid,
                    NULL, NULL, NULL, NULL, 'test', NULL, NULL)
            """
        ),
        {"id": uuid.uuid4(), "tid": tenant.id, "rid": str(tenant.id)},
    )
    await db.flush()

    await delete_tenant(db, tenant.id)

    # NULL-tenant audit rows are visible only to a platform-admin request
    # (the audit SELECT policy); read the surviving row back as one.
    await db.execute(text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    rows = (
        await db.execute(
            text("SELECT tenant_id FROM audit_logs WHERE resource_id = :rid"),
            {"rid": str(tenant.id)},
        )
    ).all()
    assert len(rows) == 1
    assert rows[0][0] is None


async def test_delete_tenant_refuses_an_unknown_tenant(db: AsyncSession) -> None:
    with pytest.raises(ValueError, match="tenant not found"):
        await delete_tenant(db, uuid.uuid4())
