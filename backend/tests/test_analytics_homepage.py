"""``GET /api/v1/analytics/homepage`` — the command centre's one call.

Pinned here:

1. The route is mounted with a typed response model, and the router only
   delegates (tenant + permission codes) to the service read model.
2. Permission gates: a section the caller may not see is ``null`` (shop
   money ``finance:read``; shift ``orders:read``; supplier dues +
   incoming ``purchasing:read`` alone — ``inventory:write`` does not
   open them; customer dues ``customers:read``; sizes
   ``inventory:read``), and the shift never carries the opening float
   or an expected-drawer figure a blind count could leak from.
3. The merchant-day arithmetic: tenant-local midnight, yesterday at the
   same elapsed wall-clock time, ``delta_pct`` null on a non-positive base.
4. Every SQL template the service ships parses as PostgreSQL (offline,
   via pglast — the same parser the migration tests use), so a syntax
   error cannot wait for CI's database to be discovered.
5. DB-backed: one seeded shop day end to end — till + web money netting
   refunds exactly like the revenue summary, hourly/channel splits, open
   shift cash, supplier/customer dues, a selling low size, incoming
   goods, and the timeline. Skips locally without a database, runs in CI.
"""

from __future__ import annotations

import ast
import importlib
import pathlib
import re
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pglast
import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from app.modules.analytics import router as analytics_router
from app.modules.analytics import schemas
from app.modules.analytics import service as analytics_service

homepage_service = importlib.import_module("app.modules.analytics.services.homepage")

TENANT = uuid.UUID("33333333-3333-3333-3333-333333333333")
# 12:00 in Cairo (EET, UTC+2) on 2026-12-24.
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
ALL_PERMISSIONS = {
    "finance:read",
    "orders:read",
    "purchasing:read",
    "customers:read",
    "inventory:read",
}


# ------------------------------------------------------------------- unit ---


