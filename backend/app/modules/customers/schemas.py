"""CUSTOMERS module pydantic contract — request bodies and response models.

Why this file exists (gap-register P8)
--------------------------------------
Every one of the 19 routes in ``router.py`` used to return a bare ``dict`` with
no ``response_model``, so the published OpenAPI document described ``{}`` for
the whole CRM surface: a generated client produced a contract with no fields,
and nothing on the server said what a route owes the caller. ``tests/
test_customers_http_surface.py`` pins the two halves — a model must be attached,
and the DOCUMENT must carry real properties.

Money (§47/ADR-053)
-------------------
``lifetime_value`` and the 360's order/payment aggregates are ``Decimal`` in
Python and cross JSON as ``str(Decimal)`` — the rule the ORDERS router already
ships for ``grand_total``/``amount`` (``"grand_total": str(o.grand_total)``),
and the rule ``tests/test_customer_money_wire.py`` proves for this column. The
payload builders keep doing that stringification; the fields below are typed
``str`` so the contract states it too. They are deliberately NOT ``float`` (a
twelve-figure amount loses its cent) and NOT ``Decimal`` (OpenAPI then says
``number | string``, which tells a client nothing about what actually arrives).

§146 redaction is why the PII columns are nullable
--------------------------------------------------
``_customer_summary`` replaces ``phone``/``email`` with ``None`` for a caller
without ``pii:read``. A model that declared them ``str`` would raise while
serializing a refusal, turning a privacy rule into a 500.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------- request bodies


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=31)
    email: str | None = Field(default=None, max_length=320)
    locale: str | None = Field(default=None, max_length=15)
    extra: dict | None = None


class CustomerCreate(BaseModel):
    """``POST /customers`` — the merchant adds a customer BEFORE selling to them.

    S-01: the only way a customer row used to come into being was implicitly,
    from a till sale carrying ``customer_phone``. A shop owner who wants to
    register a regular (and open their credit account) first had no route at
    all. The body is deliberately the same vocabulary as ``CustomerUpdate``:
    one create, one edit, one set of names to learn.
    """

    name: str = Field(min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=31)
    email: str | None = Field(default=None, max_length=320)
    locale: str | None = Field(default=None, max_length=15)


class ArchiveBody(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class MergeCandidateDecision(BaseModel):
    decision: Literal["merged", "rejected", "dismissed"]
    # Which side of the pair survives; required reading for "merged" —
    # omitted means customer_a, the review screen always sends it.
    canonical_customer_id: UUID | None = None


class MergeReviewIdentity(BaseModel):
    channel: str
    external_id: str | None = None  # masked (§146) without pii:read


class MergeReviewCustomer(BaseModel):
    id: UUID
    name: str
    phone: str | None = None  # masked (§146) without pii:read
    email: str | None = None
    lifetime_value: str
    created_at: str | None = None
    merged_away: bool = False
    identities: list[MergeReviewIdentity] = []
    conversations_count: int = 0
    orders_count: int = 0


class MergeCandidateOut(BaseModel):
    id: UUID
    match_type: str
    confidence: float
    status: str
    evidence: dict = {}
    created_at: str | None = None
    customer_a: MergeReviewCustomer
    customer_b: MergeReviewCustomer


class MergeCandidateResolved(BaseModel):
    id: UUID
    status: str


class MergeDetectOut(BaseModel):
    detected_pairs: int
    queued: int


class MergeEventOut(BaseModel):
    id: UUID
    canonical_customer_id: UUID
    canonical_name: str | None = None
    merged_away_customer_id: UUID
    merged_away_name: str | None = None
    source: str
    created_at: str | None = None
    undone_at: str | None = None
    reversible: bool = False
    # Money/goods that moved on the survivor after the merge; the undo
    # control warns from these instead of pretending undo un-pays.
    post_merge_payments: int = 0
    post_merge_shipments: int = 0


class MergeUndoOut(BaseModel):
    id: UUID
    canonical_customer_id: UUID
    merged_away_customer_id: UUID
    undone_at: str
    already_undone: bool = False


class TagBody(BaseModel):
    name: str = Field(min_length=1, max_length=63)


class NoteBody(BaseModel):
    body: str = Field(min_length=1)


class IntegrationBody(BaseModel):
    provider: str = Field(max_length=63)
    kind: str = "channel"
    config: dict = {}
    credentials: dict = {}
    status: str = "connected"


class IntegrationConnectBody(BaseModel):
    """Credentials are accepted only by the server-side verifier."""

    # Must stay in lockstep with platform.channel_specs.CONNECTION_SPECS —
    # the drift is pinned by tests/test_channel_connections.py.
    provider: Literal["facebook", "instagram", "messenger", "telegram", "webchat", "whatsapp"]
    credentials: dict[str, str] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)


class IntegrationDisconnectBody(BaseModel):
    """Explicit confirmation for ``POST /integrations/{id}/disconnect``.

    Disconnecting stops the tenant's inbound provider traffic, so the route
    refuses to run on a defaulted body: the caller must send ``confirm: true``.
    """

    confirm: bool = False


class IntegrationVerificationOut(BaseModel):
    id: UUID
    provider: str
    status: str
    credentials_verified: bool
    display_name: str | None = None
    verified_at: str | None = None
    public_key: str | None = None
    message: str | None = None


# -------------------------------------------------------------- list envelopes


class CustomerSummary(BaseModel):
    """The one customer shape the list, the PATCH echo and the merge echo share."""

    id: UUID
    name: str
    phone: str | None = None  # redacted (§146) without pii:read
    email: str | None = None
    # True when phone/email were withheld, so the list says "hidden"
    # instead of claiming the customer has no number.
    pii_redacted: bool = False
    lifetime_value: str = Field(
        description="str(Decimal) (§47/ADR-053) — never parse this as a float."
    )
    is_blocked: bool
    created_at: str | None = None
    # List money columns (customers page 2026-12-24): signed ledger balance
    # (+ owes the shop, - deposit held for them, 0 settled / no account),
    # the nearest open installment due date and what remains on it, plus the
    # row facts the table shows. Money crosses as str(Decimal) like
    # lifetime_value. Defaults keep single-customer echoes valid before the
    # extras query runs; list/lookup/update fill them from the ledger.
    account_balance: str = "0"
    has_account: bool = False
    nearest_due_date: str | None = None
    nearest_due_remaining: str | None = None
    overdue_days: int | None = None
    last_purchase_at: str | None = None
    orders_count: int = 0
    tags: list[str] = []
    # Apparel row facts (HAMED 2026-12-25): the sizes this customer
    # actually buys (top 3 by quantity) and the channels they are
    # known on. Debt/deposit stays off the list surface.
    sizes: list[str] = []
    colors: list[str] = []
    channels: list[str] = []
    # The row's segment badge, decided by the server with the same
    # predicates as the segment chips/summary — the browser used to
    # recompute it and could disagree with the chip that filters to it.
    segment_status: str | None = None
    # Last piece actually taken (title · colour / size), so the list
    # answers "what did they take last" without opening every profile.
    last_item: dict | None = None
    is_archived: bool = False


class CustomerSummaryStats(BaseModel):
    """Whole-book aggregates (B-04) — never sums of the loaded page."""

    total: int
    active: int
    blocked: int
    vip: int
    has_phone: int
    total_lifetime_value: str
    average_lifetime_value: str
    vip_threshold: str
    archived: int = 0
    debtors: int = 0
    overdue: int = 0
    # Chip counts for every segment the page offers — a chip without its
    # count read as "none" next to counted neighbours (DEFECTS #3).
    loyal: int = 0
    at_risk: int = 0
    lapsed: int = 0
    deposits: int = 0
    due_7_days: int = 0


class CustomerList(BaseModel):
    items: list[CustomerSummary]
    next_cursor: str | None = Field(
        default=None,
        description="Opaque keyset position for the requested sort; pass it "
        "back as `cursor` with the same segment/sort/search.",
    )
    summary: CustomerSummaryStats | None = None


class TagOut(BaseModel):
    id: UUID
    name: str
    color: str | None = None


class IdentityOut(BaseModel):
    id: UUID
    channel: str
    # Redacted (§146) without pii:read, like phone/email: the channel is
    # visible, the handle that reaches the person is not.
    external_id: str | None = None
    # Instagram only, filled once the profile was read (None = not known, never a guess).
    username: str | None = None
    verified: bool | None = None
    follower_count: int | None = None
    follows_you: bool | None = None
    you_follow: bool | None = None


class AddressOut(BaseModel):
    id: UUID
    label: str | None = None
    line1: str
    line2: str | None = None
    city: str | None = None
    region: str | None = None
    postal_code: str | None = None
    country: str | None = None
    is_default: bool


class NoteOut(BaseModel):
    id: UUID
    body: str
    author_user_id: UUID | None = None
    created_at: str | None = None


class NoteCreated(BaseModel):
    """The POST echo carries what the write produced, nothing more."""

    id: UUID
    body: str


# -------------------------------------------------------------------- detail


class CustomerDetail(BaseModel):
    id: UUID
    name: str
    phone: str | None = None
    email: str | None = None
    # True when phone/email/identities/addresses/notes were withheld for
    # lack of pii:read (§146) — the client must say "hidden", never
    # "no phone / no address / no notes", and must not echo blanks back.
    pii_redacted: bool = False
    locale: str | None = None
    version: int = Field(description="Row version — the If-Match/ETag token (G-15).")
    lifetime_value: str = Field(description="str(Decimal) (§47).")
    # Ledger balance for the profile's account tab gate: the tab only
    # exists on a real nonzero balance (HAMED 2026-12-25).
    account_balance: str = "0"
    is_blocked: bool
    extra: dict
    deleted_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    tags: list[TagOut]
    identities: list[IdentityOut]
    addresses: list[AddressOut]
    notes: list[NoteOut]


class BlockState(BaseModel):
    id: UUID
    is_blocked: bool


class Archived(BaseModel):
    id: UUID
    deleted_at: str = Field(description="§143 tombstone stamp (soft delete).")


# ------------------------------------------------------------- Customer 360


class Customer360Profile(BaseModel):
    id: UUID
    name: str
    phone: str | None = None
    email: str | None = None
    # See CustomerDetail.pii_redacted.
    pii_redacted: bool = False
    locale: str | None = None
    lifetime_value: str = Field(description="str(Decimal) (§47).")
    # Ledger balance for the profile's account tab gate: the tab only
    # exists on a real nonzero balance (HAMED 2026-12-25).
    account_balance: str = "0"
    is_blocked: bool
    extra: dict
    deleted_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class Customer360Order(BaseModel):
    id: UUID
    # The DISPLAY number: the till receipt number (POS-2026-0001) when the order
    # went through the POS, else the order's own number. The receipt number is
    # what the receipt shows and what the owner searches by; showing the
    # internal ORD- number here gave one order two numbers.
    number: str
    status: str
    currency: str | None = None
    grand_total: str = Field(
        description="str(Decimal) — the ORDERS router ships the same column the same way (§47)."
    )
    channel: str | None = None
    placed_at: str | None = None
    created_at: str | None = None


class Customer360Return(BaseModel):
    """One return on this customer's orders: a POS return receipt
    (``POS-RET-…``) or an order partial-return / exchange record."""

    id: UUID
    number: str
    order_id: UUID
    order_number: str = Field(
        description="Display number of the original order — the till receipt number "
        "when it has one, else the order's own number (same rule as Customer360Order)."
    )
    amount: str = Field(description="str(Decimal) (§47) — what the return refunded.")
    kind: str = "return"
    created_at: str | None = None


class Customer360Conversation(BaseModel):
    """Pass-through of the §137 inbox read model, narrowed to this projection."""

    id: UUID
    channel: str
    status: str
    unread_count: int
    assignee_user_id: UUID | None = None
    last_message_at: str | None = None
    created_at: str | None = None


class Customer360Task(BaseModel):
    id: UUID
    title: str
    status: str
    priority: str | None = None
    source: str | None = None
    assignee_user_id: UUID | None = None
    due_date: str | None = None
    created_at: str | None = None


class Customer360Payments(BaseModel):
    """Money actually collected, refunded and still owed — all amount strings."""

    currency: str
    orders_total: str
    paid_total: str
    refunded_total: str
    net_collected: str
    outstanding: str
    payment_count: int


class Customer360Stats(BaseModel):
    orders_shown: int
    # Every order the customer has, not just the page `_orders` returned: the drawer
    # labels this "Total Orders" and divides lifetime value by it.
    orders_total: int
    # Rows the orders list itself pages over (history incl. cancelled,
    # excl. deleted) — load-older compares against THIS, not the
    # committed count above, or cancelled rows hide older orders.
    orders_history_total: int = 0
    # Same honesty for returns: the page is capped, the count is not, so
    # the drawer can page older returns instead of silently truncating.
    returns_shown: int = 0
    returns_total: int = 0
    conversations_shown: int
    tasks_shown: int
    open_tasks: int
    unread_messages: int
    event_count: int
    # Both money figures are always present: ``_payments`` returns them as
    # ``str(Decimal)`` on every path (a customer with no orders still gets
    # ``"0.00"``), so the stats projection copies them through unchanged. They
    # are typed ``str`` — required, not ``str | None`` — because §47 makes them
    # amounts that must never be read as a float, and a nullable amount would
    # publish ``number | string``-equivalent ``anyOf`` and lose the contract.
    net_collected: str = Field(description="str(Decimal) (§47); '0.00' when nothing collected.")
    outstanding: str = Field(description="str(Decimal) (§47); committed-not-yet-collected.")
    last_order_at: str | None = None
    last_message_at: str | None = None


class TimelineEntry(BaseModel):
    """One row of the merged stream; ``at`` is present by construction.

    Undated rows cannot be ordered, so the projection drops them — a nullable
    ``at`` here would mean a timeline entry the client cannot place.
    """

    kind: str
    at: str
    title: str | None = None
    subtitle: str | None = None
    ref_id: str | None = None
    meta: dict = {}


class CustomerSizeCategory(BaseModel):
    category: str | None = None
    sizes: list[str] = []


class CustomerPreferences(BaseModel):
    """Net kept taste: sizes by category (a shirt M is not a shoe 42),
    returns already subtracted."""

    sizes: list[str] = []
    sizes_by_category: list[CustomerSizeCategory] = []
    colors: list[str] = []


class CustomerExchange(BaseModel):
    at: str | None = None
    order_number: str | None = None
    replacement_number: str | None = None
    amount: str = "0"
    pieces: int = 0


class CustomerLastItem(BaseModel):
    title: str
    size: str | None = None
    color: str | None = None
    quantity: int = 0
    created_at: str | None = None


class CustomerRefusalEvent(BaseModel):
    kind: str  # full | partial
    order_number: str
    at: str | None = None


class CustomerRefusalHistory(BaseModel):
    """COD door refusals (full + partial), one definition shared by
    the profile and inbox create-order. ``warn``/``strong_warn`` are
    the documented default policy: a refusal in 180 days warns, two
    warn strongly, nothing auto-blocks or invents a deposit."""

    full: int = 0
    partial: int = 0
    total: int = 0
    recent_180d: int = 0
    last_at: str | None = None
    fee_due: str = "0"
    warn: bool = False
    strong_warn: bool = False
    events: list[CustomerRefusalEvent] = []


class Customer360(BaseModel):
    customer: Customer360Profile
    tags: list[TagOut]
    identities: list[IdentityOut]
    addresses: list[AddressOut]
    notes: list[NoteOut]
    orders: list[Customer360Order]
    returns: list[Customer360Return]
    conversations: list[Customer360Conversation]
    tasks: list[Customer360Task]
    payments: Customer360Payments
    preferences: CustomerPreferences = CustomerPreferences()
    exchanges: list[CustomerExchange] = []
    exchanges_total: int = 0
    last_items: list[CustomerLastItem] = []
    merge_pending: int = 0
    refusals: CustomerRefusalHistory = CustomerRefusalHistory()
    stats: Customer360Stats
    timeline: list[TimelineEntry]


# ------------------------------------------------- platform routes in this file


class PlatformInvitation(BaseModel):
    id: UUID
    email: str
    role_code: str | None = None
    status: str


class IntegrationOut(BaseModel):
    id: UUID
    provider: str
    kind: str
    status: str
    credentials_verified: bool = False
    display_name: str | None = None
    verified_at: str | None = None
    webhook_status: str
    last_webhook_at: str | None = None
    webhook_url: str | None = None
    # The webchat/Telegram routing identifiers are public by design. Provider
    # credentials and all other configuration stay server-side.
    public_key: str | None = None
    # Page permissions this connection lacks (Facebook and Instagram); non-empty means "connect
    # again".
    missing_scopes: list[str] = []
    # What Meta last answered when this channel's webhook subscription was removed on disconnect:
    # {"state": done|kept|pending|not_needed, "at": ..., "reason"?: ..., "meta"?: {code, ...}}.
    # "pending" means Meta still delivers events and the removal can be retried.
    meta_cleanup: dict | None = None


class ChannelDiagnosticCheck(BaseModel):
    key: str
    status: str  # ok | warning | error | unknown
    summary: str
    action: str | None = None
    detail: dict | None = None


class ChannelDiagnosticsOut(BaseModel):
    """GET /integrations/{id}/diagnostics: one channel's health, as an ordered list of checks."""

    provider: str
    state: str  # the worst check: ok | warning | error | unknown
    webhook_object: str | None = None
    callback_url: str | None = None
    last_webhook_at: str | None = None
    checks: list[ChannelDiagnosticCheck]


