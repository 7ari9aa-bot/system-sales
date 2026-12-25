"""CustomerService — lookup, CRUD, identity resolution, tags, notes, events."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, case, delete, func, or_, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contact_norm import (
    ContactNormalizationError,
    email_candidates,
    normalize_email,
    normalize_phone,
    phone_candidates,
    phone_search_candidates,
    phone_search_digits,
)
from app.core.sql import LIKE_ESCAPE, like_pattern
from app.modules.customers.models import (
    Address,
    Customer,
    CustomerEvent,
    CustomerIdentity,
    Note,
    Tag,
    customer_tags,
)
from app.modules.errors import ConflictError, NotFoundError, ValidationError

from ._common import (
    _RESOLVE_ATTEMPTS,
    _canonical_or_raw,
    _now,
)

# ONE definition of "top customer" (B-28): net lifetime value at or above this
# amount, in the store currency. The list, the segment filter, the summary
# aggregate and the drawer badge all read this same threshold; the drawer used
# to add "or >= 3 orders", so the same person was VIP in one place and not the
# other. A per-currency threshold is an owner decision (audit D-5) — until then
# the number is stated once, here, instead of copied into three screens.
VIP_LIFETIME_VALUE_THRESHOLD = 1000

CUSTOMER_SEGMENTS = (
    "all",
    "vip",
    "active",
    "blocked",
    "has_phone",
    "loyal",
    "lapsed",
    "at_risk",
    "debtors",
    "overdue",
    "due_7",
    "deposits",
    "archived",
)
CUSTOMER_SORTS = ("newest", "ltv_desc", "name_asc", "balance_desc", "due_asc")

# Day boundaries are the shop's (Africa/Cairo), never the database session's
# UTC date: an installment due "today" flipped to overdue at 02:00 Cairo
# while the merchant still saw yesterday (function audit 2026-12-23).
_CAIRO_TODAY = "(now() AT TIME ZONE 'Africa/Cairo')::date"
_BALANCE_SQL = (
    "(SELECT coalesce(sum(l.amount), 0) FROM customer_ledger l "
    "WHERE l.tenant_id = customers.tenant_id AND l.customer_id = customers.id)"
)
_NEAREST_DUE_SQL = (
    "(SELECT min(i.due_date) FROM customer_installments i "
    "WHERE i.tenant_id = customers.tenant_id AND i.customer_id = customers.id "
    "AND NOT i.cancelled AND i.paid_amount < i.amount)"
)

#: The shared till walk-in ("زبون نقدي"): a booking bucket for anonymous
#: counter sales, not a person. It must never appear in the customer
#: book, its counts, segments or export — one bucket holding every
#: anonymous sale otherwise reads as the shop's biggest "customer".
#: New rows carry ``extra.walk_in``; legacy rows are recognised by the
#: exact bootstrap shape (that name, no contact handle, source=pos).
WALK_IN_NAME = "زبون نقدي"


def walk_in_sql(alias: str = "customers") -> str:
    # COALESCE everywhere: a missing key is NULL, and NOT NULL is NULL —
    # without it every ordinary customer vanished from NOT walk-in reads.
    return (
        f"(COALESCE({alias}.extra->>'walk_in', '') = 'true' "
        f"OR ({alias}.name = 'زبون نقدي' "
        f"AND {alias}.phone IS NULL AND {alias}.email IS NULL "
        f"AND COALESCE({alias}.extra->>'source', '') = 'pos'))"
    )


def _kept_pieces_sql(alias: str) -> str:
    """Pieces of ``alias`` the customer still holds, as a SQL expression.

    Lines minus both return doors (order return records, till return
    lines), plus what an exchange replacement of this order kept —
    the replacement is the same purchase, so its kept pieces are
    this purchase's kept pieces. A fully-returned order (every piece
    back through partial returns, a till return, or an exchange
    whose replacement also came back) kept NOTHING: status alone
    still said delivered/completed, so it counted as a purchase and
    made repeat returners "regulars".
    """
    a = alias
    return (
        f"((SELECT COALESCE(sum(oi.quantity), 0) FROM order_items oi "
        f"WHERE oi.tenant_id = {a}.tenant_id AND oi.order_id = {a}.id) "
        f"- (SELECT COALESCE(sum((line->>'quantity')::int), 0) "
        f"FROM jsonb_array_elements(COALESCE({a}.extra->'returns', '[]'::jsonb)) rec, "
        f"jsonb_array_elements(COALESCE(rec->'lines', '[]'::jsonb)) line) "
        f"- (SELECT COALESCE(sum(rl.quantity), 0) FROM pos_return_lines rl "
        f"WHERE rl.tenant_id = {a}.tenant_id AND rl.order_id = {a}.id) "
        f"+ (SELECT COALESCE(sum(kept.n), 0) FROM ("
        f"SELECT (SELECT COALESCE(sum(ri.quantity), 0) FROM order_items ri "
        f"WHERE ri.tenant_id = {a}.tenant_id AND ri.order_id = repl.id) "
        f"- (SELECT COALESCE(sum((l2->>'quantity')::int), 0) "
        f"FROM jsonb_array_elements(COALESCE(repl.extra->'returns', '[]'::jsonb)) r2, "
        f"jsonb_array_elements(COALESCE(r2->'lines', '[]'::jsonb)) l2) "
        f"- (SELECT COALESCE(sum(rl2.quantity), 0) FROM pos_return_lines rl2 "
        f"WHERE rl2.tenant_id = {a}.tenant_id AND rl2.order_id = repl.id) AS n "
        f"FROM orders repl WHERE repl.tenant_id = {a}.tenant_id "
        f"AND repl.deleted_at IS NULL "
        f"AND (repl.extra->>'exchange_of_order_id' = {a}.id::text "
        f"OR EXISTS (SELECT 1 FROM pos_receipts sr "
        f"JOIN pos_receipts rr ON rr.id = sr.exchange_return_receipt_id "
        f"AND rr.tenant_id = {a}.tenant_id "
        f"WHERE sr.tenant_id = {a}.tenant_id AND sr.kind = 'sale' "
        f"AND sr.order_id = repl.id AND rr.order_id = {a}.id))"
        f") kept))"
    )


def actual_purchase_sql(alias: str = "o") -> str:
    """ONE definition of an actual purchase, as a predicate on ``alias``.

    Goods actually taken AND KEPT: delivered/completed, or handed
    over at the till (a sale receipt — till orders sit at confirmed),
    with at least one piece still held (``_kept_pieces_sql`` — a
    fully-returned order kept nothing whatever its status says).
    Pending / confirmed / processing / shipped are promises that may
    still be refused at the door; cancelled/returned/refunded kept
    nothing. An exchange replacement is the SAME purchase wearing
    another size, so it never counts as a new purchase (its kept
    pieces still count for taste, netted against the returned ones,
    and for the original's kept count above). An order with no
    recorded lines cannot prove it kept nothing, so it keeps the
    status-only reading (legacy rows).
    """
    return (
        f"({alias}.deleted_at IS NULL "
        f"AND ({alias}.status IN ('delivered', 'completed') "
        f"OR EXISTS (SELECT 1 FROM pos_receipts pr WHERE pr.tenant_id = {alias}.tenant_id "
        f"AND pr.order_id = {alias}.id AND pr.kind = 'sale')) "
        f"AND {alias}.status NOT IN ('cancelled', 'returned', 'refunded') "
        f"AND COALESCE({alias}.extra->>'exchange_of_order_id', '') = '' "
        f"AND NOT EXISTS (SELECT 1 FROM pos_receipts xr "
        f"WHERE xr.tenant_id = {alias}.tenant_id AND xr.order_id = {alias}.id "
        f"AND xr.kind = 'sale' AND xr.exchange_return_receipt_id IS NOT NULL) "
        f"AND (NOT EXISTS (SELECT 1 FROM order_items oi0 "
        f"WHERE oi0.tenant_id = {alias}.tenant_id AND oi0.order_id = {alias}.id) "
        f"OR {_kept_pieces_sql(alias)} > 0))"
    )


def taken_goods_sql(alias: str = "o") -> str:
    """Goods physically taken (taste/last-items basis): like an actual
    purchase but an exchange replacement's pieces ARE the kept pieces,
    so they count here while the returned size nets out separately."""
    return (
        f"({alias}.deleted_at IS NULL "
        f"AND ({alias}.status IN ('delivered', 'completed') "
        f"OR EXISTS (SELECT 1 FROM pos_receipts pr WHERE pr.tenant_id = {alias}.tenant_id "
        f"AND pr.order_id = {alias}.id AND pr.kind = 'sale')) "
        f"AND {alias}.status NOT IN ('cancelled', 'returned', 'refunded'))"
    )


#: Size option keys as merchants actually type them (homepage's list).
_SIZE_OPTION_SQL = (
    "COALESCE(pv.option_values->>'size', pv.option_values->>'Size', "
    "pv.option_values->>'SIZE', pv.option_values->>'مقاس', "
    "pv.option_values->>'المقاس')"
)
_COLOR_OPTION_SQL = (
    "COALESCE(pv.option_values->>'color', pv.option_values->>'colour', "
    "pv.option_values->>'Color', pv.option_values->>'لون', "
    "pv.option_values->>'اللون')"
)


def _segment_clause(segment: str | None):
    """SQL predicate for one list segment, or None for the whole book."""
    if segment in (None, "", "all"):
        return None
    if segment == "vip":
        return Customer.lifetime_value >= VIP_LIFETIME_VALUE_THRESHOLD
    if segment == "active":
        # "Active" means exactly "not blocked" — the label the UI shows.
        return Customer.is_blocked.is_(False)
    if segment == "blocked":
        return Customer.is_blocked.is_(True)
    if segment == "has_phone":
        return and_(Customer.phone.is_not(None), Customer.phone != "")
    # Computed segments (Square smart groups / Lightspeed repeat-vs-at-risk,
    # plus the Egypt credit book). Raw EXISTS over the owning tables: the
    # orders/ledger/installment models belong to other modules and this
    # module must not import them (boundary ratchet). No user input is
    # interpolated — every threshold is a literal stated here.
    # "Regular" (loyal) and its neighbours count ACTUAL purchases only:
    # 3+ taken purchases, latest within 90 days. Three pending/refused/
    # returned orders never made anyone a regular.
    _actual = actual_purchase_sql("o")
    _orders = (
        "(SELECT count(*) FROM orders o WHERE o.tenant_id = customers.tenant_id "
        f"AND o.customer_id = customers.id AND {_actual})"
    )
    _last_order = (
        "(SELECT max(o.created_at) FROM orders o WHERE o.tenant_id = customers.tenant_id "
        f"AND o.customer_id = customers.id AND {_actual})"
    )
    _balance = (
        "(SELECT coalesce(sum(l.amount), 0) FROM customer_ledger l "
        "WHERE l.tenant_id = customers.tenant_id AND l.customer_id = customers.id)"
    )
    if segment == "loyal":
        return text(f"{_orders} >= 3 AND {_last_order} >= now() - interval '90 days'")
    if segment == "at_risk":
        return text(
            f"{_orders} >= 2 AND {_last_order} < now() - interval '45 days' "
            f"AND {_last_order} >= now() - interval '120 days'"
        )
    if segment == "lapsed":
        return text(f"{_orders} >= 1 AND {_last_order} < now() - interval '120 days'")
    if segment == "debtors":
        return text(f"{_balance} > 0")
    if segment == "deposits":
        return text(f"{_balance} < 0")
    if segment == "overdue":
        return text(
            "EXISTS (SELECT 1 FROM customer_installments i "
            "WHERE i.tenant_id = customers.tenant_id AND i.customer_id = customers.id "
            f"AND NOT i.cancelled AND i.paid_amount < i.amount AND i.due_date < {_CAIRO_TODAY})"
        )
    if segment == "due_7":
        return text(
            "EXISTS (SELECT 1 FROM customer_installments i "
            "WHERE i.tenant_id = customers.tenant_id AND i.customer_id = customers.id "
            "AND NOT i.cancelled AND i.paid_amount < i.amount "
            f"AND i.due_date >= {_CAIRO_TODAY} AND i.due_date <= {_CAIRO_TODAY} + 7)"
        )
    if segment == "archived":
        return and_(Customer.deleted_at.is_not(None), Customer.merged_into_customer_id.is_(None))
    raise ValidationError(f"unknown customer segment: {segment!r}")


class CustomerService:
    """All customer business rules; static methods taking (session, tenant_id)."""

    # ------------------------------------------------------------- lookup ----

    @staticmethod
    async def _fetch(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> Customer | None:
        """The raw row, dead or alive. Internal: callers use ``get``."""
        return (
            await session.execute(
                select(Customer).where(
                    Customer.id == customer_id,
                    Customer.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> Customer:
        """Fetch a LIVE customer scoped to the tenant.

        M2: a tombstone and a merged-away redirector are not customers. Checkout
        carried its own guard for them since Wave 0; every other caller had to
        remember it. Refusing here is what removes that rule from the callers —
        the two states fail differently on purpose (a deletion is gone, a merge
        points somewhere).
        """
        customer = await CustomerService._fetch(session, tenant_id, customer_id)
        if customer is None:
            raise NotFoundError(f"customer {customer_id} not found")
        if customer.deleted_at is not None:
            raise NotFoundError(f"customer {customer_id} not found (archived)")
        if customer.merged_into_customer_id is not None:
            raise ConflictError(
                f"customer {customer_id} has been merged — resolve the canonical customer first",
                details={"merged_into_customer_id": str(customer.merged_into_customer_id)},
            )
        return customer

    @staticmethod
    async def lock_live_customer(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        *,
        resolve_merged: bool = True,
        for_update: bool = False,
        allow_archived: bool = False,
    ) -> Customer:
        """The live customer row, held locked for the transaction.

        Every door that creates a child row (note, order, account, ledger
        posting, conversation) must come through here FIRST — before it
        locks any account/conversation/order row. A merge holds both
        customer rows ``FOR UPDATE`` while it snapshots and remaps, so a
        creation racing it blocks on this lock instead of inserting
        against a record that is about to become a tombstone; when the
        merge commits, the re-read under the lock sees the redirect and
        the child lands on the survivor (``resolve_merged``) or is refused
        in words (credit-terms edits, where silently retargeting would
        overwrite the survivor's own terms). Lock order is therefore one
        everywhere: customer → account/conversation/order.
        ``populate_existing`` is load-bearing: without it the lock waits
        for the merge and then hands back this session's stale copy,
        which still looks alive.

        The default lock is ``FOR SHARE`` — enough to keep a merge out.
        A door that will UPDATE the customer row itself (the identity
        touch on ingest, an order payment rewriting lifetime value) must
        pass ``for_update=True``: two transactions each holding SHARE and
        then updating the row deadlock on the lock upgrade, which is
        exactly what two messages from one customer used to do.

        ``allow_archived`` is for doors on an EXISTING thread/record (a
        reply or note on a conversation whose customer was archived):
        archiving a customer never closed their conversations, and the
        inbox still shows them, so those doors behave as they always
        did. Child-creation doors keep the default refusal.
        """
        seen: set[UUID] = set()
        current_id = customer_id
        while True:
            if current_id in seen:  # a redirect cycle is data corruption
                raise ConflictError("سجل العميل يشير إلى نفسه عبر الدمج؛ راجع السجلين")
            seen.add(current_id)
            customer = (
                await session.execute(
                    select(Customer)
                    .where(Customer.id == current_id, Customer.tenant_id == tenant_id)
                    .with_for_update(read=not for_update)
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if customer is None:
                raise NotFoundError("العميل غير موجود")
            if customer.deleted_at is not None and not allow_archived:
                raise NotFoundError("العميل غير موجود (مؤرشف)")
            if customer.merged_into_customer_id is None:
                return customer
            if not resolve_merged:
                raise ConflictError(
                    "دُمج سجل هذا العميل في سجل آخر؛ نفّذ العملية على السجل الباقي",
                    details={"merged_into_customer_id": str(customer.merged_into_customer_id)},
                )
            current_id = customer.merged_into_customer_id

    @staticmethod
    async def get_for_erasure(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID
    ) -> Customer:
        """§172: the eraser sees the rows ``get`` refuses.

        A merged-away and an already-tombstoned row are exactly what a
        data-subject request is about, and ``get``'s refusal would park the
        request open forever.
        """
        customer = await CustomerService._fetch(session, tenant_id, customer_id)
        if customer is None:
            raise NotFoundError(f"customer {customer_id} not found")
        return customer

    @staticmethod
    async def get_name_phone_map(
        session: AsyncSession, tenant_id: UUID, customer_ids: list[UUID]
    ) -> dict[UUID, tuple[str | None, str | None]]:
        """Batch-fetch customer name+phone — for cross-module read models (§8/§137).

        Returns dict keyed by customer_id with (name, phone) tuples.
        """
        if not customer_ids:
            return {}
        rows = (
            await session.execute(
                select(Customer.id, Customer.name, Customer.phone).where(
                    Customer.tenant_id == tenant_id,
                    Customer.id.in_(customer_ids),
                )
            )
        ).all()
        return {row[0]: (row[1], row[2]) for row in rows}

    @staticmethod
    async def list_customers(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        search: str | None = None,
        tag: str | None = None,
        segment: str | None = None,
        sort: str = "newest",
        limit: int = 50,
        offset: int = 0,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
        before_value: str | None = None,
        may_search_contact: bool = False,
    ) -> list[Customer]:
        """Tenant-scoped listing with optional name/phone/email search.

        Tombstoned (soft-deleted) customers are always excluded. ``tag``
        narrows to customers carrying that tag. Pass before_created_at +
        before_id for stable keyset pages.

        B-04 — segment and sort are SQL predicates/orderings over the WHOLE
        book, never a browser pass over the first page: a blocked customer
        past page one used to read as "none", and "highest spenders" only
        ranked the newest 150. Each sort pages on its own keyset pair —
        ``(created_at, id)`` newest, ``(lifetime_value, id)`` ltv_desc,
        ``(name, id)`` name_asc — carried in the opaque cursor.

        P7 — ONE sort key for every page of the default sort:
        ``(created_at DESC, id DESC)``. The
        cursor is a ``(created_at, id)`` position (``core/pagination.py``), so
        the keyset predicate below only means anything while the ORDER BY breaks
        its tie on ``id`` too. This used to order the uncursed page by ``name``,
        which made page 1's boundary row and page 2's ``<`` comparison agree on
        nothing: customers sharing a ``created_at`` repeated on the next page and
        whatever slid past the boundary was never returned. ``name`` is not
        unique and the tie does happen in practice — a CSV import or a webhook
        burst stamps rows in one transaction.
        """
        if sort not in CUSTOMER_SORTS:
            raise ValidationError(f"unknown customer sort: {sort!r}")
        stmt = select(Customer).where(Customer.tenant_id == tenant_id)
        if segment != "archived":
            stmt = stmt.where(Customer.deleted_at.is_(None))
        # A merged-away record is a redirect, not a customer: it hid
        # from profile/checkout but still listed (and exported) as a
        # second person. The walk-in bucket is not a person either.
        stmt = stmt.where(
            Customer.merged_into_customer_id.is_(None),
            text(f"NOT {walk_in_sql()}"),
        )
        segment_clause = _segment_clause(segment)
        if segment_clause is not None:
            stmt = stmt.where(segment_clause)
        if search:
            term = search.strip()
            # M12: contact values are stored canonical, so a search typed in a
            # local spelling must be canonicalized too — otherwise the row
            # exists and the merchant is told it does not. A search does not
            # know which market the number was typed in, so it tries every
            # market's canonical form (a Saudi «0512…» is not an Egyptian
            # number) plus the national digits both stored forms contain.
            #
            # §146: substring contact search is pii:read work. Without it
            # the redacted list was a probing oracle — type fragments of a
            # number/email and watch which customer appears, reconstructing
            # the very value the response withholds. A non-PII caller may
            # still find the customer by the FULL number/address they were
            # handed (exact candidates only, the cashier workflow) and by
            # name substring, which is not redacted.
            clauses = [Customer.name.ilike(like_pattern(term), escape=LIKE_ESCAPE)]
            if may_search_contact:
                patterns = {like_pattern(term)}
                patterns |= {like_pattern(v) for v in phone_search_candidates(term)}
                if national := phone_search_digits(term):
                    patterns.add(like_pattern(national))
                patterns |= {like_pattern(v) for v in email_candidates(term)}
                for column in (Customer.phone, Customer.email):
                    clauses.extend(
                        column.ilike(pattern, escape=LIKE_ESCAPE) for pattern in patterns
                    )
            else:
                exact_phone = phone_search_candidates(term)
                if exact_phone:
                    clauses.append(Customer.phone.in_(exact_phone))
                exact_email = email_candidates(term)
                if exact_email:
                    clauses.append(func.lower(Customer.email).in_([v.lower() for v in exact_email]))
            # S-02: a number typed in FULL must land on the row that HOLDS it.
            # The clauses above are substring matches, and the page is ordered
            # by created_at — so a shop with a customer called "0100" (or a
            # legacy row holding the same digits with different separators)
            # could answer a phone search with somebody else, and the credit
            # account the client opens next goes to that row. Ranking the exact
            # candidates first makes the right row the FIRST item without
            # dropping the fuzzy matches a name search still needs.
            exact_phone = phone_search_candidates(term)
            if exact_phone:
                stmt = stmt.order_by(case((Customer.phone.in_(exact_phone), 0), else_=1))
            stmt = stmt.where(or_(*clauses))
        if tag:
            stmt = stmt.where(
                select(customer_tags.c.customer_id)
                .join(Tag, Tag.id == customer_tags.c.tag_id)
                .where(
                    customer_tags.c.customer_id == Customer.id,
                    Tag.tenant_id == tenant_id,
                    Tag.name == tag,
                )
                .exists()
            )
        if before_id is not None and sort == "ltv_desc" and before_value is not None:
            from decimal import Decimal, InvalidOperation

            try:
                boundary = Decimal(before_value)
            except InvalidOperation as exc:
                raise ValidationError("invalid customer cursor") from exc
            stmt = stmt.where(
                tuple_(Customer.lifetime_value, Customer.id) < tuple_(boundary, before_id)
            )
        elif before_id is not None and sort == "name_asc" and before_value is not None:
            stmt = stmt.where(tuple_(Customer.name, Customer.id) > tuple_(before_value, before_id))
        elif before_id is not None and sort == "balance_desc" and before_value is not None:
            from decimal import Decimal, InvalidOperation

            try:
                boundary = Decimal(before_value)
            except InvalidOperation as exc:
                raise ValidationError("invalid customer cursor") from exc
            stmt = stmt.where(
                text(
                    f"({_BALANCE_SQL} < :cursor_balance OR "
                    f"({_BALANCE_SQL} = :cursor_balance AND customers.id < :cursor_id))"
                ).bindparams(cursor_balance=boundary, cursor_id=before_id)
            )
        elif before_id is not None and sort == "due_asc" and before_value is not None:
            stmt = stmt.where(
                text(
                    f"(coalesce({_NEAREST_DUE_SQL}, DATE '9999-12-31') "
                    "> CAST(:cursor_due AS date) OR "
                    f"(coalesce({_NEAREST_DUE_SQL}, DATE '9999-12-31') "
                    "= CAST(:cursor_due AS date) "
                    "AND customers.id > :cursor_id))"
                ).bindparams(cursor_due=before_value, cursor_id=before_id)
            )
        elif before_created_at is not None and before_id is not None:
            stmt = stmt.where(
                tuple_(Customer.created_at, Customer.id) < tuple_(before_created_at, before_id)
            )
        if sort == "balance_desc":
            stmt = stmt.order_by(text(f"{_BALANCE_SQL} DESC"), Customer.id.desc())
        elif sort == "due_asc":
            stmt = stmt.order_by(
                text(f"coalesce({_NEAREST_DUE_SQL}, DATE '9999-12-31') ASC"),
                Customer.id.asc(),
            )
        elif sort == "ltv_desc":
            stmt = stmt.order_by(Customer.lifetime_value.desc(), Customer.id.desc())
        elif sort == "name_asc":
            stmt = stmt.order_by(Customer.name.asc(), Customer.id.asc())
        else:
            stmt = stmt.order_by(Customer.created_at.desc(), Customer.id.desc())
        stmt = stmt.limit(limit).offset(offset)
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def refusal_history(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> dict:
        """COD refusal history for one customer — ONE definition, read by
        the customer profile and by inbox create-order alike.

        A refusal is the customer turning the parcel (or part of it)
        away at the door: a shipment failed with reason ``refused``
        (full), or a recorded door partial refusal. ``address_wrong``
        / ``no_answer`` / ``damaged`` are delivery failures, not
        refusals, and never count here — punishing a customer for the
        courier's wrong address is how a shop loses a good buyer.

        Default policy (documented decision, HAMED may override):
        warn staff when a refusal happened in the last 180 days,
        warn strongly at two or more; never auto-block and never
        invent a deposit — the merchant's deposit policy stays the
        only deposit rule, this history only informs the human
        confirming the order. Unpaid refusal fees are stated as due.
        """
        rows = (
            await session.execute(
                text(
                    """
                    SELECT kind, order_number, at FROM (
                      SELECT 'full' AS kind, o.number AS order_number,
                             max(COALESCE(s.updated_at, s.created_at)) AS at
                        FROM orders o
                        JOIN shipments s ON s.order_id = o.id
                         AND s.tenant_id = :t AND s.failure_reason = 'refused'
                       WHERE o.tenant_id = :t AND o.customer_id = :c
                         AND o.deleted_at IS NULL
                       GROUP BY o.id, o.number
                      UNION ALL
                      SELECT 'partial' AS kind, o.number AS order_number,
                             (rec->>'recorded_at')::timestamptz AS at
                        FROM orders o,
                             jsonb_array_elements(
                                 COALESCE(o.extra->'returns', '[]'::jsonb)) rec
                       WHERE o.tenant_id = :t AND o.customer_id = :c
                         AND o.deleted_at IS NULL
                         AND rec->>'kind' = 'door_partial_refusal'
                    ) events
                    ORDER BY at DESC NULLS LAST
                    """
                ),
                {"t": tenant_id, "c": customer_id},
            )
        ).all()
        fee_due = (
            await session.execute(
                text(
                    """
                    SELECT COALESCE(sum(
                        (o.extra->'refusal_fee'->>'amount')::numeric
                        - COALESCE((o.extra->'refusal_fee'->>'collected')::numeric, 0)
                    ), 0)
                      FROM orders o
                     WHERE o.tenant_id = :t AND o.customer_id = :c
                       AND o.deleted_at IS NULL
                       AND o.extra->'refusal_fee'->>'status' = 'due'
                    """
                ),
                {"t": tenant_id, "c": customer_id},
            )
        ).scalar_one()
        from datetime import UTC, timedelta

        cutoff = datetime.now(UTC) - timedelta(days=180)
        events = [
            {
                "kind": row.kind,
                "order_number": row.order_number,
                "at": row.at.isoformat() if row.at else None,
            }
            for row in rows
        ]
        recent = sum(1 for row in rows if row.at is not None and row.at >= cutoff)
        return {
            "full": sum(1 for row in rows if row.kind == "full"),
            "partial": sum(1 for row in rows if row.kind == "partial"),
            "total": len(rows),
            "recent_180d": recent,
            "last_at": events[0]["at"] if events else None,
            "fee_due": str(fee_due or 0),
            "warn": recent >= 1,
            "strong_warn": recent >= 2,
            "events": events[:10],
        }

    @staticmethod
    async def summary_stats(session: AsyncSession, tenant_id: UUID) -> dict:
        """Whole-book headline numbers for the customers page (B-04).

        Computed in SQL over every live customer of the tenant — the page
        used to sum the first 150 loaded rows and label the result a total,
        and a search silently re-based the "totals" on the search subset.
        These aggregates never depend on the loaded page or the search box.
        Money leaves as ``str(Decimal)`` like every other money field.
        """
        row = (
            await session.execute(
                select(
                    func.count(Customer.id),
                    func.count(Customer.id).filter(Customer.is_blocked.is_(False)),
                    func.count(Customer.id).filter(Customer.is_blocked.is_(True)),
                    func.count(Customer.id).filter(
                        Customer.lifetime_value >= VIP_LIFETIME_VALUE_THRESHOLD
                    ),
                    func.count(Customer.id).filter(
                        and_(Customer.phone.is_not(None), Customer.phone != "")
                    ),
                    func.coalesce(func.sum(Customer.lifetime_value), 0),
                ).where(
                    Customer.tenant_id == tenant_id,
                    Customer.deleted_at.is_(None),
                    Customer.merged_into_customer_id.is_(None),
                    text(f"NOT {walk_in_sql()}"),
                )
            )
        ).one()
        total, active, blocked, vip, has_phone, total_ltv = row
        actual = actual_purchase_sql("o")
        live_person = f"c.merged_into_customer_id IS NULL AND NOT {walk_in_sql('c')}"
        (
            archived_count,
            debtors_count,
            overdue_count,
            loyal_count,
            at_risk_count,
            lapsed_count,
            deposits_count,
            due_7_count,
        ) = (
            await session.execute(
                text(
                    f"""
                    WITH purchase_agg AS (
                      SELECT o.customer_id, count(*) AS n,
                             max(o.created_at) AS last_at
                        FROM orders o
                        JOIN customers c ON c.id = o.customer_id
                         AND c.tenant_id = :t AND c.deleted_at IS NULL
                         AND {live_person}
                       WHERE o.tenant_id = :t AND {actual}
                       GROUP BY o.customer_id
                    )
                    SELECT
                      (SELECT count(*) FROM customers c WHERE c.tenant_id = :t
                         AND c.deleted_at IS NOT NULL
                         AND c.merged_into_customer_id IS NULL) AS archived,
                      (SELECT count(*) FROM (
                         SELECT 1 FROM customer_ledger l
                         JOIN customers c ON c.id = l.customer_id
                          AND c.tenant_id = :t AND c.deleted_at IS NULL
                          AND {live_person}
                         WHERE l.tenant_id = :t
                         GROUP BY l.customer_id HAVING sum(l.amount) > 0) d) AS debtors,
                      (SELECT count(DISTINCT i.customer_id) FROM customer_installments i
                         JOIN customers c ON c.id = i.customer_id
                          AND c.tenant_id = :t AND c.deleted_at IS NULL
                          AND {live_person}
                         WHERE i.tenant_id = :t AND NOT i.cancelled
                           AND i.paid_amount < i.amount
                           AND i.due_date < {_CAIRO_TODAY}) AS overdue,
                      -- One grouped pass over actual purchases for all
                      -- three recency segments (was 7 correlated
                      -- count/max subqueries per customer).
                      (SELECT count(*) FILTER (
                           WHERE n >= 3 AND last_at >= now() - interval '90 days')
                         FROM purchase_agg) AS loyal,
                      (SELECT count(*) FILTER (
                           WHERE n >= 2
                             AND last_at < now() - interval '45 days'
                             AND last_at >= now() - interval '120 days')
                         FROM purchase_agg) AS at_risk,
                      (SELECT count(*) FILTER (
                           WHERE n >= 1 AND last_at < now() - interval '120 days')
                         FROM purchase_agg) AS lapsed,
                      (SELECT count(*) FROM (
                         SELECT 1 FROM customer_ledger l
                         JOIN customers c ON c.id = l.customer_id
                          AND c.tenant_id = :t AND c.deleted_at IS NULL
                          AND {live_person}
                         WHERE l.tenant_id = :t
                         GROUP BY l.customer_id HAVING sum(l.amount) < 0) d) AS deposits,
                      (SELECT count(DISTINCT i.customer_id) FROM customer_installments i
                         JOIN customers c ON c.id = i.customer_id
                          AND c.tenant_id = :t AND c.deleted_at IS NULL
                          AND {live_person}
                         WHERE i.tenant_id = :t AND NOT i.cancelled
                           AND i.paid_amount < i.amount
                           AND i.due_date >= {_CAIRO_TODAY}
                           AND i.due_date <= {_CAIRO_TODAY} + 7) AS due_7_days
                    """
                ),
                {"t": tenant_id},
            )
        ).one()
        avg_ltv = (total_ltv / total) if total else total_ltv
        return {
            "total": int(total or 0),
            "active": int(active or 0),
            "blocked": int(blocked or 0),
            "vip": int(vip or 0),
            "has_phone": int(has_phone or 0),
            "total_lifetime_value": str(total_ltv),
            "average_lifetime_value": str(avg_ltv),
            "vip_threshold": str(VIP_LIFETIME_VALUE_THRESHOLD),
            "archived": int(archived_count or 0),
            "debtors": int(debtors_count or 0),
            "overdue": int(overdue_count or 0),
            "loyal": int(loyal_count or 0),
            "at_risk": int(at_risk_count or 0),
            "lapsed": int(lapsed_count or 0),
            "deposits": int(deposits_count or 0),
            "due_7_days": int(due_7_count or 0),
        }

    @staticmethod
    async def page_extras(
        session: AsyncSession, tenant_id: UUID, customer_ids: list[UUID]
    ) -> dict[UUID, dict]:
        """Row facts for one page of the list, in ONE query.

        The table's balance and nearest-due columns (customers page
        2026-12-24) read the ledger/installments/orders/tags of OTHER
        modules, so — like the segment predicates — this is raw SQL over
        their tables, never an import (boundary ratchet). Balance is the
        ledger sum (the truth; ``balance_after`` is only a cache), signed
        + owes / - deposit. ``overdue_days`` is Cairo-dated.
        """
        if not customer_ids:
            return {}
        rows = (
            (
                await session.execute(
                    text(
                        f"""
                    SELECT c.id,
                      coalesce(led.balance, 0) AS balance,
                      EXISTS (SELECT 1 FROM customer_accounts a
                         WHERE a.tenant_id = :t AND a.customer_id = c.id) AS has_account,
                      due.due_date AS nearest_due_date,
                      due.remaining AS nearest_due_remaining,
                      CASE WHEN due.due_date IS NOT NULL AND due.due_date < {_CAIRO_TODAY}
                           THEN ({_CAIRO_TODAY} - due.due_date) END AS overdue_days,
                      ord.last_purchase_at AS last_purchase_at,
                      coalesce(ord.orders_count, 0) AS orders_count,
                      coalesce((SELECT array_agg(tg.name ORDER BY tg.name)
                         FROM customer_tags ct
                         JOIN tags tg ON tg.id = ct.tag_id AND tg.tenant_id = :t
                         WHERE ct.customer_id = c.id), '{{}}') AS tags,
                      coalesce((SELECT array_agg(sz.label ORDER BY sz.n DESC, sz.label)
                         FROM (SELECT CASE WHEN cat.name IS NULL THEN {_SIZE_OPTION_SQL}
                                           ELSE cat.name || ' · ' || {_SIZE_OPTION_SQL} END
                                      AS label,
                                      sum(kept.n) AS n
                                 FROM (SELECT oi.variant_id AS variant_id,
                                              sum(oi.quantity) AS n
                                         FROM orders o
                                         JOIN order_items oi
                                           ON oi.order_id = o.id AND oi.tenant_id = :t
                                        WHERE o.tenant_id = :t AND o.customer_id = c.id
                                          AND {taken_goods_sql("o")}
                                        GROUP BY oi.variant_id
                                       UNION ALL
                                       SELECT rl.variant_id, -sum(rl.quantity)
                                         FROM pos_return_lines rl
                                         JOIN orders o ON o.id = rl.order_id
                                          AND o.tenant_id = :t
                                        WHERE rl.tenant_id = :t
                                          AND o.customer_id = c.id
                                        GROUP BY rl.variant_id
                                       UNION ALL
                                       SELECT (line->>'variant_id')::uuid,
                                              -sum((line->>'quantity')::int)
                                         FROM orders o,
                                              jsonb_array_elements(
                                                COALESCE(o.extra->'returns', '[]'::jsonb)) rec,
                                              jsonb_array_elements(
                                                COALESCE(rec->'lines', '[]'::jsonb)) line
                                        WHERE o.tenant_id = :t AND o.customer_id = c.id
                                          AND line->>'variant_id' IS NOT NULL
                                        GROUP BY (line->>'variant_id')::uuid) kept
                                 JOIN product_variants pv
                                   ON pv.id = kept.variant_id AND pv.tenant_id = :t
                                 JOIN products prod
                                   ON prod.id = pv.product_id AND prod.tenant_id = :t
                                 LEFT JOIN categories cat
                                   ON cat.id = prod.category_id AND cat.tenant_id = :t
                                WHERE {_SIZE_OPTION_SQL} IS NOT NULL
                                GROUP BY cat.name, {_SIZE_OPTION_SQL}
                               HAVING sum(kept.n) > 0
                                ORDER BY n DESC, label
                                LIMIT 3) sz), '{{}}') AS sizes,
                      CASE
                        WHEN coalesce(ord.orders_count, 0) = 0 THEN 'no_purchase'
                        WHEN ord.orders_count >= 3
                             AND ord.last_purchase_at >= now() - interval '90 days'
                          THEN 'loyal'
                        WHEN ord.orders_count >= 2
                             AND ord.last_purchase_at < now() - interval '45 days'
                             AND ord.last_purchase_at >= now() - interval '120 days'
                          THEN 'at_risk'
                        WHEN ord.last_purchase_at < now() - interval '120 days'
                          THEN 'lapsed'
                        ELSE 'customer' END AS segment_status,
                      (SELECT jsonb_build_object('title', li.title, 'size', li.size,
                                                 'color', li.color)
                         FROM (SELECT oi.title AS title,
                                      {_SIZE_OPTION_SQL} AS size,
                                      {_COLOR_OPTION_SQL} AS color
                                 FROM orders o
                                 JOIN order_items oi ON oi.order_id = o.id
                                  AND oi.tenant_id = :t
                                 LEFT JOIN product_variants pv ON pv.id = oi.variant_id
                                  AND pv.tenant_id = :t
                                WHERE o.tenant_id = :t AND o.customer_id = c.id
                                  AND {taken_goods_sql("o")}
                                ORDER BY o.created_at DESC, oi.id DESC LIMIT 1) li)
                        AS last_item,
                      coalesce((SELECT array_agg(cl.label ORDER BY cl.n DESC, cl.label)
                         FROM (SELECT {_COLOR_OPTION_SQL} AS label,
                                      sum(oi.quantity) AS n
                                 FROM orders o
                                 JOIN order_items oi ON oi.order_id = o.id
                                  AND oi.tenant_id = :t
                                 JOIN product_variants pv ON pv.id = oi.variant_id
                                  AND pv.tenant_id = :t
                                WHERE o.tenant_id = :t AND o.customer_id = c.id
                                  AND {taken_goods_sql("o")}
                                  AND {_COLOR_OPTION_SQL} IS NOT NULL
                                GROUP BY label ORDER BY n DESC, label LIMIT 3) cl), '{{}}')
                        AS colors,
                      coalesce((SELECT array_agg(DISTINCT ci.channel)
                         FROM customer_identities ci
                        WHERE ci.tenant_id = :t AND ci.customer_id = c.id),
                        '{{}}') AS channels
                    FROM customers c
                    -- One grouped pass per fact over the PAGE's ids, not a
                    -- correlated subquery per row (150 rows = 150 ledger
                    -- sums + 300 order scans before; perf majors).
                    LEFT JOIN (
                      SELECT l.customer_id, sum(l.amount) AS balance
                        FROM customer_ledger l
                       WHERE l.tenant_id = :t AND l.customer_id = ANY(:ids)
                       GROUP BY l.customer_id
                    ) led ON led.customer_id = c.id
                    LEFT JOIN (
                      SELECT o.customer_id, max(o.created_at) AS last_purchase_at,
                             count(*) AS orders_count
                        FROM orders o
                       WHERE o.tenant_id = :t AND o.customer_id = ANY(:ids)
                         AND {actual_purchase_sql("o")}
                       GROUP BY o.customer_id
                    ) ord ON ord.customer_id = c.id
                    LEFT JOIN LATERAL (
                      SELECT i.due_date, sum(i.amount - i.paid_amount) AS remaining
                      FROM customer_installments i
                      WHERE i.tenant_id = :t AND i.customer_id = c.id
                        AND NOT i.cancelled AND i.paid_amount < i.amount
                      GROUP BY i.due_date
                      ORDER BY i.due_date
                      LIMIT 1
                    ) due ON true
                    WHERE c.tenant_id = :t AND c.id = ANY(:ids)
                    """
                    ),
                    {"t": tenant_id, "ids": customer_ids},
                )
            )
            .mappings()
            .all()
        )
        return {
            row["id"]: {
                "account_balance": str(row["balance"]),
                "has_account": bool(row["has_account"]),
                "nearest_due_date": row["nearest_due_date"].isoformat()
                if row["nearest_due_date"]
                else None,
                "nearest_due_remaining": str(row["nearest_due_remaining"])
                if row["nearest_due_remaining"] is not None
                else None,
                "overdue_days": int(row["overdue_days"])
                if row["overdue_days"] is not None
                else None,
                "last_purchase_at": row["last_purchase_at"].isoformat()
                if row["last_purchase_at"]
                else None,
                "orders_count": int(row["orders_count"] or 0),
                "tags": list(row["tags"] or []),
                "sizes": list(row["sizes"] or []),
                "colors": list(row["colors"] or []),
                "segment_status": row["segment_status"],
                "last_item": dict(row["last_item"]) if row["last_item"] else None,
                "channels": list(row["channels"] or []),
            }
            for row in rows
        }

    # ------------------------------------------------------------- crud ----

    @staticmethod
    async def create_from_import(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        name: str,
        email: str | None = None,
        phone: str | None = None,
        source: str = "csv_import",
        tags: str | None = None,
        walk_in: bool = False,
    ) -> Customer:
        """Create one customer from a CSV row through the SAME rules (§161/ADR-056).

        The §161 import pipeline hands each validated row here UNCHANGED. This
        is the customers intake, and it is not a bypass: the contact handles are
        canonicalised with ``normalize_phone``/``normalize_email`` and then
        resolved with the very resolver the webhook path uses
        (``_resolve_live_by_contact``), which matches the canonical value AND
        the raw typing because legacy rows still hold what a human typed. So a
        CSV line can never clone a customer that ``update_customer``/
        ``get_or_create_by_identity`` refuse.

        Refusals differ on purpose. A handle that collides with a live customer
        raises ``ConflictError`` — the one exception the pipeline surfaces as a
        visible conflict rather than folding into a generic error. A handle that
        cannot be canonicalised lets ``ContactNormalizationError`` (the project's
        400) propagate: it is refused as that row's error, never stored as a
        fabricated ``+…`` that would poison the uniqueness key.
        """
        canonical_phone = normalize_phone(phone)
        canonical_email = normalize_email(email)

        if phone:
            clash = await CustomerService._resolve_live_by_contact(
                session, tenant_id, Customer.phone, phone_candidates(phone)
            )
            if clash is not None:
                raise ConflictError(
                    f"customer with phone '{canonical_phone}' already exists (id {clash.id})"
                )
        if email:
            clash = await CustomerService._resolve_live_by_contact(
                session, tenant_id, Customer.email, email_candidates(email)
            )
            if clash is not None:
                raise ConflictError(
                    f"customer with email '{canonical_email}' already exists (id {clash.id})"
                )

        # ``source`` is provenance, not a column: it rides ``extra`` so the row
        # records where it came in without inventing a schema for a CSV.
        extra: dict = {"source": source} if source else {}
        if walk_in:
            # Durable marker: the book excludes the bucket by this, not
            # by hoping nobody renames it (legacy rows match by shape).
            extra["walk_in"] = True
        customer = Customer(
            tenant_id=tenant_id,
            name=name,
            phone=canonical_phone,
            email=canonical_email,
            extra=extra,
        )
        try:
            async with session.begin_nested():
                session.add(customer)
                await session.flush()
        except IntegrityError:
            # Lost a phone race with a concurrent write (uq_customers_tenant_phone).
            raise ConflictError(f"customer with phone '{canonical_phone}' already exists") from None

        if tags:
            for tag in (t.strip() for t in tags.split(",")):
                if tag:
                    await CustomerService.add_tag(session, tenant_id, customer.id, tag)
        return customer

    @staticmethod
    async def find_or_create_by_phone(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        phone: str | None,
        name: str | None = None,
        source: str = "pos",
    ) -> tuple[Customer | None, str | None]:
        """The customer a till should book a sale to from a typed phone number.

        Returns ``(customer, problem)``. ``problem`` is a short code when the
        phone could not be used, and the caller decides what to do: a sale is
        never refused over an OPTIONAL phone, but the cashier must be told it
        was not recorded.

        - no phone typed: ``(None, None)``, an ordinary walk-in.
        - an unusable number (``ContactNormalizationError``): ``(None, "invalid_phone")``;
          nothing is stored, so no fabricated ``+..`` reaches the uniqueness key.
        - a live customer already holding it (canonical OR the raw spelling a
          legacy row kept): that customer, never a second one.
        - that customer is blocked: ``(None, "customer_unavailable")``. A blocked
          customer cannot transact, and the till is not told why.
        - otherwise a new customer, named as typed (or by the phone itself when
          the cashier gave no name). A concurrent write that took the number
          first (``uq_customers_tenant_phone``) is re-read, not an error.
        """
        if phone is None or not phone.strip():
            return None, None
        try:
            canonical = normalize_phone(phone)
        except ContactNormalizationError:
            return None, "invalid_phone"

        found = await CustomerService._resolve_live_by_contact(
            session, tenant_id, Customer.phone, phone_candidates(phone)
        )
        if found is None:
            label = (name or "").strip() or canonical
            try:
                found = await CustomerService.create_from_import(
                    session, tenant_id, name=label, phone=phone, source=source
                )
            except ConflictError:
                # Lost a race with a concurrent sale/intake: the row exists now.
                found = await CustomerService._resolve_live_by_contact(
                    session, tenant_id, Customer.phone, phone_candidates(phone)
                )
                if found is None:
                    return None, "customer_unavailable"
        if found.is_blocked:
            return None, "customer_unavailable"
        return found, None

    @staticmethod
    async def find_or_create_by_name(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        name: str | None,
        source: str = "pos",
    ) -> tuple[Customer | None, str | None]:
        """The customer a till should book a sale to from a typed NAME alone.

        UX pass part 2, finding 6: the cashier typed «عميل اختبار UX», sold,
        and the invoice landed on the shared walk-in — the name was a label
        the server discarded, so the return and the sales log showed
        «زبون نقدي» with no trace to the person. A name the cashier bothered
        to type is a booking instruction, the way Shopify POS / Square treat
        it: it creates (or reuses) that customer.

        Duplicate handling is explicit, never a silent merge:
        - exactly one live customer carries the name (trimmed, case-folded):
          that customer — the regular the cashier meant, search pick or not;
        - none: a new name-only customer, source recorded;
        - several: names are not identities, so picking one at random would
          book the sale to a stranger. A new customer is created and the
          caller is told (``name_duplicate_created``) so the cashier learns
          to pick from the list next time;
        - that one customer is blocked: ``(None, "customer_unavailable")``,
          mirroring the phone path — the till is not told why.
        """
        label = (name or "").strip()
        if not label:
            return None, None
        matches = await CustomerService._live_name_matches(session, tenant_id, label)
        if len(matches) == 1:
            found = matches[0]
            if found.is_blocked:
                return None, "customer_unavailable"
            return found, None
        created = await CustomerService.create_from_import(
            session, tenant_id, name=label, source=source
        )
        return created, ("name_duplicate_created" if matches else None)

    @staticmethod
    async def _live_name_matches(
        session: AsyncSession, tenant_id: UUID, label: str
    ) -> list[Customer]:
        """Up to two live customers carrying this exact name (trimmed, case-folded)."""
        return list(
            (
                await session.execute(
                    select(Customer)
                    .where(
                        Customer.tenant_id == tenant_id,
                        func.lower(func.trim(Customer.name)) == label.lower(),
                        Customer.deleted_at.is_(None),
                        Customer.merged_into_customer_id.is_(None),
                    )
                    .order_by(Customer.created_at)
                    .limit(2)
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def peek_till_customer(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        phone: str | None,
        name: str | None,
    ) -> tuple[Customer | None, bool | None]:
        """Who a sale WOULD book to from a typed phone/name, writing nothing.

        The read-only mirror of ``find_or_create_by_phone`` then
        ``find_or_create_by_name``, for the till quote: eligibility (segment
        pins, per-customer limits) must be judged against the same person
        the sale resolves, but a quote runs on every keystroke and must not
        create customers for half-typed names.

        Returns ``(customer, prospective_has_phone)``:

        - an existing live, unblocked customer: ``(customer, None)``;
        - nobody yet, but the sale will create one (a usable new phone, or
          a name with zero/several live matches): ``(None, has_phone)`` —
          whether the created row will carry a phone;
        - identification that fails outright (unusable or blocked phone
          with no usable name, a single blocked name match, nothing typed):
          ``(None, None)`` — the sale falls through to the till's default
          or walk-in customer, and so does the quote.
        """
        if phone and phone.strip():
            try:
                normalize_phone(phone)
            except ContactNormalizationError:
                pass  # unusable: the sale falls through to the typed name
            else:
                found = await CustomerService._resolve_live_by_contact(
                    session, tenant_id, Customer.phone, phone_candidates(phone)
                )
                if found is None:
                    return None, True
                if not found.is_blocked:
                    return found, None
                # Blocked holder: the sale falls through to the typed name.
        label = (name or "").strip()
        if label:
            matches = await CustomerService._live_name_matches(session, tenant_id, label)
            if len(matches) == 1:
                if matches[0].is_blocked:
                    return None, None
                return matches[0], None
            return None, False
        return None, None

    @staticmethod
    async def create_customer(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        name: str,
        phone: str | None = None,
        email: str | None = None,
        locale: str | None = None,
        source: str = "manual",
    ) -> Customer:
        """``POST /customers`` — the merchant registers a customer up front (S-01).

        Until now a customer row could only come into being implicitly, from a
        till sale carrying ``customer_phone``; a shop owner who wanted a regular
        in the book (and a credit account for them) had no route, so
        ``POST /customers`` answered 405 and the UI could not add one.

        This is a HUMAN write and it goes through the very same intake as the
        CSV import: ``create_from_import`` canonicalises the handles, resolves
        a live holder through ``_resolve_live_by_contact`` (canonical AND the
        raw spelling legacy rows kept) and refuses a collision with
        ``ConflictError`` (409) instead of cloning the person. An unparseable
        phone raises ``ContactNormalizationError`` (400) rather than storing a
        fabricated ``+…`` that would poison the uniqueness key.
        """
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValidationError("customer name must not be blank")
        customer = await CustomerService.create_from_import(
            session, tenant_id, name=clean_name, phone=phone, email=email, source=source
        )
        if locale:
            customer.locale = locale
            await session.flush()
        # Gap 10: a newly registered customer rings the owners' bell, in
        # plain Arabic. This door is the manual registration (POST
        # /customers) — the till and the import flows have their own doors
        # (find_or_create_by_phone / create_from_import) and do not notify
        # per row. There is no loyalty module to enrol into yet: a loyalty
        # enrolment has no code path, so it cannot notify either.
        from app.modules.notifications.service import NotificationService

        contact = customer.phone or customer.email or ""
        await NotificationService.notify_roles(
            session,
            tenant_id,
            roles=("owner",),
            kind="new_customer",
            title=f"New customer: {clean_name}",
            title_ar=f"عميل جديد: {clean_name}",
            body=f"New customer {clean_name} was registered.",
            body_ar=(
                f"تم تسجيل عميل جديد: {clean_name}"
                + (f" ({contact})" if contact else "")
                + ". رحّب به في زيارته القادمة."
            ),
            payload={
                "customer_id": str(customer.id),
                "name": clean_name,
                "phone": customer.phone,
                "email": customer.email,
            },
            dedup_key=f"new_customer:{customer.id}",
        )
        return customer

    @staticmethod
    async def find_by_phone(
        session: AsyncSession, tenant_id: UUID, phone: str | None
    ) -> Customer | None:
        """The ONE live customer holding this number, or ``None`` (S-02).

        ``GET /customers/lookup?phone=`` answers with a single row or a 404 —
        never a fuzzy list a client can mis-pick from. Matching goes through
        ``phone_candidates`` (Egyptian ``+20``/``0020``/leading zero, separators
        and spaces), so the spelling a merchant types and the canonical value a
        row stores are the same number. Tombstoned and merged rows never adopt
        an identity (M2), which is why this delegates to the resolver rather
        than querying the column itself.
        """
        if phone is None or not phone.strip():
            return None
        return await CustomerService._resolve_by_phone(session, tenant_id, phone)

    @staticmethod
    async def update_customer(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, **fields: object
    ) -> Customer:
        """Partial update; unknown fields and a taken phone are rejected."""
        allowed = {"name", "phone", "email", "locale", "extra"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValidationError(f"unknown customer fields: {sorted(unknown)}")
        if "name" in fields and fields["name"] is None:
            raise ValidationError("name must not be null")

        # M12: canonicalize BEFORE the session is touched. The phone column is a
        # uniqueness key, so a value this layer cannot canonicalize must never
        # reach it — and the canonical form is what gets stored.
        typed_phone = fields.get("phone")
        if typed_phone is not None:
            fields["phone"] = normalize_phone(typed_phone)
        if fields.get("email") is not None:
            fields["email"] = normalize_email(fields["email"])

        customer = await CustomerService.get(session, tenant_id, customer_id)

        new_phone = fields.get("phone")
        if new_phone is not None and new_phone != customer.phone:
            # Match the canonical value AND the raw spelling, because rows
            # written before this layer still hold whatever was typed.
            duplicate = (
                await session.execute(
                    select(Customer.id).where(
                        Customer.tenant_id == tenant_id,
                        Customer.phone.in_(phone_candidates(typed_phone)),
                        Customer.id != customer_id,
                        Customer.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if duplicate is not None:
                raise ConflictError(f"customer phone '{new_phone}' already exists")

        for key, value in fields.items():
            setattr(customer, key, value)
        await session.flush()
        return customer

    @staticmethod
    async def set_blocked(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, *, blocked: bool
    ) -> Customer:
        """Toggle the ``is_blocked`` flag (blocked customers cannot transact)."""
        customer = await CustomerService.get(session, tenant_id, customer_id)
        customer.is_blocked = blocked
        await session.flush()
        return customer

    @staticmethod
    async def archive(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        *,
        deleted_by: UUID | None = None,
        reason: str | None = None,
    ) -> Customer:
        """Soft-delete via the §143 tombstone columns (never a hard delete)."""
        # get() refuses an already-deleted row, so the tombstone cannot be
        # stamped twice from here.
        customer = await CustomerService.get(session, tenant_id, customer_id)
        customer.deleted_at = _now()
        customer.deleted_by = deleted_by
        customer.deletion_reason = reason
        await session.flush()
        return customer

    @staticmethod
    async def unarchive(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> Customer:
        """Undo an archive: the tombstone is cleared, history untouched.
        A merged-away record stays merged — restoring it would resurrect a
        duplicate the merge already resolved."""
        customer = await CustomerService._fetch(session, tenant_id, customer_id)
        if customer is None:
            raise NotFoundError(f"customer {customer_id} not found")
        if customer.merged_into_customer_id is not None:
            raise ConflictError("هذا العميل مدمج في سجل آخر ولا يمكن استعادته منفصلاً")
        if customer.deleted_at is None:
            raise ConflictError("هذا العميل غير مؤرشف")
        # The phone may have been taken by a live customer while archived.
        if customer.phone:
            clash = (
                await session.execute(
                    select(Customer.id).where(
                        Customer.tenant_id == tenant_id,
                        Customer.phone == customer.phone,
                        Customer.id != customer_id,
                        Customer.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if clash is not None:
                raise ConflictError("رقم الهاتف مسجل الآن لعميل آخر")
        customer.deleted_at = None
        customer.deleted_by = None
        customer.deletion_reason = None
        await session.flush()
        return customer

    # ---------------------------------------------------------- identity ----

    @staticmethod
    async def get_or_create_by_identity(
        session: AsyncSession,
        tenant_id: UUID,
        channel: str,
        external_id: str,
        *,
        name: str | None = None,
        phone: str | None = None,
        email: str | None = None,
        identity_extra: dict | None = None,
    ) -> Customer:
        """Resolve a channel handle to a customer, creating the cheapest match.

        1. an existing (tenant, channel, external_id) identity wins — the
           customer's last_seen_at is touched;
        2. else a customer holding the same phone/email adopts the new identity;
        3. else a fresh customer + identity pair is created.

        Retries once on unique violations so concurrent webhook deliveries
        converge on the same customer instead of failing.
        """
        # M12: resolve AND store on the canonical form, so one human writing one
        # handle three ways is still one customer.
        canonical_phone = _canonical_or_raw(phone, normalize_phone)
        canonical_email = _canonical_or_raw(email, normalize_email)

        for _attempt in range(_RESOLVE_ATTEMPTS):
            customer = await CustomerService._resolve_by_identity(
                session, tenant_id, channel, external_id
            )
            if customer is not None:
                # Hold the live row FOR UPDATE (resolving a merge redirect):
                # the conversation/message this ingest is about to create
                # must not land on a record a concurrent merge tombstones,
                # and _touch below updates this very row — under FOR SHARE
                # two concurrent ingests for one customer deadlocked on
                # the lock upgrade.
                customer = await CustomerService.lock_live_customer(
                    session, tenant_id, customer.id, for_update=True
                )
                if identity_extra:
                    # What the channel says about this handle (a WhatsApp BSUID, a username) lives
                    # on the IDENTITY, not the customer: the same human is a different handle on
                    # every channel, and a phone number may not even exist for a BSUID-only one.
                    identity = await CustomerService.channel_identity(
                        session, tenant_id, customer.id, channel
                    )
                    if identity is not None and identity.external_id == external_id:
                        identity.extra = {**(identity.extra or {}), **identity_extra}
                CustomerService._touch(customer, name)
                return customer

            # The ORIGINAL spellings go in, not the canonical ones: the resolver
            # tries canonical first and then the typed form, which is what a row
            # written before this layer still holds.
            phone_customer = await CustomerService._resolve_by_phone(session, tenant_id, phone)
            contact_customer = phone_customer or await CustomerService._resolve_by_email(
                session, tenant_id, email
            )
            if contact_customer is not None:
                # FOR UPDATE: _touch updates this row (see above).
                contact_customer = await CustomerService.lock_live_customer(
                    session, tenant_id, contact_customer.id, for_update=True
                )
                try:
                    async with session.begin_nested():
                        session.add(
                            CustomerIdentity(
                                tenant_id=tenant_id,
                                customer_id=contact_customer.id,
                                channel=channel,
                                external_id=external_id,
                                extra=dict(identity_extra or {}),
                            )
                        )
                        await session.flush()
                except IntegrityError:
                    continue  # identity appeared concurrently — re-resolve
                CustomerService._touch(contact_customer, name)
                return contact_customer

            try:
                async with session.begin_nested():
                    customer = Customer(
                        tenant_id=tenant_id,
                        name=name or canonical_phone or "",
                        phone=canonical_phone,
                        email=canonical_email,
                    )
                    session.add(customer)
                    await session.flush()
                    session.add(
                        CustomerIdentity(
                            tenant_id=tenant_id,
                            customer_id=customer.id,
                            channel=channel,
                            external_id=external_id,
                            extra=dict(identity_extra or {}),
                        )
                    )
                    await session.flush()
            except IntegrityError:
                continue  # phone/identity race — re-resolve
            return customer

        raise ConflictError(
            f"could not resolve identity {channel}:{external_id} after {_RESOLVE_ATTEMPTS} attempts"
        )

    @staticmethod
    async def channel_identity(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, channel: str
    ) -> CustomerIdentity | None:
        """The customer's identity row on one channel, or None. Never crosses tenants."""
        return (
            await session.execute(
                select(CustomerIdentity).where(
                    CustomerIdentity.tenant_id == tenant_id,
                    CustomerIdentity.customer_id == customer_id,
                    CustomerIdentity.channel == channel,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def get_for_tenant(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID
    ) -> Customer | None:
        """The customer when it is this tenant's, else None (no raise: the caller decides)."""
        customer = await session.get(Customer, customer_id)
        return customer if customer is not None and customer.tenant_id == tenant_id else None

    @staticmethod
    async def find_by_identity(
        session: AsyncSession, tenant_id: UUID, channel: str, external_id: str
    ) -> Customer | None:
        """Find a live customer holding this channel identity, or None."""
        return await CustomerService._resolve_by_identity(session, tenant_id, channel, external_id)

    @staticmethod
    async def find_by_bsuid_alias(
        session: AsyncSession, tenant_id: UUID, bsuid: str
    ) -> Customer | None:
        """The customer whose WhatsApp identity carries this BSUID as its alias.

        A phone-keyed identity records the BSUID in ``extra``; events that
        name only the BSUID (a marketing stop) must still find that person
        instead of splitting them into a second customer.
        """
        customer_id = (
            await session.execute(
                select(CustomerIdentity.customer_id).where(
                    CustomerIdentity.tenant_id == tenant_id,
                    CustomerIdentity.channel == "whatsapp",
                    CustomerIdentity.extra["bsuid"].astext == bsuid,
                )
            )
        ).scalar_one_or_none()
        if customer_id is None:
            return None
        return await CustomerService.get_for_tenant(session, tenant_id, customer_id)

    @staticmethod
    async def _resolve_by_identity(
        session: AsyncSession, tenant_id: UUID, channel: str, external_id: str
    ) -> Customer | None:
        identity = (
            await session.execute(
                select(CustomerIdentity).where(
                    CustomerIdentity.tenant_id == tenant_id,
                    CustomerIdentity.channel == channel,
                    CustomerIdentity.external_id == external_id,
                )
            )
        ).scalar_one_or_none()
        if identity is None:
            return None
        # get() raises for a tombstone: an erased person is never resurrected by
        # the next inbound message on their old handle.
        return await CustomerService.get(session, tenant_id, identity.customer_id)

    @staticmethod
    async def _resolve_live_by_contact(
        session: AsyncSession, tenant_id: UUID, column, candidates: list[str]
    ) -> Customer | None:
        """First live customer holding one of ``candidates``, canonical first.

        One-at-a-time rather than IN(...): legacy rows can hold two spellings of
        the same handle, and the canonical one must win. A dead row never adopts
        a new identity (M2 again — this query does not go through get()).
        """
        for candidate in candidates:
            customer = (
                await session.execute(
                    select(Customer).where(
                        Customer.tenant_id == tenant_id,
                        column == candidate,
                        Customer.deleted_at.is_(None),
                        Customer.merged_into_customer_id.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if customer is not None:
                return customer
        return None

    @staticmethod
    async def _resolve_by_phone(
        session: AsyncSession, tenant_id: UUID, phone: str | None
    ) -> Customer | None:
        if not phone:
            return None
        return await CustomerService._resolve_live_by_contact(
            session, tenant_id, Customer.phone, phone_candidates(phone)
        )

    @staticmethod
    async def _resolve_by_email(
        session: AsyncSession, tenant_id: UUID, email: str | None
    ) -> Customer | None:
        if not email:
            return None
        return await CustomerService._resolve_live_by_contact(
            session, tenant_id, Customer.email, email_candidates(email)
        )

    @staticmethod
    def _touch(customer: Customer, name: str | None) -> None:
        """Mark the customer as seen; backfill a name only while it is empty."""
        customer.last_seen_at = _now()
        if name and not (customer.name or "").strip():
            customer.name = name

    # -------------------------------------------------------- tags/notes ----

    @staticmethod
    async def list_tags(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> list[Tag]:
        """Tags currently linked to a customer (empty when none)."""
        await CustomerService.get(session, tenant_id, customer_id)
        rows = (
            (
                await session.execute(
                    select(Tag)
                    .join(customer_tags, customer_tags.c.tag_id == Tag.id)
                    .where(
                        customer_tags.c.customer_id == customer_id,
                        Tag.tenant_id == tenant_id,
                    )
                    .order_by(Tag.name.asc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def add_tag(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, tag_name: str
    ) -> Tag:
        """Link a tag to a customer; the tag row is created on first use."""
        customer_id = (await CustomerService.lock_live_customer(session, tenant_id, customer_id)).id
        tag_name = tag_name.strip()
        if not tag_name:
            raise ValueError("tag name must not be empty")

        tag = (
            await session.execute(
                select(Tag).where(Tag.tenant_id == tenant_id, Tag.name == tag_name)
            )
        ).scalar_one_or_none()
        if tag is None:
            # Race-safe create: another request may tag concurrently.
            await session.execute(
                pg_insert(Tag)
                .values(tenant_id=tenant_id, name=tag_name)
                .on_conflict_do_nothing(index_elements=["tenant_id", "name"])
            )
            tag = (
                await session.execute(
                    select(Tag).where(Tag.tenant_id == tenant_id, Tag.name == tag_name)
                )
            ).scalar_one()

        link = (
            await session.execute(
                select(customer_tags.c.tag_id).where(
                    customer_tags.c.customer_id == customer_id,
                    customer_tags.c.tag_id == tag.id,
                )
            )
        ).first()
        if link is None:
            await session.execute(
                customer_tags.insert().values(customer_id=customer_id, tag_id=tag.id)
            )
        return tag

    @staticmethod
    async def remove_tag(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, tag_name: str
    ) -> None:
        """Unlink a tag; a missing tag or link is a no-op."""
        await CustomerService.get(session, tenant_id, customer_id)
        await session.execute(
            delete(customer_tags).where(
                customer_tags.c.customer_id == customer_id,
                customer_tags.c.tag_id.in_(
                    select(Tag.id).where(Tag.tenant_id == tenant_id, Tag.name == tag_name)
                ),
            )
        )

    @staticmethod
    async def add_note(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        author_user_id: UUID | None,
        body: str,
    ) -> Note:
        # A note written while the record merges lands on the survivor,
        # never on the tombstone (lock_live_customer blocks on the merge,
        # then follows its redirect).
        customer_id = (await CustomerService.lock_live_customer(session, tenant_id, customer_id)).id
        note = Note(
            tenant_id=tenant_id,
            customer_id=customer_id,
            author_user_id=author_user_id,
            body=body,
        )
        session.add(note)
        await session.flush()
        return note

    @staticmethod
    async def list_notes(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> list[Note]:
        """Notes for a customer, newest first."""
        await CustomerService.get(session, tenant_id, customer_id)
        rows = (
            (
                await session.execute(
                    select(Note)
                    .where(
                        Note.tenant_id == tenant_id,
                        Note.customer_id == customer_id,
                    )
                    .order_by(Note.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def list_identities(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID
    ) -> list[CustomerIdentity]:
        """Channel handles mapped to a customer."""
        await CustomerService.get(session, tenant_id, customer_id)
        rows = (
            (
                await session.execute(
                    select(CustomerIdentity)
                    .where(
                        CustomerIdentity.tenant_id == tenant_id,
                        CustomerIdentity.customer_id == customer_id,
                    )
                    .order_by(CustomerIdentity.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def list_addresses(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID
    ) -> list[Address]:
        """Delivery addresses on file for a customer."""
        await CustomerService.get(session, tenant_id, customer_id)
        rows = (
            (
                await session.execute(
                    select(Address)
                    .where(
                        Address.tenant_id == tenant_id,
                        Address.customer_id == customer_id,
                    )
                    .order_by(Address.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def add_address(session, tenant_id, customer_id, **fields) -> Address:
        customer = await CustomerService.lock_live_customer(session, tenant_id, customer_id)
        if fields.get("is_default"):
            for other in await CustomerService.list_addresses(session, tenant_id, customer.id):
                other.is_default = False
        address = Address(tenant_id=tenant_id, customer_id=customer.id, **fields)
        session.add(address)
        await session.flush()
        return address

    @staticmethod
    async def update_address(session, tenant_id, customer_id, address_id, **fields) -> Address:
        await CustomerService.get(session, tenant_id, customer_id)
        address = (
            await session.execute(
                select(Address).where(
                    Address.tenant_id == tenant_id,
                    Address.customer_id == customer_id,
                    Address.id == address_id,
                )
            )
        ).scalar_one_or_none()
        if address is None:
            raise NotFoundError("العنوان غير موجود")
        if fields.get("is_default"):
            for other in await CustomerService.list_addresses(session, tenant_id, customer_id):
                if other.id != address_id:
                    other.is_default = False
        for key, value in fields.items():
            setattr(address, key, value)
        await session.flush()
        return address

    @staticmethod
    async def delete_address(session, tenant_id, customer_id, address_id) -> None:
        await CustomerService.get(session, tenant_id, customer_id)
        result = await session.execute(
            delete(Address).where(
                Address.tenant_id == tenant_id,
                Address.customer_id == customer_id,
                Address.id == address_id,
            )
        )
        if result.rowcount == 0:
            raise NotFoundError("العنوان غير موجود")
        await session.flush()

    @staticmethod
    async def update_profile(session, tenant_id, customer_id, profile: dict) -> Customer:
        """Apparel clienteling facts (birthday, sizes, preferences) live in
        extra['profile'] — validated by the router schema, merged here so
        other extra keys (source, contact marks) survive."""
        customer = await CustomerService.get(session, tenant_id, customer_id)
        extra = dict(customer.extra or {})
        merged = dict(extra.get("profile") or {})
        for key, value in profile.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value
        extra["profile"] = merged
        customer.extra = extra
        await session.flush()
        return customer

    @staticmethod
    async def list_events(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        *,
        limit: int = 100,
        event_types: list[str] | None = None,
    ) -> list[CustomerEvent]:
        """Read the per-customer event log, newest first (Customer 360 timeline).

        `record_event` has always written here but nothing ever read it back —
        the timeline was write-only. Raises NotFoundError for an unknown
        customer so a 360 request cannot silently return an empty history.
        """
        await CustomerService.get(session, tenant_id, customer_id)
        stmt = select(CustomerEvent).where(
            CustomerEvent.tenant_id == tenant_id,
            CustomerEvent.customer_id == customer_id,
        )
        if event_types:
            stmt = stmt.where(CustomerEvent.event_type.in_(event_types))
        rows = (
            (
                await session.execute(
                    stmt.order_by(CustomerEvent.created_at.desc(), CustomerEvent.id.desc()).limit(
                        limit
                    )
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def record_event(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        event_type: str,
        payload: dict | None = None,
    ) -> CustomerEvent:
        """Append to the per-customer event log (channel messages, etc.).

        Through the lock like every child-creation door: an event racing
        a merge lands on the survivor, never on the tombstone, and an
        archived customer is refused in words instead of collecting new
        history nobody will read.
        """
        customer_id = (await CustomerService.lock_live_customer(session, tenant_id, customer_id)).id
        event = CustomerEvent(
            tenant_id=tenant_id,
            customer_id=customer_id,
            event_type=event_type,
            payload=payload or {},
        )
        session.add(event)
        await session.flush()
        return event