def test_homepage_route_is_mounted_with_a_typed_contract() -> None:
    paths = create_app().openapi()["paths"]
    assert "/api/v1/analytics/homepage" in paths
    schema = paths["/api/v1/analytics/homepage"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert schema["$ref"].endswith("/HomepageOut")


@pytest.mark.parametrize(
    ("permissions", "expected"),
    [
        (
            set(),
            {
                "money": False,
                "orders": False,
                "shift": False,
                "work": False,
                "supplier_dues": False,
                "customer_dues": False,
                "sizes": False,
                "incoming": False,
                "receipt_events": False,
            },
        ),
        (
            ALL_PERMISSIONS,
            {
                "money": True,
                "orders": True,
                "shift": True,
                "work": True,
                "supplier_dues": True,
                "customer_dues": True,
                "sizes": True,
                "incoming": True,
                "receipt_events": True,
            },
        ),
        # inventory:write receives goods; it does not read what the shop
        # owes for them. It opens no homepage section at all.
        (
            {"inventory:write"},
            {
                "money": False,
                "orders": False,
                "shift": False,
                "work": False,
                "supplier_dues": False,
                "customer_dues": False,
                "sizes": False,
                "incoming": False,
                "receipt_events": False,
            },
        ),
        (
            {"finance:read"},
            {
                "money": True,
                "orders": False,
                "shift": False,
                "work": False,
                "supplier_dues": False,
                "customer_dues": False,
                "sizes": False,
                "incoming": False,
                "receipt_events": False,
            },
        ),
        (
            {"customers:read"},
            {
                "money": False,
                "orders": False,
                "shift": False,
                "work": False,
                "supplier_dues": False,
                "customer_dues": True,
                "sizes": False,
                "incoming": False,
                "receipt_events": False,
            },
        ),
    ],
)
def test_section_gates_follow_the_permission_contract(permissions, expected) -> None:
    assert homepage_service.section_gates(permissions) == expected
    assert homepage_service.section_gates(None) == homepage_service.section_gates(set())


def test_business_window_is_the_tenant_day_and_yesterday_same_time() -> None:
    business_date, today_start, prev_start, prev_until, local_now = (
        homepage_service.business_window(NOW, "Africa/Cairo")
    )
    assert business_date == date(2026, 12, 24)
    assert local_now.hour == 12
    # Cairo midnight is 22:00 UTC the evening before.
    assert today_start == datetime(2026, 12, 23, 22, 0, tzinfo=UTC)
    assert prev_start == datetime(2026, 12, 22, 22, 0, tzinfo=UTC)
    # Yesterday at the same wall-clock time, not the whole of yesterday.
    assert prev_until == datetime(2026, 12, 23, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("net", "previous", "expected"),
    [
        (Decimal("450.00"), Decimal("100.00"), "350.0"),
        (Decimal("50.00"), Decimal("100.00"), "-50.0"),
        (Decimal("50.00"), Decimal("0.00"), None),
        (Decimal("50.00"), Decimal("-20.00"), None),
    ],
)
def test_delta_pct_is_null_on_a_non_positive_base(net, previous, expected) -> None:
    assert homepage_service.delta_pct(net, previous) == expected


async def test_router_delegates_with_the_callers_permissions(monkeypatch) -> None:
    calls = []

    async def fake_homepage(session, tenant_id, *, permissions=None, now=None):
        calls.append((session, tenant_id, permissions))
        return {"ok": True}

    monkeypatch.setattr(analytics_service, "homepage", fake_homepage)
    ctx = SimpleNamespace(session=object(), tenant_id=TENANT, permission_codes={"orders:read"})
    assert await analytics_router.analytics_homepage(ctx) == {"ok": True}
    assert calls == [(ctx.session, TENANT, {"orders:read"})]


def test_shift_schema_cannot_leak_an_expected_drawer_figure() -> None:
    fields = set(schemas.HomepageShiftOut.model_fields) | set(
        schemas.HomepageShiftSessionOut.model_fields
    )
    assert not any("expected" in field or "variance" in field for field in fields)
    # Float + cash_in - cash_out IS the expected drawer: the float leg
    # must not exist on the wire at all.
    assert "opening_float" not in fields


def _sample_payload() -> dict:
    return {
        "as_of": NOW.isoformat(),
        "timezone": "Africa/Cairo",
        "currency": "EGP",
        "business_date": "2026-12-24",
        "first_day": False,
        "today": {
            "gross": "100.00",
            "refunded": "10.00",
            "net": "90.00",
            "orders": 2,
            "paid_orders": 2,
            "aov": "45.00",
            "previous_same_time_net": "0.00",
            "delta_pct": None,
            "hourly": [
                {"hour": 9, "gross": "100.00", "refunded": "10.00", "net": "90.00", "orders": 2}
            ],
            "channels": [{"channel": "pos", "orders": 2, "net": "90.00"}],
        },
        "shift": None,
        "dues": {"supplier": None, "customer": None},
        "sizes": None,
        "incoming": None,
        "timeline": [
            {"at": NOW.isoformat(), "kind": "return", "amount": "-10.00", "label": "SO-1"}
        ],
    }


def test_homepage_schema_accepts_the_contract_and_refuses_float_money() -> None:
    assert schemas.HomepageOut.model_validate(_sample_payload()).today.net == "90.00"
    broken = _sample_payload()
    broken["today"]["net"] = 90.0  # a Decimal that escaped formatting
    with pytest.raises(ValidationError):
        schemas.HomepageOut.model_validate(broken)


def _parse(sql: str) -> None:
    bound = re.sub(r"(?<![:\w]):[a-z_]+", "$1", sql)
    pglast.parse_sql(bound)


def test_every_homepage_sql_template_parses_as_postgres() -> None:
    from app.modules.analytics.services._common import _UNPLACED_ORDER_STATUSES
    from app.modules.analytics.services.revenue import (
        _GROSS_MONEY_SQL,
        _REFUNDED_MONEY_SQL,
    )

    namespace = {
        "_GROSS_MONEY_SQL": _GROSS_MONEY_SQL,
        "_REFUNDED_MONEY_SQL": _REFUNDED_MONEY_SQL,
        "_UNPLACED_ORDER_STATUSES": _UNPLACED_ORDER_STATUSES,
        "TIMELINE_LIMIT": homepage_service.TIMELINE_LIMIT,
    }
    tree = ast.parse(pathlib.Path(homepage_service.__file__).read_text(encoding="utf-8"))
    inner = {
        id(value)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for value in node.values
    }
    templates = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Constant, ast.JoinedStr)) and id(node) not in inner:
            try:
                value = eval(compile(ast.Expression(node), "<sql>", "eval"), {}, namespace)
            except Exception:
                continue
            if isinstance(value, str) and "SELECT" in value.upper() and len(value) > 80:
                templates.append(value)
    # Guard the guard: if extraction ever finds nothing, this test is lying.
    assert len(templates) >= 12
    for template in templates:
        _parse(template)


