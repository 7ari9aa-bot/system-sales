"""CustomerService — lookup, CRUD, identity resolution, tags, notes, events."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, case, delete, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contact_norm import (
    ContactNormalizationError,
    classify_stored_phone,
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
    _BACKFILL_KEY,
    _ISSUE_MARK_KEYS,
    _ISSUE_RESOLUTIONS,
    _RESOLVE_ATTEMPTS,
    ISSUE_CANONICAL_COLLISION,
    _canonical_or_raw,
    _contact_flag,
    _now,
    _open_contact_issues,
)

# ONE definition of "top customer" (B-28): net lifetime value at or above this
# amount, in the store currency. The list, the segment filter, the summary
# aggregate and the drawer badge all read this same threshold; the drawer used
# to add "or >= 3 orders", so the same person was VIP in one place and not the
# other. A per-currency threshold is an owner decision (audit D-5) — until then
# the number is stated once, here, instead of copied into three screens.
VIP_LIFETIME_VALUE_THRESHOLD = 1000

CUSTOMER_SEGMENTS = ("all", "vip", "active", "blocked", "has_phone")
CUSTOMER_SORTS = ("newest", "ltv_desc", "name_asc")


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
        stmt = select(Customer).where(
            Customer.tenant_id == tenant_id,
            Customer.deleted_at.is_(None),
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
            patterns = {like_pattern(term)}
            patterns |= {like_pattern(v) for v in phone_search_candidates(term)}
            if national := phone_search_digits(term):
                patterns.add(like_pattern(national))
            patterns |= {like_pattern(v) for v in email_candidates(term)}
            clauses = []
            for column in (Customer.name, Customer.phone, Customer.email):
                clauses.extend(column.ilike(pattern, escape=LIKE_ESCAPE) for pattern in patterns)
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
        elif before_created_at is not None and before_id is not None:
            stmt = stmt.where(
                tuple_(Customer.created_at, Customer.id) < tuple_(before_created_at, before_id)
            )
        if sort == "ltv_desc":
            stmt = stmt.order_by(Customer.lifetime_value.desc(), Customer.id.desc())
        elif sort == "name_asc":
            stmt = stmt.order_by(Customer.name.asc(), Customer.id.asc())
        else:
            stmt = stmt.order_by(Customer.created_at.desc(), Customer.id.desc())
        stmt = stmt.limit(limit).offset(offset)
        return list((await session.execute(stmt)).scalars().all())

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
                )
            )
        ).one()
        total, active, blocked, vip, has_phone, total_ltv = row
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
        }

    @staticmethod
    async def contact_data_quality_report(
        session: AsyncSession, tenant_id: UUID, *, limit: int = 200
    ) -> list[dict]:
        """Rows the M12 backfill could NOT fix, read straight off its marks.

        Migration ``d5a1c7e94b02`` writes two kinds of mark into
        ``customers.extra -> data_quality -> m12_contact_backfill``: a phone
        whose ``+964`` may be the old Iraq default rather than a country code,
        and a pair that would collide on ``uq_customers_tenant_phone``. Both
        need a person — one to say what the number really was, one to decide
        which customer survives — and until now neither was readable anywhere.
        This is the queue behind ``GET /customers/contact-data-issues``.

        Deliberate: the queue comes from the MARKS, not a live re-scan — a row
        the backfill merely rewrote carries a mark with nothing to act on, and
        is dropped here. ``phone_state`` IS re-classified per row, which is what
        makes a human-corrected row visibly corrected instead of quietly wrong.
        Tombstoned and merged-away rows are excluded: a dead row is not a
        quarantined CONTACT any more — resolve refuses it, so the queue must
        not promise it.
        """
        mark = func.jsonb_extract_path(Customer.extra, "data_quality", _BACKFILL_KEY)
        rows = (
            await session.execute(
                select(Customer.id, Customer.name, Customer.phone, Customer.email, Customer.extra)
                .where(
                    Customer.tenant_id == tenant_id,
                    mark.isnot(None),
                    Customer.deleted_at.is_(None),
                    Customer.merged_into_customer_id.is_(None),
                )
                .order_by(Customer.id.asc())
                .limit(limit)
            )
        ).all()
        items: list[dict] = []
        for row in rows:
            flag = _contact_flag(row.extra)
            issues = _open_contact_issues(flag)
            if not issues:
                continue
            items.append(CustomerService._contact_issue_view(row, flag, issues))
        return items

    @staticmethod
    def _contact_issue_view(row, flag: dict, issues: list[str]) -> dict:
        """One queue item — the mark's facts, the raw stored value, and the
        LIVE classification. Never a value the server does not have: keys the
        mark does not carry come back ``None``/empty, and the screen says so."""
        collision = flag.get("phone_collision") or {}
        return {
            "customer_id": str(row.id),
            "name": row.name,
            "phone": row.phone,
            "email": row.email,
            "phone_state": classify_stored_phone(row.phone),
            "issues": issues,
            "legacy_raw": flag.get("legacy_raw"),
            "suspected_phone": flag.get("suspected_phone"),
            "canonical_phone": collision.get("canonical"),
            "peer_customer_ids": collision.get("peer_customer_ids") or [],
        }

    @staticmethod
    async def resolve_contact_issue(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        *,
        issue: str,
        resolution: str,
        phone: str | None = None,
        actor_user_id: UUID | None = None,
    ) -> dict:
        """Clear ONE quarantine mark the operator has actually decided.

        What is safe to automate, and what is not:

        * ``confirm_genuine`` / ``correct`` for a ``+9640`` review mark —
          safe: they change a MARK (and, for ``correct``, the one column the
          operator restates, canonicalized by the same strict rule every human
          write uses and clash-checked against live rows).
        * ``confirm_distinct`` for a collision — safe: it records that two
          rows are two people; each keeps its own spelling.
        * MERGING the colliding pair is NOT offered, deliberately. A merge
          retargets orders, conversations, ledgers and identities onto one
          survivor and tombstones the other — whose lifetime value and
          history survive is a business decision ``IdentityMergeService``
          guards behind explicit human approval (``POST /customers/merge``).
          A mark-clearing endpoint that could trigger it would let a queue
          click decide that, so it refuses instead — and says where the real
          merge lives.

        A row whose issue is not open answers ``ConflictError`` naming the
        server's REAL open issues — an already-resolved row never reports
        success a second time.
        """
        from app.core.audit import write_audit_row

        customer = await CustomerService.get(session, tenant_id, customer_id)
        if issue not in _ISSUE_MARK_KEYS:
            raise ValidationError(
                f"unknown contact issue '{issue}'; openable issues are {sorted(_ISSUE_MARK_KEYS)}"
            )
        open_issues = _open_contact_issues(_contact_flag(customer.extra))
        if issue not in open_issues:
            raise ConflictError(
                f"customer {customer_id} has no open '{issue}' contact issue — "
                f"the server's real state: open issues are "
                f"{open_issues if open_issues else 'none (row is clean)'}"
            )
        allowed = _ISSUE_RESOLUTIONS[issue]
        if resolution not in allowed:
            refusal = ""
            if issue == ISSUE_CANONICAL_COLLISION:
                refusal = (
                    " — a merge moves orders, conversations and ledgers and "
                    "tombstones a customer, which is a human decision owned by "
                    "POST /customers/merge, not by this endpoint"
                )
            raise ValidationError(
                f"resolution '{resolution}' is not offered for '{issue}'; "
                f"allowed: {list(allowed)}{refusal}"
            )

        before_flag = _contact_flag(customer.extra)
        cleared = [k for k in _ISSUE_MARK_KEYS[issue] if k in before_flag]
        after_flag = {k: v for k, v in before_flag.items() if k not in _ISSUE_MARK_KEYS[issue]}

        phone_before = customer.phone
        if resolution == "correct":
            if not phone:
                raise ValidationError(f"resolution 'correct' for '{issue}' requires the real phone")
            canonical = normalize_phone(phone)  # strict, like every human write
            clash = (
                await session.execute(
                    select(Customer.id).where(
                        Customer.tenant_id == tenant_id,
                        Customer.phone.in_(phone_candidates(phone)),
                        Customer.id != customer_id,
                        Customer.deleted_at.is_(None),
                        Customer.merged_into_customer_id.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if clash is not None:
                raise ConflictError(
                    f"customer phone '{canonical}' already belongs to customer {clash}"
                )
            customer.phone = canonical

        # Rebuild extra WHOLESALE: JSONB has no in-place mutation the ORM can
        # see, and the mark is merged additively with any other data_quality
        # keys the row may have gained since.
        extra = dict(customer.extra or {})
        quality = dict(extra.get("data_quality") or {})
        if after_flag:
            quality[_BACKFILL_KEY] = after_flag
        else:
            quality.pop(_BACKFILL_KEY, None)
        if quality:
            extra["data_quality"] = quality
        else:
            extra.pop("data_quality", None)
        customer.extra = extra
        await session.flush()

        await write_audit_row(
            session,
            tenant_id,
            actor_user_id,
            action="customer.contact_issue_resolved",
            resource_type="customer",
            resource_id=str(customer_id),
            before={
                "issue": issue,
                "cleared_keys": cleared,
                "phone_before": phone_before,
            },
            after={
                "resolution": resolution,
                "phone_after": customer.phone,
                "remaining_issues": _open_contact_issues(after_flag),
            },
        )
        return CustomerService._contact_issue_view(
            customer, after_flag, _open_contact_issues(after_flag)
        )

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
