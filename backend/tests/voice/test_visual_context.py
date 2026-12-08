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
    assert (
        parse_visual_context_frame('{"type": "visual_context", "deck": null, "item_id": null}')
        is None
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"type": "visual_context", "deck": "orders", "item_id": "x"}',
        '{"type": "visual_context", "deck": "products", "item_id": "not-a-uuid"}',
        '{"type": "visual_context", "deck": "reports", "item_id": "profit"}',
        '{"type": "visual_context", "deck": "products"}',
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
    def __init__(self, row):
        self.row = row
        self.params = None

    async def execute(self, _statement, params=None):
        self.params = params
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


async def test_another_shops_card_resolves_to_nothing() -> None:
    text = await resolve_visual_context(
        _FakeSession(None),
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck="products", item_id=PRODUCT_ID),
        permission_codes=set(),
    )
    assert text is None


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