class _CapturingSession:
    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, statement, *_args, **_kwargs):
        self.statements.append(str(statement))
        return SimpleNamespace(all=lambda: [])


@pytest.mark.parametrize("include_receipts", [True, False])
async def test_timeline_sql_parses_with_and_without_receipts(include_receipts) -> None:
    session = _CapturingSession()
    events = await homepage_service._timeline(
        session,
        TENANT,
        today_start=datetime(2026, 12, 23, 22, 0, tzinfo=UTC),
        now=NOW,
        include_receipts=include_receipts,
    )
    assert events == []
    assert len(session.statements) == 1
    _parse(session.statements[0])
    assert ("goods_receipts" in session.statements[0]) is include_receipts


# --------------------------------------------------------------------- DB ---


async def _seed_shop_day(db: AsyncSession, tenant_ctx) -> uuid.UUID:
    """One Cairo shop day: till + web sales, a refund, dues, stock, goods."""
    from sqlalchemy import text as sa_text

    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.customer_accounts.models import (
        CustomerInstallment,
        CustomerInstallmentPlan,
        CustomerLedgerEntry,
    )
    from app.modules.customers.models import Customer
    from app.modules.inventory.models import InventoryBalance, Warehouse
    from app.modules.orders.models import Order, OrderItem, OrderPayment, Refund
    from app.modules.pos.models import PosCashMovement, PosReceipt, PosRegister, PosSession
    from app.modules.purchasing.models import (
        GoodsReceipt,
        GoodsReceiptLine,
        PurchaseOrder,
        PurchaseOrderLine,
        Supplier,
        SupplierPayment,
    )

    tid = tenant_ctx.tenant_id
    await db.execute(
        sa_text("UPDATE tenants SET timezone = 'Africa/Cairo' WHERE id = :id"),
        {"id": str(tid)},
    )

    customer = Customer(tenant_id=tid, name="Buyer One")
    warehouse = Warehouse(tenant_id=tid, name="Main", code="MAIN")
    product = Product(
        tenant_id=tid, title="Hoodie", slug=f"hoodie-{uuid.uuid4().hex[:8]}", status="active"
    )
    db.add_all([customer, warehouse, product])
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid,
        product_id=product.id,
        sku="HOOD-L",
        option_values={"size": "L", "color": "أسود"},
        price=Decimal("200.00"),
        is_active=True,
    )
    db.add(variant)
    await db.flush()
    db.add(
        InventoryBalance(
            tenant_id=tid, warehouse_id=warehouse.id, variant_id=variant.id, on_hand=1, reserved=0
        )
    )

    register = PosRegister(tenant_id=tid, name="Till 1", code="T1", warehouse_id=warehouse.id)
    db.add(register)
    await db.flush()
    session = PosSession(
        tenant_id=tid,
        register_id=register.id,
        status="OPEN",
        cashier_user_id=tenant_ctx.user.id,
        opened_at=datetime(2026, 12, 24, 6, 0, tzinfo=UTC),
        opening_float=Decimal("500.00"),
    )
    db.add(session)
    await db.flush()
    db.add_all(
        [
            PosCashMovement(
                tenant_id=tid,
                session_id=session.id,
                direction="in",
                reason="cash_sale",
                amount=Decimal("300.00"),
            ),
            PosCashMovement(
                tenant_id=tid,
                session_id=session.id,
                direction="out",
                reason="pay_out",
                amount=Decimal("20.00"),
            ),
            # Vault money, not drawer money: must not enter cash_in.
            PosCashMovement(
                tenant_id=tid,
                session_id=session.id,
                direction="in",
                reason="bank_deposit",
                amount=Decimal("999.00"),
            ),
        ]
    )

    def order(number, channel, placed_at, total):
        return Order(
            tenant_id=tid,
            customer_id=customer.id,
            number=number,
            status="completed",
            channel=channel,
            grand_total=Decimal(total),
            placed_at=placed_at,
        )

    till_order = order("SO-TILL", "pos", datetime(2026, 12, 24, 7, 0, tzinfo=UTC), "300.00")
    web_order = order("SO-WEB", "whatsapp", datetime(2026, 12, 24, 8, 0, tzinfo=UTC), "200.00")
    yesterday_early = order("SO-Y1", "whatsapp", datetime(2026, 12, 23, 5, 0, tzinfo=UTC), "100.00")
    yesterday_late = order(
        "SO-Y2", "whatsapp", datetime(2026, 12, 23, 15, 0, tzinfo=UTC), "1000.00"
    )
    db.add_all([till_order, web_order, yesterday_early, yesterday_late])
    await db.flush()
    db.add(
        PosReceipt(
            tenant_id=tid,
            order_id=till_order.id,
            session_id=session.id,
            number="R-1",
            kind="sale",
            issued_at=datetime(2026, 12, 24, 7, 0, tzinfo=UTC),
        )
    )
    web_payment = OrderPayment(
        tenant_id=tid,
        order_id=web_order.id,
        method="card",
        status="captured",
        amount=Decimal("200.00"),
        paid_at=datetime(2026, 12, 24, 8, 0, tzinfo=UTC),
    )
    db.add_all(
        [
            web_payment,
            OrderPayment(
                tenant_id=tid,
                order_id=yesterday_early.id,
                method="card",
                status="captured",
                amount=Decimal("100.00"),
                paid_at=datetime(2026, 12, 23, 5, 0, tzinfo=UTC),
            ),
            OrderPayment(
                tenant_id=tid,
                order_id=yesterday_late.id,
                method="card",
                status="captured",
                amount=Decimal("1000.00"),
                paid_at=datetime(2026, 12, 23, 15, 0, tzinfo=UTC),
            ),
            OrderItem(
                tenant_id=tid,
                order_id=web_order.id,
                variant_id=variant.id,
                title="Hoodie",
                quantity=3,
                unit_price=Decimal("200.00"),
                total=Decimal("600.00"),
            ),
        ]
    )
    await db.flush()
    db.add(
        Refund(
            tenant_id=tid,
            payment_id=web_payment.id,
            amount=Decimal("50.00"),
            status="processed",
            processed_at=datetime(2026, 12, 24, 9, 0, tzinfo=UTC),
        )
    )

    supplier = Supplier(tenant_id=tid, name="Supplier A")
    db.add(supplier)
    await db.flush()
    due_po = PurchaseOrder(
        tenant_id=tid,
        number="PO-DUE",
        supplier_id=supplier.id,
        warehouse_id=warehouse.id,
        order_date=date(2026, 11, 1),
        status="received",
        total=Decimal("1000.00"),
        due_date=date(2026, 12, 20),
        received_at=datetime(2026, 12, 24, 9, 30, tzinfo=UTC),
    )
    incoming_po = PurchaseOrder(
        tenant_id=tid,
        number="PO-IN",
        supplier_id=supplier.id,
        warehouse_id=warehouse.id,
        order_date=date(2026, 12, 23),
        status="sent",
        total=Decimal("500.00"),
        expected_at=date(2026, 12, 27),
    )
    # Owed but not near: one far-future due date, one with no agreed
    # date. Neither may inflate the near headline; the dateless one is
    # named in its own total.
    far_po = PurchaseOrder(
        tenant_id=tid,
        number="PO-FAR",
        supplier_id=supplier.id,
        warehouse_id=warehouse.id,
        order_date=date(2026, 12, 1),
        status="received",
        total=Decimal("2000.00"),
        due_date=date(2027, 1, 20),
        received_at=datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
    )
    nodate_po = PurchaseOrder(
        tenant_id=tid,
        number="PO-NODATE",
        supplier_id=supplier.id,
        warehouse_id=warehouse.id,
        order_date=date(2026, 12, 1),
        status="received",
        total=Decimal("300.00"),
        received_at=datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
    )
    db.add_all([due_po, incoming_po, far_po, nodate_po])
    await db.flush()
    due_line = PurchaseOrderLine(
        tenant_id=tid,
        purchase_order_id=due_po.id,
        variant_id=variant.id,
        quantity=10,
        quantity_received=10,
        quantity_closed_short=0,
        unit_cost=Decimal("100.00"),
        line_total=Decimal("1000.00"),
        position=1,
    )
    db.add_all(
        [
            due_line,
            PurchaseOrderLine(
                tenant_id=tid,
                purchase_order_id=incoming_po.id,
                variant_id=variant.id,
                quantity=10,
                quantity_received=0,
                quantity_closed_short=0,
                unit_cost=Decimal("50.00"),
                line_total=Decimal("500.00"),
                position=1,
            ),
            PurchaseOrderLine(
                tenant_id=tid,
                purchase_order_id=far_po.id,
                variant_id=variant.id,
                quantity=20,
                quantity_received=20,
                quantity_closed_short=0,
                unit_cost=Decimal("100.00"),
                line_total=Decimal("2000.00"),
                position=1,
            ),
            PurchaseOrderLine(
                tenant_id=tid,
                purchase_order_id=nodate_po.id,
                variant_id=variant.id,
                quantity=3,
                quantity_received=3,
                quantity_closed_short=0,
                unit_cost=Decimal("100.00"),
                line_total=Decimal("300.00"),
                position=1,
            ),
            SupplierPayment(
                tenant_id=tid,
                supplier_id=supplier.id,
                purchase_order_id=due_po.id,
                amount=Decimal("400.00"),
                method="cash",
                paid_on=date(2026, 12, 1),
            ),
        ]
    )
    await db.flush()
    receipt = GoodsReceipt(
        tenant_id=tid,
        number="GR-1",
        purchase_order_id=due_po.id,
        warehouse_id=warehouse.id,
        status="posted",
        received_at=datetime(2026, 12, 24, 9, 30, tzinfo=UTC),
    )
    db.add(receipt)
    await db.flush()
    db.add(
        GoodsReceiptLine(
            tenant_id=tid,
            goods_receipt_id=receipt.id,
            purchase_order_line_id=due_line.id,
            variant_id=variant.id,
            quantity=10,
            unit_cost=Decimal("100.0000"),
            line_total=Decimal("1000.0000"),
            position=1,
            condition="good",
        )
    )

    db.add(
        CustomerLedgerEntry(
            tenant_id=tid,
            customer_id=customer.id,
            entry_type="charge",
            amount=Decimal("800.00"),
            balance_after=Decimal("800.00"),
        )
    )
    plan = CustomerInstallmentPlan(
        tenant_id=tid, customer_id=customer.id, total=Decimal("800.00"), cadence="monthly"
    )
    db.add(plan)
    await db.flush()
    db.add_all(
        [
            CustomerInstallment(
                tenant_id=tid,
                plan_id=plan.id,
                customer_id=customer.id,
                seq_no=1,
                amount=Decimal("300.00"),
                paid_amount=Decimal("100.00"),
                due_date=date(2026, 12, 22),
            ),
            CustomerInstallment(
                tenant_id=tid,
                plan_id=plan.id,
                customer_id=customer.id,
                seq_no=2,
                amount=Decimal("500.00"),
                paid_amount=Decimal("0.00"),
                due_date=date(2026, 12, 28),
            ),
        ]
    )
    await db.flush()
    return tid


