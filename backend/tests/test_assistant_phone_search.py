"""Person/phone search must find the customer who is actually in the shop.

Live 2026-12-09: «رقم 01012345678 اشترى ايه؟» answered that the number is
not in the shop's records while أحمد محمد with that phone exists. The
stored form is canonical E.164 (``+201012345678``, contact_norm), the
owner types the local form, and every search surface — the assistant's
person/order/chat reads, the customers list, the unified search — must
meet in the middle for Egyptian AND Saudi numbers, in every spelling a
person (or the model) plausibly sends: local, +CC, 00CC, bare CC,
spaces/dashes, Arabic-Indic digits, and a JSON number with the trunk
zero already eaten.
"""

from __future__ import annotations

import pytest

from app.core.search import PostgresSearch
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.agents.sales_intelligence.tools import (
    CustomerLookupArgs,
    _shop_read,
    _si_find_customer,
    _si_find_order,
)
from app.modules.customers.models import Customer
from app.modules.customers.services.customer import CustomerService
from app.modules.orders.models import Order

pytestmark = pytest.mark.usefixtures("db")

OWNER = {"customers:read", "orders:read", "pii:read", "conversations:read"}

EG_FORMS = [
    "01012345678",
    "+201012345678",
    "00201012345678",
    "201012345678",
    "1012345678",
    "0101 234 5678",
    "0101-234-5678",
    "+20 101 234 5678",
    "٠١٠١٢٣٤٥٦٧٨",
    "رقم 01012345678",
]

SA_FORMS = [
    "0512345678",
    "+966512345678",
    "00966512345678",
    "966512345678",
    "512345678",
    "0512 345 678",
    "+966 51 234 5678",
]


async def _customer(db, t, name, phone):
    c = Customer(tenant_id=t, name=name, phone=phone)
    db.add(c)
    await db.flush()
    return c


async def test_every_egyptian_spelling_finds_the_customer(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _customer(db, t, "أحمد محمد", "+201012345678")
    for q in EG_FORMS:
        r = await _si_find_customer(db, t, query=q)
        assert r["status"] == "ok", q
        assert [m["name"] for m in r["matches"]] == ["أحمد محمد"], q


async def test_every_saudi_spelling_finds_the_customer(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _customer(db, t, "سارة العتيبي", "+966512345678")
    for q in SA_FORMS:
        r = await _si_find_customer(db, t, query=q)
        assert r["status"] == "ok", q
        assert [m["name"] for m in r["matches"]] == ["سارة العتيبي"], q


async def test_a_legacy_locally_stored_phone_is_found_by_every_spelling(db, tenant_ctx):
    """Rows written before canonicalisation hold the local spelling verbatim."""
    t = tenant_ctx.tenant_id
    await _customer(db, t, "قديم", "01012345678")
    await _customer(db, t, "قديمة", "0512345678")
    for q in ("01012345678", "+201012345678", "00201012345678"):
        r = await _si_find_customer(db, t, query=q)
        assert [m["name"] for m in r["matches"]] == ["قديم"], q
    for q in ("0512345678", "+966512345678", "00966512345678"):
        r = await _si_find_customer(db, t, query=q)
        assert [m["name"] for m in r["matches"]] == ["قديمة"], q


async def test_the_name_finds_the_customer_in_any_order_or_spelling(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _customer(db, t, "أحمد علي محمد", "+201012345678")
    for q in ("أحمد محمد", "احمد محمد", "محمد أحمد", "أحمد"):
        r = await _si_find_customer(db, t, query=q)
        assert [m["name"] for m in r["matches"]] == ["أحمد علي محمد"], q


async def test_a_customer_with_no_orders_is_reported_as_existing(db, tenant_ctx):
    """«اشترى ايه؟» over a customer who never bought: exists, bought nothing.

    The result must carry that fact plainly — an empty orders list beside a
    match is what the model paraphrased live as "not in the records".
    """
    t = tenant_ctx.tenant_id
    await _customer(db, t, "أحمد محمد", "+201012345678")
    with asking_with(OWNER):
        r = await _shop_read(db, t, view="customer", query="01012345678")
    assert r["status"] == "ok"
    assert r["matches"][0]["order_count"] == 0
    assert any("exists" in note and "no orders" in note for note in r["limitations"])


async def test_order_search_by_phone_surfaces_the_customer_who_never_bought(db, tenant_ctx):
    """The model may pick view=order for «اشترى ايه؟». No order matching must
    not read as "this person is not in the records" when the customer is."""
    t = tenant_ctx.tenant_id
    await _customer(db, t, "أحمد محمد", "+201012345678")
    r = await _si_find_order(db, t, query="01012345678")
    assert r["matches"] == []
    assert [m["name"] for m in r["customer_matches"]] == ["أحمد محمد"]
    assert any("customer exists" in note for note in r["limitations"])


async def test_order_search_by_saudi_phone_finds_the_order(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    c = await _customer(db, t, "سارة العتيبي", "+966512345678")
    db.add(Order(tenant_id=t, number="SA-1", customer_id=c.id, status="confirmed", grand_total=100))
    await db.flush()
    for q in ("0512345678", "+966512345678"):
        r = await _si_find_order(db, t, query=q)
        assert [o["number"] for o in r["matches"]] == ["SA-1"], q


async def test_a_phone_sent_as_a_json_number_still_searches(db, tenant_ctx):
    """Models send phone numbers as JSON numbers; the trunk zero is already
    gone (1012345678). That is an argument-shape fact, not a missing person."""
    args = CustomerLookupArgs(query=1012345678)
    assert args.query == "1012345678"
    t = tenant_ctx.tenant_id
    await _customer(db, t, "أحمد محمد", "+201012345678")
    with asking_with(OWNER):
        r = await _shop_read(db, t, view="customer", query=args.query)
    assert [m["name"] for m in r["matches"]] == ["أحمد محمد"]


async def test_the_customers_list_search_finds_local_spellings(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _customer(db, t, "أحمد محمد", "+201012345678")
    await _customer(db, t, "سارة العتيبي", "+966512345678")
    for q, name in [
        ("01012345678", "أحمد محمد"),
        ("+201012345678", "أحمد محمد"),
        ("0512345678", "سارة العتيبي"),
        ("+966512345678", "سارة العتيبي"),
        ("00966512345678", "سارة العتيبي"),
    ]:
        rows = await CustomerService.list_customers(db, t, search=q)
        assert [c.name for c in rows] == [name], q


async def test_the_unified_search_finds_local_spellings(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _customer(db, t, "أحمد محمد", "+201012345678")
    await _customer(db, t, "سارة العتيبي", "+966512345678")
    for q, name in [
        ("01012345678", "أحمد محمد"),
        ("0512345678", "سارة العتيبي"),
        ("+966512345678", "سارة العتيبي"),
    ]:
        hits = await PostgresSearch().search(
            db,
            t,
            q,
            entity_types=["customer"],
            permission_codes=frozenset({"customers:read"}),
            allowed_channels=frozenset(),
        )
        assert [h.title for h in hits] == [name], q


async def test_phone_search_never_crosses_tenants(db, tenant_ctx, make_tenant):
    from app.core.db import bind_tenant

    t = tenant_ctx.tenant_id
    other = await make_tenant()
    await bind_tenant(db, other.id)
    await _customer(db, other.id, "أحمد محمد", "+201012345678")
    await bind_tenant(db, t)
    r = await _si_find_customer(db, t, query="01012345678")
    assert r["status"] == "no_match"
    assert r["matches"] == []