class MessengerReconcileOut(BaseModel):
    """POST /integrations/{id}/messenger-reconcile: what Meta lists that we never stored."""

    supported: bool
    reason: str | None = None
    missing_locally: list[str] = []
    stale_locally: list[str] = []
    error: str | None = None
    # The walk reports its own bounds and whether it could prove absence; extra keys are kept.
    model_config = {"extra": "allow"}


class ReconnectCapabilityOut(BaseModel):
    capability: str
    plan: dict


class ReconnectPlanOut(BaseModel):
    """GET /integrations/{id}/reconnect-plan: one Page connection and what to ask Meta for."""

    page_id: str | None = None
    connected: bool
    has_token: bool
    granted_scopes: list[str]
    page_tasks: list[str]
    subscribed_fields: list[str] | None = None
    capabilities: list[ReconnectCapabilityOut]
    states: dict


class WhatsAppRoadmapOut(BaseModel):
    """GET /integrations/{id}/whatsapp-roadmap: the features Meta gates, each with its state."""

    connected: bool
    onboarding_mode: str
    features: list[dict]


class IntegrationUpserted(BaseModel):
    id: UUID
    status: str


class MetaOAuthChoosePageOut(BaseModel):
    """Contract for POST /integrations/meta/oauth/choose-page: which channel was connected,
    as ``<provider>:<display name>`` (the popup shows it back to the owner)."""

    connected: str