async def test_homepage_end_to_end_for_a_seeded_shop_day(db: AsyncSession, tenant_ctx) -> None:
    tid = await _seed_shop_day(db, tenant_ctx)
    payload = await homepage_service.homepage(db, tid, permissions=ALL_PERMISSIONS, now=NOW)
    # The wire contract itself accepts what the service built.
    schemas.HomepageOut.model_validate(payload)

    assert payload["timezone"] == "Africa/Cairo"
    assert payload["business_date"] == "2026-12-24"
    assert payload["currency"] == "EGP"
    assert payload["first_day"] is False

    today = payload["today"]
    # Till 300 + web 200 gross; the 50 web refund nets out; yesterday's
    # late 1000 is after the same-time cut and stays out of the base.
    assert (today["gross"], today["refunded"], today["net"]) == ("500.00", "50.00", "450.00")
    assert today["orders"] == 2
    assert today["aov"] == "225.00"
    assert today["previous_same_time_net"] == "100.00"
    assert today["delta_pct"] == "350.0"
    assert len(today["hourly"]) == 13  # 00..12 Cairo
    by_hour = {row["hour"]: row for row in today["hourly"]}
    assert by_hour[9] == {
        "hour": 9,
        "gross": "300.00",
        "refunded": "0.00",
        "net": "300.00",
        "orders": 1,
    }
    assert by_hour[10]["net"] == "200.00"
    assert by_hour[11]["net"] == "-50.00"
    assert today["channels"] == [
        {"channel": "pos", "orders": 1, "net": "300.00"},
        {"channel": "whatsapp", "orders": 1, "net": "150.00"},
    ]

    shift = payload["shift"]
    assert shift["open_count"] == 1
    assert shift["cash_in"] == "300.00"  # the 999 bank deposit is not drawer cash
    assert shift["cash_out"] == "20.00"
    assert shift["sessions"][0]["register_name"] == "Till 1"
    assert shift["sessions"][0]["cashier_name"] == "Test Owner"
    # The 500 opening float is seeded and must NOT come back: with
    # cash_in/cash_out it prices the expected drawer (blind count).
    assert "opening_float" not in shift["sessions"][0]

    supplier = payload["dues"]["supplier"]
    # 600 overdue + 2000 far-future + 300 dateless.
    assert supplier["total"] == "2900.00"
    assert supplier["overdue"] == "600.00"
    # Near = overdue + due within 7 days: the far and dateless
    # documents stay out of it, the dateless one named separately.
    assert supplier["near_total"] == "600.00"
    assert supplier["no_due_date_total"] == "300.00"
    assert supplier["documents"][0] == {
        "id": supplier["documents"][0]["id"],
        "number": "PO-DUE",
        "supplier_name": "Supplier A",
        "balance": "600.00",
        "due_date": "2026-12-20",
        "days_overdue": 4,
    }
    assert [doc["number"] for doc in supplier["documents"]] == [
        "PO-DUE",
        "PO-FAR",
        "PO-NODATE",
    ]

    customer = payload["dues"]["customer"]
    assert customer["total_owed"] == "800.00"
    assert customer["overdue_amount"] == "200.00"
    assert customer["due_next_7_days"] == "500.00"
    # Near includes the overdue part (the old headline hid it), and
    # the 100 owed beyond the plan is named as unscheduled.
    assert customer["near_total"] == "700.00"
    assert customer["unscheduled_amount"] == "100.00"
    assert [(item["remaining"], item["overdue"]) for item in customer["items"]] == [
        ("200.00", True),
        ("500.00", False),
    ]

    sizes = payload["sizes"]
    assert (sizes["low"], sizes["out"]) == (1, 0)
    assert len(sizes["rows"]) == 1
    row = sizes["rows"][0]
    assert row["product_name"] == "Hoodie"
    assert (row["size"], row["color"]) == ("L", "أسود")
    assert row["on_hand"] == 1
    assert row["sold_7d"] == 3
    assert row["revenue_7d"] == "600.00"
    assert row["incoming"] == 10
    assert row["status"] == "low"

    incoming = payload["incoming"]
    assert incoming["total_pieces"] == 10
    assert incoming["orders"] == [
        {
            "id": incoming["orders"][0]["id"],
            "number": "PO-IN",
            "supplier_name": "Supplier A",
            "status": "sent",
            "expected_at": "2026-12-27",
            "total": "500.00",
            "pieces": 10,
            "received_pieces": 0,
        }
    ]

    timeline = payload["timeline"]
    assert [(event["kind"], event["amount"], event["label"]) for event in timeline] == [
        ("receipt", "1000.00", "GR-1 — Supplier A"),
        ("return", "-50.00", "SO-WEB"),
        ("sale", "200.00", "SO-WEB"),
        ("sale", "300.00", "SO-TILL"),
    ]


