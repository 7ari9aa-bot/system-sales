"""Visual assistant context: the card on screen reaches the assistant's turn.

The browser sends only deck + item id; facts are resolved server-side,
tenant-scoped, under the caller's permissions. These tests pin the frame
grammar, the reverse-focus matcher, and the resolver's honesty (another
shop's card, or a deck the caller may not read, resolves to nothing).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.voice.application.visual_context import (
    VisualContextRef,
    match_visual_focus,
    parse_visual_context_frame,
    resolve_visual_context,
)
from app.modules.voice.routers.sessions import control_frame

PRODUCT_ID = str(uuid.uuid4())


def test_a_focus_frame_is_a_reference_not_facts() -> None:
    ref = parse_visual_context_frame(
        f'{{"type": "visual_context", "deck": "products", "item_id": "{PRODUCT_ID}"}}'
    )
    assert ref == VisualContextRef(deck="products", item_id=PRODUCT_ID)
    assert (
        control_frame(
            f'{{"type": "visual_context", "deck": "products", "item_id": "{PRODUCT_ID}"}}'
        )
        == "visual_context"
    )


def test_clearing_the_card_is_explicit() -> None:
    # Closed is a state the assistant hears about, not silence it can fill
    # with a deck the owner already shut.
    assert parse_visual_context_frame(
        '{"type": "visual_context", "deck": null, "item_id": null}'
    ) == VisualContextRef(deck=None, closed=True)


def test_an_open_deck_with_no_focused_card_still_parses() -> None:
    ref = parse_visual_context_frame(
        '{"type": "visual_context", "deck": "products", "item_id": null,'
        ' "query": "قميص", "count": 0, "state": "empty"}'
    )
    assert ref == VisualContextRef(
        deck="products", item_id=None, query="قميص", count=0, state="empty"
    )


def test_the_full_screen_state_parses_neighbours_search_and_position() -> None:
    left, right = str(uuid.uuid4()), str(uuid.uuid4())
    ref = parse_visual_context_frame(
        '{"type": "visual_context", "deck": "products",'
        f' "item_id": "{PRODUCT_ID}", "left_id": "{left}", "right_id": "{right}",'
        ' "query": "كتان", "count": 7, "position": 3, "state": "ready"}'
    )
    assert ref == VisualContextRef(
        deck="products",
        item_id=PRODUCT_ID,
        left_id=left,
        right_id=right,
        query="كتان",
        count=7,
        position=3,
        state="ready",
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"type": "visual_context", "deck": "orders", "item_id": "x"}',
        '{"type": "visual_context", "deck": "products", "item_id": "not-a-uuid"}',
        '{"type": "visual_context", "deck": "reports", "item_id": "profit"}',
        '{"type": "visual_context", "deck": null, "item_id": null, "left_id": "x"}',
        '{"type": "visual_context", "deck": "products", "item_id": null, "left_id": "'
        + PRODUCT_ID
        + '"}',
        '{"type": "visual_context", "deck": "products", "item_id": "'
        + PRODUCT_ID
        + '", "left_id": "'
        + PRODUCT_ID
        + '"}',
        '{"type": "visual_context", "deck": "products", "item_id": "'
        + PRODUCT_ID
        + '", "count": -1}',
        '{"type": "visual_context", "deck": "products", "item_id": "'
        + PRODUCT_ID
        + '", "count": 2, "position": 3}',
        '{"type": "visual_context", "deck": "products", "item_id": "'
        + PRODUCT_ID
        + '", "state": "loading"}',
        '{"type": "visual_context", "deck": "products", "item_id": null, "state": "weird"}',
        "not json",
    ],
)
def test_malformed_visual_frames_are_ignored(text: str) -> None:
    assert parse_visual_context_frame(text) == "invalid"
    assert control_frame(text) is None


def test_report_cards_are_metric_keys() -> None:
    ref = parse_visual_context_frame(
        '{"type": "visual_context", "deck": "reports", "item_id": "sales_today"}'
    )
    assert ref == VisualContextRef(deck="reports", item_id="sales_today")


def test_reverse_focus_needs_exactly_one_named_entity() -> None:
    candidates = [
        ("products", "p1", "قميص كتان أبيض"),
        ("products", "p2", "بنطلون جينز"),
        ("suppliers", "s1", "المتحدة للأحذية"),
    ]
    assert match_visual_focus("قميص كتان أبيض اتباع منه ٥", candidates) == VisualContextRef(
        deck="products", item_id="p1"
    )
    # Two names: the screen stays where the owner put it.
    assert match_visual_focus("قميص كتان أبيض وبنطلون جينز", candidates) is None
    assert match_visual_focus("مفيش أسماء هنا", candidates) is None


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _FakeSession:
    """Rows in call order: one row repeats, a list is consumed in turn."""

    def __init__(self, row):
        self.rows = list(row) if isinstance(row, list) else None
        self.row = row
        self.params = None
        self.calls = []

    async def execute(self, _statement, params=None):
        self.params = params
        self.calls.append(params)
        if self.rows is not None:
            return _FakeResult(self.rows.pop(0) if self.rows else None)
        return _FakeResult(self.row)


async def test_product_context_carries_measured_facts() -> None:
    tenant_id = uuid.uuid4()
    session = _FakeSession(
        SimpleNamespace(
            title="قميص كتان أبيض",
            status="active",
            price_min=Decimal("450"),
            price_max=Decimal("450"),
            variants=4,
            stock=18,
            sold_total=120,
            sold_30d=25,
        )
    )
    text = await resolve_visual_context(
        session,
        tenant_id=tenant_id,
        ref=VisualContextRef(deck="products", item_id=PRODUCT_ID),
        permission_codes={"analytics:read"},
    )
    assert text is not None
    assert "قميص كتان أبيض" in text
    assert "450.00" in text
    assert "18 قطعة" in text
    assert "25 قطعة في آخر ٣٠ يوم" in text
    # Tenant scoping is in the query parameters, never the client's word.
    assert session.params == {"item_id": PRODUCT_ID, "tenant_id": str(tenant_id)}


async def test_another_shops_card_is_unavailable_not_invented() -> None:
    text = await resolve_visual_context(
        _FakeSession(None),
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck="products", item_id=PRODUCT_ID),
        permission_codes=set(),
    )
    assert text is not None
    assert "كروت المنتجات مفتوحة" in text
    assert "مش متاح" in text
    assert "متخترعش" in text


async def test_money_decks_respect_the_tool_gates() -> None:
    session = _FakeSession(SimpleNamespace())
    for deck in ("expenses", "suppliers"):
        text = await resolve_visual_context(
            session,
            tenant_id=uuid.uuid4(),
            ref=VisualContextRef(deck=deck, item_id=PRODUCT_ID),
            permission_codes={"analytics:read"},
        )
        assert text is None, deck
        assert session.params is None  # refused before any read


async def test_supplier_context_says_who_owes_whom() -> None:
    session = _FakeSession(
        SimpleNamespace(
            name="المتحدة للأحذية",
            company=None,
            city="القاهرة",
            status="active",
            owed=Decimal("-500"),
            orders_count=3,
        )
    )
    text = await resolve_visual_context(
        session,
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck="suppliers", item_id=PRODUCT_ID),
        permission_codes={"purchasing:read"},
    )
    assert text is not None
    assert "هو المدين للمحل بـ500.00" in text


def _product_row(title: str, stock: int, sold_30d: int):
    return SimpleNamespace(
        title=title,
        status="active",
        price_min=Decimal("450"),
        price_max=Decimal("450"),
        variants=4,
        stock=stock,
        sold_total=sold_30d * 2,
        sold_30d=sold_30d,
    )


async def test_the_assistant_sees_the_open_deck_neighbours_and_search() -> None:
    left, right = str(uuid.uuid4()), str(uuid.uuid4())
    session = _FakeSession(
        [
            _product_row("قميص كتان أبيض", 4, 25),
            _product_row("بلوزة بيضاء", 9, 3),
            _product_row("بنطلون جينز", 0, 40),
        ]
    )
    text = await resolve_visual_context(
        session,
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(
            deck="products",
            item_id=PRODUCT_ID,
            left_id=left,
            right_id=right,
            query="كتان",
            count=7,
            position=3,
        ),
        permission_codes={"analytics:read"},
    )
    assert text is not None
    # «ايه اللي قدامي؟» — the deck, the search, and where the owner sits.
    assert "كروت المنتجات مفتوحة" in text
    assert "البحث الحالي في الكروت: «كتان»" in text
    assert "رقم 3 من 7" in text
    # «اتباع منها قد ايه؟» — the focused card's measured facts.
    assert "قميص كتان أبيض" in text
    assert "25 قطعة في آخر ٣٠ يوم" in text
    # «واللي جنبها؟» — both peeks, by physical side, with real numbers.
    assert "الكارت اللي على شمالها: «بلوزة بيضاء»" in text
    assert "اتباع منه 3 قطعة في آخر ٣٠ يوم" in text
    assert "الكارت اللي على يمينها: «بنطلون جينز»" in text
    assert "المتاح منه 0 قطعة" in text
    # Every card resolved tenant-scoped, in focus/left/right order.
    assert [call["item_id"] for call in session.calls] == [PRODUCT_ID, left, right]


async def test_a_neighbour_from_another_shop_is_not_claimed() -> None:
    session = _FakeSession([_product_row("قميص كتان أبيض", 4, 25), None])
    text = await resolve_visual_context(
        session,
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck="products", item_id=PRODUCT_ID, left_id=str(uuid.uuid4())),
        permission_codes=set(),
    )
    assert text is not None
    assert "قميص كتان أبيض" in text
    assert "شمالها:" not in text


async def test_open_but_empty_deck_and_closed_screen_are_both_spoken() -> None:
    empty = await resolve_visual_context(
        _FakeSession(None),
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck="products", query="قميص", count=0, state="empty"),
        permission_codes=set(),
    )
    assert empty is not None
    assert "كروت المنتجات مفتوحة" in empty
    assert "مفيش له نتائج" in empty

    loading = await resolve_visual_context(
        _FakeSession(None),
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck="suppliers", state="loading"),
        permission_codes={"purchasing:read"},
    )
    assert loading is not None
    assert "كروت الموردين مفتوحة" in loading
    assert "لسه بتحمّل" in loading

    closed = await resolve_visual_context(
        _FakeSession(None),
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck=None, closed=True),
        permission_codes=set(),
    )
    assert closed is not None
    assert "مفيش كروت معروضة" in closed
    assert "متقولش إن في كارت معروض" in closed

    # No screen state ever sent stays silence — the turn runs as before.
    assert (
        await resolve_visual_context(
            _FakeSession(None), tenant_id=uuid.uuid4(), ref=None, permission_codes=set()
        )
        is None
    )
