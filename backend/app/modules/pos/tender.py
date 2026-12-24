"""Tender rules: how a counter sale is paid, what change is owed, what the drawer should hold.

Pure functions only: no database, no clock, no session. The cashier service resolves the shop's
settings and the sale total, hands them in, and writes whatever this module returns. Keeping the
arithmetic here means it is tested without a database and cannot drift between the sale, the
return and the shift close.

The vocabulary is the closed set of ``PAYMENT_METHODS`` in ``profiles.py``. Cash is the only
method that can be tendered above the amount owed (the customer hands over a 200 note for a
170 sale); every other method is charged exactly what it covers.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.modules.errors import ValidationError

CASH = "cash"
ZERO = Decimal("0.00")


_QUANTUM = Decimal("0.01")


def to_money(value: object, field: str = "amount") -> Decimal:
    """A finite amount rounded half-up to two places, the scale of every MONEY column.

    Mirrors ``orders.money.to_money`` on purpose instead of importing it: this module is pure
    arithmetic and must not add a dependency from ``pos`` on ``orders`` internals. A bad figure
    is a ``ValidationError`` (a 422), never a bare ``ValueError``.
    """
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f"{field} must be a valid number") from None
    if not amount.is_finite():
        raise ValidationError(f"{field} must be a finite number")
    if amount.adjusted() > 20:
        # Quantizing 1e100 raises InvalidOperation, not a ValidationError.
        raise ValidationError(f"{field} is too large")
    return amount.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class TenderLine:
    """One way the customer paid.

    ``amount`` is what this line covers of the sale. ``tendered`` is only for cash: the money
    physically handed over, which may exceed ``amount``. ``reference`` is the approval, RRN or
    transfer number a non-cash line may need.
    """

    method: str
    amount: Decimal
    tendered: Decimal | None = None
    reference: str | None = None


@dataclass(frozen=True, slots=True)
class TenderResult:
    """What a validated set of tender lines means for the till."""

    lines: tuple[TenderLine, ...]
    paid: Decimal
    cash_kept: Decimal
    tendered_cash: Decimal | None
    change: Decimal
    by_method: Mapping[str, Decimal]


def parse_lines(raw: object) -> list[TenderLine]:
    """Turn the request's payment list into ``TenderLine`` values, or refuse it."""
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise ValidationError("payments must be a list")
    lines: list[TenderLine] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ValidationError(f"payments[{index}] must be an object")
        method = str(item.get("method", "")).strip()
        if not method:
            raise ValidationError(f"payments[{index}].method is required")
        amount = to_money(item.get("amount"), f"payments[{index}].amount")
        if amount <= ZERO:
            raise ValidationError(f"payments[{index}].amount must be greater than zero")
        raw_tendered = item.get("tendered")
        tendered = (
            to_money(raw_tendered, f"payments[{index}].tendered")
            if raw_tendered is not None
            else None
        )
        reference = item.get("reference")
        reference = str(reference).strip() if reference is not None else None
        lines.append(TenderLine(method, amount, tendered, reference or None))
    return lines


