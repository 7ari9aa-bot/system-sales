"""IdentityMergeService — §27-28 duplicate customer resolution.

The merge itself is human-approved (detection only creates candidates).
What this module adds around the original remap:

- A row-level snapshot in ``IdentityMergeEvent.details`` recording exactly
  which rows moved, which open conversations were folded (and which
  messages and internal notes moved with them, plus the folded
  conversation's assignee and status), how the two credit accounts were
  consolidated, and both lifetime values before the merge. The merge moves
  ONLY the snapshot's ids — never a blind ``WHERE customer_id = :away``
  sweep — so a row created after the snapshot is neither moved by the merge
  nor dragged back by its undo.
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

from app.modules.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError


def _customer_value():
    """The customer-value merge door — core, so no import cycle closes
    (the customer_value module imports customers for its live lock)."""
    from app.core import customer_value

    return customer_value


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
        ("pos_held_carts", "customer_id"),
    ]
    # customer_accounts / customer_ledger are deliberately NOT in the remap
    # list: the ledger is append-only (trigger + grants forbid UPDATE), and
    # the account row is unique per (tenant, customer). They are merged
    # logically in _merge_customer_account instead — balance transferred by
    # adjustment entries, terms consolidated — never left split on the
    # tombstoned record.

    @staticmethod
    async def _record_assignment(
        session, tenant_id, conversation_id, *, assigned_to_user_id, assigned_by_user_id, reason
    ) -> None:
        """Assignment history + bell, the shape ConversationService.assign writes.

        Merge/undo move conversations between owners without going through
        assign (the row is mid-fold); the owner must still be told and the
        audit trail must still show the hand-over.
        """
        assignment_id = uuid.uuid4()
        await session.execute(
            text(
                "INSERT INTO assignments "
                "(id, tenant_id, conversation_id, assigned_to_user_id, "
                " assigned_by_user_id, reason) "
                "VALUES (:id, :t, :cid, :assignee, :actor, :reason)"
            ),
            {
                "id": assignment_id,
                "t": tenant_id,
                "cid": conversation_id,
                "assignee": assigned_to_user_id,
                "actor": assigned_by_user_id,
                "reason": reason,
            },
        )
        if assigned_to_user_id is not None and assigned_to_user_id != assigned_by_user_id:
            from app.core.events.writer import add_outbox_event

            await add_outbox_event(
                session,
                aggregate_type="conversation",
                aggregate_id=conversation_id,
                event_type="conversation.assigned",
                tenant_id=tenant_id,
                payload={
                    "conversation_id": str(conversation_id),
                    "assignment_id": str(assignment_id),
                    "assigned_to_user_id": str(assigned_to_user_id),
                    "assigned_by_user_id": (
                        str(assigned_by_user_id) if assigned_by_user_id else None
                    ),
                    "reason": reason,
                },
            )

    @staticmethod
    async def _merge_open_conversations(
        session,
        tenant_id,
        canonical_customer_id,
        merged_away_customer_id,
        *,
        performed_by_user_id=None,
    ) -> list[dict]:
        """Resolve open-conversation conflicts BEFORE the generic FK remap.

        The partial unique index uq_conversations_open_tenant_customer_channel
        (tenant, customer, channel WHERE status <> 'closed') forbids two open
        conversations for one customer on one channel. A blind remap of
        conversations.customer_id violates it whenever both customers already
        talk to us on the same channel. Open conflicts are folded here: the
        merged conversation's messages AND internal notes move into the
        canonical conversation (notes hidden on a closed folded row would be
        staff knowledge silently lost), and the merged conversation is
        closed, after which the generic remap can re-point it safely.

        Everything moves by snapshot id only. The fold record keeps the
        merged conversation's assignee and status (waiting_human / paused
        are merchant intent, not decoration) and what the canonical
        conversation held before, so undo restores both sides exactly
        instead of forcing the folded row back to 'open'. Where the
        canonical conversation has no assignee, the merged one's assignee
        carries over — the work keeps its owner — and a waiting_human /
        paused merged conversation lends that status to an otherwise plain
        'open' canonical one.

        Returns the fold record for the reversal snapshot.
        """
        folds: list[dict] = []
        merged_open = (
            (
                await session.execute(
                    text(
                        "SELECT id, channel, status, assignee_user_id, unread_count, "
                        "last_message_at, last_customer_message_at FROM conversations "
                        "WHERE tenant_id = :t AND customer_id = :mid AND status <> 'closed' "
                        # Id order: every multi-conversation locker takes
                        # rows in the same order or two of them deadlock.
                        "ORDER BY id FOR UPDATE"
                    ),
                    {"t": tenant_id, "mid": merged_away_customer_id},
                )
            )
            .mappings()
            .all()
        )

        for row in merged_open:
            canonical_open = (
                (
                    await session.execute(
                        text(
                            "SELECT id, status, assignee_user_id, unread_count FROM conversations "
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
                )
                .mappings()
                .one_or_none()
            )

            if canonical_open is None:
                # No conflict: re-point now so the conversation stays open
                # under the canonical customer, with its assignee and status.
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
            note_ids = [
                str(n)
                for n in (
                    await session.execute(
                        text(
                            "SELECT id FROM conversation_notes "
                            "WHERE tenant_id = :t AND conversation_id = :merged_conv"
                        ),
                        {"t": tenant_id, "merged_conv": row["id"]},
                    )
                ).scalars()
            ]
            # Both customers had an open conversation on this channel: fold the
            # merged one into the canonical one, then close the merged one
            # (mirrors ConversationService.close: status + unread_count reset).
            # Snapshot ids only — a message or note that lands after the
            # snapshot is not swept along.
            if message_ids:
                await session.execute(
                    text(
                        "UPDATE messages SET conversation_id = :canonical_conv "
                        "WHERE tenant_id = :t AND conversation_id = :merged_conv "
                        "AND id = ANY(:ids)"
                    ),
                    {
                        "t": tenant_id,
                        "canonical_conv": canonical_open["id"],
                        "merged_conv": row["id"],
                        "ids": [uuid.UUID(m) for m in message_ids],
                    },
                )
            if note_ids:
                await session.execute(
                    text(
                        "UPDATE conversation_notes SET conversation_id = :canonical_conv "
                        "WHERE tenant_id = :t AND conversation_id = :merged_conv "
                        "AND id = ANY(:ids)"
                    ),
                    {
                        "t": tenant_id,
                        "canonical_conv": canonical_open["id"],
                        "merged_conv": row["id"],
                        "ids": [uuid.UUID(n) for n in note_ids],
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
                    "canonical_conv": canonical_open["id"],
                    "merged_conv": row["id"],
                },
            )
            # Carry the owner / waiting state the canonical row lacks.
            carried_assignee = None
            if canonical_open["assignee_user_id"] is None and row["assignee_user_id"] is not None:
                carried_assignee = row["assignee_user_id"]
                await session.execute(
                    text(
                        "UPDATE conversations SET assignee_user_id = :assignee, "
                        "updated_at = now() WHERE tenant_id = :t AND id = :cid"
                    ),
                    {
                        "t": tenant_id,
                        "cid": canonical_open["id"],
                        "assignee": carried_assignee,
                    },
                )
                # The carry is a real assignment: history row + bell, or
                # the new owner inherits work nobody told them about.
                await IdentityMergeService._record_assignment(
                    session,
                    tenant_id,
                    canonical_open["id"],
                    assigned_to_user_id=carried_assignee,
                    assigned_by_user_id=performed_by_user_id,
                    reason="merge",
                )
            carried_status = None
            if canonical_open["status"] == "open" and row["status"] in (
                "waiting_human",
                "paused",
            ):
                carried_status = row["status"]
                await session.execute(
                    text(
                        "UPDATE conversations SET status = :status, updated_at = now() "
                        "WHERE tenant_id = :t AND id = :cid"
                    ),
                    {"t": tenant_id, "cid": canonical_open["id"], "status": carried_status},
                )
            await session.execute(
                text(
                    "UPDATE conversations SET status = 'closed', unread_count = 0, "
                    "merged_into_conversation_id = :canonical_conv "
                    "WHERE tenant_id = :t AND id = :cid"
                ),
                {
                    "t": tenant_id,
                    "cid": row["id"],
                    "canonical_conv": canonical_open["id"],
                },
            )
            inbound_counts = {
                row_count["conversation_id"]: int(row_count["inbound"] or 0)
                for row_count in (
                    await session.execute(
                        text(
                            "SELECT conversation_id, count(*) AS inbound FROM messages "
                            "WHERE tenant_id = :t AND direction = 'inbound' "
                            "AND conversation_id IN (:merged_conv, :canonical_conv) "
                            "GROUP BY conversation_id"
                        ),
                        {
                            "t": tenant_id,
                            "merged_conv": row["id"],
                            "canonical_conv": canonical_open["id"],
                        },
                    )
                )
                .mappings()
                .all()
            }
            folds.append(
                {
                    # Inbound totals at fold time: undo derives post-merge
                    # arrivals by subtraction, because created_at is the
                    # transaction timestamp and cannot order a message
                    # whose transaction started before the merge committed.
                    "canonical_inbound_before": inbound_counts.get(canonical_open["id"], 0),
                    "merged_inbound_before": inbound_counts.get(row["id"], 0),
                    "merged_conversation_id": str(row["id"]),
                    "canonical_conversation_id": str(canonical_open["id"]),
                    "channel": row["channel"],
                    "message_ids": message_ids,
                    "note_ids": note_ids,
                    "merged_unread_count": int(row["unread_count"] or 0),
                    "merged_status_before": row["status"],
                    "merged_assignee_before": (
                        str(row["assignee_user_id"]) if row["assignee_user_id"] else None
                    ),
                    "canonical_status_before": canonical_open["status"],
                    "canonical_assignee_before": (
                        str(canonical_open["assignee_user_id"])
                        if canonical_open["assignee_user_id"]
                        else None
                    ),
                    "canonical_unread_count_before": int(canonical_open["unread_count"] or 0),
                    "carried_assignee": str(carried_assignee) if carried_assignee else None,
                    "carried_status": carried_status,
                }
            )
        return folds

    # ------------------------------------------------------------------
    # Credit account (customer_accounts / customer_ledger)
    # ------------------------------------------------------------------

    @staticmethod
    async def _lock_customer_accounts(session, tenant_id, customer_ids) -> dict:
        """Both customers' account rows, locked in customer-id order.

        Called only AFTER both customer rows are held FOR UPDATE. Every
        creation door takes the same order — customer row first (FOR
        SHARE, resolving a merge redirect), then account/conversation/
        order — so a posting, a POS return and a merge serialise instead
        of deadlocking, and no child row can be created against a record
        whose merge is in flight.
        """
        rows = {}
        for customer_id in sorted(customer_ids, key=str):
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT id, customer_id, credit_limit, note "
                            "FROM customer_accounts "
                            "WHERE tenant_id = :t AND customer_id = :cid FOR UPDATE"
                        ),
                        {"t": tenant_id, "cid": customer_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            rows[customer_id] = dict(row) if row is not None else None
        return rows

    @staticmethod
    async def _ledger_balance(session, tenant_id, customer_id) -> Decimal:
        total = (
            await session.execute(
                text(
                    "SELECT coalesce(sum(amount), 0) FROM customer_ledger "
                    "WHERE tenant_id = :t AND customer_id = :cid"
                ),
                {"t": tenant_id, "cid": customer_id},
            )
        ).scalar_one()
        return Decimal(str(total)).quantize(Decimal("0.01"))

    @staticmethod
    async def _post_ledger_adjustment(
        session,
        tenant_id,
        customer_id,
        amount: Decimal,
        *,
        order_id,
        reason: str,
        actor_user_id,
        idempotency_key: str,
    ) -> uuid.UUID:
        """One signed adjustment entry; the ledger itself is never edited."""
        current = await IdentityMergeService._ledger_balance(session, tenant_id, customer_id)
        entry_id = uuid.uuid4()
        await session.execute(
            text(
                "INSERT INTO customer_ledger "
                "(id, tenant_id, customer_id, entry_type, amount, order_id, "
                " reason, actor_user_id, idempotency_key, balance_after) "
                "VALUES (:id, :t, :cid, 'adjustment', :amount, :order_id, "
                " :reason, :actor, :key, :balance_after)"
            ),
            {
                "id": entry_id,
                "t": tenant_id,
                "cid": customer_id,
                "amount": amount,
                "order_id": order_id,
                "reason": reason,
                "actor": actor_user_id,
                "key": idempotency_key,
                "balance_after": current + amount,
            },
        )
        return entry_id

    @staticmethod
    def _account_snapshot(row) -> dict | None:
        if row is None:
            return None
        return {
            "id": str(row["id"]),
            "credit_limit": (str(row["credit_limit"]) if row["credit_limit"] is not None else None),
            "note": row["note"],
        }

    @staticmethod
    async def _merge_customer_account(
        session,
        tenant_id,
        *,
        canonical_customer_id,
        merged_away_customer_id,
        accounts: dict,
        event_id,
        performed_by_user_id,
    ) -> dict:
        """Consolidate the two credit accounts; return the reversal record.

        The ledger is append-only, so the merged-away balance cannot be
        re-pointed — it is transferred: an adjustment per order (so a
        per-invoice "still owed" read stays true after the merge) zeroing
        the away record, mirrored on the survivor. Terms: the survivor's
        account absorbs the away one (limits sum, an unlimited side stays
        unlimited, notes join); with no survivor account the away account
        row itself moves; with a balance but no account anywhere a
        zero-limit account is opened for the survivor to hold it — never
        a silent widening of credit. Nothing is left split on the
        tombstoned record, and undo reverses every step from the record
        returned here.
        """
        canonical_account = accounts.get(canonical_customer_id)
        away_account = accounts.get(merged_away_customer_id)
        balances = (
            (
                await session.execute(
                    text(
                        "SELECT order_id, sum(amount) AS total FROM customer_ledger "
                        "WHERE tenant_id = :t AND customer_id = :mid "
                        "GROUP BY order_id HAVING sum(amount) <> 0"
                    ),
                    {"t": tenant_id, "mid": merged_away_customer_id},
                )
            )
            .mappings()
            .all()
        )
        # The ledger boundary: entries with a higher seq were posted after
        # this merge. Undo judges "the survivor adopted the account" from
        # those alone — pre-merge entries (a balance held without an
        # account) are the survivor's own history, not adoption.
        ledger_seq_before = (
            await session.execute(
                text(
                    "SELECT coalesce(max(seq), 0) FROM customer_ledger "
                    "WHERE tenant_id = :t AND customer_id = :cid"
                ),
                {"t": tenant_id, "cid": canonical_customer_id},
            )
        ).scalar_one()
        record = {
            "ledger_seq_before": int(ledger_seq_before or 0),
            "canonical_account_before": IdentityMergeService._account_snapshot(canonical_account),
            "away_account_before": IdentityMergeService._account_snapshot(away_account),
            "canonical_account_after": None,
            "away_account_moved": False,
            "canonical_account_created": False,
            "transfers": [],
        }
        if away_account is None and not balances:
            return record

        if canonical_account is None and away_account is not None:
            await session.execute(
                text(
                    "UPDATE customer_accounts SET customer_id = :canonical, "
                    "updated_at = now() WHERE tenant_id = :t AND id = :id"
                ),
                {
                    "t": tenant_id,
                    "canonical": canonical_customer_id,
                    "id": away_account["id"],
                },
            )
            record["away_account_moved"] = True
            record["canonical_account_after"] = record["away_account_before"]
        elif canonical_account is None:
            created_id = uuid.uuid4()
            await session.execute(
                text(
                    "INSERT INTO customer_accounts "
                    "(id, tenant_id, customer_id, credit_limit, note) "
                    "VALUES (:id, :t, :cid, 0, NULL)"
                ),
                {"id": created_id, "t": tenant_id, "cid": canonical_customer_id},
            )
            record["canonical_account_created"] = True
            record["canonical_account_after"] = {
                "id": str(created_id),
                "credit_limit": "0.00",
                "note": None,
            }
        elif away_account is not None:
            if canonical_account["credit_limit"] is None or away_account["credit_limit"] is None:
                merged_limit = None
            else:
                merged_limit = Decimal(str(canonical_account["credit_limit"])) + Decimal(
                    str(away_account["credit_limit"])
                )
            notes = [
                note
                for note in (canonical_account["note"], away_account["note"])
                if note and note.strip()
            ]
            merged_note = "؛ ".join(dict.fromkeys(notes)) or None
            await session.execute(
                text(
                    "UPDATE customer_accounts SET credit_limit = :limit, "
                    "note = :note, updated_at = now() "
                    "WHERE tenant_id = :t AND id = :id"
                ),
                {
                    "t": tenant_id,
                    "id": canonical_account["id"],
                    "limit": merged_limit,
                    "note": merged_note,
                },
            )
            await session.execute(
                text("DELETE FROM customer_accounts WHERE tenant_id = :t AND id = :id"),
                {"t": tenant_id, "id": away_account["id"]},
            )
            record["canonical_account_after"] = {
                "id": str(canonical_account["id"]),
                "credit_limit": str(merged_limit) if merged_limit is not None else None,
                "note": merged_note,
            }

        for balance in balances:
            amount = Decimal(str(balance["total"])).quantize(Decimal("0.01"))
            order_id = balance["order_id"]
            suffix = str(order_id) if order_id else "none"
            away_entry = await IdentityMergeService._post_ledger_adjustment(
                session,
                tenant_id,
                merged_away_customer_id,
                -amount,
                order_id=order_id,
                reason="نقل رصيد حساب العميل إلى السجل الباقي عند دمج السجلين",
                actor_user_id=performed_by_user_id,
                idempotency_key=f"identity-merge:{event_id}:out:{suffix}",
            )
            canonical_entry = await IdentityMergeService._post_ledger_adjustment(
                session,
                tenant_id,
                canonical_customer_id,
                amount,
                order_id=order_id,
                reason="نقل رصيد حساب العميل من السجل المدمج عند دمج السجلين",
                actor_user_id=performed_by_user_id,
                idempotency_key=f"identity-merge:{event_id}:in:{suffix}",
            )
            record["transfers"].append(
                {
                    "order_id": str(order_id) if order_id else None,
                    "amount": str(amount),
                    "away_entry_id": str(away_entry),
                    "canonical_entry_id": str(canonical_entry),
                }
            )
        return record

    @staticmethod
    def _account_terms(snapshot_or_row) -> tuple[Decimal | None, str | None]:
        if snapshot_or_row is None:
            return None, None
        limit = snapshot_or_row.get("credit_limit") if isinstance(snapshot_or_row, dict) else None
        return (Decimal(str(limit)) if limit is not None else None), snapshot_or_row.get("note")

    @staticmethod
    def _is_unchanged_account(current_row, snapshot) -> bool:
        """The account the merge left behind, still exactly as it left it.

        Same row id AND same terms as ``canonical_account_after``. A limit
        the merchant raised (or a note they edited, or a fresh account
        opened after deleting the merged one) is their newer decision:
        undo must neither move that account to the restored customer nor
        delete it — it stays the survivor's, and the restored customer
        gets its own original terms back beside it.
        """
        if current_row is None or not snapshot:
            return False
        if str(current_row["id"]) != str(snapshot.get("id")):
            return False
        return IdentityMergeService._account_terms(
            {
                "credit_limit": current_row["credit_limit"],
                "note": current_row["note"],
            }
        ) == IdentityMergeService._account_terms(snapshot)

    @staticmethod
    def _account_limit_unchanged(current_row, snapshot) -> bool:
        """Same row, same credit limit — the note may differ.

        A note-only edit after the merge is merchant words, not a new
        credit decision: treating it as adoption left the summed limit
        on the survivor AND restored the away account beside it,
        doubling the capacity the two records held between them. The
        limit is the capacity; the note is not.
        """
        if current_row is None or not snapshot:
            return False
        if str(current_row["id"]) != str(snapshot.get("id")):
            return False
        return (
            IdentityMergeService._account_terms(
                {"credit_limit": current_row["credit_limit"], "note": None}
            )[0]
            == IdentityMergeService._account_terms(snapshot)[0]
        )

    @staticmethod
    async def _restore_away_account(session, tenant_id, merged_away_customer_id, away_before):
        """The restored customer's own account, original terms, fresh id.

        Fresh id because the original row may still exist as the
        survivor's (adopted/edited) account — reusing it would collide.
        """
        if away_before is None:
            return
        await session.execute(
            text(
                "INSERT INTO customer_accounts "
                "(id, tenant_id, customer_id, credit_limit, note) "
                "VALUES (:id, :t, :cid, :limit, :note)"
            ),
            {
                "id": uuid.uuid4(),
                "t": tenant_id,
                "cid": merged_away_customer_id,
                "limit": (
                    Decimal(away_before["credit_limit"])
                    if away_before.get("credit_limit") is not None
                    else None
                ),
                "note": away_before.get("note"),
            },
        )

    @staticmethod
    async def _undo_customer_account(
        session,
        tenant_id,
        *,
        canonical_customer_id,
        merged_away_customer_id,
        accounts: dict,
        record: dict | None,
        event_id,
        performed_by_user_id,
        event_created_at=None,
    ) -> None:
        """Reverse _merge_customer_account from its record.

        Transfer adjustments are mirrored back first. The account row then
        returns to its pre-merge shape — unless the survivor has since
        adopted it (post-merge postings of its own, or edited terms), in
        which case it is the survivor's own account now and stays; the
        restored customer simply gets its own original account back beside
        it. "Post-merge" is judged by the ledger seq boundary the merge
        recorded: entries that predate the merge are the survivor's own
        history (a balance held without an account is not adoption), and
        counting them doubled the credit limit on an immediate undo — the
        moved account stayed with the survivor AND a second one was
        created for the restored customer.
        """
        if not record:
            return
        # The mirror is the transferred amount NET of what already
        # settled it on the survivor after the merge. A payment, a
        # deposit, a return adjustment, or a reversal of one of the
        # away record's own entries (posted on the survivor, where the
        # balance lived) has already discharged part of the transferred
        # balance: mirroring the gross amount back would resurrect that
        # part as debt on the restored record and drive the survivor
        # negative by the same figure. New business on the survivor
        # (charges, deposit_applied) is not settlement and stays put.
        # Payments are not allocated to an invoice in this ledger, so
        # general settlement is allocated across the transfers in order,
        # never past zero on any of them; order-specific settlement
        # (a reversal, a return adjustment) nets against its own order.
        seq_boundary = record.get("ledger_seq_before")
        transfers = record.get("transfers") or []
        if transfers:
            settlement_rows = (
                (
                    await session.execute(
                        text(
                            "SELECT l.entry_type, l.amount, l.order_id, "
                            "l.reverses_entry_id, orig.customer_id AS orig_customer_id "
                            "FROM customer_ledger l "
                            "LEFT JOIN customer_ledger orig ON orig.id = l.reverses_entry_id "
                            "WHERE l.tenant_id = :t AND l.customer_id = :cid "
                            "AND (l.idempotency_key IS NULL "
                            "     OR (l.idempotency_key NOT LIKE :merge_key "
                            "         AND l.idempotency_key NOT LIKE :undo_key)) "
                            "AND ((CAST(:boundary AS bigint) IS NOT NULL AND l.seq > :boundary) "
                            "     OR (CAST(:boundary AS bigint) IS NULL "
                            "         AND l.created_at > CAST(:event_at AS timestamptz))) "
                            "AND l.entry_type IN "
                            "    ('payment', 'deposit', 'reversal', 'adjustment') "
                            "ORDER BY l.seq"
                        ),
                        {
                            "t": tenant_id,
                            "cid": canonical_customer_id,
                            "merge_key": f"identity-merge:{event_id}:%",
                            "undo_key": f"identity-merge-undo:{event_id}:%",
                            "boundary": int(seq_boundary) if seq_boundary is not None else None,
                            "event_at": event_created_at,
                        },
                    )
                )
                .mappings()
                .all()
            )
            transfer_entry_ids = {
                uuid.UUID(t["canonical_entry_id"]) for t in transfers if t.get("canonical_entry_id")
            }
            mirrors = [Decimal(str(t["amount"])) for t in transfers]
            general_pool: list[Decimal] = []
            for row in settlement_rows:
                amount = Decimal(str(row["amount"]))
                if row["entry_type"] == "reversal":
                    # Only a reversal of the away record's own entry (or
                    # of the transfer itself) discharges transferred
                    # balance; reversing the survivor's own new business
                    # is the survivor's affair.
                    if (
                        row["orig_customer_id"] != merged_away_customer_id
                        and row["reverses_entry_id"] not in transfer_entry_ids
                    ):
                        continue
                    for index, transfer in enumerate(transfers):
                        if transfer.get("order_id") == (
                            str(row["order_id"]) if row["order_id"] else None
                        ):
                            mirrors[index] += amount
                            break
                    else:
                        general_pool.append(amount)
                    continue
                elif row["entry_type"] == "adjustment" and row["order_id"] is not None:
                    # Order-specific: net against that order's transfer,
                    # only while it settles (opposite sign) it.
                    for index, transfer in enumerate(transfers):
                        if transfer.get("order_id") == str(row["order_id"]) and (
                            amount * mirrors[index] < 0
                        ):
                            mirrors[index] += amount
                            break
                    continue
                general_pool.append(amount)
            for pool_amount in general_pool:
                # Allocate each settlement entry in turn (netting them
                # first would let a new-debt adjustment cancel a payment).
                remaining = pool_amount
                for index in range(len(mirrors)):
                    if remaining == 0 or mirrors[index] == 0:
                        continue
                    if remaining * mirrors[index] > 0:
                        continue  # same sign: not settlement of this transfer
                    applied = (
                        max(remaining, -mirrors[index])
                        if mirrors[index] > 0
                        else min(remaining, -mirrors[index])
                    )
                    mirrors[index] += applied
                    remaining -= applied
            for transfer, mirror in zip(transfers, mirrors, strict=True):
                if mirror == 0:
                    continue
                order_id = uuid.UUID(transfer["order_id"]) if transfer.get("order_id") else None
                suffix = transfer.get("order_id") or "none"
                await IdentityMergeService._post_ledger_adjustment(
                    session,
                    tenant_id,
                    merged_away_customer_id,
                    mirror,
                    order_id=order_id,
                    reason="إعادة رصيد حساب العميل عند التراجع عن دمج السجلين",
                    actor_user_id=performed_by_user_id,
                    idempotency_key=f"identity-merge-undo:{event_id}:back:{suffix}",
                )
                await IdentityMergeService._post_ledger_adjustment(
                    session,
                    tenant_id,
                    canonical_customer_id,
                    -mirror,
                    order_id=order_id,
                    reason="إعادة رصيد حساب العميل عند التراجع عن دمج السجلين",
                    actor_user_id=performed_by_user_id,
                    idempotency_key=f"identity-merge-undo:{event_id}:out:{suffix}",
                )

        canonical_now = accounts.get(canonical_customer_id)
        away_now = accounts.get(merged_away_customer_id)
        away_before = record.get("away_account_before")
        canonical_before = record.get("canonical_account_before")
        after = record.get("canonical_account_after")

        # Postings on the survivor AFTER the merge, beyond the merge's own
        # transfers (and this undo's mirrors): real use of the account.
        boundary = record.get("ledger_seq_before")
        if boundary is None:
            # Snapshot from before the boundary was recorded: the merge's
            # own transfer entries are the last pre-undo fact on the
            # survivor, so anything past their seq is post-merge. With no
            # transfers either, fall back to the event's instant.
            transfer_ids = [
                transfer["canonical_entry_id"]
                for transfer in record.get("transfers") or []
                if transfer.get("canonical_entry_id")
            ]
            if transfer_ids:
                boundary = (
                    await session.execute(
                        text(
                            "SELECT coalesce(max(seq), 0) FROM customer_ledger "
                            "WHERE tenant_id = :t AND id = ANY(:ids)"
                        ),
                        {
                            "t": tenant_id,
                            "ids": [uuid.UUID(entry_id) for entry_id in transfer_ids],
                        },
                    )
                ).scalar_one()
        if boundary is not None:
            post_merge_entries = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM customer_ledger "
                        "WHERE tenant_id = :t AND customer_id = :cid AND seq > :boundary "
                        "AND (idempotency_key IS NULL "
                        "     OR (idempotency_key NOT LIKE :merge_key "
                        "         AND idempotency_key NOT LIKE :undo_key))"
                    ),
                    {
                        "t": tenant_id,
                        "cid": canonical_customer_id,
                        "boundary": int(boundary),
                        "merge_key": f"identity-merge:{event_id}:%",
                        "undo_key": f"identity-merge-undo:{event_id}:%",
                    },
                )
            ).scalar_one()
        else:
            post_merge_entries = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM customer_ledger "
                        "WHERE tenant_id = :t AND customer_id = :cid "
                        "AND created_at > :event_at "
                        "AND (idempotency_key IS NULL "
                        "     OR (idempotency_key NOT LIKE :merge_key "
                        "         AND idempotency_key NOT LIKE :undo_key))"
                    ),
                    {
                        "t": tenant_id,
                        "cid": canonical_customer_id,
                        "event_at": event_created_at,
                        "merge_key": f"identity-merge:{event_id}:%",
                        "undo_key": f"identity-merge-undo:{event_id}:%",
                    },
                )
            ).scalar_one()
        survivor_adopted = int(post_merge_entries or 0) > 0
        unchanged = IdentityMergeService._is_unchanged_account(canonical_now, after)
        limit_unchanged = IdentityMergeService._account_limit_unchanged(canonical_now, after)

        if record.get("away_account_moved"):
            # A note-only edit does not adopt the account: the row (with
            # the merchant's edited note on it) moves back whole, rather
            # than staying AND being restored beside itself at double
            # capacity.
            if canonical_now is not None and limit_unchanged and not survivor_adopted:
                if away_now is None:
                    # Immediate undo: the very row that moved moves back —
                    # pre-merge state exactly, limit not doubled.
                    await session.execute(
                        text(
                            "UPDATE customer_accounts SET customer_id = :mid, "
                            "updated_at = now() WHERE tenant_id = :t AND id = :id"
                        ),
                        {
                            "t": tenant_id,
                            "mid": merged_away_customer_id,
                            "id": canonical_now["id"],
                        },
                    )
                # away_now present: a second account already sits on the
                # restored record; leave both where they are rather than
                # violating the one-account-per-customer rule.
            elif away_now is None:
                # Adopted, terms-edited, replaced or deleted after the
                # merge: whatever the survivor holds now is theirs; the
                # restored customer gets its original terms back.
                await IdentityMergeService._restore_away_account(
                    session, tenant_id, merged_away_customer_id, away_before
                )
            return

        if record.get("canonical_account_created"):
            # The zero-limit holder the merge opened for a balance with no
            # account anywhere: delete it only while it is still exactly
            # that — used or re-termed since, it is the survivor's account.
            if canonical_now is not None and unchanged and not survivor_adopted:
                await session.execute(
                    text("DELETE FROM customer_accounts WHERE tenant_id = :t AND id = :id"),
                    {"t": tenant_id, "id": canonical_now["id"]},
                )
            return

        if canonical_before is not None and away_before is not None:
            # Both accounts existed: give the restored customer its account
            # back (original id — the merge deleted that row), and return
            # the survivor's terms to what they were — unless they were
            # edited after the merge, which is the merchant's newer
            # decision and stands.
            if away_now is None:
                await session.execute(
                    text(
                        "INSERT INTO customer_accounts "
                        "(id, tenant_id, customer_id, credit_limit, note) "
                        "VALUES (:id, :t, :cid, :limit, :note)"
                    ),
                    {
                        "id": uuid.UUID(away_before["id"]),
                        "t": tenant_id,
                        "cid": merged_away_customer_id,
                        "limit": (
                            Decimal(away_before["credit_limit"])
                            if away_before.get("credit_limit") is not None
                            else None
                        ),
                        "note": away_before.get("note"),
                    },
                )
            if canonical_now is not None and limit_unchanged:
                # The summed limit returns to the survivor's own even
                # when only the note was edited — otherwise restoring
                # the away account doubles the pair's capacity. An
                # edited note is the merchant's newer words and stays;
                # an untouched joined note returns to the survivor's own.
                await session.execute(
                    text(
                        "UPDATE customer_accounts SET credit_limit = :limit, "
                        "note = :note, updated_at = now() "
                        "WHERE tenant_id = :t AND id = :id"
                    ),
                    {
                        "t": tenant_id,
                        "id": canonical_now["id"],
                        "limit": (
                            Decimal(canonical_before["credit_limit"])
                            if canonical_before.get("credit_limit") is not None
                            else None
                        ),
                        "note": (
                            canonical_before.get("note") if unchanged else canonical_now["note"]
                        ),
                    },
                )

    @staticmethod
    async def _require_credit_permission(
        session, tenant_id, customer_ids, permission_codes
    ) -> None:
        """Merging (or undoing) records that carry credit is a credit act.

        Consolidation sums the two limits onto the survivor — the same
        widening ``open_account`` needs ``pos:override`` for — and moves
        balances between records. A caller who may edit customers but not
        open credit must not do it by merging. ``permission_codes=None``
        is the trusted internal caller (workers/tests); HTTP passes the
        caller's real codes.
        """
        if permission_codes is None or "pos:override" in permission_codes:
            return
        carries_credit = (
            await session.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM customer_accounts "
                    "  WHERE tenant_id = :t AND customer_id = ANY(:ids)) "
                    "OR EXISTS (SELECT 1 FROM customer_ledger "
                    "  WHERE tenant_id = :t AND customer_id = ANY(:ids) "
                    "  GROUP BY customer_id HAVING sum(amount) <> 0) "
                    # Store credit and loyalty points are money the shop
                    # owes; consolidating them onto the survivor is the
                    # same manager act as consolidating a credit account.
                    "OR EXISTS (SELECT 1 FROM store_credit_accounts "
                    "  WHERE tenant_id = :t AND customer_id = ANY(:ids) "
                    "  AND balance <> 0) "
                    "OR EXISTS (SELECT 1 FROM loyalty_accounts "
                    "  WHERE tenant_id = :t AND customer_id = ANY(:ids) "
                    "  AND points_balance <> 0)"
                ),
                {"t": tenant_id, "ids": list(customer_ids)},
            )
        ).scalar_one()
        if carries_credit:
            raise PermissionDeniedError(
                "لأحد السجلين حساب آجل أو رصيد متجر أو نقاط ولاء؛ "
                "الدمج والتراجع عنه يحتاجان صلاحية تجاوز نقطة البيع"
            )

    @staticmethod
    async def merge(
        session,
        tenant_id,
        *,
        canonical_customer_id,
        merged_away_customer_id,
        performed_by_user_id=None,
        source: str = "human",
        permission_codes=None,
    ):
        from app.core.audit import write_audit_row
        from app.core.events.writer import add_outbox_event
        from app.modules.customers.models import IdentityMergeEvent

        if canonical_customer_id == merged_away_customer_id:
            raise ConflictError("لا يمكن دمج سجل العميل في نفسه")

        # Customers first, in id order, then their accounts — the one lock
        # order every creation door takes (customer FOR SHARE, then
        # account/conversation/order). A note/order/posting racing this
        # merge blocks on the customer row and then resolves to the
        # survivor; it can neither land on the tombstone nor deadlock the
        # merge, and two opposite merges serialise on the id order.
        for customer_id in sorted((canonical_customer_id, merged_away_customer_id), key=str):
            await session.execute(
                text("SELECT id FROM customers WHERE tenant_id = :t AND id = :cid FOR UPDATE"),
                {"t": tenant_id, "cid": customer_id},
            )
        await IdentityMergeService._require_credit_permission(
            session,
            tenant_id,
            (canonical_customer_id, merged_away_customer_id),
            permission_codes,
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
            raise NotFoundError("سجل العميل الباقي غير موجود أو مدمج بالفعل")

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
            raise NotFoundError("سجل العميل المراد دمجه غير موجود أو مدمج بالفعل")

        # Lock the accounts now that both customer rows are held: an
        # account opened while the customer lock was waited on is part of
        # this merge, not a split left behind on the dead record.
        accounts = await IdentityMergeService._lock_customer_accounts(
            session, tenant_id, (canonical_customer_id, merged_away_customer_id)
        )
        event_id = uuid.uuid4()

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
            session,
            tenant_id,
            canonical_customer_id,
            merged_away_customer_id,
            performed_by_user_id=performed_by_user_id,
        )

        # Store credit, loyalty points, gift-card pointers, the consented
        # profile and no-receipt returns move to the survivor too —
        # balances by ledger entries, never left split on the tombstone.
        # BEFORE the generic remap below: the remap moves the away
        # record's consent rows onto the survivor, after which the two
        # records' grants are indistinguishable and the profile's
        # per-record consent check could only pool them.
        customer_value_record = await _customer_value().transfer_customer_value_on_merge(
            session,
            tenant_id,
            canonical_customer_id=canonical_customer_id,
            merged_away_customer_id=merged_away_customer_id,
            event_id=event_id,
            actor_user_id=performed_by_user_id,
        )

        # Remap every child table to the canonical customer — the snapshot
        # ids ONLY. A blind WHERE fk = :mid sweep would also move rows
        # created after the snapshot, which undo (correctly) refuses to
        # move back, stranding them on the survivor.
        for table, fk in IdentityMergeService._REMAP_TABLES:
            ids = remapped.get(table) or []
            if not ids:
                continue
            await session.execute(
                text(
                    f"UPDATE {table} SET {fk} = :canonical "
                    f"WHERE tenant_id = :t AND {fk} = :mid AND id = ANY(:ids)"
                ),
                {
                    "canonical": canonical_customer_id,
                    "t": tenant_id,
                    "mid": merged_away_customer_id,
                    "ids": [uuid.UUID(i) for i in ids],
                },
            )

        # Tags are a join table with no tenant column; union the snapshot
        # tags onto the canonical customer (a tag both already hold stays
        # one row), and remove exactly those from the away record.
        if away_tag_ids:
            await session.execute(
                text(
                    "INSERT INTO customer_tags (customer_id, tag_id) "
                    "SELECT :canonical, unnest(CAST(:ids AS uuid[])) "
                    "ON CONFLICT DO NOTHING"
                ),
                {
                    "canonical": canonical_customer_id,
                    "ids": [uuid.UUID(t) for t in away_tag_ids],
                },
            )
            await session.execute(
                text("DELETE FROM customer_tags WHERE customer_id = :mid AND tag_id = ANY(:ids)"),
                {
                    "mid": merged_away_customer_id,
                    "ids": [uuid.UUID(t) for t in away_tag_ids],
                },
            )

        # The credit account consolidates logically (see the helper): no
        # balance or terms stay behind on the tombstoned record.
        account_record = await IdentityMergeService._merge_customer_account(
            session,
            tenant_id,
            canonical_customer_id=canonical_customer_id,
            merged_away_customer_id=merged_away_customer_id,
            accounts=accounts,
            event_id=event_id,
            performed_by_user_id=performed_by_user_id,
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
            id=event_id,
            tenant_id=tenant_id,
            canonical_customer_id=canonical_customer_id,
            merged_away_customer_id=merged_away_customer_id,
            performed_by_user_id=performed_by_user_id,
            source=source,
            details={
                "snapshot_version": 2,
                "remapped": remapped,
                "folded_conversations": folds,
                "customer_account": account_record,
                "customer_value": customer_value_record,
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
        permission_codes=None,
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
            raise NotFoundError("عملية الدمج غير موجودة")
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
        if details.get("snapshot_version") not in (1, 2):
            raise ConflictError(
                "سُجّلت عملية الدمج هذه قبل وجود لقطات التراجع، ولا يمكن التراجع عنها تلقائيًا"
            )

        # Same lock order as merge (customers, then accounts) so undo
        # cannot deadlock against a credit posting or a POS return.
        for customer_id in sorted((canonical_id, away_id), key=str):
            await session.execute(
                text("SELECT id FROM customers WHERE tenant_id = :t AND id = :cid FOR UPDATE"),
                {"t": tenant_id, "cid": customer_id},
            )
        await IdentityMergeService._require_credit_permission(
            session, tenant_id, (canonical_id, away_id), permission_codes
        )
        accounts = await IdentityMergeService._lock_customer_accounts(
            session, tenant_id, (canonical_id, away_id)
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
            raise NotFoundError("أحد سجلَّي العميل غير موجود")
        if by_id[canonical_id]["merged_into_customer_id"] is not None:
            raise ConflictError("السجل الباقي دُمج هو نفسه في سجل آخر؛ تراجع عن ذلك الدمج أولًا")
        if by_id[canonical_id]["deleted_at"] is not None:
            # Undoing into an archived survivor would resurrect the
            # merged-away record while its balances/conversations move
            # back out of a record nobody can open — refuse until the
            # survivor is restored, in words.
            raise ConflictError("السجل الباقي مؤرشف؛ استعده أولًا ثم تراجع عن الدمج")
        if by_id[away_id]["merged_into_customer_id"] != canonical_id:
            raise ConflictError("السجل المدمج لم يعد يشير إلى السجل الباقي")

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
                    "لدى العميل المستعاد محادثة مفتوحة أخرى على القناة نفسها؛ "
                    "أغلقها قبل التراجع عن الدمج"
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

        # Unfold: messages and internal notes return to their own
        # conversation, which resumes its ORIGINAL status and assignee
        # (a waiting_human / paused conversation is not forced back to
        # 'open') with its unread count; the canonical conversation's
        # standing facts are recomputed from the messages it still holds,
        # and any assignee/status it only carried for the fold goes back
        # if nobody has touched it since.
        for fold in folds:
            current_rows = {
                row["id"]: row
                for row in (
                    await session.execute(
                        text(
                            "SELECT id, assignee_user_id, unread_count FROM conversations "
                            "WHERE tenant_id = :t AND id IN (:folded, :canonical_conv) "
                            "ORDER BY id FOR UPDATE"
                        ),
                        {
                            "t": tenant_id,
                            "folded": fold["merged_conversation_id"],
                            "canonical_conv": fold["canonical_conversation_id"],
                        },
                    )
                )
                .mappings()
                .all()
            }
            folded_now = current_rows.get(uuid.UUID(fold["merged_conversation_id"])) or {}
            canonical_now_row = current_rows.get(uuid.UUID(fold["canonical_conversation_id"])) or {}
            if fold.get("note_ids"):
                await session.execute(
                    text(
                        "UPDATE conversation_notes SET conversation_id = :folded "
                        "WHERE tenant_id = :t AND conversation_id = :canonical_conv "
                        "AND id = ANY(:ids)"
                    ),
                    {
                        "folded": fold["merged_conversation_id"],
                        "t": tenant_id,
                        "canonical_conv": fold["canonical_conversation_id"],
                        "ids": [uuid.UUID(i) for i in fold["note_ids"]],
                    },
                )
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
            assignee_clause = (
                "assignee_user_id = :assignee, " if "merged_assignee_before" in fold else ""
            )
            await session.execute(
                text(
                    "UPDATE conversations SET status = :status, "
                    + assignee_clause
                    + "unread_count = :unread, merged_into_conversation_id = NULL, "
                    "updated_at = now() "
                    "WHERE tenant_id = :t AND id = :folded"
                ),
                {
                    # Snapshot v1 folds recorded neither: 'open' and the
                    # assignee still on the row are the honest defaults.
                    "status": fold.get("merged_status_before") or "open",
                    "assignee": (
                        uuid.UUID(fold["merged_assignee_before"])
                        if fold.get("merged_assignee_before")
                        else None
                    ),
                    # The snapshot count plus anything that landed on the
                    # closed folded row since (a legacy producer): undo
                    # must not hide unread work either side gained.
                    "unread": int(fold.get("merged_unread_count") or 0)
                    + int(folded_now.get("unread_count") or 0),
                    "t": tenant_id,
                    "folded": fold["merged_conversation_id"],
                },
            )
            restored_assignee = (
                uuid.UUID(fold["merged_assignee_before"])
                if fold.get("merged_assignee_before")
                else None
            )
            if "merged_assignee_before" in fold and restored_assignee != folded_now.get(
                "assignee_user_id"
            ):
                await IdentityMergeService._record_assignment(
                    session,
                    tenant_id,
                    uuid.UUID(fold["merged_conversation_id"]),
                    assigned_to_user_id=restored_assignee,
                    assigned_by_user_id=performed_by_user_id,
                    reason="merge_undo",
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
            # Canonical unread: give back the folded count, but never
            # below the post-merge arrivals still unread. Subtracting
            # blindly hid new messages whenever the merged ones had been
            # read in between (read all, two new arrive, undo subtracted
            # the old folded count from the two). Messages carry no
            # per-row read marker, so arrivals since the merge are the
            # floor the counter may not cross.
            canonical_unread_now = int(canonical_now_row.get("unread_count") or 0)
            folded_unread = int(fold.get("merged_unread_count") or 0)
            new_inbound = 0
            if "canonical_inbound_before" in fold:
                current_inbound = int(
                    (
                        await session.execute(
                            text(
                                "SELECT count(*) FROM messages "
                                "WHERE tenant_id = :t AND conversation_id = :canonical_conv "
                                "AND direction = 'inbound'"
                            ),
                            {
                                "t": tenant_id,
                                "canonical_conv": fold["canonical_conversation_id"],
                            },
                        )
                    ).scalar_one()
                    or 0
                )
                # Folded messages already moved back above, so what
                # remains beyond the canonical conversation's own
                # pre-merge inbound total arrived after the merge.
                new_inbound = max(
                    0, current_inbound - int(fold.get("canonical_inbound_before") or 0)
                )
            elif event.created_at is not None:
                new_inbound = int(
                    (
                        await session.execute(
                            text(
                                "SELECT count(*) FROM messages "
                                "WHERE tenant_id = :t AND conversation_id = :canonical_conv "
                                "AND direction = 'inbound' AND created_at > :event_at "
                                "AND NOT (id = ANY(:folded_ids))"
                            ),
                            {
                                "t": tenant_id,
                                "canonical_conv": fold["canonical_conversation_id"],
                                "event_at": event.created_at,
                                "folded_ids": [uuid.UUID(i) for i in fold.get("message_ids") or []]
                                or [uuid.UUID(int=0)],
                            },
                        )
                    ).scalar_one()
                    or 0
                )
            canonical_unread_after = max(
                canonical_unread_now - folded_unread,
                min(canonical_unread_now, new_inbound),
            )
            await session.execute(
                text(
                    "UPDATE conversations SET unread_count = :unread "
                    "WHERE tenant_id = :t AND id = :canonical_conv"
                ),
                {
                    "unread": canonical_unread_after,
                    "t": tenant_id,
                    "canonical_conv": fold["canonical_conversation_id"],
                },
            )
            # Give back what the canonical conversation only carried for
            # the fold — and only while it still holds exactly that value:
            # a reassignment or status change since the merge is newer
            # merchant intent and stands.
            if fold.get("carried_assignee"):
                before_assignee = (
                    uuid.UUID(fold["canonical_assignee_before"])
                    if fold.get("canonical_assignee_before")
                    else None
                )
                reverted = await session.execute(
                    text(
                        "UPDATE conversations SET assignee_user_id = :before, "
                        "updated_at = now() WHERE tenant_id = :t AND id = :cid "
                        "AND assignee_user_id = :carried"
                    ),
                    {
                        "t": tenant_id,
                        "cid": fold["canonical_conversation_id"],
                        "carried": uuid.UUID(fold["carried_assignee"]),
                        "before": before_assignee,
                    },
                )
                if reverted.rowcount:
                    await IdentityMergeService._record_assignment(
                        session,
                        tenant_id,
                        uuid.UUID(fold["canonical_conversation_id"]),
                        assigned_to_user_id=before_assignee,
                        assigned_by_user_id=performed_by_user_id,
                        reason="merge_undo",
                    )
            if fold.get("carried_status"):
                await session.execute(
                    text(
                        "UPDATE conversations SET status = :before, "
                        "updated_at = now() WHERE tenant_id = :t AND id = :cid "
                        "AND status = :carried"
                    ),
                    {
                        "t": tenant_id,
                        "cid": fold["canonical_conversation_id"],
                        "carried": fold["carried_status"],
                        "before": fold.get("canonical_status_before") or "open",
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

        # The credit account returns to its pre-merge shape (transfers
        # mirrored back, terms and row restored) from the same snapshot.
        await IdentityMergeService._undo_customer_account(
            session,
            tenant_id,
            canonical_customer_id=canonical_id,
            merged_away_customer_id=away_id,
            accounts=accounts,
            record=details.get("customer_account"),
            event_id=event.id,
            performed_by_user_id=performed_by_user_id,
            event_created_at=event.created_at,
        )

        # The customer-value transfer reverses from its own record
        # (absent on merges recorded before it existed: nothing moved).
        await _customer_value().reverse_customer_value_on_undo(
            session,
            tenant_id,
            canonical_customer_id=canonical_id,
            merged_away_customer_id=away_id,
            record=details.get("customer_value"),
            event_id=event.id,
            actor_user_id=performed_by_user_id,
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
            raise ConflictError("يجب أن يكون مرشح الدمج سجلَّين مختلفين")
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

        def not_queued(a: str, b: str) -> str:
            # Candidates are stored normalised (smaller id first), so the
            # pair can be excluded in the scan itself. Without this the
            # LIMIT page was the same already-queued pairs on every run
            # and duplicates beyond it starved forever.
            return (
                "NOT EXISTS (SELECT 1 FROM identity_merge_candidates q "
                "WHERE q.tenant_id = :t "
                f"AND q.customer_a_id = LEAST({a}, {b}) "
                f"AND q.customer_b_id = GREATEST({a}, {b})) "
            )

        for a, b in (
            await session.execute(
                text(
                    "SELECT c1.id, c2.id FROM customers c1 "
                    "JOIN customers c2 ON c2.tenant_id = c1.tenant_id AND c2.id > c1.id "
                    f"WHERE c1.tenant_id = :t AND {alive('c1')} AND {alive('c2')} "
                    "AND c1.email IS NOT NULL AND c1.email <> '' "
                    "AND lower(c1.email) = lower(c2.email) "
                    f"AND {not_queued('c1.id', 'c2.id')}"
                    "ORDER BY c1.id, c2.id LIMIT :limit"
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
                    f"AND {not_queued('c.id', 'i.customer_id')}"
                    "ORDER BY c.id, i.customer_id LIMIT :limit"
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
                    f"AND {not_queued('c1.id', 'c2.id')}"
                    "ORDER BY c1.id, c2.id LIMIT :limit"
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
    async def _customer_review_rows(session, tenant_id, customer_ids, *, reveal_pii: bool) -> dict:
        """Review rows for many customers in three queries, not 3N.

        The queue page renders up to ``limit`` candidates; per-candidate
        lookups made it 6 queries a row. One pass for the customers, one
        for their identities, one for both counts.
        """
        ids = list(dict.fromkeys(customer_ids))
        if not ids:
            return {}

        def masked(value: str | None) -> str | None:
            if value is None:
                return None
            if reveal_pii:
                return value
            tail = value[-3:] if len(value) > 3 else ""
            return f"•••{tail}" if tail else "•••"

        customers = {
            row["id"]: row
            for row in (
                await session.execute(
                    text(
                        "SELECT id, name, phone, email, lifetime_value, created_at, "
                        "merged_into_customer_id FROM customers "
                        "WHERE tenant_id = :t AND id = ANY(:ids)"
                    ),
                    {"t": tenant_id, "ids": ids},
                )
            ).mappings()
        }
        identities: dict = {customer_id: [] for customer_id in ids}
        for row in (
            await session.execute(
                text(
                    "SELECT customer_id, channel, external_id FROM customer_identities "
                    "WHERE tenant_id = :t AND customer_id = ANY(:ids) "
                    "ORDER BY customer_id, channel"
                ),
                {"t": tenant_id, "ids": ids},
            )
        ).mappings():
            identities[row["customer_id"]].append(
                {"channel": row["channel"], "external_id": masked(row["external_id"])}
            )
        counts = {
            row["customer_id"]: row
            for row in (
                await session.execute(
                    text(
                        "SELECT c.id AS customer_id, "
                        "(SELECT count(*) FROM conversations "
                        " WHERE tenant_id = :t AND customer_id = c.id) AS conversations, "
                        "(SELECT count(*) FROM orders "
                        " WHERE tenant_id = :t AND customer_id = c.id) AS orders "
                        "FROM customers c WHERE c.tenant_id = :t AND c.id = ANY(:ids)"
                    ),
                    {"t": tenant_id, "ids": ids},
                )
            ).mappings()
        }
        out = {}
        for customer_id in ids:
            row = customers.get(customer_id)
            if row is None:
                raise NotFoundError("العميل غير موجود")
            out[customer_id] = {
                "id": str(row["id"]),
                "name": row["name"],
                "phone": masked(row["phone"]),
                "email": masked(row["email"]),
                "lifetime_value": str(row["lifetime_value"]),
                "created_at": row["created_at"].isoformat() if row["created_at"] else None,
                "merged_away": row["merged_into_customer_id"] is not None,
                "identities": identities[customer_id],
                "conversations_count": int(counts[customer_id]["conversations"]),
                "orders_count": int(counts[customer_id]["orders"]),
            }
        return out

    @staticmethod
    async def list_candidates(
        session, tenant_id, *, status: str = "pending", reveal_pii: bool = False, limit: int = 100
    ) -> list[dict]:
        from app.modules.customers.models import IdentityMergeCandidate

        if status not in ("pending", "merged", "rejected", "dismissed"):
            raise ValidationError("حالة مرشحات الدمج المطلوبة غير معروفة")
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
        candidates = list(rows.scalars())
        review = await IdentityMergeService._customer_review_rows(
            session,
            tenant_id,
            [c.customer_a_id for c in candidates] + [c.customer_b_id for c in candidates],
            reveal_pii=reveal_pii,
        )
        return [
            {
                "id": str(candidate.id),
                "match_type": candidate.match_type,
                "confidence": float(candidate.confidence),
                "status": candidate.status,
                "evidence": candidate.evidence or {},
                "created_at": candidate.created_at.isoformat() if candidate.created_at else None,
                "customer_a": review[candidate.customer_a_id],
                "customer_b": review[candidate.customer_b_id],
            }
            for candidate in candidates
        ]

    @staticmethod
    async def list_merge_events(session, tenant_id, *, limit: int = 50) -> list[dict]:
        from app.modules.customers.models import IdentityMergeEvent

        rows = await session.execute(
            select(IdentityMergeEvent)
            .where(IdentityMergeEvent.tenant_id == tenant_id)
            .order_by(IdentityMergeEvent.created_at.desc())
            .limit(limit)
        )
        events = list(rows.scalars())
        if not events:
            return []
        # Names, post-merge money movement and shipments for the whole
        # page in three queries — this was three queries PER event.
        # Post-merge movement is what the undo button warns from:
        # undoing after a payment, reversal, settlement adjustment or
        # shipment does not un-pay or un-ship anything, and the merchant
        # must see that before clicking, not after.
        names = {
            row.id: row.name
            for row in await session.execute(
                text("SELECT id, name FROM customers WHERE tenant_id = :t AND id = ANY(:ids)"),
                {
                    "t": tenant_id,
                    "ids": list(
                        {event.canonical_customer_id for event in events}
                        | {event.merged_away_customer_id for event in events}
                    ),
                },
            )
        }
        live = [e for e in events if e.undone_at is None and e.created_at is not None]
        payments: dict = {}
        shipments: dict = {}
        if live:
            boundaries = [
                ((e.details or {}).get("customer_account") or {}).get("ledger_seq_before")
                for e in live
            ]
            for row in (
                await session.execute(
                    text(
                        "SELECT ev.event_id, count(l.id) AS n "
                        "FROM unnest(CAST(:event_ids AS uuid[]), "
                        "            CAST(:customer_ids AS uuid[]), "
                        "            CAST(:boundaries AS bigint[]), "
                        "            CAST(:event_ats AS timestamptz[])) "
                        "     AS ev(event_id, customer_id, boundary, event_at) "
                        "LEFT JOIN customer_ledger l "
                        "  ON l.tenant_id = :t AND l.customer_id = ev.customer_id "
                        " AND ((ev.boundary IS NOT NULL AND l.seq > ev.boundary) "
                        "      OR (ev.boundary IS NULL AND l.created_at > ev.event_at)) "
                        " AND l.entry_type IN "
                        "     ('payment', 'deposit', 'charge', 'reversal', 'adjustment') "
                        " AND (l.idempotency_key IS NULL "
                        "      OR l.idempotency_key NOT LIKE "
                        "         'identity-merge:' || ev.event_id || ':%') "
                        "GROUP BY ev.event_id"
                    ),
                    {
                        "t": tenant_id,
                        "event_ids": [e.id for e in live],
                        "customer_ids": [e.canonical_customer_id for e in live],
                        "boundaries": [int(b) if b is not None else None for b in boundaries],
                        "event_ats": [e.created_at for e in live],
                    },
                )
            ).mappings():
                payments[row["event_id"]] = int(row["n"] or 0)
            for row in (
                await session.execute(
                    text(
                        "SELECT ev.event_id, count(sh.id) AS n "
                        "FROM unnest(CAST(:event_ids AS uuid[]), "
                        "            CAST(:customer_ids AS uuid[]), "
                        "            CAST(:event_ats AS timestamptz[])) "
                        "     AS ev(event_id, customer_id, event_at) "
                        "LEFT JOIN orders o "
                        "  ON o.tenant_id = :t AND o.customer_id = ev.customer_id "
                        "LEFT JOIN shipments sh "
                        "  ON sh.tenant_id = :t AND sh.order_id = o.id "
                        " AND sh.shipped_at > ev.event_at "
                        "GROUP BY ev.event_id"
                    ),
                    {
                        "t": tenant_id,
                        "event_ids": [e.id for e in live],
                        "customer_ids": [e.canonical_customer_id for e in live],
                        "event_ats": [e.created_at for e in live],
                    },
                )
            ).mappings():
                shipments[row["event_id"]] = int(row["n"] or 0)
        return [
            {
                "post_merge_payments": payments.get(event.id, 0),
                "post_merge_shipments": shipments.get(event.id, 0),
                "id": str(event.id),
                "canonical_customer_id": str(event.canonical_customer_id),
                "canonical_name": names.get(event.canonical_customer_id),
                "merged_away_customer_id": str(event.merged_away_customer_id),
                "merged_away_name": names.get(event.merged_away_customer_id),
                "source": event.source,
                "created_at": event.created_at.isoformat() if event.created_at else None,
                "undone_at": event.undone_at.isoformat() if event.undone_at else None,
                "reversible": (event.details or {}).get("snapshot_version") in (1, 2)
                and event.undone_at is None,
            }
            for event in events
        ]

    @staticmethod
    async def resolve_merge_candidate(
        session,
        tenant_id,
        *,
        candidate_id,
        decision: str,  # merged | rejected | dismissed
        canonical_customer_id=None,
        decided_by_user_id=None,
        permission_codes=None,
    ):
        from app.modules.customers.models import IdentityMergeCandidate

        if decision not in ("merged", "rejected", "dismissed"):
            raise ValidationError("قرار مراجعة الدمج غير معروف")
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
            raise NotFoundError("مرشح الدمج غير موجود")
        if candidate.status != "pending":
            # Idempotent replay of the same decision; a different one is a
            # conflict the reviewer must see, not a silent overwrite.
            if candidate.status == decision:
                return candidate
            decided = {
                "merged": "الدَّمج",
                "rejected": "الرفض",
                "dismissed": "التجاهل",
            }.get(candidate.status, candidate.status)
            raise ConflictError(f"حُسم مرشح الدمج هذا بالفعل بقرار {decided}")

        if decision == "merged":
            pair = {candidate.customer_a_id, candidate.customer_b_id}
            canonical = canonical_customer_id or candidate.customer_a_id
            if canonical not in pair:
                raise ValidationError("يجب أن يكون السجل الباقي أحد سجلَّي المرشح")
            away = (pair - {canonical}).pop()
            await IdentityMergeService.merge(
                session,
                tenant_id,
                canonical_customer_id=canonical,
                merged_away_customer_id=away,
                performed_by_user_id=decided_by_user_id,
                source="candidate",
                permission_codes=permission_codes,
            )

        candidate.status = decision
        candidate.decided_by_user_id = decided_by_user_id
        candidate.decided_at = datetime.now(UTC)
        await session.flush()
        return candidate