async def test_homepage_sections_are_null_without_their_permissions(
    db: AsyncSession, tenant_ctx
) -> None:
    tid = await _seed_shop_day(db, tenant_ctx)

    payload = await homepage_service.homepage(db, tid, permissions=set(), now=NOW)
    assert payload["shift"] is None
    assert payload["dues"] is None
    assert payload["sizes"] is None
    assert payload["incoming"] is None
    # Receipt events name a supplier and a cost: gated with purchasing.
    assert all(event["kind"] != "receipt" for event in payload["timeline"])
    # Shop money needs finance:read and order activity needs
    # orders:read: with neither, counts are null too, not a live feed
    # for any analytics:read login.
    assert payload["today"]["net"] is None
    assert payload["today"]["gross"] is None
    assert payload["today"]["orders"] is None
    assert all(row["net"] is None for row in payload["today"]["hourly"])
    assert all(row["net"] is None for row in payload["today"]["channels"])
    assert all(event["amount"] is None for event in payload["timeline"])

    # orders:read alone (the staff / cashier grant) counts orders but
    # never prices the shop.
    counter = await homepage_service.homepage(db, tid, permissions={"orders:read"}, now=NOW)
    assert counter["today"]["orders"] == 2
    assert counter["today"]["net"] is None
    assert counter["today"]["gross"] is None

    partial = await homepage_service.homepage(db, tid, permissions={"customers:read"}, now=NOW)
    assert partial["dues"]["supplier"] is None
    assert partial["dues"]["customer"]["total_owed"] == "800.00"

    # inventory:write receives goods; it must not open supplier dues,
    # incoming cost, or receipt events without purchasing:read.
    stock_writer = await homepage_service.homepage(
        db, tid, permissions={"inventory:write"}, now=NOW
    )
    assert stock_writer["dues"] is None
    assert stock_writer["incoming"] is None
    assert all(event["kind"] != "receipt" for event in stock_writer["timeline"])

    # A cashier-shaped grant: shift who/where shows, drawer cash and
    # shop money do not (blind count + finance gate together).
    cashier = await homepage_service.homepage(
        db,
        tid,
        permissions={"orders:read", "customers:read", "inventory:read", "analytics:read"},
        now=NOW,
    )
    assert cashier["shift"]["open_count"] == 1
    assert cashier["shift"]["cash_in"] is None
    assert cashier["shift"]["cash_out"] is None
    assert cashier["today"]["net"] is None
    assert cashier["sizes"]["rows"][0]["revenue_7d"] is None
    assert cashier["dues"]["supplier"] is None
    assert cashier["incoming"] is None


