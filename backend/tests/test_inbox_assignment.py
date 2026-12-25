"""Conversation assignment: the route the inbox UI calls, and its roster.

Assignment existed in the service, the counts and the SLA clock, but no
screen could reach it. These tests pin the contract the UI is built on:
assign/unassign answer with the new assignee, a non-member is refused,
``mine``/``unassigned`` counts move with the assignment, and the assignee
roster a staff member may read carries names only — never the email and
role the settings roster (``settings:read``) guards.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from app.modules.conversations.gateway.ingest import IngestService
from app.modules.conversations.gateway.whatsapp import WhatsAppAdapter
from app.modules.conversations.inbox import InboxQuery
from app.modules.conversations.routers._deps import AssignRequest
from app.modules.conversations.routers.inbox import assign, inbox_query, list_assignees
from app.modules.identity.models import Role, TenantUser, User
from app.modules.platform.models import ChannelUserAccess
from tests._pos_helpers import ctx_for

adapter = WhatsAppAdapter()


async def _chat(db, tenant_id) -> uuid.UUID:
    wa = f"2010{uuid.uuid4().int % 10**8:08d}"
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "contacts": [{"wa_id": wa, "profile": {"name": "Sara"}}],
                            "messages": [
                                {
                                    "from": wa,
                                    "id": f"wamid.{uuid.uuid4().hex}",
                                    "timestamp": "1700000000",
                                    "type": "text",
                                    "text": {"body": "مرحبا"},
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    }
    (inbound,) = adapter.parse_inbound(payload)
    conversation_id = await IngestService.ingest(
        db, tenant_id=tenant_id, message=inbound, idempotency_scope="webhook:whatsapp"
    )
    assert conversation_id is not None
    return conversation_id


async def _member(
    db,
    tenant_id,
    *,
    full_name: str,
    email: str,
    role_code: str = "staff",
    is_active: bool = True,
) -> User:
    role = (await db.execute(sa.select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash="not-a-real-hash",
        full_name=full_name,
        is_active=is_active,
    )
    db.add(user)
    await db.flush()
    db.add(TenantUser(tenant_id=tenant_id, user_id=user.id, role_id=role.id))
    await db.flush()
    return user


async def test_assign_answers_with_the_new_assignee_and_unassign_clears_it(db, tenant_ctx):
    ctx = await ctx_for(db, tenant_ctx, "owner")
    cid = await _chat(db, tenant_ctx.tenant_id)
    colleague = await _member(
        db, tenant_ctx.tenant_id, full_name="منى سامي", email="mona@test.local"
    )

    out = await assign(cid, AssignRequest(user_id=colleague.id), ctx=ctx)
    assert out["conversation_id"] == str(cid)
    assert out["assignee_user_id"] == str(colleague.id)
    rows = await InboxQuery.page(db, tenant_ctx.tenant_id, limit=50)
    assert next(r for r in rows if r["id"] == str(cid))["assignee_user_id"] == str(colleague.id)

    out = await assign(cid, AssignRequest(user_id=None), ctx=ctx)
    assert out["assignee_user_id"] is None
    rows = await InboxQuery.page(db, tenant_ctx.tenant_id, unassigned=True, limit=50)
    assert str(cid) in {r["id"] for r in rows}


async def test_assigning_to_a_non_member_is_refused(db, tenant_ctx):
    ctx = await ctx_for(db, tenant_ctx, "owner")
    cid = await _chat(db, tenant_ctx.tenant_id)
    with pytest.raises(NotFoundError):
        await assign(cid, AssignRequest(user_id=uuid.uuid4()), ctx=ctx)


async def test_mine_and_unassigned_counts_follow_the_assignment(db, tenant_ctx):
    ctx = await ctx_for(db, tenant_ctx, "owner")
    cid = await _chat(db, tenant_ctx.tenant_id)

    counts = await InboxQuery.counts(
        db, tenant_ctx.tenant_id, channels=["whatsapp"], user_id=tenant_ctx.user.id
    )
    assert counts["whatsapp"]["unassigned"] == 1
    assert counts["whatsapp"]["mine"] == 0

    await assign(cid, AssignRequest(user_id=tenant_ctx.user.id), ctx=ctx)
    counts = await InboxQuery.counts(
        db, tenant_ctx.tenant_id, channels=["whatsapp"], user_id=tenant_ctx.user.id
    )
    assert counts["whatsapp"]["unassigned"] == 0
    assert counts["whatsapp"]["mine"] == 1

    mine = await InboxQuery.page(
        db, tenant_ctx.tenant_id, assignee_user_id=tenant_ctx.user.id, limit=50
    )
    assert {r["id"] for r in mine} == {str(cid)}


async def test_the_assignee_roster_is_names_only(db, tenant_ctx):
    ctx = await ctx_for(db, tenant_ctx, "staff")
    await _member(db, tenant_ctx.tenant_id, full_name="منى سامي", email="mona@test.local")
    # full_name is NOT NULL; "no name on file" is the empty string.
    await _member(db, tenant_ctx.tenant_id, full_name="", email="karim@test.local")

    roster = await list_assignees(ctx=ctx)
    names = {row["name"] for row in roster}
    assert "منى سامي" in names
    # No name on file: the part before the @, never the whole address.
    assert "karim" in names
    for row in roster:
        assert set(row) == {"id", "name"}
        assert "@" not in row["name"]


async def _ineligible_members(db, tenant_ctx):
    """One member per way of being unable to open a WhatsApp conversation."""
    inactive = await _member(
        db,
        tenant_ctx.tenant_id,
        full_name="غير نشطة",
        email="inactive@test.local",
        is_active=False,
    )
    # A member with no role: on the team, but conversations:read is not theirs.
    no_permission = User(
        id=uuid.uuid4(),
        email="noperm@test.local",
        password_hash="not-a-real-hash",
        full_name="بلا صلاحية",
    )
    db.add(no_permission)
    await db.flush()
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=no_permission.id, role_id=None))
    await db.flush()
    # Staff with the permission, but WhatsApp switched off for them.
    channel_locked = await _member(
        db, tenant_ctx.tenant_id, full_name="محجوبة القناة", email="locked@test.local"
    )
    db.add(
        ChannelUserAccess(
            tenant_id=tenant_ctx.tenant_id,
            user_id=channel_locked.id,
            provider="whatsapp",
            is_enabled=False,
            can_send=False,
        )
    )
    await db.flush()
    return inactive, no_permission, channel_locked


async def test_the_roster_lists_only_members_who_can_open_the_conversation(db, tenant_ctx):
    ctx = await ctx_for(db, tenant_ctx, "owner")
    eligible = await _member(
        db, tenant_ctx.tenant_id, full_name="منى سامي", email="mona@test.local"
    )
    inactive, no_permission, channel_locked = await _ineligible_members(db, tenant_ctx)

    roster = await list_assignees(channel="whatsapp", ctx=ctx)
    ids = {row["id"] for row in roster}
    assert str(eligible.id) in ids
    assert str(tenant_ctx.user.id) in ids  # the owner can open it too
    assert str(inactive.id) not in ids
    assert str(no_permission.id) not in ids
    assert str(channel_locked.id) not in ids

    # Without a channel named, channel access is not the roster's to judge;
    # active + permission still are.
    unscoped = {row["id"] for row in await list_assignees(ctx=ctx)}
    assert str(channel_locked.id) in unscoped
    assert str(inactive.id) not in unscoped
    assert str(no_permission.id) not in unscoped


async def test_assigning_to_an_ineligible_member_is_refused(db, tenant_ctx):
    ctx = await ctx_for(db, tenant_ctx, "owner")
    cid = await _chat(db, tenant_ctx.tenant_id)
    for member in await _ineligible_members(db, tenant_ctx):
        with pytest.raises(NotFoundError):
            await assign(cid, AssignRequest(user_id=member.id), ctx=ctx)
    # Nothing was assigned by the refused attempts.
    rows = await InboxQuery.page(db, tenant_ctx.tenant_id, unassigned=True, limit=50)
    assert str(cid) in {r["id"] for r in rows}


async def test_an_unknown_channel_never_answers_with_the_all_access_members(db, tenant_ctx):
    # ?channel=zzz used to narrow the roster to exactly the owner/manager
    # set: they pass every channel check, nobody else passes a channel that
    # does not exist. The roster must refuse the invented name instead of
    # disclosing who holds an all-access role.
    ctx = await ctx_for(db, tenant_ctx, "staff")
    await _member(db, tenant_ctx.tenant_id, full_name="منى سامي", email="mona@test.local")
    with pytest.raises(ValidationError):
        await list_assignees(channel="zzz", ctx=ctx)
    owner_ctx = await ctx_for(db, tenant_ctx, "owner")
    with pytest.raises(ValidationError):
        await list_assignees(channel="zzz", ctx=owner_ctx)


async def test_a_member_locked_out_of_a_channel_cannot_enumerate_its_roster(db, tenant_ctx):
    # The caller is locked out of WhatsApp themselves: answering the
    # WhatsApp roster would let them enumerate who else is locked out, by
    # subtraction from the unscoped roster.
    ctx = await ctx_for(db, tenant_ctx, "staff")
    db.add(
        ChannelUserAccess(
            tenant_id=tenant_ctx.tenant_id,
            user_id=tenant_ctx.user.id,
            provider="whatsapp",
            is_enabled=False,
            can_send=False,
        )
    )
    await db.flush()
    with pytest.raises(PermissionDeniedError):
        await list_assignees(channel="whatsapp", ctx=ctx)
    # A channel they may open still answers.
    roster = await list_assignees(channel="messenger", ctx=ctx)
    assert str(tenant_ctx.user.id) in {row["id"] for row in roster}


async def _workspace_member(
    db,
    tenant_ctx,
    *,
    full_name: str,
    email: str,
    grant_role_code: str | None,
    legacy_role_code: str | None = None,
) -> User:
    """A colleague whose membership lives in a real workspace grant.

    The grant is tenant-less — the shape RLS hides from colleagues — so
    only the trusted reader can see it; the legacy mirror, when named,
    deliberately disagrees with it.
    """
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash="not-a-real-hash",
        full_name=full_name,
    )
    db.add(user)
    await db.flush()

    async def _role_id(code: str | None):
        if code is None:
            return None
        return (await db.execute(sa.select(Role.id).where(Role.code == code))).scalar_one()

    # Raw INSERT, no RETURNING: the grant row is invisible to the caller
    # under RLS (that invisibility is the defect under test), so the ORM's
    # RETURNING of the defaults would refuse the row it just wrote. The
    # WITH CHECK branch admits it — tenant-less, on a workspace the bound
    # owner owns.
    grant_role_id = await _role_id(grant_role_code)
    await db.execute(
        sa.text(
            "INSERT INTO workspace_memberships"
            " (workspace_id, user_id, tenant_id, role_id)"
            " VALUES (:workspace_id, :user_id, NULL, :role_id)"
        ),
        {
            "workspace_id": str(tenant_ctx.tenant.workspace_id),
            "user_id": str(user.id),
            "role_id": str(grant_role_id) if grant_role_id else None,
        },
    )
    if legacy_role_code is not None:
        db.add(
            TenantUser(
                tenant_id=tenant_ctx.tenant_id,
                user_id=user.id,
                role_id=await _role_id(legacy_role_code),
            )
        )
    await db.flush()
    return user


async def test_a_tenant_less_workspace_grant_makes_its_holder_assignable(db, tenant_ctx):
    # No tenant_users row at all: membership and role live only in the
    # workspace grant, which RLS hides from the caller. The roster must
    # still offer her — deps would let her open the conversation — and
    # assign must accept her from that same pool.
    ctx = await ctx_for(db, tenant_ctx, "owner")
    cid = await _chat(db, tenant_ctx.tenant_id)
    colleague = await _workspace_member(
        db,
        tenant_ctx,
        full_name="منى سامي",
        email="mona-grant@test.local",
        grant_role_code="staff",
    )

    roster = await list_assignees(channel="whatsapp", ctx=ctx)
    assert str(colleague.id) in {row["id"] for row in roster}

    out = await assign(cid, AssignRequest(user_id=colleague.id), ctx=ctx)
    assert out["assignee_user_id"] == str(colleague.id)


async def test_the_workspace_grant_wins_over_a_divergent_legacy_mirror(db, tenant_ctx):
    # Grant says staff, mirror says no role: she is eligible. Grant says
    # no role, mirror says staff: the grant wins the other way too — a
    # member with no permissions is never offered work she cannot open.
    ctx = await ctx_for(db, tenant_ctx, "owner")
    granted = await _workspace_member(
        db,
        tenant_ctx,
        full_name="منى سامي",
        email="mona-divergent@test.local",
        grant_role_code="staff",
        legacy_role_code=None,
    )
    # _workspace_member only writes a mirror when a code is named; the
    # no-role mirror is a row with role_id NULL.
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=granted.id, role_id=None))
    revoked = await _workspace_member(
        db,
        tenant_ctx,
        full_name="كريم سامي",
        email="karim-divergent@test.local",
        grant_role_code=None,
        legacy_role_code="staff",
    )
    await db.flush()

    roster = await list_assignees(channel="whatsapp", ctx=ctx)
    ids = {row["id"] for row in roster}
    assert str(granted.id) in ids
    assert str(revoked.id) not in ids


async def test_one_conversation_reads_back_by_id_outside_the_list_filters(db, tenant_ctx):
    # The poll refreshes the OPEN conversation by id even when the current
    # filter excludes it: archived, and assigned to a colleague, it still
    # answers with its current assignee — and no counts ride along.
    ctx = await ctx_for(db, tenant_ctx, "owner")
    cid = await _chat(db, tenant_ctx.tenant_id)
    colleague = await _member(
        db, tenant_ctx.tenant_id, full_name="منى سامي", email="mona@test.local"
    )
    await assign(cid, AssignRequest(user_id=colleague.id), ctx=ctx)
    await db.execute(
        sa.text("UPDATE conversations SET archived_at = now() WHERE id = :cid"),
        {"cid": str(cid)},
    )
    await db.flush()

    out = await inbox_query(ctx=ctx, conversation_id=cid, limit=1)
    assert [row["id"] for row in out["items"]] == [str(cid)]
    assert out["items"][0]["assignee_user_id"] == str(colleague.id)
    assert out["counts"] is None

    # The channel allowlist still applies to the one-row read: a caller
    # locked out of WhatsApp gets the same empty answer the list gives.
    staff_ctx = await ctx_for(db, tenant_ctx, "staff")
    db.add(
        ChannelUserAccess(
            tenant_id=tenant_ctx.tenant_id,
            user_id=tenant_ctx.user.id,
            provider="whatsapp",
            is_enabled=False,
            can_send=False,
        )
    )
    await db.flush()
    locked = await inbox_query(ctx=staff_ctx, conversation_id=cid, limit=1)
    assert locked["items"] == []


async def test_waiting_view_oldest_first_with_cursor(db, tenant_ctx):
    """Waiting is a work queue: oldest waiting first, and its keyset
    cursor pages forward in that order (not newest-first)."""
    from datetime import UTC, datetime, timedelta

    from app.modules.conversations.models import Conversation

    older = await _chat(db, tenant_ctx.tenant_id)
    newer = await _chat(db, tenant_ctx.tenant_id)
    now = datetime.now(UTC)
    for cid, when in ((older, now - timedelta(days=2)), (newer, now - timedelta(hours=1))):
        row = await db.get(Conversation, cid)
        row.last_message_at = when
        row.last_customer_message_at = when
    await db.flush()

    rows = await InboxQuery.page(db, tenant_ctx.tenant_id, waiting_only=True, limit=50)
    ids = [r["id"] for r in rows]
    assert ids.index(str(older)) < ids.index(str(newer))

    first = await InboxQuery.page(db, tenant_ctx.tenant_id, waiting_only=True, limit=0)
    assert first[0]["id"] == str(older)
    rest = await InboxQuery.page(
        db,
        tenant_ctx.tenant_id,
        waiting_only=True,
        limit=50,
        before_at=now - timedelta(days=2),
        before_id=older,
    )
    assert str(older) not in {r["id"] for r in rest}
    assert str(newer) in {r["id"] for r in rest}
