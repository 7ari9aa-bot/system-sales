"""Ctrl+K global search: every group, permission-gated, Arabic-tolerant.

The palette surfaces the existing SearchPort; these tests pin what the
header search never had: orders/invoices and conversations as groups,
per-group bounds, and the RBAC window — a caller without an entity's
read permission (the billing-only role above all) gets no hits from
that group, and customer phone/email snippets need pii:read (§146).
"""

from __future__ import annotations

import uuid

import pytest

from app.core.search import get_search
from app.modules.conversations.models import Conversation
from app.modules.customers.models import Customer
from app.modules.inventory import models as _inventory_models  # noqa: F401  (warehouses FK)
from app.modules.orders.models import Order

pytestmark = pytest.mark.asyncio

ALL_READS = frozenset(
    {"products:read", "customers:read", "orders:read", "conversations:read", "pii:read"}
)


async def _seed(db, tenant_id):
    customer = Customer(
        tenant_id=tenant_id,
        name="حقيبة الشتاء",
        phone="+201012345678",
        email="bag@example.com",
    )
    db.add(customer)
    await db.flush()
    order = Order(
        tenant_id=tenant_id,
        number="ORD-002999",
        customer_id=customer.id,
        status="confirmed",
    )
    conversation = Conversation(
        tenant_id=tenant_id,
        customer_id=customer.id,
        channel="whatsapp",
        status="open",
    )
    db.add_all([order, conversation])
    await db.flush()
    return customer, order, conversation


async def _search(db, tenant_id, q, **kw):
    kw.setdefault("permission_codes", ALL_READS)
    return await get_search().search(db, tenant_id, q, **kw)


async def test_customer_name_matches_arabic_spelling_variants(db, tenant_ctx):
    customer, _order, _conv = await _seed(db, tenant_ctx.tenant_id)
    # ة typed as ه, and with tashkeel: the stored «حقيبة» must answer.
    for typed in ("حقيبه", "حَقِيبَة"):
        hits = await _search(db, tenant_ctx.tenant_id, typed)
        assert customer.id in {h.entity_id for h in hits if h.entity_type == "customer"}


async def test_order_found_by_number_with_arabic_indic_digits(db, tenant_ctx):
    _customer, order, _conv = await _seed(db, tenant_ctx.tenant_id)
    hits = await _search(db, tenant_ctx.tenant_id, "٠٠٢٩٩٩")
    orders = [h for h in hits if h.entity_type == "order"]
    assert [h.entity_id for h in orders] == [order.id]
    assert orders[0].title == "ORD-002999"


async def test_order_and_conversation_found_by_customer_name(db, tenant_ctx):
    _customer, order, conversation = await _seed(db, tenant_ctx.tenant_id)
    hits = await _search(db, tenant_ctx.tenant_id, "حقيبه")
    by_type = {(h.entity_type, h.entity_id) for h in hits}
    assert ("order", order.id) in by_type
    assert ("conversation", conversation.id) in by_type
    conv_hit = next(h for h in hits if h.entity_type == "conversation")
    assert conv_hit.snippet.startswith("whatsapp")


async def test_conversation_found_by_local_phone_spelling(db, tenant_ctx):
    _customer, _order, conversation = await _seed(db, tenant_ctx.tenant_id)
    hits = await _search(db, tenant_ctx.tenant_id, "٠١٠١٢٣٤٥٦٧٨")
    assert conversation.id in {h.entity_id for h in hits if h.entity_type == "conversation"}


async def test_groups_answer_only_with_their_read_permission(db, tenant_ctx):
    await _seed(db, tenant_ctx.tenant_id)
    # The billing-only role: no operational read at all.
    assert await _search(db, tenant_ctx.tenant_id, "حقيبه", permission_codes=frozenset()) == []
    # Orders-only: the order answers, customer/conversation do not leak.
    hits = await _search(
        db, tenant_ctx.tenant_id, "حقيبه", permission_codes=frozenset({"orders:read"})
    )
    assert {h.entity_type for h in hits} == {"order"}


async def test_customer_snippet_needs_pii_read(db, tenant_ctx):
    await _seed(db, tenant_ctx.tenant_id)
    without = await _search(
        db, tenant_ctx.tenant_id, "حقيبه", permission_codes=frozenset({"customers:read"})
    )
    assert [h.snippet for h in without if h.entity_type == "customer"] == [None]
    with_pii = await _search(db, tenant_ctx.tenant_id, "حقيبه")
    assert any(
        h.snippet and "bag@example.com" in h.snippet
        for h in with_pii
        if h.entity_type == "customer"
    )


async def test_search_never_crosses_tenants(db, tenant_ctx):
    await _seed(db, tenant_ctx.tenant_id)
    assert await _search(db, uuid.uuid4(), "حقيبه") == []
    assert await _search(db, uuid.uuid4(), "002999") == []


async def test_per_group_bounds_each_group(db, tenant_ctx):
    for i in range(4):
        db.add(Customer(tenant_id=tenant_ctx.tenant_id, name=f"حقيبة رقم {i}"))
    await db.flush()
    hits = await _search(db, tenant_ctx.tenant_id, "حقيبه", per_group=2)
    assert len([h for h in hits if h.entity_type == "customer"]) == 2
    # Without per_group the merged limit still caps the whole list.
    merged = await _search(db, tenant_ctx.tenant_id, "حقيبه", limit=3)
    assert len(merged) <= 3


async def test_deleted_and_merged_rows_never_surface(db, tenant_ctx):
    from datetime import UTC, datetime

    customer, order, conversation = await _seed(db, tenant_ctx.tenant_id)
    order.deleted_at = datetime.now(UTC)
    survivor = Conversation(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=customer.id,
        channel="messenger",
        status="open",
    )
    db.add(survivor)
    await db.flush()
    conversation.merged_into_conversation_id = survivor.id
    await db.flush()
    hits = await _search(db, tenant_ctx.tenant_id, "حقيبه")
    ids = {h.entity_id for h in hits}
    assert order.id not in ids
    assert conversation.id not in ids
    assert customer.id in ids
