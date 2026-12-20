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
    kw.setdefault("allowed_channels", None)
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


async def test_order_found_by_pos_receipt_number(db, tenant_ctx):
    from datetime import UTC, datetime
    from decimal import Decimal

    from app.modules.inventory.models import Warehouse
    from app.modules.pos.models import PosReceipt, PosRegister, PosSession

    _customer, order, _conv = await _seed(db, tenant_ctx.tenant_id)
    warehouse = Warehouse(tenant_id=tenant_ctx.tenant_id, name="Main", code="W-SEARCH")
    db.add(warehouse)
    await db.flush()
    register = PosRegister(
        tenant_id=tenant_ctx.tenant_id, name="Till", code="R-SEARCH", warehouse_id=warehouse.id
    )
    db.add(register)
    await db.flush()
    session = PosSession(
        tenant_id=tenant_ctx.tenant_id,
        register_id=register.id,
        status="OPEN",
        opening_float=Decimal("0"),
        opened_at=datetime.now(UTC),
    )
    db.add(session)
    await db.flush()
    db.add(
        PosReceipt(
            tenant_id=tenant_ctx.tenant_id,
            order_id=order.id,
            session_id=session.id,
            number="R-007777",
            kind="sale",
            issued_at=datetime.now(UTC),
        )
    )
    await db.flush()
    for typed in ("R-007777", "r 007777", "٠٠٧٧٧٧"):
        hits = await _search(db, tenant_ctx.tenant_id, typed)
        assert order.id in {h.entity_id for h in hits if h.entity_type == "order"}, typed


async def test_conversation_group_obeys_per_user_channel_access(db, tenant_ctx):
    """B1: a channel disabled for this user is absent from search exactly
    as in the inbox; owner/manager (None) see every channel."""
    from app.modules.platform.models import ChannelUserAccess
    from app.modules.platform.services.channel_access import allowed_providers

    customer, _order, whatsapp = await _seed(db, tenant_ctx.tenant_id)
    instagram = Conversation(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=customer.id,
        channel="instagram",
        status="open",
    )
    db.add(instagram)
    db.add(
        ChannelUserAccess(
            tenant_id=tenant_ctx.tenant_id,
            user_id=tenant_ctx.user.id,
            provider="instagram",
            is_enabled=False,
        )
    )
    await db.flush()

    staff_allowed = await allowed_providers(db, tenant_ctx.tenant_id, tenant_ctx.user.id, "staff")
    assert staff_allowed is not None and "instagram" not in staff_allowed
    hits = await _search(
        db,
        tenant_ctx.tenant_id,
        "حقيبه",
        permission_codes=frozenset({"conversations:read", "pii:read"}),
        allowed_channels=frozenset(staff_allowed),
    )
    conv_ids = {h.entity_id for h in hits if h.entity_type == "conversation"}
    assert whatsapp.id in conv_ids
    assert instagram.id not in conv_ids

    for role in ("owner", "manager"):
        assert await allowed_providers(db, tenant_ctx.tenant_id, tenant_ctx.user.id, role) is None
    hits = await _search(
        db,
        tenant_ctx.tenant_id,
        "حقيبه",
        permission_codes=frozenset({"conversations:read"}),
        allowed_channels=None,
    )
    assert instagram.id in {h.entity_id for h in hits if h.entity_type == "conversation"}
    # No channel visible at all: the group is empty, never unfiltered.
    hits = await _search(
        db,
        tenant_ctx.tenant_id,
        "حقيبه",
        permission_codes=frozenset({"conversations:read"}),
        allowed_channels=frozenset(),
    )
    assert [h for h in hits if h.entity_type == "conversation"] == []


async def test_merged_and_deleted_customers_are_tombstones(db, tenant_ctx):
    """B2: merged-away duplicates surface nowhere; a deleted customer's
    name neither matches nor snippets an order, which stays findable by
    its own number."""
    from datetime import UTC, datetime

    survivor = Customer(tenant_id=tenant_ctx.tenant_id, name="الناجي الوحيد")
    db.add(survivor)
    await db.flush()
    merged = Customer(
        tenant_id=tenant_ctx.tenant_id,
        name="مدمج مختفي",
        merged_into_customer_id=survivor.id,
    )
    deleted = Customer(
        tenant_id=tenant_ctx.tenant_id,
        name="محذوف مختفي",
        deleted_at=datetime.now(UTC),
    )
    db.add_all([merged, deleted])
    await db.flush()
    merged_order = Order(
        tenant_id=tenant_ctx.tenant_id,
        number="ORD-111111",
        customer_id=merged.id,
        status="confirmed",
    )
    deleted_order = Order(
        tenant_id=tenant_ctx.tenant_id,
        number="ORD-222222",
        customer_id=deleted.id,
        status="confirmed",
    )
    merged_conv = Conversation(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=merged.id,
        channel="whatsapp",
        status="open",
    )
    db.add_all([merged_order, deleted_order, merged_conv])
    await db.flush()

    # The merged name finds nothing at all — no customer, order, conversation.
    assert await _search(db, tenant_ctx.tenant_id, "مدمج مختفي") == []
    # The deleted name finds nothing either, order included.
    assert await _search(db, tenant_ctx.tenant_id, "محذوف مختفي") == []
    # But both orders remain findable by number, with no name snippet.
    for number, order in (("111111", merged_order), ("222222", deleted_order)):
        hits = await _search(db, tenant_ctx.tenant_id, number)
        found = [h for h in hits if h.entity_type == "order" and h.entity_id == order.id]
        assert len(found) == 1, number
        assert found[0].snippet is None