def settle(
    lines: Iterable[TenderLine],
    *,
    total: Decimal,
    allowed_methods: Iterable[str],
    reference_required: Iterable[str] = (),
    allow_partial: bool = False,
) -> TenderResult:
    """Check a sale's tender lines against the total and the shop's rules.

    Rules:
    * every method must be one the till accepts;
    * only cash may be tendered above the amount it covers, and ``tendered`` can never be less
      than ``amount``;
    * the lines must cover the whole total, unless ``allow_partial`` is set: that is a sale on a
      customer's account, where the caller posts the unpaid rest to the ledger (it may be the
      whole total, with no payment lines at all);
    * the amounts may not exceed the total, because change is a cash matter handled through
      ``tendered``, never a second way to over-collect;
    * a method the shop marked as needing a reference (card approval, transfer number) must carry
      one.
    """
    allowed = set(allowed_methods)
    needs_reference = set(reference_required)
    total = to_money(total, "total")
    chosen = tuple(lines)
    # A zero-total sale (100% discount, gift, free replacement) owes nothing,
    # so it needs no payment line at all; any line sent would over-collect
    # and is refused by the paid > total check below.
    if not chosen and not allow_partial and total > ZERO:
        raise ValidationError("at least one payment line is required")

    paid = ZERO
    cash_amount = ZERO
    cash_tendered = ZERO
    saw_cash = False
    by_method: dict[str, Decimal] = {}
    for line in chosen:
        if line.method not in allowed:
            raise ValidationError(
                f"payment method {line.method!r} is not enabled on this till; "
                f"allowed {sorted(allowed)}"
            )
        if line.method in needs_reference and not line.reference:
            raise ValidationError(f"payment method {line.method!r} needs a reference number")
        if line.method == CASH:
            saw_cash = True
            handed = line.tendered if line.tendered is not None else line.amount
            if handed < line.amount:
                raise ValidationError("cash tendered cannot be less than the amount it covers")
            cash_amount += line.amount
            cash_tendered += handed
        elif line.tendered is not None and line.tendered != line.amount:
            raise ValidationError(f"only cash can be tendered above its amount ({line.method})")
        paid += line.amount
        by_method[line.method] = by_method.get(line.method, ZERO) + line.amount

    if paid > total:
        raise ValidationError(f"payments {paid} exceed the sale total {total}")
    if paid < total and not allow_partial:
        raise ValidationError(f"payments {paid} do not cover the sale total {total}")

    change = to_money(cash_tendered - cash_amount, "change") if saw_cash else ZERO
    return TenderResult(
        lines=chosen,
        paid=to_money(paid, "paid"),
        cash_kept=to_money(cash_amount, "cash_kept"),
        tendered_cash=to_money(cash_tendered, "tendered_cash") if saw_cash else None,
        change=change,
        by_method={m: to_money(v, m) for m, v in by_method.items()},
    )


def expected_drawer_cash(
    *, opening_float: Decimal, movements: Iterable[tuple[str, str, Decimal]]
) -> Decimal:
    """The cash a drawer should hold, computed from its ledger rows.

    ``movements`` are ``(direction, reason, amount)`` rows from ``pos_cash_movements``. The
    figure is never stored by hand: a close is arithmetic over rows, so a missing row shows up
    as a variance instead of being hidden.
    """
    total = to_money(opening_float, "opening_float")
    for direction, _reason, amount in movements:
        value = to_money(amount, "amount")
        if direction == "in":
            total += value
        elif direction == "out":
            total -= value
        else:
            raise ValidationError(f"cash movement direction must be in or out, got {direction!r}")
    return to_money(total, "expected_cash")


def variance(*, counted: Decimal, expected: Decimal) -> Decimal:
    """Counted minus expected: positive is an overage, negative a shortage."""
    return to_money(to_money(counted, "counted") - to_money(expected, "expected"), "variance")


VARIANCE_REASON_MAX = 500


def check_close_variance(
    *,
    variance_amount: Decimal,
    reason: object,
    reason_required: bool,
    approval_threshold: Decimal,
    may_approve: bool,
) -> tuple[str | None, bool]:
    """What a drawer close must carry when the count did not match the expected cash.

    Returns ``(reason_to_store, approved)``. A drawer that matched stores nothing and needs
    nothing. A gap needs its reason (when the owner requires one), and a gap above the owner's
    limit needs a manager. Approval is recorded, never forbidden: the owner is often the only
    cashier, so a manager closing their own shift is the normal case.

    The reason is checked before the approval so the cashier is told the cheaper thing first.
    """
    if variance_amount == 0:
        return None, False
    text = str(reason).strip() if reason is not None else ""
    if reason_required and not text:
        raise ValidationError("the drawer is off: variance_reason is required to close")
    if len(text) > VARIANCE_REASON_MAX:
        raise ValidationError(f"variance_reason must be at most {VARIANCE_REASON_MAX} characters")
    needs_approval = approval_threshold > 0 and abs(variance_amount) > approval_threshold
    if needs_approval and not may_approve:
        # No amounts: the caller is by definition not the approver, and on a blind count
        # "off by X" plus the count they just typed IS the expected figure — they could
        # recount to the target and close clean. The manager sees the gap after approving.
        raise ValidationError(
            "the drawer is off by more than the allowed limit: "
            "manager approval is required to close"
        )
    return (text or None), needs_approval