async def test_homepage_first_day_for_an_empty_shop(db: AsyncSession, tenant_ctx) -> None:
    payload = await homepage_service.homepage(
        db, tenant_ctx.tenant_id, permissions=ALL_PERMISSIONS, now=NOW
    )
    assert payload["first_day"] is True
    assert payload["today"]["net"] == "0.00"
    assert payload["today"]["delta_pct"] is None
    assert payload["today"]["channels"] == []
    assert payload["shift"] == {
        "open_count": 0,
        "sessions": [],
        "cash_in": "0.00",
        "cash_out": "0.00",
    }
    assert payload["dues"]["supplier"]["total"] == "0.00"
    assert payload["dues"]["customer"]["total_owed"] == "0.00"
    assert payload["sizes"] == {"low": 0, "out": 0, "rows": []}
    assert payload["incoming"] == {
        "total_pieces": 0,
        "orders": [],
        "overdue_promise_orders": 0,
        "overdue_promise_pieces": 0,
        "due_today_orders": 0,
        "next_promise_date": None,
        "no_promise_orders": 0,
    }
    assert payload["work"]["stages"] == {
        "confirm": 0,
        "pick": 0,
        "ship": 0,
        "cod": 0,
        "problem": 0,
    }
    assert payload["work"]["deposit_blocked"] == 0
    assert payload["timeline"] == []