async def test_conversation_phone_snippet_needs_pii_read(db, tenant_ctx):
    _customer, _order, conversation = await _seed(db, tenant_ctx.tenant_id)
    without = await _search(
        db,
        tenant_ctx.tenant_id,
        "حقيبه",
        permission_codes=frozenset({"conversations:read"}),
    )
    hit = next(h for h in without if h.entity_id == conversation.id)
    assert hit.snippet == "whatsapp"
    with_pii = await _search(db, tenant_ctx.tenant_id, "حقيبه")
    hit = next(h for h in with_pii if h.entity_id == conversation.id)
    assert "+201012345678" in hit.snippet


async def test_people_names_do_not_bleed_through_product_widening(db, tenant_ctx):
    """N6: «محمود» is not «محمد» (skeleton) and a customer «شنطة» is not
    «حقيبة» (synonym); spelling variants and tokenized AND still work."""
    mahmoud = Customer(tenant_id=tenant_ctx.tenant_id, name="محمود سامي")
    mohamed = Customer(tenant_id=tenant_ctx.tenant_id, name="محمد سامي")
    bag = Customer(tenant_id=tenant_ctx.tenant_id, name="شنطة جلد")
    sara = Customer(tenant_id=tenant_ctx.tenant_id, name="سارة محمد خالد")
    db.add_all([mahmoud, mohamed, bag, sara])
    await db.flush()
    order = Order(
        tenant_id=tenant_ctx.tenant_id,
        number="ORD-333333",
        customer_id=sara.id,
        status="confirmed",
    )
    conversation = Conversation(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=sara.id,
        channel="whatsapp",
        status="open",
    )
    db.add_all([order, conversation])
    await db.flush()

    hits = await _search(db, tenant_ctx.tenant_id, "محمود")
    customer_ids = {h.entity_id for h in hits if h.entity_type == "customer"}
    assert mahmoud.id in customer_ids
    assert mohamed.id not in customer_ids

    hits = await _search(db, tenant_ctx.tenant_id, "حقيبة")
    assert bag.id not in {h.entity_id for h in hits if h.entity_type == "customer"}

    # Whole-phrase name, tokenized AND like the customer arm.
    hits = await _search(db, tenant_ctx.tenant_id, "سارة خالد")
    by_type = {(h.entity_type, h.entity_id) for h in hits}
    assert ("customer", sara.id) in by_type
    assert ("order", order.id) in by_type
    assert ("conversation", conversation.id) in by_type


async def test_punctuation_and_tashkeel_only_terms_search_nothing(db, tenant_ctx):
    await _seed(db, tenant_ctx.tenant_id)
    for typed in ("--", "!!!", "ًٌٍ", "ـ"):
        assert await _search(db, tenant_ctx.tenant_id, typed) == [], typed


async def test_group_truncated_only_when_more_exist(db, tenant_ctx):
    for i in range(2):
        db.add(Customer(tenant_id=tenant_ctx.tenant_id, name=f"مكتمل العدد {i}"))
    await db.flush()
    hits = await _search(db, tenant_ctx.tenant_id, "مكتمل العدد", per_group=2)
    customers = [h for h in hits if h.entity_type == "customer"]
    assert len(customers) == 2
    assert all(h.group_truncated is False for h in customers)

    db.add(Customer(tenant_id=tenant_ctx.tenant_id, name="مكتمل العدد 2"))
    await db.flush()
    hits = await _search(db, tenant_ctx.tenant_id, "مكتمل العدد", per_group=2)
    customers = [h for h in hits if h.entity_type == "customer"]
    assert len(customers) == 2
    assert all(h.group_truncated is True for h in customers)


async def test_router_per_group_is_bounded():
    from app.main import create_app

    document = create_app().openapi()
    params = {
        param["name"]: param["schema"]
        for param in document["paths"]["/api/v1/search"]["get"]["parameters"]
        if param["in"] == "query"
    }
    per_group = params["per_group"]["anyOf"][0]
    assert per_group["minimum"] == 1
    assert per_group["maximum"] == 10
    assert params["q"]["maxLength"] == 200


async def test_router_wires_channel_access_and_entitlement(monkeypatch):
    """B1+N2 at the route: the caller's allowed providers reach the port,
    and a group whose application is not entitled is dropped, not 403ed
    for the whole palette."""
    from types import SimpleNamespace

    from app.core.errors import PermissionDeniedError
    from app.modules.operations.routers import search as search_router_mod

    captured = {}

    class _Port:
        async def search(self, session, tenant_id, q, **kw):
            captured.update(kw)
            return []

    async def _gate(application, ctx):
        if application == "customer.engagement":
            raise PermissionDeniedError("not_entitled")
        return SimpleNamespace(allowed=True)

    async def _allowed(session, tenant_id, user_id, role_code):
        assert role_code == "staff"
        return {"whatsapp"}

    monkeypatch.setattr(search_router_mod, "get_search", lambda: _Port())
    monkeypatch.setattr(search_router_mod, "workspace_gate", _gate)
    monkeypatch.setattr(search_router_mod, "allowed_providers", _allowed)
    ctx = SimpleNamespace(
        session=None,
        tenant_id=uuid.uuid4(),
        user=SimpleNamespace(id=uuid.uuid4()),
        role_code="staff",
        permission_codes=set(ALL_READS),
    )
    assert await search_router_mod.global_search(ctx, q="سارة", per_group=5) == []
    assert captured["allowed_channels"] == frozenset({"whatsapp"})
    assert "customer" not in captured["entity_types"]
    assert {"product", "order", "conversation"} <= set(captured["entity_types"])
    assert captured["permission_codes"] == ALL_READS


async def test_empty_entity_types_searches_nothing():
    """entity_types=[] (no group entitled) must not widen to every group."""
    hits = await get_search().search(
        None,
        uuid.uuid4(),
        "سارة",
        entity_types=[],
        permission_codes=ALL_READS,
        allowed_channels=None,
    )
    assert hits == []
