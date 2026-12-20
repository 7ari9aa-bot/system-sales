"""Worker-side wiring for assignment automation.

The rule engine (``conversations.assignment_rules``) takes the eligible
pool as an input so it never reaches into identity/platform itself. This
module is the composition root that resolves that pool the same way the
manual assignment menu does — active members holding ``conversations:read``,
narrowed by per-user channel access — for the two unattended callers: the
automation worker (a customer just wrote) and the scheduler sweep
(backlog + escalation).
"""

from __future__ import annotations

import logging
import uuid

logger = logging.getLogger(__name__)


async def eligible_member_ids(session, tenant_id: uuid.UUID, channel: str) -> list[uuid.UUID]:
    from app.modules.identity.services.user import UserService
    from app.modules.platform.services import channel_access

    members = await UserService.members_with_permission(session, tenant_id, "conversations:read")
    # One bulk read, resolved fresh on every call: the sweep asks per
    # conversation so a member who leaves mid-sweep stops receiving work,
    # but the answer must not cost a query per member inside the lock.
    allowed_by_member = await channel_access.allowed_providers_bulk(
        session,
        tenant_id,
        [(member["id"], member["role_code"]) for member in members],
    )
    return [
        member["id"]
        for member in members
        if allowed_by_member.get(member["id"]) is None or channel in allowed_by_member[member["id"]]
    ]


async def auto_assign_conversation(session, tenant_id: uuid.UUID, payload: dict) -> None:
    """A customer wrote: hand the conversation to a human if a rule says so.

    Best-effort by contract, like the new-message bell: the message is
    already stored and the scheduler sweep retries the backlog, so a
    failure here must never fail the event's transaction. The savepoint
    keeps a DB error from aborting the caller's transaction.
    """
    from app.modules.conversations.assignment_rules import AssignmentRuleService

    try:
        conversation_id = uuid.UUID(str(payload["conversation_id"]))
        channel = str(payload.get("channel") or "")
    except (KeyError, ValueError):
        return
    if not channel:
        return
    try:
        async with session.begin_nested():
            eligible = await eligible_member_ids(session, tenant_id, channel)
            await AssignmentRuleService.try_assign(
                session, tenant_id, conversation_id, eligible_ids=eligible
            )
    except Exception:  # noqa: BLE001 — the sweep is the safety net
        logger.warning(
            "assignment.auto_assign_failed tenant=%s conversation=%s",
            tenant_id,
            conversation_id,
            exc_info=True,
        )


async def run_assignment_sweep(session, tenant_id: uuid.UUID, payload: dict) -> dict:
    from app.modules.conversations.assignment_rules import AssignmentRuleService

    async def eligible_for_channel(channel: str) -> list[uuid.UUID]:
        return await eligible_member_ids(session, tenant_id, channel)

    return await AssignmentRuleService.sweep(
        session, tenant_id, eligible_for_channel=eligible_for_channel
    )
