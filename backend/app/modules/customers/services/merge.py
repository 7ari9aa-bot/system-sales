"""IdentityMergeService — §27-28 duplicate customer resolution.

The merge itself is human-approved (detection only creates candidates).
What this module adds around the original remap:

- A row-level snapshot in ``IdentityMergeEvent.details`` recording exactly
  which rows moved, which open conversations were folded (and which
  messages moved with them), and both lifetime values before the merge.
  That snapshot is what makes a merge REVERSIBLE: ``undo_merge`` moves
  precisely those rows back — never rows created after the merge — clears
  the tombstone, and returns the candidate to pending. A merge executed
  before snapshots existed has nothing honest to reverse from and undo
  refuses it by name instead of guessing.
- Deterministic candidate detection (same email, a phone that is another
  customer's channel identity, same name + same phone suffix) with
  reason-code evidence only — the matching values themselves are PII and
  never ride the candidate row.
- Candidate listing for the review screen: both customers, their channel
  identities (masked unless the caller holds ``pii:read`` — the router
  decides), and conversation/order counts, so the human judges from facts.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select, text

from app.modules.errors import ConflictError, NotFoundError, ValidationError


class IdentityMergeService:
    """Spec §27-28: resolve duplicate customers into one canonical record.

    Human-approved (detection only creates candidates). Preserves all history by
    remapping identities/conversations/orders/notes/tags/events/consents to
    the canonical customer, tombstones the loser with merged_into redirect,
    writes an IdentityMergeEvent (with the reversal snapshot) + audit +
    customer.merged outbox event.
    """

    _REMAP_TABLES = [
        # (table, fk_column) — all tenant-scoped child tables of customers
        ("customer_identities", "customer_id"),
        ("addresses", "customer_id"),
        ("conversations", "customer_id"),
        ("orders", "customer_id"),
        ("notes", "customer_id"),
        ("customer_events", "customer_id"),
        ("leads", "customer_id"),
        ("consents", "customer_id"),
        ("touchpoints", "customer_id"),
        ("conversions", "customer_id"),
        ("memories", "customer_id"),
    ]

    @staticmethod
    async def _merge_open_conversations(
        session, tenant_id, canonical_customer_id, merged_away_customer_id
    ) -> list[dict]:
        """Resolve open-conversation conflicts BEFORE the generic FK remap.

        The partial unique index uq_conversations_open_tenant_customer_channel
        (tenant, customer, channel WHERE status <> 'closed') forbids two open
        conversations for one customer on one channel. A blind remap of
        conversations.customer_id violates it whenever both customers already
        talk to us on the same channel. Open conflicts are folded here: the
        merged conversation's messages move into the canonical conversation and
        the merged conversation is closed, after which the generic remap can
        re-point it safely.

        Returns the fold record for the reversal snapshot.
        """
        folds: list[dict] = []
        merged_open = (
            (
                await session.execute(
                    text(
                        "SELECT id, channel, unread_count, last_message_at, "
                        "last_customer_message_at FROM conversations "
                        "WHERE tenant_id = :t AND customer_id = :mid AND status <> 'closed' "
                        "FOR UPDATE"
                    ),
                    {"t": tenant_id, "mid": merged_away_customer_id},
                )
            )
            .mappings()
            .all()
        )

        for row in merged_open:
            canonical_open = (
                await session.execute(
                    text(
                        "SELECT id FROM conversations "
                        "WHERE tenant_id = :t AND customer_id = :canonical "
                        "AND channel = :channel AND status <> 'closed' "
                        "LIMIT 1 FOR UPDATE"
                    ),
                    {
                        "t": tenant_id,
                        "canonical": canonical_customer_id,
                        "channel": row["channel"],
                    },
                )
            ).scalar_one_or_none()

            if canonical_open is None:
                # No conflict: re-point now so the conversation stays open
                # under the canonical customer.
                await session.execute(
                    text(
                        "UPDATE conversations SET customer_id = :canonical "
                        "WHERE tenant_id = :t AND id = :cid"
                    ),
                    {
                        "t": tenant_id,
                        "canonical": canonical_customer_id,
                        "cid": row["id"],
                    },
                )
                continue

            message_ids = [
                str(m)
                for m in (
                    await session.execute(
                        text(
                            "SELECT id FROM messages "
                            "WHERE tenant_id = :t AND conversation_id = :merged_conv"
                        ),
                        {"t": tenant_id, "merged_conv": row["id"]},
                    )
                ).scalars()
            ]
            # Both customers had an open conversation on this channel: fold the
            # merged one into the canonical one, then close the merged one
            # (mirrors ConversationService.close: status + unread_count reset).
            await session.execute(
                text(
                    "UPDATE messages SET conversation_id = :canonical_conv "
                    "WHERE tenant_id = :t AND conversation_id = :merged_conv"
                ),
                {
                    "t": tenant_id,
                    "canonical_conv": canonical_open,
                    "merged_conv": row["id"],
                },
            )
            # The folded conversation's standing facts move with its
            # messages: unread the canonical row never counted, and the
            # last-customer-message instant that anchors the 24h window.
            # Dropping them made merged chats look read and could close a
            # window the customer had actually opened.
            await session.execute(
                text(
                    "UPDATE conversations c SET "
                    "unread_count = c.unread_count + m.unread_count, "
                    "last_message_at = GREATEST(c.last_message_at, m.last_message_at), "
                    "last_customer_message_at = GREATEST("
                    "c.last_customer_message_at, m.last_customer_message_at) "
                    "FROM conversations m "
                    "WHERE c.tenant_id = :t AND c.id = :canonical_conv "
                    "AND m.tenant_id = :t AND m.id = :merged_conv"
                ),
                {
                    "t": tenant_id,
                    "canonical_conv": canonical_open,
                    "merged_conv": row["id"],
                },
            )
            await session.execute(
                text(
                    "UPDATE conversations SET status = 'closed', unread_count = 0 "
                    "WHERE tenant_id = :t AND id = :cid"
                ),
                {"t": tenant_id, "cid": row["id"]},
            )
            folds.append(
                {
                    "merged_conversation_id": str(row["id"]),
                    "canonical_conversation_id": str(canonical_open),
                    "channel": row["channel"],
                    "message_ids": message_ids,
                    "merged_unread_count": int(row["unread_count"] or 0),
                }
            )
        return folds

    @staticmethod
    async def merge(
        session,
        tenant_id,
        *,
        canonical_customer_id,
        merged_away_customer_id,
        performed_by_user_id=None,
        source: str = "human",
    ):
        from app.core.audit import write_audit_row
        from app.core.events.writer import add_outbox_event
        from app.modules.customers.models import IdentityMergeEvent

        if canonical_customer_id == merged_away_customer_id:
            raise ConflictError("cannot merge a customer into itself")

        # Lock in id order so two opposite merges serialise instead of
        # deadlocking each other.
        for customer_id in sorted((canonical_customer_id, merged_away_customer_id), key=str):
            await session.execute(
                text("SELECT id FROM customers WHERE tenant_id = :t AND id = :cid FOR UPDATE"),
                {"t": tenant_id, "cid": customer_id},
            )

        canonical = (
            (
                await session.execute(
                    text(
                        "SELECT id, lifetime_value FROM customers WHERE tenant_id = :t "
                        "AND id = :cid AND merged_into_customer_id IS NULL "
                        "AND deleted_at IS NULL"
                    ),
                    {"t": tenant_id, "cid": canonical_customer_id},
                )
            )
            .mappings()
            .one_or_none()
        )
        if canonical is None:
            raise NotFoundError("canonical customer not found")

        merged_away = (
            (
                await session.execute(
                    text(
                        "SELECT id, lifetime_value FROM customers WHERE tenant_id = :t "
                        "AND id = :mid AND merged_into_customer_id IS NULL "
                        "AND deleted_at IS NULL"
                    ),
                    {"t": tenant_id, "mid": merged_away_customer_id},
                )
            )
            .mappings()
            .one_or_none()
        )
        if merged_away is None:
            raise NotFoundError("customer to merge away not found")

        # Snapshot BEFORE anything moves: the exact rows this merge will
        # re-point, so undo moves those rows and only those rows back.
        remapped: dict[str, list[str]] = {}
        for table, fk in IdentityMergeService._REMAP_TABLES:
            remapped[table] = [
                str(row_id)
                for row_id in (
                    await session.execute(
                        text(f"SELECT id FROM {table} WHERE tenant_id = :t AND {fk} = :mid"),
                        {"t": tenant_id, "mid": merged_away_customer_id},
                    )
                ).scalars()
            ]
        canonical_tag_ids = [
            str(t)
            for t in (
                await session.execute(
                    text("SELECT tag_id FROM customer_tags WHERE customer_id = :cid"),
                    {"cid": canonical_customer_id},
                )
            ).scalars()
        ]
        away_tag_ids = [
            str(t)
            for t in (
                await session.execute(
                    text("SELECT tag_id FROM customer_tags WHERE customer_id = :mid"),
                    {"mid": merged_away_customer_id},
                )
            ).scalars()
        ]

        # Merge open conversations FIRST: the generic remap below is a blind
        # UPDATE of conversations.customer_id, which violates the partial
        # unique index uq_conversations_open_tenant_customer_channel whenever
        # both customers already have an open conversation on the same
        # channel. Fold those conflicts here, then the remap is safe.
        folds = await IdentityMergeService._merge_open_conversations(
            session, tenant_id, canonical_customer_id, merged_away_customer_id
        )

        # Remap every child table to the canonical customer.
        for table, fk in IdentityMergeService._REMAP_TABLES:
            await session.execute(
                text(f"UPDATE {table} SET {fk} = :canonical WHERE tenant_id = :t AND {fk} = :mid"),
                {
                    "canonical": canonical_customer_id,
                    "t": tenant_id,
                    "mid": merged_away_customer_id,
                },
            )

        # Tags are a join table with no tenant column; union them onto the
        # canonical customer (a tag both already hold stays one row).
        await session.execute(
            text(
                "INSERT INTO customer_tags (customer_id, tag_id) "
                "SELECT :canonical, tag_id FROM customer_tags WHERE customer_id = :mid "
                "ON CONFLICT DO NOTHING"
            ),
            {"canonical": canonical_customer_id, "mid": merged_away_customer_id},
        )
        await session.execute(
            text("DELETE FROM customer_tags WHERE customer_id = :mid"),
            {"mid": merged_away_customer_id},
        )

        # Tombstone the merged-away customer with a redirect.
        await session.execute(
            text(
                "UPDATE customers SET merged_into_customer_id = :canonical, "
                "merged_at = :now, updated_at = now() "
                "WHERE tenant_id = :t AND id = :mid"
            ),
            {
                "canonical": canonical_customer_id,
                "now": datetime.now(UTC),
                "t": tenant_id,
                "mid": merged_away_customer_id,
            },
        )

        # Consolidated lifetime value on the canonical record. Both sides are
        # DERIVED figures (the order money path rewrites them from the ledger
        # rows, §M6) and the remap above moved those rows to the canonical
        # customer, so the sum is what a restripe of that row would derive.
        await session.execute(
            text(
                "UPDATE customers c1 SET lifetime_value = c1.lifetime_value + c2.lifetime_value "
                "FROM customers c2 WHERE c1.id = :canonical AND c2.id = :mid"
            ),
            {"canonical": canonical_customer_id, "mid": merged_away_customer_id},
        )

        event = IdentityMergeEvent(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            canonical_customer_id=canonical_customer_id,
            merged_away_customer_id=merged_away_customer_id,
            performed_by_user_id=performed_by_user_id,
            source=source,
            details={
                "snapshot_version": 1,
                "remapped": remapped,
                "folded_conversations": folds,
                "canonical_tag_ids_before": canonical_tag_ids,
                "away_tag_ids_before": away_tag_ids,
                "lifetime_value_before": {
                    "canonical": str(canonical["lifetime_value"]),
                    "merged_away": str(merged_away["lifetime_value"]),
                },
            },
        )
        session.add(event)
        await write_audit_row(
            session,
            tenant_id,
            performed_by_user_id,
            action="customer.merged",
            resource_type="customer",
            resource_id=str(canonical_customer_id),
            after={"merged_away": str(merged_away_customer_id), "source": source},
        )
        # §153: the canonical row's REAL version (Customer carries
        # VersionMixin). The merge's raw SQL above does not bump it, so read
        # the post-merge value from the row instead of hardcoding a literal.
        canonical_version = (
            await session.execute(
                text("SELECT version FROM customers WHERE tenant_id = :t AND id = :cid"),
                {"t": tenant_id, "cid": canonical_customer_id},
            )
        ).scalar_one()
        await add_outbox_event(
            session,
            aggregate_type="customer",
            aggregate_id=canonical_customer_id,
            event_type="customer.merged",
            tenant_id=tenant_id,
            payload={
                "canonical_customer_id": str(canonical_customer_id),
                "merged_away_customer_id": str(merged_away_customer_id),
                "merge_event_id": str(event.id),
            },
            aggregate_version=canonical_version,
        )
        await session.flush()
        return canonical_customer_id

    @staticmethod
    async def undo_merge(
        session,
        tenant_id,
        *,
        merge_event_id,
        performed_by_user_id=None,
    ) -> dict:
        """Reverse one merge from its snapshot, atomically.

        Only rows the snapshot names move back, and only while they still
        point at the canonical customer — work created after the merge
        stays where it was created. Refuses (rather than guessing) when the
        merge predates snapshots, the canonical customer has itself been
        merged away, or reopening a folded conversation would collide with
        a newer open conversation on the same channel. Idempotent: undoing
        an already-undone event returns its state unchanged.
        """
        from app.core.audit import write_audit_row
        from app.core.events.writer import add_outbox_event
        from app.modules.customers.models import IdentityMergeEvent

        event = (
            await session.execute(
                select(IdentityMergeEvent)
                .where(
                    IdentityMergeEvent.tenant_id == tenant_id,
                    IdentityMergeEvent.id == merge_event_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if event is None:
            raise NotFoundError("merge event not found")
        canonical_id = event.canonical_customer_id
        away_id = event.merged_away_customer_id
        if event.undone_at is not None:
            return {
                "id": str(event.id),
                "canonical_customer_id": str(canonical_id),
                "merged_away_customer_id": str(away_id),
                "undone_at": event.undone_at.isoformat(),
                "already_undone": True,
            }
        details = event.details or {}
        if details.get("snapshot_version") != 1:
            raise ConflictError(
                "this merge was recorded before reversal snapshots existed "
                "and cannot be undone automatically"
            )

        for customer_id in sorted((canonical_id, away_id), key=str):
            await session.execute(
                text("SELECT id FROM customers WHERE tenant_id = :t AND id = :cid FOR UPDATE"),
                {"t": tenant_id, "cid": customer_id},
            )
        state = (
            (
                await session.execute(
                    text(
                        "SELECT id, merged_into_customer_id, deleted_at FROM customers "
                        "WHERE tenant_id = :t AND id IN (:canonical, :mid)"
                    ),
                    {"t": tenant_id, "canonical": canonical_id, "mid": away_id},
                )
            )
            .mappings()
            .all()
        )
        by_id = {row["id"]: row for row in state}
        if canonical_id not in by_id or away_id not in by_id:
            raise NotFoundError("merged customer not found")
        if by_id[canonical_id]["merged_into_customer_id"] is not None:
            raise ConflictError(
                "the surviving customer was itself merged away; undo that merge first"
            )
        if by_id[away_id]["merged_into_customer_id"] != canonical_id:
            raise ConflictError("the merged-away customer no longer points at the survivor")

        # A folded conversation reopens under the restored customer; refuse
        # if that customer meanwhile opened a newer conversation on the
        # same channel (the partial unique index would refuse anyway —
        # say so in words instead of surfacing a constraint error).
        folds = details.get("folded_conversations") or []
        for fold in folds:
            clash = (
                await session.execute(
                    text(
                        "SELECT id FROM conversations WHERE tenant_id = :t "
                        "AND customer_id = :mid AND channel = :channel "
                        "AND status <> 'closed' AND id <> :folded LIMIT 1"
                    ),
                    {
                        "t": tenant_id,
                        "mid": away_id,
                        "channel": fold["channel"],
                        "folded": fold["merged_conversation_id"],
                    },
                )
            ).scalar_one_or_none()
            if clash is not None:
                raise ConflictError(
                    "the restored customer already has an open conversation "
                    "on the folded channel; close it before undoing"
                )

        # Move the snapshot rows back — only those still on the canonical.
        for table, fk in IdentityMergeService._REMAP_TABLES:
            ids = (details.get("remapped") or {}).get(table) or []
            if not ids:
                continue
            await session.execute(
                text(
                    f"UPDATE {table} SET {fk} = :mid "
                    f"WHERE tenant_id = :t AND {fk} = :canonical AND id = ANY(:ids)"
                ),
                {
                    "mid": away_id,
                    "t": tenant_id,
                    "canonical": canonical_id,
                    "ids": [uuid.UUID(i) for i in ids],
                },
            )

        # Unfold: messages return to their own conversation, which reopens
        # with its unread count; the canonical conversation's standing
        # facts are recomputed from the messages it still holds.
        for fold in folds:
            if fold.get("message_ids"):
                await session.execute(
                    text(
                        "UPDATE messages SET conversation_id = :folded "
                        "WHERE tenant_id = :t AND conversation_id = :canonical_conv "
                        "AND id = ANY(:ids)"
                    ),
                    {
                        "folded": fold["merged_conversation_id"],
                        "t": tenant_id,
                        "canonical_conv": fold["canonical_conversation_id"],
                        "ids": [uuid.UUID(i) for i in fold["message_ids"]],
                    },
                )
            await session.execute(
                text(
                    "UPDATE conversations SET status = 'open', "
                    "unread_count = :unread, updated_at = now() "
                    "WHERE tenant_id = :t AND id = :folded"
                ),
                {
                    "unread": int(fold.get("merged_unread_count") or 0),
                    "t": tenant_id,
                    "folded": fold["merged_conversation_id"],
                },
            )
            for conversation_id in (
                fold["merged_conversation_id"],
                fold["canonical_conversation_id"],
            ):
                await session.execute(
                    text(
                        "UPDATE conversations c SET "
                        "last_message_at = (SELECT max(m.created_at) FROM messages m "
                        "  WHERE m.tenant_id = :t AND m.conversation_id = c.id), "
                        "last_customer_message_at = (SELECT max(m.created_at) FROM messages m "
                        "  WHERE m.tenant_id = :t AND m.conversation_id = c.id "
                        "  AND m.direction = 'inbound') "
                        "WHERE c.tenant_id = :t AND c.id = :cid"
                    ),
                    {"t": tenant_id, "cid": conversation_id},
                )
            await session.execute(
                text(
                    "UPDATE conversations SET unread_count = GREATEST(unread_count - :unread, 0) "
                    "WHERE tenant_id = :t AND id = :canonical_conv"
                ),
                {
                    "unread": int(fold.get("merged_unread_count") or 0),
                    "t": tenant_id,
                    "canonical_conv": fold["canonical_conversation_id"],
                },
            )

        # Tags: the restored customer gets its own set back; tags the merge
        # added to the survivor (and it did not already hold) come off.
        canonical_before = set(details.get("canonical_tag_ids_before") or [])
        away_before = details.get("away_tag_ids_before") or []
        added_to_canonical = [t for t in away_before if t not in canonical_before]
        if added_to_canonical:
            await session.execute(
                text(
                    "DELETE FROM customer_tags WHERE customer_id = :canonical "
                    "AND tag_id = ANY(:ids)"
                ),
                {
                    "canonical": canonical_id,
                    "ids": [uuid.UUID(t) for t in added_to_canonical],
                },
            )
        if away_before:
            await session.execute(
                text(
                    "INSERT INTO customer_tags (customer_id, tag_id) "
                    "SELECT :mid, unnest(CAST(:ids AS uuid[])) ON CONFLICT DO NOTHING"
                ),
                {"mid": away_id, "ids": [uuid.UUID(t) for t in away_before]},
            )

        # Lifetime values: the restored customer regains its pre-merge
        # figure; the survivor gives back exactly that amount (work booked
        # after the merge stays in its figure).
        lifetime_before = details.get("lifetime_value_before") or {}
        away_lifetime = Decimal(str(lifetime_before.get("merged_away") or "0"))
        await session.execute(
            text(
                "UPDATE customers SET lifetime_value = :away_lifetime, "
                "merged_into_customer_id = NULL, merged_at = NULL, updated_at = now() "
                "WHERE tenant_id = :t AND id = :mid"
            ),
            {"away_lifetime": away_lifetime, "t": tenant_id, "mid": away_id},
        )
        await session.execute(
            text(
                "UPDATE customers SET "
                "lifetime_value = GREATEST(lifetime_value - :away_lifetime, 0), "
                "updated_at = now() WHERE tenant_id = :t AND id = :canonical"
            ),
            {"away_lifetime": away_lifetime, "t": tenant_id, "canonical": canonical_id},
        )

        event.undone_at = datetime.now(UTC)
        event.undone_by_user_id = performed_by_user_id

        # The pair goes back to the review queue if it came from one.
        await session.execute(
            text(
                "UPDATE identity_merge_candidates SET status = 'pending', "
                "decided_by_user_id = NULL, decided_at = NULL "
                "WHERE tenant_id = :t AND status = 'merged' AND ("
                "(customer_a_id = :canonical AND customer_b_id = :mid) OR "
                "(customer_a_id = :mid AND customer_b_id = :canonical))"
            ),
            {"t": tenant_id, "canonical": canonical_id, "mid": away_id},
        )

        await write_audit_row(
            session,
            tenant_id,
            performed_by_user_id,
            action="customer.merge_undone",
            resource_type="customer",
            resource_id=str(canonical_id),
            after={"restored": str(away_id), "merge_event_id": str(event.id)},
        )
        canonical_version = (
            await session.execute(
                text("SELECT version FROM customers WHERE tenant_id = :t AND id = :cid"),
                {"t": tenant_id, "cid": canonical_id},
            )
        ).scalar_one()
        await add_outbox_event(
            session,
            aggregate_type="customer",
            aggregate_id=canonical_id,
            event_type="customer.merge_undone",
            tenant_id=tenant_id,
            payload={
                "canonical_customer_id": str(canonical_id),
                "restored_customer_id": str(away_id),
                "merge_event_id": str(event.id),
            },
            aggregate_version=canonical_version,
        )
        await session.flush()
        return {
            "id": str(event.id),
            "canonical_customer_id": str(canonical_id),
            "merged_away_customer_id": str(away_id),
            "undone_at": event.undone_at.isoformat(),
            "already_undone": False,
        }

    @staticmethod
    async def create_merge_candidate(
        session,
        tenant_id,
        *,
        customer_a_id,
        customer_b_id,
        match_type="ai_suggested",
        confidence=0.5,
        evidence=None,
    ):
        from app.modules.customers.models import IdentityMergeCandidate

        if customer_a_id == customer_b_id:
            raise ConflictError("candidate must be two different customers")
        # One row per unordered pair: normalise the order so (a, b) and
        # (b, a) cannot both queue for review.
        first, second = sorted((customer_a_id, customer_b_id), key=str)
        candidate = IdentityMergeCandidate(
            tenant_id=tenant_id,
            customer_a_id=first,
            customer_b_id=second,
            match_type=match_type,
            confidence=confidence,
            evidence=evidence or {},
            status="pending",
        )
        session.add(candidate)
        await session.flush()
        return candidate

    @staticmethod
    async def detect_candidates(session, tenant_id, *, limit: int = 200) -> dict:
        """Queue deterministic duplicate pairs for human review.

        Three signals, each a fact rather than a guess: the same email on
        two records; one record's phone being the other's channel identity
        (the WhatsApp-number-vs-typed-phone duplicate); the same name with
        the same phone suffix (country-code spelling). Evidence carries
        reason codes only — the matching email/phone is PII and stays off
        the candidate row. Pairs already decided (rejected/dismissed/merged)
        are never resurrected: the unique pair constraint is the arbiter.
        """
        pairs: dict[tuple[str, str], set[str]] = {}

        def note(a, b, reason: str) -> None:
            if a == b:
                return
            key = tuple(sorted((str(a), str(b))))
            pairs.setdefault(key, set()).add(reason)

        def alive(alias: str) -> str:
            return f"{alias}.merged_into_customer_id IS NULL AND {alias}.deleted_at IS NULL"

        for a, b in (
            await session.execute(
                text(
                    "SELECT c1.id, c2.id FROM customers c1 "
                    "JOIN customers c2 ON c2.tenant_id = c1.tenant_id AND c2.id > c1.id "
                    f"WHERE c1.tenant_id = :t AND {alive('c1')} AND {alive('c2')} "
                    "AND c1.email IS NOT NULL AND c1.email <> '' "
                    "AND lower(c1.email) = lower(c2.email) LIMIT :limit"
                ),
                {"t": tenant_id, "limit": limit},
            )
        ).tuples():
            note(a, b, "same_email")

        for a, b in (
            await session.execute(
                text(
                    "SELECT c.id, i.customer_id FROM customers c "
                    "JOIN customer_identities i ON i.tenant_id = c.tenant_id "
                    "AND i.customer_id <> c.id "
                    "JOIN customers owner ON owner.id = i.customer_id "
                    "AND owner.tenant_id = c.tenant_id "
                    f"WHERE c.tenant_id = :t AND {alive('c')} AND {alive('owner')} "
                    "AND c.phone IS NOT NULL "
                    "AND regexp_replace(c.phone, '\\D', '', 'g') <> '' "
                    "AND regexp_replace(c.phone, '\\D', '', 'g') = "
                    "    regexp_replace(i.external_id, '\\D', '', 'g') "
                    "LIMIT :limit"
                ),
                {"t": tenant_id, "limit": limit},
            )
        ).tuples():
            note(a, b, "phone_matches_channel_identity")

        for a, b in (
            await session.execute(
                text(
                    "SELECT c1.id, c2.id FROM customers c1 "
                    "JOIN customers c2 ON c2.tenant_id = c1.tenant_id AND c2.id > c1.id "
                    f"WHERE c1.tenant_id = :t AND {alive('c1')} AND {alive('c2')} "
                    "AND lower(btrim(c1.name)) = lower(btrim(c2.name)) "
                    "AND c1.phone IS NOT NULL AND c2.phone IS NOT NULL "
                    "AND length(regexp_replace(c1.phone, '\\D', '', 'g')) >= 9 "
                    "AND right(regexp_replace(c1.phone, '\\D', '', 'g'), 9) = "
                    "    right(regexp_replace(c2.phone, '\\D', '', 'g'), 9) "
                    "LIMIT :limit"
                ),
                {"t": tenant_id, "limit": limit},
            )
        ).tuples():
            note(a, b, "same_name_and_phone_suffix")

        created = 0
        for (first, second), reasons in list(pairs.items())[:limit]:
            result = await session.execute(
                text(
                    "INSERT INTO identity_merge_candidates "
                    "(id, tenant_id, customer_a_id, customer_b_id, match_type, "
                    " confidence, status, evidence) "
                    "VALUES (gen_random_uuid(), :t, :a, :b, 'deterministic', "
                    " :confidence, 'pending', CAST(:evidence AS jsonb)) "
                    "ON CONFLICT (tenant_id, customer_a_id, customer_b_id) DO NOTHING"
                ),
                {
                    "t": tenant_id,
                    "a": uuid.UUID(first),
                    "b": uuid.UUID(second),
                    "confidence": 0.95 if "same_email" in reasons else 0.85,
                    "evidence": '{"reasons": ['
                    + ", ".join(f'"{r}"' for r in sorted(reasons))
                    + "]}",
                },
            )
            created += result.rowcount or 0
        await session.flush()
        return {"detected_pairs": len(pairs), "queued": created}

    @staticmethod
    async def _customer_review_row(session, tenant_id, customer_id, *, reveal_pii: bool) -> dict:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT id, name, phone, email, lifetime_value, created_at, "
                        "merged_into_customer_id FROM customers "
                        "WHERE tenant_id = :t AND id = :cid"
                    ),
                    {"t": tenant_id, "cid": customer_id},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise NotFoundError("customer not found")
        identities = (
            (
                await session.execute(
                    text(
                        "SELECT channel, external_id FROM customer_identities "
                        "WHERE tenant_id = :t AND customer_id = :cid ORDER BY channel"
                    ),
                    {"t": tenant_id, "cid": customer_id},
                )
            )
            .mappings()
            .all()
        )
        counts = (
            (
                await session.execute(
                    text(
                        "SELECT "
                        "(SELECT count(*) FROM conversations "
                        " WHERE tenant_id = :t AND customer_id = :cid) AS conversations, "
                        "(SELECT count(*) FROM orders "
                        " WHERE tenant_id = :t AND customer_id = :cid) AS orders"
                    ),
                    {"t": tenant_id, "cid": customer_id},
                )
            )
            .mappings()
            .one()
        )

        def masked(value: str | None) -> str | None:
            if value is None:
                return None
            if reveal_pii:
                return value
            tail = value[-3:] if len(value) > 3 else ""
            return f"•••{tail}" if tail else "•••"

        return {
            "id": str(row["id"]),
            "name": row["name"],
            "phone": masked(row["phone"]),
            "email": masked(row["email"]),
            "lifetime_value": str(row["lifetime_value"]),
            "created_at": row["created_at"].isoformat() if row["created_at"] else None,
            "merged_away": row["merged_into_customer_id"] is not None,
            "identities": [
                {"channel": i["channel"], "external_id": masked(i["external_id"])}
                for i in identities
            ],
            "conversations_count": int(counts["conversations"]),
            "orders_count": int(counts["orders"]),
        }

    @staticmethod
    async def list_candidates(
        session, tenant_id, *, status: str = "pending", reveal_pii: bool = False, limit: int = 100
    ) -> list[dict]:
        from app.modules.customers.models import IdentityMergeCandidate

        if status not in ("pending", "merged", "rejected", "dismissed"):
            raise ValidationError(f"invalid status: {status}")
        rows = await session.execute(
            select(IdentityMergeCandidate)
            .where(
                IdentityMergeCandidate.tenant_id == tenant_id,
                IdentityMergeCandidate.status == status,
            )
            .order_by(
                IdentityMergeCandidate.confidence.desc(),
                IdentityMergeCandidate.created_at,
            )
            .limit(limit)
        )
        out = []
        for candidate in rows.scalars():
            out.append(
                {
                    "id": str(candidate.id),
                    "match_type": candidate.match_type,
                    "confidence": float(candidate.confidence),
                    "status": candidate.status,
                    "evidence": candidate.evidence or {},
                    "created_at": candidate.created_at.isoformat()
                    if candidate.created_at
                    else None,
                    "customer_a": await IdentityMergeService._customer_review_row(
                        session, tenant_id, candidate.customer_a_id, reveal_pii=reveal_pii
                    ),
                    "customer_b": await IdentityMergeService._customer_review_row(
                        session, tenant_id, candidate.customer_b_id, reveal_pii=reveal_pii
                    ),
                }
            )
        return out

    @staticmethod
    async def list_merge_events(session, tenant_id, *, limit: int = 50) -> list[dict]:
        from app.modules.customers.models import IdentityMergeEvent

        rows = await session.execute(
            select(IdentityMergeEvent)
            .where(IdentityMergeEvent.tenant_id == tenant_id)
            .order_by(IdentityMergeEvent.created_at.desc())
            .limit(limit)
        )
        out = []
        for event in rows.scalars():
            names = {
                row.id: row.name
                for row in await session.execute(
                    text("SELECT id, name FROM customers WHERE tenant_id = :t AND id IN (:a, :b)"),
                    {
                        "t": tenant_id,
                        "a": event.canonical_customer_id,
                        "b": event.merged_away_customer_id,
                    },
                )
            }
            out.append(
                {
                    "id": str(event.id),
                    "canonical_customer_id": str(event.canonical_customer_id),
                    "canonical_name": names.get(event.canonical_customer_id),
                    "merged_away_customer_id": str(event.merged_away_customer_id),
                    "merged_away_name": names.get(event.merged_away_customer_id),
                    "source": event.source,
                    "created_at": event.created_at.isoformat() if event.created_at else None,
                    "undone_at": event.undone_at.isoformat() if event.undone_at else None,
                    "reversible": (event.details or {}).get("snapshot_version") == 1
                    and event.undone_at is None,
                }
            )
        return out

    @staticmethod
    async def resolve_merge_candidate(
        session,
        tenant_id,
        *,
        candidate_id,
        decision: str,  # merged | rejected | dismissed
        canonical_customer_id=None,
        decided_by_user_id=None,
    ):
        from app.modules.customers.models import IdentityMergeCandidate

        if decision not in ("merged", "rejected", "dismissed"):
            raise ValidationError(f"invalid decision: {decision}")
        candidate = (
            await session.execute(
                select(IdentityMergeCandidate)
                .where(
                    IdentityMergeCandidate.tenant_id == tenant_id,
                    IdentityMergeCandidate.id == candidate_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if candidate is None:
            raise NotFoundError("merge candidate not found")
        if candidate.status != "pending":
            # Idempotent replay of the same decision; a different one is a
            # conflict the reviewer must see, not a silent overwrite.
            if candidate.status == decision:
                return candidate
            raise ConflictError(f"candidate already decided as {candidate.status}")

        if decision == "merged":
            pair = {candidate.customer_a_id, candidate.customer_b_id}
            canonical = canonical_customer_id or candidate.customer_a_id
            if canonical not in pair:
                raise ValidationError("canonical customer must be one of the pair")
            away = (pair - {canonical}).pop()
            await IdentityMergeService.merge(
                session,
                tenant_id,
                canonical_customer_id=canonical,
                merged_away_customer_id=away,
                performed_by_user_id=decided_by_user_id,
                source="candidate",
            )

        candidate.status = decision
        candidate.decided_by_user_id = decided_by_user_id
        candidate.decided_at = datetime.now(UTC)
        await session.flush()
        return candidate
