"""Automation worker: business events -> active workflows.

The relay fans every business event out to ``automation.events`` (see
``app.core.events.outbox.AUTOMATION_STREAM``); this pool is the consumer that
was missing — ``WorkflowService.execute_for_event`` existed with its loop
guard and per-(workflow, event) idempotency, but nothing ever called it, so
an active workflow never fired.

One event, one transaction: stage the executions and run them in the same
commit, so a crash redelivers the event and ``execute_for_event`` hands back
the executions it already staged instead of ringing every bell again. A
workflow the merchant paused between staging and running is cancelled, not
executed and not left ``running`` forever.
"""

from __future__ import annotations

import logging
import uuid

from app.core.db import SessionLocal, bind_tenant
from app.core.errors import ConflictError, ValidationError
from app.core.events.bus import Event
from app.core.events.outbox import AUTOMATION_STREAM
from app.core.events.schemas import deserialize_event
from app.modules.automation.service import SELF_TRIGGER_PREFIXES, WorkflowService
from app.workers.base import StreamWorker, defer_unless_tenant_allows

logger = logging.getLogger(__name__)


class AutomationWorker(StreamWorker):
    stream = AUTOMATION_STREAM
    group = "automation-workers"
    name = "automation-worker"

    async def handle(self, event: Event) -> None:
        try:
            envelope = deserialize_event(event)
        except (ValidationError, KeyError, TypeError, ValueError):
            logger.warning("automation.event_without_envelope id=%s", event.id)
            return
        if envelope.type.strip().lower().startswith(SELF_TRIGGER_PREFIXES):
            return  # automation never triggers on its own output
        # The stable dedupe identity is the outbox row id (survives relay
        # re-publish); the envelope id is the fallback for hand-staged rows.
        raw_event_id = str(envelope.meta.get("outbox_id") or envelope.id)
        try:
            event_id = uuid.UUID(raw_event_id)
        except ValueError:
            logger.warning("automation.event_without_stable_id id=%s", event.id)
            return
        tenant_id = envelope.tenant_id
        async with SessionLocal() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                await defer_unless_tenant_allows(session, tenant_id, "allows_automation")
                if envelope.type == "conversation.assigned":
                    await self._notify_assignee(session, tenant_id, envelope.payload)
                elif envelope.type == "message.received":
                    # Assignment automation: a customer wrote into an
                    # unassigned conversation — a matching rule hands it to
                    # a human now instead of at the next sweep.
                    from app.workers.inbox_assignment import auto_assign_conversation

                    await auto_assign_conversation(session, tenant_id, envelope.payload)
                elif envelope.type == "conversation.note_mentioned":
                    await self._notify_mentioned(session, tenant_id, envelope.payload)
                executions = await WorkflowService.execute_for_event(
                    session,
                    tenant_id,
                    event_type=envelope.type,
                    event_id=event_id,
                    context={
                        **envelope.payload,
                        "aggregate_type": envelope.aggregate_type,
                        "aggregate_id": str(envelope.aggregate_id),
                        "occurred_at": envelope.occurred_at.isoformat(),
                    },
                )
                for execution in executions:
                    if execution.status != "running":
                        continue  # replay of an event already handled
                    try:
                        await WorkflowService.run_execution(session, tenant_id, execution.id)
                    except ConflictError:
                        # Paused/archived after staging: the merchant withdrew
                        # it, so the staged run is cancelled — visible and
                        # terminal, never executed, never stuck "running".
                        await WorkflowService.cancel_staged(
                            session,
                            tenant_id,
                            execution.id,
                            reason="workflow is no longer active",
                        )

    @staticmethod
    async def _notify_assignee(session, tenant_id, payload: dict) -> None:
        """Ring the assignee's bell for a conversation.assigned event.

        Deduped on the assignment row, so an at-least-once redelivery of the
        event cannot ring twice.
        """
        from app.modules.notifications.service import NotificationService

        try:
            assignee = uuid.UUID(str(payload["assigned_to_user_id"]))
        except (KeyError, ValueError):
            return
        await NotificationService.create(
            session,
            tenant_id,
            assignee,
            kind="conversation_assigned",
            title="A conversation was assigned to you",
            title_ar="أُسندت إليك محادثة",
            body="A customer conversation was assigned to you. Open the inbox to reply.",
            body_ar="أُسندت إليك محادثة عميل. افتح صندوق الوارد للرد عليها.",
            action_url="/inbox",
            payload={"conversation_id": payload.get("conversation_id")},
            dedup_key=f"conversation_assigned:{payload.get('assignment_id')}",
        )

    @staticmethod
    async def _notify_mentioned(session, tenant_id, payload: dict) -> None:
        """Ring each teammate @mentioned in an internal note.

        Deduped on (note, user) so an at-least-once redelivery of the
        event cannot ring twice. The note body never rides the
        notification — it is internal text; the bell only says where.
        """
        from app.modules.notifications.service import NotificationService

        note_id = payload.get("note_id")
        for raw_user_id in payload.get("mentioned_user_ids") or []:
            try:
                user_id = uuid.UUID(str(raw_user_id))
            except ValueError:
                continue
            await NotificationService.create(
                session,
                tenant_id,
                user_id,
                kind="conversation_note_mention",
                title="You were mentioned in an internal note",
                title_ar="ذُكرت في ملاحظة داخلية",
                body="A teammate mentioned you in an internal note on a customer conversation.",
                body_ar="ذكرك أحد أعضاء الفريق في ملاحظة داخلية على محادثة عميل.",
                action_url="/inbox",
                payload={
                    "conversation_id": payload.get("conversation_id"),
                    "note_id": note_id,
                },
                dedup_key=f"conversation_note_mention:{note_id}:{user_id}",
            )
