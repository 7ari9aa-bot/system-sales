"""الموسم بقى موصول بالمساعد: سؤال «مبيعات SS26» بقى له إجابة من بيانات المحل.

الفجوة اللي سجلتها مراجعة قيمة المنتج: `SIShopArgs` مفيهاش `season`، والتقسيمات في
`compiler.py` كانت channel/size/color بس، بينما فلتر الموسم موجود في شاشة المخزون
(`pos/stock_view.py:234`) — يعني صاحب المحل يقدر يفلتر الموسم في الشاشة والمساعد لأ.

الموسم في النظام ده لافتة على الصنف (`products.season`)، مش على سطر البيع، فالسؤال
«مبيعات SS26» لازم يعدي على المنتج من الـvariant. الاختبارات دي بتقيس القراءتين على
قاعدة حقيقية: الرف مش متفلتر، والرف مفلتر، والبيع مفلتر — وبتتحقق إن الموسم على ريد
مش بتاعة منتج بيترفض بصوت عالي بدل ما يتجاهل بصمت.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.agents.sales_intelligence.tools import _shop_read
from app.modules.errors import ValidationError

pytestmark = pytest.mark.asyncio

# The owner's own permissions: the reads under test need inventory and sales access, and the
# season refusal must be about the view, not about a missing right.
OWNER = ("inventory:read", "orders:read", "analytics:read", "customers:read", "finance:read")


async def _seed(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    """منتجان بموسمين مختلفين، ولكل واحد variant ورصيده، وبيع لكل واحد."""
    ids = {}
    now = datetime.now(UTC)
    warehouse_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO warehouses (id, tenant_id, name, code, is_active, created_at, updated_at)"
            " VALUES (:id, :t, 'المخزن', 'MAIN', true, now(), now())"
        ),
        {"id": warehouse_id, "t": tenant_id},
    )
    for season, title, qty, price in (
        ("SS26", "تيشيرت صيفي", 7, "100"),
        ("FW26", "جاكيت شتوي", 3, "200"),
    ):
        product_id, variant_id = uuid.uuid4(), uuid.uuid4()
        await session.execute(
            text(
                "INSERT INTO products (id, tenant_id, title, slug, status, season, created_at,"
                " updated_at)"
                " VALUES (:id, :t, :title, :slug, 'active', :season, now(), now())"
            ),
            {
                "id": product_id,
                "t": tenant_id,
                "title": title,
                "slug": f"p-{season.lower()}",
                "season": season,
            },
        )
        await session.execute(
            text(
                "INSERT INTO product_variants (id, tenant_id, product_id, title, sku, price,"
                " is_active, option_values, created_at, updated_at)"
                " VALUES (:id, :t, :p, 'default', :sku, :price, true, '{}'::jsonb, now(), now())"
            ),
            {
                "id": variant_id,
                "t": tenant_id,
                "p": product_id,
                "sku": f"SKU-{season}",
                "price": Decimal(price),
            },
        )
        await session.execute(
            text(
                "INSERT INTO inventory_balances (id, tenant_id, variant_id, warehouse_id, on_hand,"
                " reserved, quarantined)"
                " VALUES (:id, :t, :v, :w, :qty, 0, 0)"
            ),
            {
                "id": uuid.uuid4(),
                "t": tenant_id,
                "v": variant_id,
                "w": warehouse_id,
                "qty": qty,
            },
        )
        customer_id = uuid.uuid4()
        await session.execute(
            text(
                "INSERT INTO customers (id, tenant_id, name, is_blocked, lifetime_value, extra,"
                " created_at, updated_at, version)"
                " VALUES (:id, :t, :name, false, 0, '{}'::jsonb, now(), now(), 1)"
            ),
            {"id": customer_id, "t": tenant_id, "name": f"زبون {season}"},
        )
        order_id = uuid.uuid4()
        await session.execute(
            text(
                "INSERT INTO orders (id, tenant_id, number, customer_id, status, currency,"
                " subtotal, discount_total, shipping_total, tax_total, grand_total, extra,"
                " placed_at, created_at, updated_at, version, tax_included)"
                " VALUES (:id, :t, :n, :c, 'delivered', 'EGP', CAST(:total AS numeric), 0, 0, 0,"
                " CAST(:total AS numeric),"
                " '{}'::jsonb, :at, now(), now(), 1, 0)"
            ),
            {
                "id": order_id,
                "t": tenant_id,
                "n": f"INV-{season}",
                "c": customer_id,
                "total": Decimal(price) * qty,
                "at": now - timedelta(days=2),
            },
        )
        await session.execute(
            text(
                "INSERT INTO order_items (id, tenant_id, order_id, variant_id, title, quantity,"
                " unit_price, total, created_at, discount_pct, tax_rate, tax_included)"
                " VALUES (:id, :t, :o, :v, :title, :qty, :price, :total, now(), 0, 0, 0)"
            ),
            {
                "id": uuid.uuid4(),
                "t": tenant_id,
                "o": order_id,
                "v": variant_id,
                "title": title,
                "qty": qty,
                "total": Decimal(price) * qty,
                "price": Decimal(price),
            },
        )
        ids[season] = {"product": product_id, "variant": variant_id}
    await session.flush()
    return ids


async def test_stock_can_be_read_for_one_season(tenant_ctx, db):
    await _seed(db, tenant_ctx.tenant_id)

    with asking_with(OWNER):
        whole = await _shop_read(db, tenant_ctx.tenant_id, view="stock", limit=25)
        summer = await _shop_read(db, tenant_ctx.tenant_id, view="stock", limit=25, season="ss26")

    assert whole["summary"]["total_units"]["available"] == 10, "الرف كله لازم يجمع الموسمين"
    assert summer["summary"]["total_units"]["available"] == 7, "SS26 لوحده = 7 قطع"
    assert [row["title"] for row in summer["summary"]["items"]] == ["تيشيرت صيفي"]


async def test_sales_can_be_read_for_one_season(tenant_ctx, db):
    await _seed(db, tenant_ctx.tenant_id)

    with asking_with(OWNER):
        summer = await _shop_read(db, tenant_ctx.tenant_id, view="products", season=" SS26 ")

    entries = summer["summary"]["entries"]
    assert [row["title"] for row in entries] == ["تيشيرت صيفي"]
    assert entries[0]["units"] == 7
    assert Decimal(entries[0]["revenue"]) == Decimal("700.00")


async def test_a_season_on_a_read_that_has_none_is_refused(tenant_ctx, db):
    """الموسم مش على سطور البيع ولا الخزنة: الطلب يترفض بدل ما يتجاهل."""
    with asking_with(OWNER), pytest.raises(ValidationError) as caught:
        await _shop_read(db, tenant_ctx.tenant_id, view="refunds", season="SS26")
    assert "SS26" not in str(caught.value) or "stock" in str(caught.value)


async def test_a_season_the_shop_never_used_says_so_instead_of_zero(tenant_ctx, db):
    """موسم مش مسجّل مش «صفر مبيعات»: الرد لازم يقول الموسومات اللي موجودة فعلًا.

    القياس الحي على الإنتاج: «مبيعات موسم SS26 كانت كام؟» رجع نص «الرد ما عدّاش مراجعة
    الأرقام» لأن قراءة الموسم رجعت فاضية بلا حقيقة، فالنموذج ما لقاش رقم يستند عليه.
    الحقيقة الناقصة هي نفسها اللي لازم تتقال: المحل مفيهوش حاجة باللافتة دي.
    """
    await _seed(db, tenant_ctx.tenant_id)

    with asking_with(OWNER):
        shelf = await _shop_read(db, tenant_ctx.tenant_id, view="stock", season="FW25")
        sales = await _shop_read(db, tenant_ctx.tenant_id, view="products", season="FW25")

    for payload in (shelf, sales):
        note = " ".join(payload["limitations"])
        assert "FW25" in note
        assert "SS26" in note and "FW26" in note, "الموسومات المسجلة لازم تتسمى"
        assert "not a zero sale" in note, "ممنوع تتقال صفر مبيعات"


async def test_a_season_that_matches_says_what_it_left_out(tenant_ctx, db):
    await _seed(db, tenant_ctx.tenant_id)
    with asking_with(OWNER):
        shelf = await _shop_read(db, tenant_ctx.tenant_id, view="stock", season="SS26")
    note = " ".join(shelf["limitations"])
    assert "SS26" in note and "other seasons are not included" in note
