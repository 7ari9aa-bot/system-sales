"""PRIVACY services — deletion propagation (§172) + data subject requests.

Deletion chain (EVERY step, never a bare DELETE):
    Application Service → policy check → domain deletion (tombstone)
    → derived data (memories, vectors, transcripts) → audit → events.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.core.events.writer import add_outbox_event
from app.modules.privacy.models import Consent, DataSubjectRequest

logger = logging.getLogger(__name__)


def _customer_service():
    """The customers module's service — one import site for this file."""
    from app.modules.customers.service import CustomerService

    return CustomerService


#: Every consent purpose the ledger recognises.
LEDGER_PURPOSES = (
    "service_messages",
    "marketing",
    "ai_processing",
    "analytics",
)

#: The channels a consent can be scoped to — one vocabulary everywhere
#: (privacy routes, the STOP signal). ``facebook`` is the Page
#: spelling of the Messenger surface; it canonicalises to ``messenger``
#: so a grant and a revocation under the two spellings govern one scope,
#: exactly as the outbound gate already treats them.
LEDGER_CHANNELS = (
    "whatsapp",
    "instagram",
    "messenger",
    "telegram",
    "webchat",
    "in_store",
    "email",
    "sms",
)


def canonical_channel(channel: str) -> str:
    """The one spelling a channel is stored and compared under."""
    normalised = (channel or "").strip().lower()
    if normalised == "facebook":
        return "messenger"
    if normalised not in LEDGER_CHANNELS:
        raise ValidationError("قناة الموافقة غير معروفة")
    return normalised


async def _lock_customer_for_consent(session, tenant_id, customer_id):
    """Lock the customer row (resolving a merge) for a consent write.

    Archived records still lock — revoking consent must remain possible
    for them. Returns the surviving customer id.
    """
    seen = set()
    current = customer_id
    while current not in seen:
        seen.add(current)
        merged_into = (
            await session.execute(
                text(
                    "SELECT merged_into_customer_id FROM customers "
                    "WHERE tenant_id = :t AND id = :cid FOR UPDATE"
                ),
                {"t": tenant_id, "cid": current},
            )
        ).scalar_one_or_none()
        # scalar_one_or_none cannot tell "no row" from "row, not merged";
        # probe existence separately only when the value is None.
        if merged_into is None:
            exists = (
                await session.execute(
                    text("SELECT 1 FROM customers WHERE tenant_id = :t AND id = :cid"),
                    {"t": tenant_id, "cid": current},
                )
            ).scalar_one_or_none()
            if exists is None:
                raise NotFoundError("العميل غير موجود")
            return current
        current = merged_into
    return current