# ---------------------------------------------------------- denominations ----
#: Egyptian cash in circulation, largest first (CBE notes 200..1, coins
#: 50/25 piastres). Keys are the wire form so JSON round-trips exactly.
EGP_DENOMINATIONS: tuple[str, ...] = (
    "200",
    "100",
    "50",
    "20",
    "10",
    "5",
    "1",
    "0.50",
    "0.25",
)
MAX_DENOMINATION_COUNT = 100_000


def parse_denominations(raw: object) -> tuple[dict[str, int], Decimal] | None:
    """Validate a denomination count ``{face_value: pieces}``.

    Returns ``(clean_counts, total)`` with zero rows dropped, or ``None``
    when no count was sent. A face value outside the EGP set, a fractional
    or negative piece count, or a bool is refused: the count is evidence,
    and a silently reinterpreted row would make the total unprovable.
    The total is derived here, never trusted from the client.
    """
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValidationError("denominations must be an object of {face_value: pieces}")
    counts: dict[str, int] = {}
    total = ZERO
    for face, pieces in raw.items():
        key = str(face).strip()
        # Accept "0.5" for the 50-piastre piece; store the canonical key.
        if key == "0.5":
            key = "0.50"
        if key not in EGP_DENOMINATIONS:
            raise ValidationError(
                f"unknown denomination {face!r}; allowed {list(EGP_DENOMINATIONS)}"
            )
        if isinstance(pieces, bool) or not isinstance(pieces, int):
            raise ValidationError(f"denominations[{key}] must be a whole number of pieces")
        if pieces < 0 or pieces > MAX_DENOMINATION_COUNT:
            raise ValidationError(
                f"denominations[{key}] must be between 0 and {MAX_DENOMINATION_COUNT}"
            )
        if pieces:
            counts[key] = counts.get(key, 0) + pieces
            total += Decimal(key) * pieces
    return counts, to_money(total, "denominations total")


def check_count_matches(
    parsed: tuple[dict[str, int], Decimal] | None, stated: Decimal, field: str
) -> dict[str, int] | None:
    """A denomination count and the typed total must be the same money."""
    if parsed is None:
        return None
    counts, total = parsed
    if total != to_money(stated, field):
        raise ValidationError(
            f"the denomination count totals {total}, not the stated {field} "
            f"{to_money(stated, field)}; recount or correct the total"
        )
    return counts


DEPOSIT_DESTINATIONS = ("safe", "bank", "owner")


def check_close_allocation(
    *,
    counted: Decimal,
    next_float: object = None,
    deposit_amount: object = None,
    deposit_destination: object = None,
) -> tuple[Decimal | None, Decimal | None, str | None]:
    """Where the counted cash goes: float left for tomorrow + amount removed.

    Shopify's close shape. All-or-nothing: sending any part means the whole
    allocation must account for every counted pound — a partial allocation
    leaves cash whose custody nobody recorded. ``deposit_amount`` may be
    omitted and is then derived as counted − next_float.
    """
    if next_float is None and deposit_amount is None and deposit_destination is None:
        return None, None, None
    if next_float is None:
        raise ValidationError("next_float is required when recording a close allocation")
    float_left = to_money(next_float, "next_float")
    if float_left < 0:
        raise ValidationError("next_float must not be negative")
    if float_left > counted:
        raise ValidationError("next_float cannot exceed the counted cash")
    removed = (
        to_money(deposit_amount, "deposit_amount")
        if deposit_amount is not None
        else to_money(counted - float_left, "deposit_amount")
    )
    if removed < 0:
        raise ValidationError("deposit_amount must not be negative")
    if float_left + removed != counted:
        raise ValidationError(
            "next_float + deposit_amount must equal the counted cash "
            f"({counted}); unallocated cash has no recorded custody"
        )
    destination = str(deposit_destination).strip() if deposit_destination else None
    if removed > 0 and destination not in DEPOSIT_DESTINATIONS:
        raise ValidationError(
            f"deposit_destination must be one of {list(DEPOSIT_DESTINATIONS)} "
            "when cash is removed at close"
        )
    if removed == 0:
        destination = None
    return float_left, removed, destination
