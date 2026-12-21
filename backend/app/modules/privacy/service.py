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


#: Every consent purpose the ledger recognises. ``personalization`` is the
#: apparel profile (size / colours / occasions): holding it without a
#: granted row of this purpose is refused by the customer_value service.
LEDGER_PURPOSES = (
    "service_messages",
    "marketing",
    "ai_processing",
    "analytics",
    "personalization",
)

#: The channels a consent can be scoped to — one vocabulary everywhere
#: (centre, privacy routes, the STOP signal). ``facebook`` is the Page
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

    The same lock the preference upsert takes: a grant/revoke racing a
    profile write serialises with it, so a revocation cannot slip
    between the consent check and the profile write. Archived records
    still lock — revoking consent and erasing derived data must remain
    possible for them. Returns the surviving customer id.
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


async def _erase_preference_if_unconsented(session, tenant_id, customer_id) -> bool:
    """Delete the apparel profile when no personalization grant remains.

    "Remains" is the ledger's own rule — per channel the newest row
    decides — not "a granted row exists somewhere in history": revoking
    the newest grant of the last granting channel leaves older granted
    rows behind, and reading those as a live basis kept the profile
    (and its snapshot) standing after the withdrawal.

    The merge log's profile snapshot is the same derived data: it is
    scrubbed in the same transaction, or the fields survive there and
    a merge undo can revive them after the withdrawal.
    """
    remaining = await ConsentService.latest_granted(
        session, tenant_id, customer_id, purpose="personalization"
    )
    if remaining is not None:
        return False
    result = await session.execute(
        text("DELETE FROM customer_preferences WHERE tenant_id = :t AND customer_id = :c"),
        {"t": tenant_id, "c": customer_id},
    )
    from app.core.customer_value import scrub_merge_profile_snapshots

    scrubbed = await scrub_merge_profile_snapshots(session, tenant_id, customer_id)
    return bool(result.rowcount) or scrubbed > 0