class ConsentService:
    @staticmethod
    async def revoke_one(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        consent_id: uuid.UUID,
    ) -> Consent:
        """Revoke one ledger row by id, through the service door.

        The customer row locks first (resolving a merge), then the
        ledger row re-reads under that lock, so a concurrent revoke
        cannot be overwritten by a stale copy.
        """
        from sqlalchemy import select

        consent = (
            await session.execute(
                select(Consent).where(
                    Consent.tenant_id == tenant_id,
                    Consent.id == consent_id,
                )
            )
        ).scalar_one_or_none()
        if consent is None:
            raise NotFoundError("الموافقة غير موجودة")
        await _lock_customer_for_consent(session, tenant_id, consent.customer_id)
        # Re-read under the customer lock: a concurrent revoke may have
        # landed while the lock was waited on.
        consent = (
            await session.execute(
                select(Consent)
                .where(Consent.tenant_id == tenant_id, Consent.id == consent_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        if consent.status != "revoked":
            consent.status = "revoked"
            consent.revoked_at = datetime.now(UTC)
            await session.flush()
        return consent

    @staticmethod
    async def grant(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        channel: str,
        purpose: str,
        source: str | None = None,
        proof: dict | None = None,
    ) -> Consent:
        """Record a consent grant for a LIVE customer of this tenant.

        Through the customer lock like every child-creation door: a
        grant recorded while the customer merges lands on the survivor
        (where the marketing gate will read it), and an archived or
        other-tenant customer id is refused instead of writing a ledger
        row nobody can ever honour.
        """
        if purpose not in LEDGER_PURPOSES:
            raise ValidationError("غرض الموافقة غير معروف")
        channel = canonical_channel(channel)
        customer_id = (
            await _customer_service().lock_live_customer(
                session, tenant_id, customer_id, for_update=True
            )
        ).id
        consent = Consent(
            tenant_id=tenant_id,
            customer_id=customer_id,
            channel=channel,
            purpose=purpose,
            status="granted",
            source=source,
            proof=proof or {},
        )
        session.add(consent)
        await session.flush()
        return consent


async def _scrub_merge_profile_snapshots(session, tenant_id, customer_id) -> int:
    """Erase dormant profile snapshots from merge records (raw SQL).

    The customer-value feature and its tables are gone, but a merge
    record may still hold a consented-profile snapshot
    in ``identity_merge_events.details``. Erasure scrubs it too, or the
    fields survive in the merge log. The record keeps an ``erased``
    marker. Returns how many merge records were scrubbed.
    """
    result = await session.execute(
        text(
            "UPDATE identity_merge_events "
            "SET details = jsonb_set(details, '{customer_value,preference}', "
            "    CAST(:erased AS jsonb)) "
            "WHERE tenant_id = :t "
            "AND (canonical_customer_id = :cid OR merged_away_customer_id = :cid) "
            "AND details #> '{customer_value,preference}' IS NOT NULL "
            "AND details #>> '{customer_value,preference,erased}' IS DISTINCT FROM 'true'"
        ),
        {"t": tenant_id, "cid": customer_id, "erased": '{"erased": true}'},
    )
    await session.flush()
    return int(result.rowcount or 0)


class DeletionService:
    @staticmethod
    async def propagate_customer_deletion(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        requested_by_user_id: uuid.UUID | None = None,
        reason: str = "data_subject_request",
    ) -> dict:
        """Full deletion propagation for one customer (spec §172 order).

        Returns a report of what was deleted where — auditable proof.
        """

        from app.core.audit import write_audit_row

        customer = await _customer_service().get_for_erasure(session, tenant_id, customer_id)
        if customer.deleted_at is not None:
            raise ValidationError("customer already deleted")

        report: dict = {"customer_id": str(customer_id), "steps": []}

        # 1) Domain deletion — tombstone (§143), keeps referential history
        customer.deleted_at = datetime.now(UTC)
        customer.deleted_by = requested_by_user_id
        customer.deletion_reason = reason
        customer.is_blocked = True
        report["steps"].append({"step": "domain_tombstone", "done": True})

        # 1b) The tombstone alone kept the person's name/phone/email on
        # the row, their channel identities, addresses, staff notes,
        # leads and order snapshots intact — "deleted" in name only.
        # Erasure scrubs the identifying fields everywhere they were
        # copied, keeping only the anonymised financial skeleton
        # (order totals, ledger amounts) legal retention requires.
        avatar_keys = [
            row[0]
            for row in (
                await session.execute(
                    text(
                        "SELECT extra->>'avatar_key' FROM customer_identities "
                        "WHERE tenant_id = :t AND customer_id = :c "
                        "AND extra->>'avatar_key' IS NOT NULL"
                    ),
                    {"t": tenant_id, "c": customer_id},
                )
            ).all()
            if row[0]
        ]
        if isinstance(customer.extra, dict) and customer.extra.get("avatar_key"):
            avatar_keys.append(customer.extra["avatar_key"])
        captured_phone = customer.phone
        customer.name = "عميل محذوف"
        customer.phone = None
        customer.email = None
        customer.locale = None
        customer.extra = {}
        customer.last_seen_at = None
        await session.flush()
        scrub_steps = [
            (
                "identities_deleted",
                "DELETE FROM customer_identities WHERE tenant_id = :t AND customer_id = :c",
            ),
            (
                "addresses_deleted",
                "DELETE FROM addresses WHERE tenant_id = :t AND customer_id = :c",
            ),
            ("notes_deleted", "DELETE FROM notes WHERE tenant_id = :t AND customer_id = :c"),
            (
                "customer_events_deleted",
                "DELETE FROM customer_events WHERE tenant_id = :t AND customer_id = :c",
            ),
            ("leads_deleted", "DELETE FROM leads WHERE tenant_id = :t AND customer_id = :c"),
            (
                "conversation_notes_deleted",
                "DELETE FROM conversation_notes WHERE tenant_id = :t AND conversation_id IN "
                "(SELECT id FROM conversations WHERE customer_id = :c)",
            ),
            (
                "merge_candidates_deleted",
                "DELETE FROM identity_merge_candidates WHERE tenant_id = :t "
                "AND (customer_a_id = :c OR customer_b_id = :c)",
            ),
            (
                "consents_revoked_proof_scrubbed",
                "UPDATE consents SET status = 'revoked', "
                "revoked_at = COALESCE(revoked_at, now()), proof = CAST(:erased AS jsonb) "
                "WHERE tenant_id = :t AND customer_id = :c",
            ),
            (
                "order_snapshots_scrubbed",
                "UPDATE orders SET shipping_address = NULL, extra = CAST(:erased AS jsonb) "
                "WHERE tenant_id = :t AND customer_id = :c",
            ),
            (
                "shipment_labels_scrubbed",
                "UPDATE shipments SET label_url = NULL, tracking_number = NULL "
                "WHERE tenant_id = :t AND order_id IN "
                "(SELECT id FROM orders WHERE tenant_id = :t AND customer_id = :c)",
            ),
        ]
        for step_name, sql in scrub_steps:
            result = await session.execute(
                text(sql), {"t": tenant_id, "c": customer_id, "erased": '{"erased": true}'}
            )
            report["steps"].append({"step": step_name, "rows": result.rowcount or 0})
        # POS receipts snapshot the buyer name/phone (orders/models
        # customer_name/customer_phone live on the receipt table in some
        # schemas) — probe columns, never assume.
        for table in ("pos_receipts",):
            cols = (
                (
                    await session.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = :tbl AND column_name IN "
                            "('customer_name', 'customer_phone')"
                        ),
                        {"tbl": table},
                    )
                )
                .scalars()
                .all()
            )
            if cols:
                assignments = ", ".join(f"{col} = NULL" for col in cols)
                result = await session.execute(
                    text(
                        f"UPDATE {table} SET {assignments} WHERE tenant_id = :t "
                        "AND order_id IN (SELECT id FROM orders "
                        "WHERE tenant_id = :t AND customer_id = :c)"
                    ),
                    {"t": tenant_id, "c": customer_id},
                )
                report["steps"].append(
                    {"step": "receipt_snapshots_scrubbed", "rows": result.rowcount or 0}
                )
        if captured_phone:
            result = await session.execute(
                text(
                    "DELETE FROM draft_carts WHERE tenant_id = :t "
                    "AND regexp_replace(COALESCE(customer_phone, ''), '\\D', '', 'g') = "
                    "regexp_replace(:phone, '\\D', '', 'g')"
                ),
                {"t": tenant_id, "phone": captured_phone},
            )
            report["steps"].append({"step": "draft_carts_deleted", "rows": result.rowcount or 0})
        if avatar_keys:
            from app.core.storage import get_storage

            try:
                unreleased = list(await get_storage().delete_objects(avatar_keys) or [])
            except Exception as exc:  # reported leak, not a failed erasure
                unreleased = list(avatar_keys)
                logger.warning("privacy.avatar_release.unreachable error=%s", exc)
            report["steps"].append(
                {
                    "step": "avatar_objects_released",
                    "released": len(avatar_keys) - len(unreleased),
                    "failed": unreleased,
                }
            )

        # 2) Derived data: AI memories (hard delete — §131 minimal retention)
        result = await session.execute(
            text("DELETE FROM memories WHERE tenant_id = :t AND customer_id = :c"),
            {"t": tenant_id, "c": customer_id},
        )
        report["steps"].append({"step": "memories_deleted", "rows": result.rowcount or 0})

        # The merge log holds a profile snapshot for undo; erasure
        # scrubs it too, whichever side of a merge this record was.
        scrubbed = await _scrub_merge_profile_snapshots(session, tenant_id, customer_id)
        report["steps"].append({"step": "merge_profile_snapshots_scrubbed", "rows": scrubbed})
        # §131: delete knowledge chunks that carry this customer's conversation
        # content from the vector store. These are the embeddings used for
        # retrieval — they must be purged, not just the memories table.
        # knowledge_chunks may not exist yet (fail open). A failed DELETE
        # would ABORT the whole transaction — the except block cannot un-poison
        # it — so probe with to_regclass first, which never raises.
        chunks_exist = (
            await session.execute(text("SELECT to_regclass('public.knowledge_chunks') IS NOT NULL"))
        ).scalar()
        if chunks_exist:
            result = await session.execute(
                text(
                    "DELETE FROM knowledge_chunks kc "
                    "USING conversations c "
                    "WHERE kc.conversation_id = c.id "
                    "AND c.tenant_id = :t AND c.customer_id = :c"
                ),
                {"t": tenant_id, "c": customer_id},
            )
            report["steps"].append({"step": "vector_chunks_deleted", "rows": result.rowcount or 0})
        else:
            report["steps"].append(
                {"step": "vector_chunks_deleted", "rows": 0, "note": "table not found"}
            )

        # §131: remove from search index. For PostgresSearch this is a no-op
        # (the tombstone in step 1 already hides the row). For an external
        # search engine, this deletes the customer document from the index.
        try:
            from app.core.search import get_search

            search = get_search()
            removed = await search.delete_from_index(
                session, tenant_id, entity_type="customer", entity_id=customer_id
            )
            report["steps"].append({"step": "search_index_purged", "rows": removed})
        except Exception:
            report["steps"].append(
                {
                    "step": "search_index_purged",
                    "note": "failed",
                    "error": "search port unavailable",
                }
            )

        # §131: anonymize message transcripts — don't hard-delete (referential
        # integrity for orders/conversations), but strip PII from body text.
        result = await session.execute(
            text(
                "UPDATE messages SET body = '[REDACTED]', media_url = NULL, "
                "payload = CAST(:erased AS jsonb), "
                "provider_metadata = CAST(:erased AS jsonb), "
                "template_vars = CAST(:erased AS jsonb) "
                "WHERE tenant_id = :t AND conversation_id IN ("
                "  SELECT id FROM conversations WHERE customer_id = :c"
                ")"
            ),
            {"t": tenant_id, "c": customer_id, "erased": '{"erased": true}'},
        )
        report["steps"].append({"step": "transcripts_anonymized", "rows": result.rowcount or 0})

        # §131: the agent's own trace of this customer. ``agent_runs.input``
        # carries the customer's message verbatim (and ``output`` the reply),
        # ``tool_calls.args``/``result`` carry whatever the tools were asked
        # and answered — order numbers, names, addresses. Anonymising the
        # transcript while leaving the run trace intact erases the copy the
        # shop reads and keeps the copy the system wrote. Runs are found by
        # conversation AND by the customer id stamped into input (a run whose
        # conversation was never linked still names its subject there). The
        # rows stay — status/tokens/cost are the shop's aggregate accounting —
        # with every content-bearing field replaced by an erased marker.
        # Pending approvals for the same runs/conversations are cancelled and
        # scrubbed too: a parked approval must never resume into an action
        # for a customer who asked to be erased.
        run_scope = (
            "SELECT id FROM agent_runs WHERE tenant_id = :t AND ("
            "  conversation_id IN (SELECT id FROM conversations WHERE customer_id = :c)"
            "  OR input->>'customer_id' = CAST(:c AS text))"
        )
        result = await session.execute(
            text(
                "UPDATE tool_calls SET args = CAST(:erased AS jsonb), "
                "result = CASE WHEN result IS NULL THEN NULL "
                "ELSE CAST(:erased AS jsonb) END, error = NULL "
                f"WHERE tenant_id = :t AND run_id IN ({run_scope})"
            ),
            {"t": tenant_id, "c": customer_id, "erased": '{"erased": true}'},
        )
        report["steps"].append({"step": "tool_calls_scrubbed", "rows": result.rowcount or 0})
        result = await session.execute(
            text(
                "UPDATE approval_requests SET payload = CAST(:erased AS jsonb), "
                "payload_hash = NULL, rejection_reason = NULL, entity_id = 'erased', "
                "status = CASE WHEN status = 'PENDING' THEN 'CANCELLED' ELSE status END "
                "WHERE tenant_id = :t AND ("
                f"  run_id IN ({run_scope})"
                "  OR conversation_id IN ("
                "    SELECT id FROM conversations WHERE customer_id = :c))"
            ),
            {"t": tenant_id, "c": customer_id, "erased": '{"erased": true}'},
        )
        report["steps"].append({"step": "approval_requests_scrubbed", "rows": result.rowcount or 0})
        # Staff feedback on an AI reply snapshots the customer's message and
        # the reply verbatim (``ai_reply_feedback.snapshot``) — the same
        # trace, one table over. Scrubbed before ``agent_runs`` below,
        # while ``run_scope`` can still find runs by the customer id stamped
        # into their input. The verdict itself (rating/reason/status) is
        # aggregate quality accounting and stays.
        result = await session.execute(
            text(
                "UPDATE ai_reply_feedback SET snapshot = CAST(:erased AS jsonb), "
                "note = NULL "
                "WHERE tenant_id = :t AND ("
                f"  run_id IN ({run_scope})"
                "  OR conversation_id IN ("
                "    SELECT id FROM conversations WHERE customer_id = :c)"
                "  OR message_id IN ("
                "    SELECT id FROM messages WHERE tenant_id = :t AND conversation_id IN ("
                "      SELECT id FROM conversations WHERE customer_id = :c)))"
            ),
            {"t": tenant_id, "c": customer_id, "erased": '{"erased": true}'},
        )
        report["steps"].append({"step": "ai_reply_feedback_scrubbed", "rows": result.rowcount or 0})
        result = await session.execute(
            text(
                "UPDATE agent_runs SET input = CAST(:erased AS jsonb), "
                "output = CASE WHEN output IS NULL THEN NULL "
                "ELSE CAST(:erased AS jsonb) END, error = NULL "
                f"WHERE id IN ({run_scope})"
            ),
            {"t": tenant_id, "c": customer_id, "erased": '{"erased": true}'},
        )
        report["steps"].append({"step": "agent_runs_scrubbed", "rows": result.rowcount or 0})

        # §131/§172, and the half `PII_DATA_MAP.md` demands of every store:
        # "storage delete + row delete". The step above only strips the
        # POINTER (`media_url = NULL`); the `attachments` rows still hold the
        # subject's media — including each voice note's `transcript_text` — and
        # the bytes in the bucket are now named by nothing at all. A
        # data-subject deletion was therefore the one path that leaked media
        # for certain. Rows first, bytes last: releasing before the rows are
        # gone could delete an object a live customer's message still points
        # at. A release that fails is REPORTED in the audited report rather
        # than aborting the request — a dead bucket must not make a deletion
        # impossible to close, and an unreported leak is what made the old
        # path unauditable.
        media_rows = (
            await session.execute(
                text(
                    "SELECT a.id, a.storage_key FROM attachments a "
                    "WHERE a.tenant_id = :t AND ("
                    "  a.conversation_id IN ("
                    "    SELECT id FROM conversations WHERE customer_id = :c)"
                    "  OR a.message_id IN ("
                    "    SELECT m.id FROM messages m "
                    "    JOIN conversations mc ON mc.id = m.conversation_id "
                    "    WHERE mc.customer_id = :c))"
                ),
                {"t": tenant_id, "c": customer_id},
            )
        ).all()
        if media_rows:
            result = await session.execute(
                text(
                    "DELETE FROM attachments "
                    "WHERE id = ANY(CAST(:ids AS uuid[])) AND tenant_id = :t"
                ),
                {"ids": [str(row[0]) for row in media_rows], "t": tenant_id},
            )
            report["steps"].append({"step": "media_rows_deleted", "rows": result.rowcount or 0})

            keys = [row[1] for row in media_rows if row[1]]
            if keys:
                from app.core.storage import get_storage

                try:
                    unreleased = list(await get_storage().delete_objects(keys) or [])
                    error = None
                except Exception as exc:  # reported leak, not a failed erasure
                    unreleased = list(keys)
                    error = f"{type(exc).__name__}: {exc}"
                    logger.warning(
                        "privacy.media_release.unreachable keys=%d error=%s",
                        len(keys),
                        exc,
                    )
                step: dict = {
                    "step": "media_objects_released",
                    "released": len(keys) - len(unreleased),
                    "failed": unreleased,
                }
                if error:
                    step["error"] = error
                report["steps"].append(step)

        # §131: emit an event so downstream systems can purge their own copies
        # of this customer's data (CRM sync, marketing tools, etc.).
        await add_outbox_event(
            session,
            aggregate_type="customer",
            aggregate_id=customer_id,
            event_type="privacy.customer_purge_required",
            tenant_id=tenant_id,
            payload={
                "customer_id": str(customer_id),
                "reason": reason,
                "requested_by": str(requested_by_user_id) if requested_by_user_id else None,
            },
            # §153: the customer row's real version (VersionMixin), not a literal.
            aggregate_version=customer.version,
        )

        # 4) Close pending data subject requests for this customer
        result = await session.execute(
            text(
                "UPDATE data_subject_requests SET status = 'completed', "
                "completed_at = now() WHERE tenant_id = :t AND customer_id = :c "
                "AND request_type = 'delete' "
                "AND status IN ('pending', 'in_progress')"
            ),
            {"t": tenant_id, "c": customer_id},
        )
        report["steps"].append({"step": "dsr_closed", "rows": result.rowcount or 0})

        # 5) Audit + event
        await write_audit_row(
            session,
            tenant_id,
            requested_by_user_id,
            action="privacy.customer_deleted",
            resource_type="customer",
            resource_id=str(customer_id),
            after=report,
        )
        await add_outbox_event(
            session,
            aggregate_type="customer",
            aggregate_id=customer_id,
            event_type="privacy.customer_deleted",
            tenant_id=tenant_id,
            payload=report,
            # §153: same customer aggregate — the row's real version (the
            # tombstone path does not bump it), never a fabricated literal.
            aggregate_version=customer.version,
        )
        await session.flush()
        return report


class DataRequestService:
    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        request_type: str,
        requested_by_user_id: uuid.UUID | None = None,
        payload_scope: dict | None = None,
    ) -> DataSubjectRequest:
        if request_type not in ("access", "export", "delete", "rectify"):
            raise ValidationError(f"invalid request type: {request_type}")
        # The customer must exist in THIS tenant: a request against a
        # foreign/ghost id used to be accepted and then parked forever
        # (or, worse, executed against nothing while reporting success).
        exists = (
            await session.execute(
                text("SELECT 1 FROM customers WHERE tenant_id = :t AND id = :c"),
                {"t": tenant_id, "c": customer_id},
            )
        ).scalar_one_or_none()
        if exists is None:
            raise NotFoundError("العميل غير موجود")
        request = DataSubjectRequest(
            tenant_id=tenant_id,
            customer_id=customer_id,
            request_type=request_type,
            requested_by_user_id=requested_by_user_id,
            status="pending",
            payload_scope=payload_scope or {},
        )
        session.add(request)
        await session.flush()
        return request

    @staticmethod
    async def execute(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        request: DataSubjectRequest,
        *,
        requested_by_user_id: uuid.UUID | None = None,
    ) -> dict:
        """Execute one DSAR of ANY type, once, from a live status.

        Previously only ``delete`` could execute (access/export/rectify
        were refused forever) and execute ignored status, so a rejected
        or completed request could be run again. Now: pending/in_progress
        only; access/export return the customer's data bundle; rectify
        applies the corrected fields carried in ``payload_scope``;
        delete runs the §172 chain. Every execution is audited and the
        request closes with its outcome.
        """
        from app.core.audit import write_audit_row

        if request.status not in ("pending", "in_progress"):
            raise ValidationError(f"طلب بيانات العميل في حالة {request.status} ولا يمكن تنفيذه")
        request.status = "in_progress"
        await session.flush()
        try:
            if request.request_type == "delete":
                result = await DeletionService.propagate_customer_deletion(
                    session,
                    tenant_id,
                    request.customer_id,
                    requested_by_user_id=requested_by_user_id,
                )
                # The deletion chain closes pending delete requests,
                # including this one.
                await session.refresh(request)
                return {"request_id": str(request.id), "report": result}
            if request.request_type in ("access", "export"):
                bundle = await DataRequestService._customer_bundle(
                    session, tenant_id, request.customer_id
                )
                request.status = "completed"
                request.completed_at = datetime.now(UTC)
                request.result_ref = f"inline:{request.request_type}:{request.id}"
                request.error = None
                await session.flush()
                await write_audit_row(
                    session,
                    tenant_id,
                    requested_by_user_id,
                    action=f"privacy.dsar_{request.request_type}_executed",
                    resource_type="customer",
                    resource_id=str(request.customer_id),
                    after={"request_id": str(request.id), "counts": bundle["counts"]},
                )
                return {"request_id": str(request.id), "data": bundle}
            if request.request_type == "rectify":
                changes = (request.payload_scope or {}).get("rectification") or {}
                applied = await DataRequestService._rectify(
                    session, tenant_id, request.customer_id, changes
                )
                request.status = "completed"
                request.completed_at = datetime.now(UTC)
                request.error = None
                await session.flush()
                await write_audit_row(
                    session,
                    tenant_id,
                    requested_by_user_id,
                    action="privacy.dsar_rectify_executed",
                    resource_type="customer",
                    resource_id=str(request.customer_id),
                    after={"request_id": str(request.id), "fields": sorted(applied)},
                )
                return {"request_id": str(request.id), "rectified": applied}
            raise ValidationError(f"invalid request type: {request.request_type}")
        except Exception as exc:
            request.status = "failed"
            request.error = f"{type(exc).__name__}: {exc}"[:500]
            await session.flush()
            raise

    @staticmethod
    async def _rectify(session, tenant_id, customer_id, changes: dict) -> dict:
        """Apply corrected identity fields; nothing else is rectifiable here."""
        allowed = {"name", "phone", "email", "locale"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValidationError(f"حقول لا يمكن تصحيحها من هنا: {sorted(unknown)}")
        if not changes:
            raise ValidationError("طلب التصحيح بلا حقول مصححة")
        customer = await _customer_service().get_for_erasure(session, tenant_id, customer_id)
        if customer.deleted_at is not None:
            raise ValidationError("customer already deleted")
        applied = {}
        for field, value in changes.items():
            value = str(value).strip() if value is not None else None
            if field == "name" and not value:
                raise ValidationError("الاسم لا يمكن أن يكون فارغًا")
            setattr(customer, field, value or None)
            applied[field] = value
        await session.flush()
        return applied

    @staticmethod
    async def _customer_bundle(session, tenant_id, customer_id) -> dict:
        """Everything held about one customer, for access/export DSARs."""
        import json as _json

        def rows(sql, params):
            return session.execute(text(sql), params)

        params = {"t": tenant_id, "c": customer_id}
        customer = (
            (
                await rows(
                    "SELECT id, name, phone, email, locale, is_blocked, extra, "
                    "created_at, deleted_at FROM customers "
                    "WHERE tenant_id = :t AND id = :c",
                    params,
                )
            )
            .mappings()
            .one_or_none()
        )
        if customer is None:
            raise NotFoundError("العميل غير موجود")

        async def fetch(sql):
            result = await rows(sql, params)
            return [dict(row) for row in result.mappings().all()]

        bundle = {
            "customer": dict(customer),
            "identities": await fetch(
                "SELECT channel, external_id, extra FROM customer_identities "
                "WHERE tenant_id = :t AND customer_id = :c"
            ),
            "addresses": await fetch(
                "SELECT label, line1, line2, city, region, postal_code, country "
                "FROM addresses WHERE tenant_id = :t AND customer_id = :c"
            ),
            "consents": await fetch(
                "SELECT channel, purpose, status, source, captured_at, revoked_at "
                "FROM consents WHERE tenant_id = :t AND customer_id = :c "
                "ORDER BY captured_at"
            ),
            "orders": await fetch(
                "SELECT number, status, currency, grand_total, channel, "
                "shipping_address, placed_at FROM orders "
                "WHERE tenant_id = :t AND customer_id = :c ORDER BY placed_at"
            ),
            "conversations": await fetch(
                "SELECT id, channel, status, created_at FROM conversations "
                "WHERE tenant_id = :t AND customer_id = :c"
            ),
            "messages": await fetch(
                "SELECT m.direction, m.sender_type, m.body, m.content_type, "
                "m.created_at FROM messages m JOIN conversations cv "
                "ON cv.id = m.conversation_id "
                "WHERE m.tenant_id = :t AND cv.customer_id = :c "
                "ORDER BY m.created_at LIMIT 5000"
            ),
            "notes": await fetch(
                "SELECT body, created_at FROM notes WHERE tenant_id = :t AND customer_id = :c"
            ),
        }
        # JSON-safe: UUID/datetime/Decimal via default=str round-trip.
        bundle = _json.loads(_json.dumps(bundle, default=str))
        bundle["counts"] = {
            key: (len(value) if isinstance(value, list) else 1) for key, value in bundle.items()
        }
        return bundle
