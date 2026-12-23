"""TEAM1 round A — agentic grounding / apparel truth regressions.

Each test pins a hole the round-1 review proved against the digit-only
gates and the customer catalog surface:

* a price spelled in Arabic words (خمسمية) walked past both agents'
  number gates, which only ever read digit runs;
* a number that belonged to ANOTHER variant (the black one's price
  quoted for the red one) passed, because presence in the fact list
  was never binding to the labelled row it came from;
* quarantined units counted as available in the customer catalog and
  in vision verification, so held-for-inspection stock read متوفر;
* an Arabic size/colour filter (المقاس: لارج / اللون: الأسود) never
  matched a variant stored as {"size": "L", "color": "black"}, search
  results carried no option_values to tell variants apart, and the
  out-of-stock drop ran AFTER LIMIT, returning short/empty pages.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.modules.ai.agents.customer.grounding import (
    check_grounding,
    check_unsourced_numerals,
)
from app.modules.ai.agents.customer.ledger import (
    facts_from_tool_calls,
    labelled_facts_from_tool_calls,
)
from app.modules.ai.agents.sales_intelligence.response import (
    labelled_item_facts,
    validate_answer,
)
from app.modules.catalog.models import Product, ProductVariant

# ---------------------------------------------------------- spelled numbers --


def test_customer_spelled_price_must_trace_to_a_fact():
    assert check_grounding("سعره خمسمية جنيه", ["300.00"]) is not None
    assert check_grounding("سعره خمسمية جنيه", ["500.00"]) is None
    # Compound: ألف وخمسمية وخمسة وعشرين = 1525.
    assert check_grounding("بألف وخمسمية وخمسة وعشرين جنيه", ["1525.00"]) is None
    assert check_grounding("بألف وخمسمية وخمسة وعشرين جنيه", ["1500.00"]) is not None
    # Egyptian teens/tens: أربعتاشر = 14, تلاتين = 30.
    assert check_grounding("الاسترجاع خلال أربعتاشر يوم", ["30"]) is not None
    assert check_grounding("الاسترجاع خلال أربعتاشر يوم", ["14"]) is None


def test_customer_spelled_number_with_no_tool_is_unsourced():
    assert check_unsourced_numerals("الاسترجاع خلال أربعتاشر يوم", "عايز أرجع") is not None
    # Echoing the customer's own spelled count is not a claim.
    assert check_unsourced_numerals("تمام، تلاتة تيشرت", "عايز تلاتة تيشرت") is None
    assert check_unsourced_numerals("تمام، 3 تيشرت", "عايز تلاتة تيشرت") is None


def test_ambiguous_words_are_not_numbers_by_themselves():
    # مية is water until money/count context makes it 100; واحد is a pronoun.
    assert check_grounding("اشرب مية وارتاح", ["300.00"]) is None
    assert check_grounding("واحد منهم هيعجبك أكيد", ["300.00"]) is None
    assert check_grounding("سعره بمية جنيه", ["300.00"]) is not None
    assert check_grounding("سعره بمية جنيه", ["100.00"]) is None


def test_owner_spelled_number_must_be_measured():
    assert validate_answer("مبيعاتك خمسمية جنيه.", {"300"}, []) != []
    assert validate_answer("مبيعاتك خمسمية جنيه.", {"500"}, []) == []
    # The measured window may be named in words too: آخر تلاتين يوم = 30d.
    assert validate_answer("آخر تلاتين يوم مبيعاتك 500.", {"500"}, [], window_days={"30"}) == []
    assert validate_answer("آخر تلاتين يوم مبيعاتك 500.", {"500"}, [], window_days={"7"}) != []
    # صفر is "none", not a measurement (the customer gate's 0 rule).
    assert validate_answer("مفيش مبيعات، صفر.", set(), []) == []


# ------------------------------------------------------------- variant swap --

_CALLS = [
    {
        "name": "search_catalog",
        "status": "ok",
        "args": {},
        "result": {
            "total_matches": 1,
            "results": [
                {
                    "variant_id": str(uuid.uuid4()),
                    "title": "تيشيرت",
                    "sku": "TEE-RED-L",
                    "price": "500.00",
                    "option_values": {"اللون": "أحمر", "المقاس": "L"},
                    "availability": {"status": "متوفر"},
                },
                {
                    "variant_id": str(uuid.uuid4()),
                    "title": "تيشيرت",
                    "sku": "TEE-BLK-M",
                    "price": "300.00",
                    "option_values": {"اللون": "أسود", "المقاس": "M"},
                    "availability": {"status": "خلص"},
                },
            ],
        },
    }
]


def test_customer_variant_price_swap_is_refused():
    facts = facts_from_tool_calls(_CALLS)
    labelled = labelled_facts_from_tool_calls(_CALLS)
    assert check_grounding("الأحمر بـ500 جنيه", facts, labelled=labelled) is None
    assert check_grounding("الأسود بـ300 جنيه", facts, labelled=labelled) is None
    # 300 is a real fact — for the BLACK one. Quoting it for red is the swap.
    assert check_grounding("الأحمر بـ300 جنيه", facts, labelled=labelled) is not None
    assert check_grounding("الأحمر بتلتمية جنيه", facts, labelled=labelled) is not None
    # A correct two-line listing still passes.
    assert check_grounding("الأحمر بـ500 جنيه\nالأسود بـ300 جنيه", facts, labelled=labelled) is None


def test_customer_variant_availability_swap_is_refused():
    facts = facts_from_tool_calls(_CALLS)
    labelled = labelled_facts_from_tool_calls(_CALLS)
    assert check_grounding("الأحمر متوفر", facts, labelled=labelled) is None
    assert check_grounding("الأسود خلص", facts, labelled=labelled) is None
    assert check_grounding("الأسود متوفر", facts, labelled=labelled) is not None
    assert check_grounding("الأحمر خلص", facts, labelled=labelled) is not None


def test_owner_labelled_item_swap_is_refused():
    evidence = {
        "facts": [
            {"metric": "stock_available", "value": "40", "filters": {"title": "تيشيرت"}},
            {"metric": "stock_available", "value": "39", "filters": {"title": "كاب"}},
        ]
    }
    labelled = labelled_item_facts(evidence)
    allowed = {"40", "39"}
    assert validate_answer("التيشيرت فيه 40 قطعة.", allowed, [], labelled_facts=labelled) == []
    assert validate_answer("الكاب فيه 40 قطعة.", allowed, [], labelled_facts=labelled) != []
    assert (
        validate_answer(
            "التيشيرت فيه 40 قطعة، والكاب فيه 39 قطعة.", allowed, [], labelled_facts=labelled
        )
        == []
    )


# ------------------------------------------------- quarantine + search (DB) --


async def _warehouse(db, tenant_id):
    from app.modules.inventory.models import Warehouse

    warehouse = Warehouse(
        tenant_id=tenant_id,
        name=f"w-{uuid.uuid4().hex[:6]}",
        code=f"W-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(warehouse)
    await db.flush()
    return warehouse.id


async def _product_with_variant(db, tenant_id, *, title, option_values, price="100.00"):
    product = Product(
        tenant_id=tenant_id,
        title=title,
        slug=f"p-{uuid.uuid4().hex[:8]}",
        status="active",
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        sku=f"SKU-{uuid.uuid4().hex[:6].upper()}",
        title=title,
        price=Decimal(price),
        option_values=option_values,
    )
    db.add(variant)
    await db.flush()
    return product, variant


async def test_quarantined_stock_is_not_available_to_customers(db, tenant_ctx):
    """Held-for-inspection units are on hand but NOT sellable: the customer
    agent and vision must both read them as out of stock."""
    from app.modules.ai.agents.customer.tools.catalog import _search_catalog
    from app.modules.ai.agents.customer.vision.verifier import verify_products
    from app.modules.inventory.models import InventoryBalance

    tenant_id = tenant_ctx.tenant_id
    product, variant = await _product_with_variant(
        db, tenant_id, title="قميص محجوز", option_values={"size": "M"}
    )
    db.add(
        InventoryBalance(
            tenant_id=tenant_id,
            warehouse_id=await _warehouse(db, tenant_id),
            variant_id=variant.id,
            on_hand=10,
            reserved=0,
            quarantined=10,
        )
    )
    await db.flush()

    found = await _search_catalog(db, tenant_id, query="محجوز")
    assert found["results"], found
    assert found["results"][0]["availability"]["status"] == "خلص"

    verified = await verify_products(db, tenant_id, [product.id])
    assert verified[product.id]["available_variants"] == 0


async def test_arabic_size_colour_filter_matches_stored_english(db, tenant_ctx):
    """المقاس: لارج + اللون: الأسود must find {"size": "L", "color": "black"},
    and the result must carry its option_values so variants stay distinct."""
    from app.modules.ai.agents.customer.tools.catalog import _search_catalog

    tenant_id = tenant_ctx.tenant_id
    _, wanted = await _product_with_variant(
        db, tenant_id, title="تيشيرت قطن", option_values={"size": "L", "color": "black"}
    )
    await _product_with_variant(
        db, tenant_id, title="تيشيرت قطن", option_values={"size": "M", "color": "white"}
    )

    found = await _search_catalog(
        db,
        tenant_id,
        query="تيشيرت",
        option_values={"المقاس": "لارج", "اللون": "الأسود"},
        limit=5,
    )
    assert [row["variant_id"] for row in found["results"]] == [str(wanted.id)]
    assert found["results"][0]["option_values"] == {"size": "L", "color": "black"}


async def test_out_of_stock_drop_happens_before_limit(db, tenant_ctx, monkeypatch):
    """With show_out_of_stock off, empty variants must not spend the LIMIT:
    an in-stock match ranked after them still fills the page."""
    from app.modules.ai.agents.customer.tools.catalog import _search_catalog
    from app.modules.inventory.models import InventoryBalance
    from app.modules.settings.service import SettingsService

    async def fake_value(self, key):
        return {
            "customer_agent.show_prices": True,
            "customer_agent.show_stock": True,
            "catalog.show_out_of_stock": False,
        }[key]

    monkeypatch.setattr(SettingsService, "value", fake_value)
    tenant_id = tenant_ctx.tenant_id
    warehouse_id = await _warehouse(db, tenant_id)
    # Alphabetically-first empty variants would fill a limit=1 page if the
    # drop ran after LIMIT; the stocked one sorts last.
    for title in ("أقميص أ", "أقميص ب"):
        await _product_with_variant(db, tenant_id, title=title, option_values={"size": "M"})
    _, stocked = await _product_with_variant(
        db, tenant_id, title="أقميص ي", option_values={"size": "M"}
    )
    db.add(
        InventoryBalance(
            tenant_id=tenant_id,
            warehouse_id=warehouse_id,
            variant_id=stocked.id,
            on_hand=9,
            reserved=0,
            quarantined=0,
        )
    )
    await db.flush()

    found = await _search_catalog(db, tenant_id, query="أقميص", limit=1)
    assert [row["variant_id"] for row in found["results"]] == [str(stocked.id)]
    assert found["total_matches"] == 1
