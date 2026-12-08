"""The card the owner is looking at, as context for the assistant's turn.

GPT-Live only listens and speaks; the thinking is the backend assistant turn
(client delegation). A context frame to the voice model itself is refused
without a delegation id (measured against the real gateway — see
``runtime/gpt_live.py``), so the focused card cannot be injected into the
voice model mid-call. It does not need to be: the card is context for the
BRAIN, and the brain is ours.

The browser therefore sends only references — the open deck, the focused
card, the two cards peeking beside it, and the screen state around them
(search text, position, loading/empty/error) — on the audio socket, and
this module resolves them at turn time, tenant-scoped and under the
caller's permissions, into measured facts. Business numbers never come
from the client, a card from another shop resolves to nothing, and a stale
card is re-read fresh on every turn instead of being believed from focus
time. An explicit "no cards on screen" frame is context too: without it
the assistant could keep talking about a deck the owner already closed.

Reads are parameter-bound SQL read models (the ``customers/timeline``
precedent), so voice gains no import coupling to catalog/inventory/expenses/
purchasing/pos.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import text

logger = logging.getLogger(__name__)

DECKS = ("products", "reports", "expenses", "suppliers")

#: Report cards are metrics, not rows: the id is one of these keys and the
#: value is computed here, never sent by the browser.
REPORT_METRICS = ("sales_today", "sales_30d", "invoices_30d", "returns_30d", "pieces_30d")

_REPORT_LABELS = {
    "sales_today": "صافي مبيعات النهاردة",
    "sales_30d": "صافي مبيعات آخر ٣٠ يوم",
    "invoices_30d": "عدد فواتير آخر ٣٠ يوم",
    "returns_30d": "مرتجعات آخر ٣٠ يوم",
    "pieces_30d": "عدد القطع المباعة آخر ٣٠ يوم",
}

#: Money decks follow the same gates the assistant tools enforce
#: (``si_finance``: expenses need ``finance:read``, suppliers need
#: ``purchasing:read``). A caller without the gate gets no context at all —
#: the card may be on their screen, but its facts do not enter the turn.
_DECK_PERMISSION = {"expenses": "finance:read", "suppliers": "purchasing:read"}

_DECK_LABELS = {
    "products": "المنتجات",
    "reports": "التقارير",
    "expenses": "المصروفات",
    "suppliers": "الموردين",
}

#: What the open deck is showing when no card is focused (or alongside one).
_DECK_STATES = ("ready", "loading", "empty", "error")


@dataclass(frozen=True, slots=True)
class VisualContextRef:
    """One screen state, as references only.

    ``closed=True`` is the explicit "no cards on screen" state (deck/item
    both None). A deck with ``item_id=None`` is open but showing no focused
    card — loading, empty, a search with no match, or an error. ``left_id``
    / ``right_id`` are the cards physically peeking on each side of the
    focused one, so «واللي جنبها؟» / «اللي على شمالها؟» have a referent.
    ``query``/``count``/``position`` describe the screen, not the business:
    they are worded as screen state and never as measured facts.
    """

    deck: str | None
    item_id: str | None = None
    left_id: str | None = None
    right_id: str | None = None
    query: str = ""
    count: int | None = None
    position: int | None = None
    state: str = "ready"
    closed: bool = False


def _valid_item_id(deck: str, value: object) -> str | None:
    """One card reference, normalised — or None when it is not one."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if deck == "reports":
        return value if value in REPORT_METRICS else None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def _valid_count(value: object) -> int | None | str:
    """A screen count/position: absent is None, garbage is "invalid"."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return "invalid"
    return value if 0 <= value <= 100_000 else "invalid"


def parse_visual_context_frame(raw: str) -> VisualContextRef | str:
    """Read one ``visual_context`` control frame.

    Returns the screen state as a ref — including the explicit closed
    state (deck/item null) and an open deck with no focused card — or the
    string ``"invalid"`` for anything malformed, which the caller ignores
    rather than guessing at. Older frames carrying only deck + item_id
    still parse: the neighbours/search fields are additive.
    """
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return "invalid"
    if not isinstance(payload, dict) or payload.get("type") != "visual_context":
        return "invalid"
    deck = payload.get("deck")
    item_id = payload.get("item_id")
    left_id = payload.get("left_id")
    right_id = payload.get("right_id")
    if deck is None and item_id is None:
        # Explicit clear. Neighbours without a deck are nonsense, not a clear.
        if left_id is not None or right_id is not None:
            return "invalid"
        return VisualContextRef(deck=None, closed=True)
    if deck not in DECKS:
        return "invalid"
    focused = None
    if item_id is not None:
        focused = _valid_item_id(deck, item_id)
        if focused is None:
            return "invalid"
    neighbours: dict[str, str | None] = {}
    for key, raw_id in (("left_id", left_id), ("right_id", right_id)):
        if raw_id is None:
            neighbours[key] = None
            continue
        # A peek without a focused card, or the focused card peeking at
        # itself, is a frame we do not act on.
        neighbour = _valid_item_id(deck, raw_id)
        if neighbour is None or focused is None or neighbour == focused:
            return "invalid"
        neighbours[key] = neighbour
    if neighbours["left_id"] is not None and neighbours["left_id"] == neighbours["right_id"]:
        return "invalid"
    query = payload.get("query")
    if query is None:
        query = ""
    if not isinstance(query, str) or len(query) > 200:
        return "invalid"
    count = _valid_count(payload.get("count"))
    position = _valid_count(payload.get("position"))
    if count == "invalid" or position == "invalid":
        return "invalid"
    if position is not None and (position < 1 or (count is not None and position > count)):
        return "invalid"
    if focused is not None and count is not None and count < 1:
        return "invalid"
    state = payload.get("state")
    if state is None:
        state = "ready" if focused is not None else "empty"
    if state not in _DECK_STATES:
        return "invalid"
    if focused is not None and state != "ready":
        return "invalid"
    return VisualContextRef(
        deck=deck,
        item_id=focused,
        left_id=neighbours["left_id"],
        right_id=neighbours["right_id"],
        query=" ".join(query.split())[:80],
        count=count,
        position=position,
        state=state,
    )


def _clean(value: object, limit: int = 120) -> str:
    """A shop-written name, made safe to sit inside a context line."""
    text_value = " ".join(str(value or "").split())
    text_value = text_value.replace("[", "(").replace("]", ")")
    return text_value[:limit]


def _money(value: object) -> str:
    return str(Decimal(str(value or 0)).quantize(Decimal("0.01")))


async def resolve_visual_context(
    session,
    *,
    tenant_id: uuid.UUID,
    ref: VisualContextRef | None,
    permission_codes=None,
) -> str | None:
    """The open deck as one measured-facts line for the assistant, or None.

    The line says which deck is open, what the search/position on screen
    is, the focused card's fresh facts, and the two peeking neighbours in
    brief — so «ايه اللي قدامي؟», «اتباع منها قد ايه؟» and «واللي جنبها؟»
    all resolve to what is actually displayed. A closed screen resolves
    to an explicit "no cards" line, never silence the model can fill with
    a deck the owner already shut.

    None means: no screen state was ever sent, or a deck the caller may
    not read (refused before any read). A focused card that is not this
    shop's is reported as unavailable, not invented; a neighbour that is
    not this shop's is simply not claimed.
    """
    if ref is None:
        return None
    if ref.closed or ref.deck is None:
        return (
            "مفيش كروت معروضة قدام صاحب المحل دلوقتي (الكروت مقفولة). "
            "لو سأل «ايه اللي قدامي؟» قوله إن مفيش كروت مفتوحة، "
            "ومتقولش إن في كارت معروض قدامه."
        )
    gate = _DECK_PERMISSION.get(ref.deck)
    if gate and permission_codes is not None and gate not in permission_codes:
        return None
    try:
        resolver = _RESOLVERS[ref.deck]
        parts = [f"كروت {_DECK_LABELS[ref.deck]} مفتوحة قدام صاحب المحل دلوقتي."]
        if ref.query:
            parts.append(f"البحث الحالي في الكروت: «{_clean(ref.query, 80)}».")
        if ref.count is not None and ref.position is not None and ref.item_id is not None:
            parts.append(f"الكارت المركّز هو رقم {ref.position} من {ref.count} كارت ظاهر.")
        elif ref.count is not None and ref.item_id is not None:
            parts.append(f"عدد الكروت الظاهرة {ref.count}.")
        if ref.item_id is None:
            parts.append(
                {
                    "loading": "الكروت لسه بتحمّل، فمفيش كارت مركّز لسه.",
                    "error": "حصلت مشكلة في جلب بيانات الكروت، فمفيش كارت معروض.",
                    "empty": (
                        "البحث ده مفيش له نتائج ظاهرة، فمفيش كارت مركّز."
                        if ref.query
                        else "الـdeck فاضي، فمفيش كارت مركّز."
                    ),
                    "ready": "مفيش كارت مركّز دلوقتي.",
                }[ref.state]
            )
            parts.append("متخترعش كارت مش ظاهر على الشاشة.")
            return " ".join(parts)
        focused = await resolver(session, tenant_id, ref.item_id)
        if focused is None:
            parts.append("الكارت المركّز مش متاح أو مش من منتجات/بيانات المحل ده.")
            parts.append("متخترعش بيانات عنه.")
            return " ".join(parts)
        parts.append(f"الكارت اللي في النص والمركّز عليه: {focused}")
        for side, neighbour_id in (("شمالها", ref.left_id), ("يمينها", ref.right_id)):
            if neighbour_id is None:
                continue
            brief = await resolver(session, tenant_id, neighbour_id, brief=True)
            if brief is not None:
                parts.append(f"والكارت اللي على {side}: {brief}")
        parts.append(
            "لو سأل «ايه اللي قدامي؟» فالمقصود الكروت دي، ولو قال «دي/منها» "
            "فالمقصود الكارت المركّز، ولو قال «اللي جنبها» فالمقصود الكارت "
            "اللي على شمالها أو يمينها حسب ما يقول. متخترعش كارت مش ظاهر."
        )
        return " ".join(parts)
    except Exception:  # noqa: BLE001 — context must never cost the answer
        logger.warning("voice.visual_context_failed deck=%s", ref.deck, exc_info=True)
        return None


async def _product_context(
    session, tenant_id: uuid.UUID, item_id: str, *, brief: bool = False
) -> str | None:
    row = (
        await session.execute(
            text(
                "SELECT p.title AS title, p.status AS status, "
                " (SELECT MIN(v.price) FROM product_variants v "
                "   WHERE v.product_id = p.id AND v.tenant_id = p.tenant_id "
                "     AND v.is_active) AS price_min, "
                " (SELECT MAX(v.price) FROM product_variants v "
                "   WHERE v.product_id = p.id AND v.tenant_id = p.tenant_id "
                "     AND v.is_active) AS price_max, "
                " (SELECT COUNT(*) FROM product_variants v "
                "   WHERE v.product_id = p.id AND v.tenant_id = p.tenant_id "
                "     AND v.is_active) AS variants, "
                " COALESCE((SELECT SUM(GREATEST(b.on_hand - COALESCE(b.quarantined, 0) "
                "     - b.reserved, 0)) FROM inventory_balances b "
                "   JOIN product_variants v ON v.id = b.variant_id "
                "     AND v.tenant_id = b.tenant_id "
                "   WHERE v.product_id = p.id AND b.tenant_id = p.tenant_id), 0) AS stock, "
                " COALESCE((SELECT SUM(oi.quantity) FROM order_items oi "
                "   JOIN product_variants v ON v.id = oi.variant_id "
                "     AND v.tenant_id = oi.tenant_id "
                "   JOIN orders o ON o.id = oi.order_id AND o.tenant_id = oi.tenant_id "
                "   WHERE v.product_id = p.id AND oi.tenant_id = p.tenant_id "
                "     AND o.status != 'cancelled'), 0) AS sold_total, "
                " COALESCE((SELECT SUM(oi.quantity) FROM order_items oi "
                "   JOIN product_variants v ON v.id = oi.variant_id "
                "     AND v.tenant_id = oi.tenant_id "
                "   JOIN orders o ON o.id = oi.order_id AND o.tenant_id = oi.tenant_id "
                "   WHERE v.product_id = p.id AND oi.tenant_id = p.tenant_id "
                "     AND o.status != 'cancelled' "
                "     AND o.created_at >= now() - interval '30 days'), 0) AS sold_30d "
                "FROM products p WHERE p.id = :item_id AND p.tenant_id = :tenant_id"
            ),
            {"item_id": item_id, "tenant_id": str(tenant_id)},
        )
    ).first()
    if row is None:
        return None
    price = (
        _money(row.price_min)
        if row.price_min == row.price_max
        else f"{_money(row.price_min)} إلى {_money(row.price_max)}"
    )
    if brief:
        return (
            f"«{_clean(row.title)}»، سعره {price}، المتاح منه {int(row.stock or 0)} قطعة، "
            f"اتباع منه {int(row.sold_30d or 0)} قطعة في آخر ٣٠ يوم."
        )
    return (
        f"المنتج المعروض قدام صاحب المحل دلوقتي: «{_clean(row.title)}» "
        f"(معرّفه {item_id})، سعره {price}، المتاح منه {int(row.stock or 0)} قطعة، "
        f"اتباع منه {int(row.sold_30d or 0)} قطعة في آخر ٣٠ يوم "
        f"و{int(row.sold_total or 0)} قطعة إجمالاً، وعدد مقاساته/ألوانه النشطة "
        f"{int(row.variants or 0)}. لو سأل عن «دي» أو «منها» فالمقصود المنتج ده، "
        "وتقدر تتأكد بأدواتك قبل أي رقم تاني."
    )


async def _expense_context(
    session, tenant_id: uuid.UUID, item_id: str, *, brief: bool = False
) -> str | None:
    row = (
        await session.execute(
            text(
                "SELECT e.number AS number, e.description AS description, "
                " e.amount AS amount, e.expense_date AS expense_date, "
                " e.payment_method AS payment_method, e.status AS status, "
                " c.name AS category "
                "FROM expenses e "
                "JOIN expense_categories c ON c.id = e.category_id "
                "  AND c.tenant_id = e.tenant_id "
                "WHERE e.id = :item_id AND e.tenant_id = :tenant_id"
            ),
            {"item_id": item_id, "tenant_id": str(tenant_id)},
        )
    ).first()
    if row is None:
        return None
    if brief:
        return (
            f"«{_clean(row.description)}»، مبلغه {_money(row.amount)}، "
            f"بنده «{_clean(row.category)}»، تاريخه {row.expense_date}."
        )
    return (
        f"المصروف المعروض قدام صاحب المحل دلوقتي: «{_clean(row.description)}» "
        f"({_clean(row.number, 40)})، مبلغه {_money(row.amount)}، "
        f"بنده «{_clean(row.category)}»، تاريخه {row.expense_date}، "
        f"طريقة دفعه {row.payment_method}، وحالته {row.status}. "
        "لو سأل عن «ده» فالمقصود المصروف ده."
    )


async def _supplier_context(
    session, tenant_id: uuid.UUID, item_id: str, *, brief: bool = False
) -> str | None:
    # The owed formula is the supplier statement's own (received orders minus
    # net payments minus accepted credit returns) — same as the card shows.
    row = (
        await session.execute(
            text(
                "SELECT s.name AS name, s.company AS company, s.city AS city, "
                " s.status AS status, "
                " COALESCE((SELECT SUM(po.total) FROM purchase_orders po "
                "   WHERE po.supplier_id = s.id AND po.tenant_id = s.tenant_id "
                "     AND po.status = 'received'), 0) "
                " - COALESCE((SELECT SUM(CASE WHEN sp.reverses_payment_id IS NULL "
                "     THEN sp.amount ELSE -sp.amount END) FROM supplier_payments sp "
                "   WHERE sp.supplier_id = s.id AND sp.tenant_id = s.tenant_id), 0) "
                " - COALESCE((SELECT SUM(sr.total) FROM supplier_returns sr "
                "   WHERE sr.supplier_id = s.id AND sr.tenant_id = s.tenant_id "
                "     AND sr.status = 'accepted' AND sr.settlement = 'credit'), 0) "
                "   AS owed, "
                " (SELECT COUNT(*) FROM purchase_orders po "
                "   WHERE po.supplier_id = s.id AND po.tenant_id = s.tenant_id "
                "     AND po.status = 'received') AS orders_count "
                "FROM suppliers s WHERE s.id = :item_id AND s.tenant_id = :tenant_id"
            ),
            {"item_id": item_id, "tenant_id": str(tenant_id)},
        )
    ).first()
    if row is None:
        return None
    owed = Decimal(str(row.owed or 0))
    owed_text = f"المستحق له {_money(owed)}" if owed >= 0 else f"هو المدين للمحل بـ{_money(-owed)}"
    company = f"، شركته «{_clean(row.company)}»" if row.company else ""
    if brief:
        return f"«{_clean(row.name)}»{company}، {owed_text}."
    return (
        f"المورد المعروض قدام صاحب المحل دلوقتي: «{_clean(row.name)}»{company}، "
        f"{owed_text}، وعدد طلبات الشراء المستلمة منه {int(row.orders_count or 0)}، "
        f"وحالته {row.status}. لو سأل عن «ده» فالمقصود المورد ده."
    )


async def _report_context(
    session, tenant_id: uuid.UUID, item_id: str, *, brief: bool = False
) -> str | None:
    # Same receipt rules as the sales report: sale receipts, voided orders
    # excluded, returns on the day they happened, shop timezone for "today".
    row = (
        await session.execute(
            text(
                "WITH tz AS (SELECT COALESCE(NULLIF(timezone, ''), 'UTC') AS zone "
                "  FROM tenants WHERE id = :tenant_id), "
                "sales AS (SELECT "
                "  COALESCE(SUM(o.grand_total) FILTER (WHERE "
                "    date(timezone((SELECT zone FROM tz), r.issued_at)) = "
                "    date(timezone((SELECT zone FROM tz), now()))), 0) AS today_net_gross, "
                "  COALESCE(SUM(o.grand_total), 0) AS gross_30d, "
                "  COUNT(*) AS invoices_30d "
                "  FROM pos_receipts r "
                "  JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id "
                "  WHERE r.tenant_id = :tenant_id AND r.kind = 'sale' "
                "    AND o.status != 'cancelled' "
                "    AND r.issued_at >= now() - interval '30 days'), "
                "pieces AS (SELECT COALESCE(SUM(oi.quantity), 0) AS pieces_30d "
                "  FROM pos_receipts r "
                "  JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id "
                "  JOIN order_items oi ON oi.order_id = o.id "
                "    AND oi.tenant_id = r.tenant_id "
                "  WHERE r.tenant_id = :tenant_id AND r.kind = 'sale' "
                "    AND o.status != 'cancelled' "
                "    AND r.issued_at >= now() - interval '30 days'), "
                "returns AS (SELECT "
                "  COALESCE(SUM(rl.refund_total) FILTER (WHERE "
                "    date(timezone((SELECT zone FROM tz), r.issued_at)) = "
                "    date(timezone((SELECT zone FROM tz), now()))), 0) AS today_returns, "
                "  COALESCE(SUM(rl.refund_total), 0) AS returns_30d "
                "  FROM pos_return_lines rl "
                "  JOIN pos_receipts r ON r.id = rl.receipt_id "
                "    AND r.tenant_id = rl.tenant_id "
                "  WHERE rl.tenant_id = :tenant_id "
                "    AND r.issued_at >= now() - interval '30 days') "
                "SELECT sales.today_net_gross, sales.gross_30d, sales.invoices_30d, "
                " pieces.pieces_30d, returns.today_returns, returns.returns_30d "
                "FROM sales, pieces, returns"
            ),
            {"tenant_id": str(tenant_id)},
        )
    ).first()
    if row is None:
        return None
    values = {
        "sales_today": _money(
            Decimal(str(row.today_net_gross or 0)) - Decimal(str(row.today_returns or 0))
        ),
        "sales_30d": _money(Decimal(str(row.gross_30d or 0)) - Decimal(str(row.returns_30d or 0))),
        "invoices_30d": str(int(row.invoices_30d or 0)),
        "returns_30d": _money(row.returns_30d),
        "pieces_30d": str(int(row.pieces_30d or 0)),
    }
    label = _REPORT_LABELS[item_id]
    if brief:
        return f"«{label}» وقيمته {values[item_id]}."
    return (
        f"كارت التقرير المعروض قدام صاحب المحل دلوقتي: «{label}» وقيمته "
        f"{values[item_id]}. لو سأل عن «الرقم ده» فالمقصود الكارت ده، "
        "وتقدر تتأكد بأدواتك قبل أي تفصيل."
    )


_RESOLVERS = {
    "products": _product_context,
    "reports": _report_context,
    "expenses": _expense_context,
    "suppliers": _supplier_context,
}


def match_visual_focus(
    answer: str, candidates: list[tuple[str, str, str]]
) -> VisualContextRef | None:
    """The one named entity an answer is about, for the reverse direction.

    ``candidates`` are (deck, item_id, name). Only an exact name mention of
    exactly one distinct entity focuses a card — two names or none means the
    screen stays where the owner put it. Deterministic, no model guessing.
    """
    if not answer:
        return None
    found: dict[tuple[str, str], str] = {}
    for deck, item_id, name in candidates:
        name = (name or "").strip()
        if len(name) >= 4 and name in answer:
            found[(deck, item_id)] = name
    if len(found) != 1:
        return None
    (deck, item_id), _name = next(iter(found.items()))
    return VisualContextRef(deck=deck, item_id=item_id)


async def find_visual_focus(
    session, *, tenant_id: uuid.UUID, answer: str
) -> VisualContextRef | None:
    """Match an answer against this shop's product/supplier names."""
    if not (answer or "").strip():
        return None
    try:
        rows = (
            await session.execute(
                text(
                    "SELECT 'products' AS deck, id::text AS item_id, title AS name "
                    "FROM products WHERE tenant_id = :tenant_id AND status = 'active' "
                    "UNION ALL "
                    "SELECT 'suppliers', id::text, name FROM suppliers "
                    "WHERE tenant_id = :tenant_id AND status = 'active' "
                    "LIMIT 2000"
                ),
                {"tenant_id": str(tenant_id)},
            )
        ).all()
    except Exception:  # noqa: BLE001 — focusing a card never costs the answer
        logger.warning("voice.visual_focus_match_failed", exc_info=True)
        return None
    return match_visual_focus(answer, [(r.deck, r.item_id, r.name) for r in rows])