class ConsentService:
    @staticmethod
    async def latest_for_customer(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
    ) -> list[Consent]:
        """The newest ledger row per (purpose, channel) — the centre's truth.

        The ledger is append-only history; what a consent centre shows (and
        what any gate must read) is the latest row for each scope, never
        "a grant exists somewhere in the past".
        """
        from sqlalchemy import select

        rows = (
            (
                await session.execute(
                    select(Consent).where(
                        Consent.tenant_id == tenant_id,
                        Consent.customer_id == customer_id,
                    )
                )
            )
            .scalars()
            .all()
        )

        def _effective(row: Consent):
            # A revocation recorded in place moves the decision instant
            # to revoked_at; an exact tie resolves to revoked, the same
            # fail-closed rule the outbound marketing gate applies.
            instant = max(row.captured_at, row.revoked_at or row.captured_at)
            return (instant, row.status == "revoked", row.created_at)

        latest: dict[tuple[str, str], Consent] = {}
        for row in rows:
            try:
                channel = canonical_channel(row.channel)
            except ValidationError:
                channel = row.channel
            key = (row.purpose, channel)
            current = latest.get(key)
            if current is None or _effective(row) > _effective(current):
                latest[key] = row
        return list(latest.values())

    @staticmethod
    async def latest_granted(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        purpose: str,
    ) -> Consent | None:
        """The live grant for one purpose on any channel, or ``None``.

        A purpose counts as granted only when its newest row (per channel)
        is granted on at least one channel; a later revocation on that
        channel closes it again.
        """
        for row in await ConsentService.latest_for_customer(session, tenant_id, customer_id):
            if row.purpose == purpose and row.status == "granted":
                return row
        return None

    @staticmethod
    async def revoke_purpose(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        purpose: str,
        channel: str | None = None,
    ) -> int:
        """Revoke every live grant of one purpose; returns rows revoked.

        Recorded on the ledger rows themselves (status + revoked_at), the
        same shape the single-row revoke route has always written. The
        customer row is locked first — the preference upsert's lock — and
        a personalization revocation that leaves no granted channel
        erases the derived profile in the same transaction.
        """
        from sqlalchemy import select

        if purpose not in LEDGER_PURPOSES:
            raise ValidationError("غرض الموافقة غير معروف")
        customer_id = await _lock_customer_for_consent(session, tenant_id, customer_id)
        stmt = select(Consent).where(
            Consent.tenant_id == tenant_id,
            Consent.customer_id == customer_id,
            Consent.purpose == purpose,
            Consent.status == "granted",
        )
        if channel is not None:
            canonical = canonical_channel(channel)
            spellings = [canonical, "facebook"] if canonical == "messenger" else [canonical]
            stmt = stmt.where(Consent.channel.in_(spellings))
        rows = (await session.execute(stmt.with_for_update())).scalars().all()
        now = datetime.now(UTC)
        for row in rows:
            row.status = "revoked"
            row.revoked_at = now
        await session.flush()
        if purpose == "personalization":
            await _erase_preference_if_unconsented(session, tenant_id, customer_id)
            await session.flush()
        return len(rows)

    @staticmethod
    async def revoke_one(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        consent_id: uuid.UUID,
    ) -> Consent:
        """Revoke one ledger row by id, erasing derived data it carried.

        The single-row route used to flip the status itself, which left
        a personalization profile standing after its only consent was
        revoked through that door. Every revoke path goes through here
        or ``revoke_purpose`` now.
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
        customer_id = await _lock_customer_for_consent(session, tenant_id, consent.customer_id)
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
        if consent.purpose == "personalization":
            await _erase_preference_if_unconsented(session, tenant_id, customer_id)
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

        # 2) Derived data: AI memories (hard delete — §131 minimal retention)
        result = await session.execute(
            text("DELETE FROM memories WHERE tenant_id = :t AND customer_id = :c"),
            {"t": tenant_id, "c": customer_id},
        )
        report["steps"].append({"step": "memories_deleted", "rows": result.rowcount or 0})

        # The consented apparel profile is derived personal data with no
        # retention basis once the subject is erased.
        result = await session.execute(
            text("DELETE FROM customer_preferences WHERE tenant_id = :t AND customer_id = :c"),
            {"t": tenant_id, "c": customer_id},
        )
        report["steps"].append(
            {"step": "customer_preference_deleted", "rows": result.rowcount or 0}
        )
        # The merge log holds a profile snapshot for undo; erasure
        # scrubs it too, whichever side of a merge this record was.
        from app.core.customer_value import scrub_merge_profile_snapshots

        scrubbed = await scrub_merge_profile_snapshots(session, tenant_id, customer_id)
        report["steps"].append({"step": "merge_profile_snapshots_scrubbed", "rows": scrubbed})
        # A gift card addressed to this customer carries their name as
        # free text; the card's money history stays, the name goes.
        result = await session.execute(
            text(
                "UPDATE gift_cards SET recipient_name = NULL "
                "WHERE tenant_id = :t AND recipient_customer_id = :c "
                "AND recipient_name IS NOT NULL"
            ),
            {"t": tenant_id, "c": customer_id},
        )
        report["steps"].append(
            {"step": "gift_card_recipient_name_cleared", "rows": result.rowcount or 0}
        )
        # A no-receipt return's note is staff free text about this
        # customer; the return's money record stays, the note goes.
        result = await session.execute(
            text(
                "UPDATE no_receipt_returns SET note = NULL "
                "WHERE tenant_id = :t AND customer_id = :c AND note IS NOT NULL"
            ),
            {"t": tenant_id, "c": customer_id},
        )
        report["steps"].append(
            {"step": "no_receipt_return_notes_cleared", "rows": result.rowcount or 0}
        )
        # Live store-credit / points balances are shop liabilities tied
        # to this identity. Settling vs anonymising them is a product
        # decision erasure must not invent — but it must not hide them
        # either: the report names exactly what remains stranded.
        credit_rows = (
            (
                await session.execute(
                    text(
                        "SELECT currency, balance FROM store_credit_accounts "
                        "WHERE tenant_id = :t AND customer_id = :c AND balance <> 0"
                    ),
                    {"t": tenant_id, "c": customer_id},
                )
            )
            .mappings()
            .all()
        )
        points = (
            await session.execute(
                text(
                    "SELECT points_balance FROM loyalty_accounts "
                    "WHERE tenant_id = :t AND customer_id = :c"
                ),
                {"t": tenant_id, "c": customer_id},
            )
        ).scalar_one_or_none()
        report["steps"].append(
            {
                "step": "customer_value_balances_remaining",
                "store_credit": {row["currency"]: str(row["balance"]) for row in credit_rows},
                "loyalty_points": points or 0,
            }
        )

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
                "UPDATE messages SET body = '[REDACTED]', media_url = NULL "
                "WHERE tenant_id = :t AND conversation_id IN ("
                "  SELECT id FROM conversations WHERE customer_id = :c"
                ")"
            ),
            {"t": tenant_id, "c": customer_id},
        )
        report["steps"].append({"step": "transcripts_anonymized", "rows": result.rowcount or 0})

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
    ) -> DataSubjectRequest:
        if request_type not in ("access", "export", "delete", "rectify"):
            raise ValidationError(f"invalid request type: {request_type}")
        request = DataSubjectRequest(
            tenant_id=tenant_id,
            customer_id=customer_id,
            request_type=request_type,
            requested_by_user_id=requested_by_user_id,
            status="pending",
        )
        session.add(request)
        await session.flush()
        return request
