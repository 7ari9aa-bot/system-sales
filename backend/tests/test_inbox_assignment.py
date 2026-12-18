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

from app.core.errors import NotFoundError
from app.modules.conversations.gateway.ingest import IngestService
from app.modules.conversations.gateway.whatsapp import WhatsAppAdapter
from app.modules.conversations.inbox import InboxQuery
from app.modules.conversations.routers._deps import AssignRequest
from app.modules.conversations.routers.inbox import assign, list_assignees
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
