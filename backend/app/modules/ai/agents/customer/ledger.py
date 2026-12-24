"""Fact ledger — the numbers a reply may honestly use (grounding §12).

Facts come ONLY from tool results the run actually executed. Anything else
the model writes is unsourced and the grounding controller will bounce it.

ISO dates are EXCLUDED on purpose: a raw ``2026-10-25`` would leave the
model's "25 أكتوبر" ungrounded. Tools that carry dates (search_catalog's
restock) return a ready phrased label with Western digits instead — see
``_restock_label`` in the customer tools.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_IGNORE_KEY_SUFFIXES = ("_id", "_at", "_url", "_token", "_hash")
_IGNORE_KEYS = frozenset(
    {
        "id",
        "uuid",
        # NOT "sku": `search_catalog` publishes the SKU to the model on
        # purpose, so the model quoting "BW-1" must be grounded. Excluding
        # it made every SKU containing a digit read as an ungrounded numeral
        # and blocked an otherwise correct reply.
        "code",
        "barcode",
        "tracking_number",
        "phone",
        "email",
        "url",
        "image",
        "media_url",
        "image_url",
        # Instructions TO the model, not facts ABOUT the business. A guidance
        # sentence is not quotable data: counted as a fact it would also turn an
        # empty result ("nothing to ground on") into one that grounds strictly.
        "note",
        "hint",
    }
)
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _should_ignore_key(key: str) -> bool:
    k = key.lower()
    if k in _IGNORE_KEYS:
        return True
    return any(k.endswith(suffix) for suffix in _IGNORE_KEY_SUFFIXES)


def _is_id_or_date_string(s: str) -> bool:
    s_clean = s.strip()
    if _UUID_RE.match(s_clean):
        return True
    if _ISO_DATE_RE.match(s_clean):
        return True
    return False


def _walk_scalars(value, out: list[str]) -> None:
    """Collect non-bool scalar leaves representing actual business facts.
    Excludes UUIDs, ISO dates, URLs, and entity ID columns (P1-10)."""
    if isinstance(value, dict):
        for key, child in value.items():
            if _should_ignore_key(str(key)):
                continue
            _walk_scalars(child, out)
    elif isinstance(value, list):
        for child in value:
            _walk_scalars(child, out)
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, (int, float, Decimal)):
        out.append(str(value))
    elif isinstance(value, str):
        if not _is_id_or_date_string(value):
            out.append(value)


_PRICE_KEYS = frozenset({"price", "total", "amount", "unit_price", "compare_at_price"})

_STATUS_WORDS = frozenset({"متوفر", "قليل", "خلص", "هيتجدد"})

# Kind classification for typed grounding: which values a tool returned
# AS price / stock / discount. The flat fact list loses this, and with
# it the difference between «السعر 500 جنيه، متوفر 3 قطع» and the swap.
# Key-shape rules, discount first (discount_total is money AND discount),
# then stock (total_available is stock, not a money total), then price.
_PRICE_KEY_WORDS = (
    "price",
    "total",
    "amount",
    "deposit",
    "fee",
    "balance",
    "revenue",
    "cost",
    "subtotal",
)


def _kinds_for_key(key: str) -> tuple[str, ...]:
    k = key.lower()
    parts = set(k.split("_"))
    if "discount" in parts or k in {"percent_off", "offer_percent"}:
        return ("discount", "price") if parts & {"total", "amount"} else ("discount",)
    if parts & {"matches", "count", "rows"}:
        return ()  # total_matches counts rows; it is neither price nor stock
    if "stock" in parts or "available" in parts or k.endswith("_quantity") or k == "quantity":
        return ("stock",)
    if parts & set(_PRICE_KEY_WORDS):
        return ("price",)
    return ()


def _decimal_or_none(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    if isinstance(value, str):
        try:
            return Decimal(value.strip())
        except InvalidOperation:
            return None
    return None


def _labelled_row(node: dict) -> dict | None:
    """One labelled fact row, or None when the dict is not one.

    A row is a dict carrying a price-like number AND an identity a reply
    could name: variant ``option_values``, a sku, or a title. ``numbers``
    is every numeric leaf the row owns (its price, a restock day count, a
    numeric size); ``price_numbers`` is the subset a swap would borrow.
    Identity strings (sku/barcode) are labels, never owned numbers.
    """
    labels: list[str] = []
    option_values = node.get("option_values")
    if isinstance(option_values, dict):
        labels.extend(str(v) for v in option_values.values() if str(v).strip())
    sku = node.get("sku")
    if isinstance(sku, str) and sku.strip():
        labels.append(sku.strip())
    title = node.get("title") if isinstance(node.get("title"), str) else None
    if not labels and not title:
        return None

    numbers: set[Decimal] = set()
    price_numbers: set[Decimal] = set()
    stock_numbers: set[Decimal] = set()
    discount_numbers: set[Decimal] = set()

    def _collect(value: object, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                if not _should_ignore_key(str(child_key)):
                    _collect(child, str(child_key).lower())
        elif isinstance(value, list):
            for child in value:
                _collect(child, key)
        elif key not in {"sku", "barcode", "code"}:
            number = _decimal_or_none(value)
            if number is not None:
                numbers.add(number)
                if key in _PRICE_KEYS:
                    price_numbers.add(number)
                kinds = _kinds_for_key(key)
                if "stock" in kinds:
                    stock_numbers.add(number)
                if "discount" in kinds:
                    discount_numbers.add(number)
                if "price" in kinds:
                    price_numbers.add(number)

    _collect(node)
    if not price_numbers:
        return None
    status = None
    availability = node.get("availability")
    if isinstance(availability, dict) and availability.get("status") in _STATUS_WORDS:
        status = availability["status"]
    elif node.get("status") in _STATUS_WORDS:
        status = node["status"]
    return {
        "labels": labels,
        "title": title,
        "numbers": numbers,
        "price_numbers": price_numbers,
        "stock_numbers": stock_numbers,
        "discount_numbers": discount_numbers,
        "status": status,
    }


def labelled_facts_from_tool_calls(tool_calls_made: list[dict]) -> list[dict]:
    """The labelled rows behind the flat facts, for variant binding.

    ``facts_from_tool_calls`` flattens every scalar into one list, which
    proves a number EXISTS somewhere in the results but not that it
    belongs to the variant a reply names. These rows keep that binding:
    identity labels + the numbers that row owns + its availability.
    Failed/denied calls contribute nothing, exactly like the flat ledger.
    """
    rows: list[dict] = []
    seen: set[tuple] = set()

    def _walk(node: object) -> None:
        if isinstance(node, dict):
            row = _labelled_row(node)
            if row is not None:
                key = (
                    tuple(sorted(row["labels"])),
                    row["title"],
                    tuple(sorted(row["price_numbers"])),
                    row["status"],
                )
                if key not in seen:
                    seen.add(key)
                    rows.append(row)
            for child in node.values():
                _walk(child)
        elif isinstance(node, list):
            for child in node:
                _walk(child)

    for call in tool_calls_made:
        if call.get("status") != "ok":
            continue
        _walk(call.get("result"))
    return rows


def facts_from_tool_calls(
    tool_calls_made: list[dict],
    *,
    policy_facts: list[str] | None = None,
) -> list[str]:
    """String facts from every OK tool result of this run.

    Failed or denied tool calls contribute nothing — their error text must
    never become quotable "data". Money stays the exact Decimal string the
    tools serialized (§47), which is what makes substring matching reliable
    for prices.

    Policy numbers are NOT pre-approved: a policy number is a fact only when
    a tool actually returned it (store info / knowledge search over the
    tenant's own policy) or a caller passes that tenant's verified policy
    numbers in explicitly.
    """
    facts: list[str] = []
    if policy_facts:
        facts.extend(policy_facts)

    for call in tool_calls_made:
        if call.get("status") != "ok":
            continue
        result = call.get("result")
        if isinstance(result, dict):
            _walk_scalars(result, facts)
    return facts


def typed_facts_from_tool_calls(
    tool_calls_made: list[dict],
) -> dict[str, set[Decimal]]:
    """Values grouped by the kind their tool key declares.

    ``{"price": {...}, "stock": {...}, "discount": {...}}`` from every
    OK tool result — the evidence ``check_grounding`` needs to refuse a
    price/stock swap or a discount borrowed from the stock count.
    Failed/denied calls contribute nothing, like the flat ledger.
    """
    typed: dict[str, set[Decimal]] = {"price": set(), "stock": set(), "discount": set()}

    def _walk(value: object, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                if not _should_ignore_key(str(child_key)):
                    _walk(child, str(child_key).lower())
        elif isinstance(value, list):
            for child in value:
                _walk(child, key)
        elif key not in {"sku", "barcode", "code"}:
            kinds = _kinds_for_key(key)
            if kinds:
                number = _decimal_or_none(value)
                if number is not None:
                    for kind in kinds:
                        typed[kind].add(number)

    for call in tool_calls_made:
        if call.get("status") != "ok":
            continue
        _walk(call.get("result"))
    return typed