class MetaOAuthStartOut(BaseModel):
    """P8 contract for GET /integrations/meta/oauth/start: the ONLY field the
    frontend consumes is the Meta-owned dialog URL it navigates to."""

    authorize_url: str


class AddressBody(BaseModel):
    label: str | None = Field(default=None, max_length=63)
    line1: str = Field(min_length=1, max_length=255)
    line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=127)
    region: str | None = Field(default=None, max_length=127)
    postal_code: str | None = Field(default=None, max_length=31)
    country: str | None = Field(default=None, max_length=2)
    is_default: bool = False


class CustomerProfileBody(BaseModel):
    """Apparel clienteling facts; null clears a field."""

    birthday: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    sizes: list[str] | None = Field(default=None, max_length=12)
    preferences: str | None = Field(default=None, max_length=500)

    @field_validator("birthday")
    @classmethod
    def _birthday_is_a_real_past_date(cls, value: str | None) -> str | None:
        # The pattern alone accepted 9999-99-99 and future birthdays,
        # which then poisoned every age/birthday read downstream.
        if value is None:
            return None
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("birthday must be a real calendar date") from exc
        if parsed > date.today() or parsed.year < 1900:
            raise ValueError("birthday must be a past date")
        return value

    @field_validator("sizes")
    @classmethod
    def _sizes_are_short_labels(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value if item and item.strip()]
        if any(len(item) > 31 for item in cleaned):
            raise ValueError("each size must be at most 31 characters")
        return cleaned


class ImportBody(BaseModel):
    content: str = Field(min_length=1, max_length=2_000_000)
    dry_run: bool = True


class ImportErrorRow(BaseModel):
    line: int
    reason: str


class ImportReport(BaseModel):
    total: int
    created: int
    duplicates: int
    errors: list[ImportErrorRow]
