"""Purchases 100% backend: invoice/VAT/terms, draft edit, close-short, send/print
data, aging, inline model creation, barcode handoff, audit/outbox, pay permission,
GR line note, and the AI owed formula agreeing with the supplier statement."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.modules.catalog.service import CatalogService
from app.modules.errors import ConflictError, PermissionDeniedError, ValidationError
from app.modules.identity.deps import TenantContext
from app.modules.purchasing.service import (
    GoodsReceiptService,
    PurchaseService,
    SupplierPaymentService,
    SupplierService,
)

D = Decimal


async def _variant(db, tenant_ctx, price="200.00"):
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="قميص", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    return await CatalogService.add_variant(db, tenant_ctx.tenant_id, product.id, price=price)


async def _supplier(db, tenant_ctx, **kw):
    return await SupplierService.create(
        db, tenant_ctx.tenant_id, name=f"مورد {uuid.uuid4().hex[:6]}", **kw
    )


def _ctx(db, tenant_ctx, perms):
    return TenantContext(
        session=db,
        user=tenant_ctx.user,
        tenant_id=tenant_ctx.tenant_id,
        role_code="owner",
        permission_codes=set(perms),
    )


def test_vat_included_rate_extracts_from_gross():
    doc = PurchaseService._document_fields(total=D("114.00"), vat_rate="14", vat_included=True)
    assert doc["vat_amount"] == D("14.00")


async def test_supplier_terms_tax_email_and_po_invoice_vat_due(db, tenant_ctx):
    supplier = await _supplier(
        db,
        tenant_ctx,
        tax_registration_number="123-456-789",
        email="sales@supplier.example",
        payment_terms_days=30,
    )
    assert supplier.payment_terms_days == 30
    assert supplier.tax_registration_number == "123-456-789"
    var = await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "100.00"}],
        order_date=date(2026, 12, 1),
        supplier_invoice_ref="INV-77",
        supplier_invoice_date=date(2026, 12, 2),
        vat_rate="14",
        freight_amount="50.00",
        discount_amount="20.00",
        receive_now=True,
        created_by=tenant_ctx.user.id,
    )
    # VAT from rate on (goods - discount): 980 * 14% = 137.20.
    assert order.vat_amount == D("137.20")
    # Due date derives from invoice date + supplier terms.
    assert order.due_date == date(2027, 1, 1)
    assert order.payment_terms_days == 30
    # Payable = goods + VAT + freight - discount.
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, supplier.id)
    assert statement["balance"] == D("1167.20")
    # Same supplier + same invoice ref again is a double entry, refused.
    with pytest.raises(ConflictError):
        await PurchaseService.create(
            db,
            tenant_ctx.tenant_id,
            supplier_id=supplier.id,
            lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "10.00"}],
            supplier_invoice_ref="inv-77",
        )


async def test_vat_included_is_recorded_not_added_twice(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "114.00"}],
        vat_amount="14.00",
        vat_included=True,
        receive_now=True,
    )
    assert order.vat_included is True
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, supplier.id)
    assert statement["balance"] == D("114.00")


async def test_draft_edit_replaces_lines_and_terms(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx, payment_terms_days=15)
    var = await _variant(db, tenant_ctx)
    var2 = await _variant(db, tenant_ctx)
    # Approval threshold keeps it a draft: edit is a draft-only operation.
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_ctx.tenant_id).set(
        "purchasing.approval_required", True, scope=Scope.TENANT
    )
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 5, "unit_cost": "10.00"}],
    )
    assert order.status == "draft"
    edited = await PurchaseService.update_draft(
        db,
        tenant_ctx.tenant_id,
        order.id,
        lines=[{"variant_id": str(var2.id), "quantity": 3, "unit_cost": "20.00"}],
        note="معدّلة",
        expected_at=date(2026, 12, 20),
        due_date=date(2027, 1, 5),
        actor_user_id=tenant_ctx.user.id,
    )
    assert edited.total == D("60.00")
    assert edited.note == "معدّلة"
    assert edited.expected_at == date(2026, 12, 20)
    assert edited.due_date == date(2027, 1, 5)
    lines = await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id)
    assert [ln.variant_id for ln in lines] == [var2.id]
    await PurchaseService.approve(db, tenant_ctx.tenant_id, order.id, tenant_ctx.user.id)
    with pytest.raises(ConflictError):
        await PurchaseService.update_draft(db, tenant_ctx.tenant_id, order.id, note="too late")


async def test_close_short_keeps_payable_for_arrived_only(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "100.00"}],
    )
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=order.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 7,
                "unit_cost": "100.00",
                "condition": "good",
                "note": "وصل ٧ بس",
            },
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 1,
                "unit_cost": "100.00",
                "condition": "reject",
                "note": "تالف",
            },
        ],
    )
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    # GR line note persists.
    gr_lines = await GoodsReceiptService.lines_of(db, tenant_ctx.tenant_id, gr.id)
    assert {ln.note for ln in gr_lines} == {"وصل ٧ بس", "تالف"}
    closed = await PurchaseService.close_short(
        db,
        tenant_ctx.tenant_id,
        order.id,
        reason="المورد أكد إن الباقي مش جاي",
        actor_user_id=tenant_ctx.user.id,
    )
    assert closed.status == "closed_short"
    assert closed.closed_short_at is not None
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id))[0]
    assert line.quantity_closed_short == 2
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, supplier.id)
    assert statement["balance"] == D("700.00")
    # Nothing more can arrive on a closed-short order.
    with pytest.raises(ConflictError):
        await PurchaseService.receive(db, tenant_ctx.tenant_id, order.id)
    # But what arrived can still be paid.
    payment = await SupplierPaymentService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        purchase_order_id=order.id,
        amount="700.00",
        method="cheque",
        cheque_due_date=date.today() + timedelta(days=20),
        reference="CHQ-1",
    )
    assert payment.method == "cheque"
    assert payment.reference == "CHQ-1"


async def test_send_marks_sent_and_document_carries_whatsapp(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx, phone="0100 123 4567")
    var = await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 2, "unit_cost": "50.00"}],
        expected_at=date(2026, 12, 25),
    )
    sent = await PurchaseService.mark_sent(
        db, tenant_ctx.tenant_id, order.id, channel="whatsapp", actor_user_id=tenant_ctx.user.id
    )
    assert sent.status == "sent"
    assert sent.sent_at is not None
    assert sent.sent_channel == "whatsapp"
    document = await PurchaseService.document(db, tenant_ctx.tenant_id, order.id)
    assert document["number"] == order.number
    assert document["supplier"]["phone"] == "0100 123 4567"
    assert document["expected_at"] == "2026-12-25"
    assert document["lines"][0]["quantity"] == 2
    assert document["whatsapp_url"].startswith("https://wa.me/201001234567?text=")
    assert order.number in document["message_text"]


async def test_aging_buckets_and_fifo_unallocated(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    today = date(2026, 12, 23)
    overdue = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "100.00"}],
        order_date=date(2026, 10, 1),
        due_date=date(2026, 11, 1),  # 52 days overdue -> 31-60
        receive_now=True,
    )
    current = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "50.00"}],
        order_date=date(2026, 12, 20),
        due_date=date(2027, 1, 10),
        receive_now=True,
    )
    assert overdue.id != current.id
    # Unallocated payment settles the oldest due first (FIFO).
    await SupplierPaymentService.create(
        db, tenant_ctx.tenant_id, supplier_id=supplier.id, amount="100.00", method="cash"
    )
    aging = await SupplierService.aging(db, tenant_ctx.tenant_id, as_of=today)
    assert aging["totals"]["current"] == D("50.00")
    assert aging["totals"]["days_31_60"] == D("0.00")
    assert aging["totals"]["total"] == D("50.00")
    row = aging["suppliers"][0]
    assert row["supplier_id"] == supplier.id
    docs = {d["purchase_order_id"]: d for d in row["documents"]}
    assert docs[current.id]["bucket"] == "current"
    assert overdue.id not in docs


async def test_inline_new_model_atomic_with_selling_price(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[],
        new_models=[
            {
                "title": "هودي شتوي",
                "variants": [
                    {
                        "option_values": {"color": "أسود", "size": "M"},
                        "quantity": 5,
                        "unit_cost": "300.00",
                        "selling_price": "550.00",
                    },
                    {
                        "option_values": {"color": "أسود", "size": "L"},
                        "quantity": 0,
                        "unit_cost": "300.00",
                        "selling_price": "550.00",
                    },
                    {
                        "option_values": {"color": "بيج", "size": "M"},
                        "quantity": 3,
                        "unit_cost": "310.00",
                        "selling_price": "575.00",
                    },
                ],
            }
        ],
        receive_now=True,
        created_by=tenant_ctx.user.id,
    )
    lines = await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id)
    # Zero-quantity variant is not created at all.
    assert len(lines) == 2
    assert order.total == D("2430.00")
    labels = await PurchaseService.barcode_labels(db, tenant_ctx.tenant_id, order.id)
    assert sorted(item["copies"] for item in labels) == [3, 5]
    assert {item["selling_price"] for item in labels} == {D("550.00"), D("575.00")}
    assert all(item["product_name"] == "هودي شتوي" for item in labels)
    # A failing inline model (no selling price) creates nothing.
    with pytest.raises(ValidationError):
        await PurchaseService.create(
            db,
            tenant_ctx.tenant_id,
            supplier_id=supplier.id,
            lines=[],
            new_models=[
                {
                    "title": "موديل ناقص",
                    "variants": [{"quantity": 1, "unit_cost": "10.00"}],
                }
            ],
        )
    count = (
        await db.execute(
            text("SELECT count(*) FROM products WHERE tenant_id=:t AND title='موديل ناقص'"),
            {"t": str(tenant_ctx.tenant_id)},
        )
    ).scalar_one()
    assert count == 0


async def test_barcode_handoff_per_good_received_qty_and_assign(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx, price="250.00")
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "100.00"}],
    )
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=order.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 6,
                "unit_cost": "100.00",
                "condition": "good",
            },
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 2,
                "unit_cost": "100.00",
                "condition": "reject",
            },
        ],
    )
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    labels = await GoodsReceiptService.barcode_labels(db, tenant_ctx.tenant_id, gr.id)
    assert len(labels) == 1
    assert labels[0]["copies"] == 6  # good only, not ordered, not damaged
    assert labels[0]["selling_price"] == D("250.00")
    assigned = await GoodsReceiptService.assign_missing_barcodes(db, tenant_ctx.tenant_id, gr.id)
    assert assigned[0]["barcode"]
    assert assigned[0]["needs_barcode"] is False


async def test_audit_and_outbox_rows_written(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "10.00"}],
        receive_now=True,
        created_by=tenant_ctx.user.id,
    )
    await SupplierPaymentService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        purchase_order_id=order.id,
        amount="10.00",
        method="cash",
        created_by=tenant_ctx.user.id,
    )
    actions = (
        await db.execute(
            text(
                "SELECT action FROM audit_logs WHERE tenant_id=:t "
                "AND resource_type IN ('purchase_order','supplier','supplier_payment')"
            ),
            {"t": str(tenant_ctx.tenant_id)},
        )
    ).scalars()
    assert {"supplier.created", "purchase_order.created", "supplier_payment.created"} <= set(
        actions
    )
    events = (
        await db.execute(
            text(
                "SELECT payload->>'event_type' FROM outbox_events "
                "WHERE meta->>'tenant_id'=:t AND aggregate_type IN "
                "('purchase_order','supplier','supplier_payment')"
            ),
            {"t": str(tenant_ctx.tenant_id)},
        )
    ).scalars()
    assert {"supplier.created", "purchase_order.created", "supplier_payment.created"} <= set(events)


async def test_pay_permission_is_separate_from_inventory_write(db, tenant_ctx):
    from app.modules.purchasing.router import _pay_ctx

    manager = _ctx(db, tenant_ctx, {"inventory:write", "purchasing:read"})
    with pytest.raises(PermissionDeniedError):
        await _pay_ctx(manager)
    owner = _ctx(db, tenant_ctx, {"inventory:write", "purchasing:pay"})
    assert await _pay_ctx(owner) is owner
    # The permission exists in the seeded matrix, owner-only.
    codes = (
        await db.execute(
            text(
                "SELECT r.code FROM role_permissions rp JOIN roles r ON r.id=rp.role_id "
                "JOIN permissions p ON p.id=rp.permission_id WHERE p.code='purchasing:pay'"
            )
        )
    ).scalars()
    assert set(codes) == {"owner"}


async def test_ai_owed_matches_statement_on_partial_and_damaged(db, tenant_ctx):
    from app.modules.ai.agents.sales_intelligence.scope import workspace_param
    from app.modules.ai.agents.sales_intelligence.tools import _OWED_SQL, _SUPPLIERS_SQL, _sql

    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "100.00"}],
        vat_amount="70.00",
    )
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=order.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 5,
                "unit_cost": "90.00",  # receipt price differs from order price
                "condition": "good",
            },
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 2,
                "unit_cost": "90.00",
                "condition": "reject",
            },
        ],
    )
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, supplier.id)
    # goods 5*90=450 at receipt cost; charges follow the arrived share of
    # the ORDER (5 of 10 units = half), not the receipt price: VAT share
    # 70 * 500/1000 = 35.00. A cheaper receipt must not shrink the freight
    # share, and rejected units carry no charges at all.
    assert statement["balance"] == D("485.00")
    params = {"tenant_id": str(tenant_ctx.tenant_id), **workspace_param()}
    owed_rows = (await db.execute(_sql(_OWED_SQL), params)).all()
    assert D(str(owed_rows[0].owed)).quantize(D("0.01")) == statement["balance"]
    supplier_rows = (await db.execute(_sql(_SUPPLIERS_SQL), params)).all()
    assert D(str(supplier_rows[0].owed)).quantize(D("0.01")) == statement["balance"]


async def test_payable_alerts_due_soon_overdue_partial(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    today = datetime.now(UTC).date()
    await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "100.00"}],
        due_date=today - timedelta(days=2),
        receive_now=True,
    )
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "10.00"}],
    )
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=order.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 4,
                "unit_cost": "10.00",
                "condition": "good",
            }
        ],
    )
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    alerts = await SupplierService.payable_alerts(
        db, tenant_ctx.tenant_id, as_of=today, partial_stale_days=0
    )
    kinds = {a["kind"] for a in alerts}
    assert "supplier_payment_overdue" in kinds
    assert "purchase_partial_pending" in kinds
    overdue = next(a for a in alerts if a["kind"] == "supplier_payment_overdue")
    assert overdue["amount"] == D("100.00")
    assert overdue["supplier_name"] == supplier.name


async def test_gr_draft_edit(db, tenant_ctx):
    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "10.00"}],
    )
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, order.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=order.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 5,
                "unit_cost": "10.00",
            }
        ],
    )
    edited = await GoodsReceiptService.update_draft(
        db,
        tenant_ctx.tenant_id,
        gr.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 8,
                "unit_cost": "10.00",
                "note": "اتعدلت",
            }
        ],
        note="مسودة معدلة",
    )
    assert edited.note == "مسودة معدلة"
    lines = await GoodsReceiptService.lines_of(db, tenant_ctx.tenant_id, gr.id)
    assert lines[0].quantity == 8
    assert lines[0].note == "اتعدلت"
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    with pytest.raises(ConflictError):
        await GoodsReceiptService.update_draft(
            db, tenant_ctx.tenant_id, gr.id, lines=[], note="late"
        )


def test_new_routes_mounted():
    from app.main import create_app

    paths = set(create_app().openapi()["paths"])
    wanted = {
        "/api/v1/purchase-orders/summary",
        "/api/v1/purchase-orders/export.csv",
        "/api/v1/purchase-orders/{order_id}/barcode-labels/assign-missing",
        "/api/v1/purchase-orders/{order_id}/close-short",
        "/api/v1/purchase-orders/{order_id}/send",
        "/api/v1/purchase-orders/{order_id}/document",
        "/api/v1/purchase-orders/{order_id}/barcode-labels",
        "/api/v1/goods-receipts/{receipt_id}/barcode-labels",
        "/api/v1/supplier-payments/aging",
    }
    assert wanted <= paths
    methods = create_app().openapi()["paths"]["/api/v1/purchase-orders/{order_id}"]
    assert "patch" in methods


async def test_payable_alerts_sweep_rings_owner_bell(db, tenant_ctx):
    from app.workers.scheduler_worker import _handle_payable_alerts

    supplier = await _supplier(db, tenant_ctx)
    var = await _variant(db, tenant_ctx)
    await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "100.00"}],
        due_date=datetime.now(UTC).date() - timedelta(days=1),
        receive_now=True,
    )
    result = await _handle_payable_alerts(db, tenant_ctx.tenant_id, {})
    assert result["alerts"] >= 1
    assert result["notifications"] >= 1
    kinds = (
        await db.execute(
            text(
                "SELECT kind FROM notifications WHERE tenant_id=:t "
                "AND kind='supplier_payment_overdue'"
            ),
            {"t": str(tenant_ctx.tenant_id)},
        )
    ).scalars()
    assert list(kinds)
    # Second sweep same day dedups instead of ringing again.
    again = await _handle_payable_alerts(db, tenant_ctx.tenant_id, {})
    count = (
        await db.execute(
            text(
                "SELECT count(*) FROM notifications WHERE tenant_id=:t "
                "AND kind='supplier_payment_overdue'"
            ),
            {"t": str(tenant_ctx.tenant_id)},
        )
    ).scalar_one()
    assert count == result["notifications"]
    assert again["alerts"] >= 1


# --- Adversarial blockers: double-pay, returns credit, charges edges ------

from app.modules.purchasing.service import SupplierReturnService  # noqa: E402
from app.modules.settings.service import SettingsService  # noqa: E402


async def _received(db, tenant_ctx, supplier, var, qty=10, cost="100.00", **kw):
    return await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": qty, "unit_cost": cost}],
        receive_now=True,
        **kw,
    )


async def test_unallocated_payment_settles_oldest_and_caps_named_payment(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    older = await _received(db, tenant_ctx, sup, var, qty=10, order_date=date(2026, 12, 1))
    newer = await _received(db, tenant_ctx, sup, var, qty=10, order_date=date(2026, 12, 5))
    # On-account 1000 settles the OLDEST invoice FIFO.
    await SupplierPaymentService.create(
        db, t, supplier_id=sup.id, amount="1000.00", method="bank_transfer"
    )
    balances = await SupplierService.document_balances(db, t, supplier_id=sup.id)
    assert balances[older.id] == D("0.00") and balances[newer.id] == D("1000.00")
    # Naming the settled invoice again is the double-pay: refused.
    with pytest.raises(ConflictError, match="still owed"):
        await SupplierPaymentService.create(
            db,
            t,
            supplier_id=sup.id,
            amount="1.00",
            method="bank_transfer",
            purchase_order_id=older.id,
        )
    # On-account beyond the whole balance is refused too.
    with pytest.raises(ConflictError, match="supplier balance"):
        await SupplierPaymentService.create(
            db, t, supplier_id=sup.id, amount="1000.01", method="bank_transfer"
        )
    aging = await SupplierService.aging(db, t, supplier_id=sup.id)
    assert aging["totals"]["total"] == D("1000.00")


async def test_excess_named_settlement_offsets_the_next_invoice(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    first = await _received(db, tenant_ctx, sup, var, qty=10, order_date=date(2026, 12, 1))
    second = await _received(db, tenant_ctx, sup, var, qty=10, order_date=date(2026, 12, 5))
    await SupplierPaymentService.create(
        db,
        t,
        supplier_id=sup.id,
        amount="1000.00",
        method="bank_transfer",
        purchase_order_id=first.id,
    )
    # Credit return against the paid invoice: capped by payable, so a
    # credit naming it is refused while cash settlement stays possible.
    with pytest.raises(ConflictError, match="still owed"):
        await SupplierReturnService.create(
            db,
            t,
            supplier_id=sup.id,
            purchase_order_id=first.id,
            settlement="credit",
            lines=[{"variant_id": str(var.id), "quantity": 1}],
        )
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=first.id,
        settlement="cash",
        lines=[{"variant_id": str(var.id), "quantity": 1}],
    )
    await SupplierReturnService.accept(db, t, ret.id)
    balances = await SupplierService.document_balances(db, t, supplier_id=sup.id)
    assert balances[first.id] == D("0.00") and balances[second.id] == D("1000.00")


async def test_free_goods_and_all_reject_charges(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    # Free goods: half arrived -> half the freight is owed, not all.
    free = await PurchaseService.create(
        db,
        t,
        supplier_id=sup.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "0.00"}],
        freight_amount="100.00",
    )
    line = (await PurchaseService._lines_in(db, t, free.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        t,
        purchase_order_id=free.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 5,
                "unit_cost": "0.00",
                "condition": "good",
            }
        ],
    )
    await GoodsReceiptService.post(db, t, gr.id)
    assert await SupplierService.received_value(db, t, free) == D("50.00")
    # All rejected: no goods kept, no freight/VAT owed at all.
    sup2 = await _supplier(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        t,
        supplier_id=sup2.id,
        lines=[{"variant_id": str(var.id), "quantity": 4, "unit_cost": "100.00"}],
        vat_amount="56.00",
        freight_amount="40.00",
    )
    line2 = (await PurchaseService._lines_in(db, t, order.id))[0]
    gr2 = await GoodsReceiptService.create(
        db,
        t,
        purchase_order_id=order.id,
        lines=[
            {
                "purchase_order_line_id": str(line2.id),
                "variant_id": str(var.id),
                "quantity": 4,
                "unit_cost": "100.00",
                "condition": "reject",
            }
        ],
    )
    await GoodsReceiptService.post(db, t, gr2.id)
    assert await SupplierService.received_value(db, t, order) == D("0.00")
    statement = await SupplierService.statement(db, t, sup2.id)
    assert statement["balance"] == D("0.00")


async def test_summary_reconciles_with_supplier_credit(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    await _received(db, tenant_ctx, sup, var, qty=10)
    await SupplierPaymentService.create(
        db, t, supplier_id=sup.id, amount="400.00", method="bank_transfer"
    )
    summary = await PurchaseService.summary(db, t)
    assert (
        summary["total_received"] - summary["paid"] - summary["credit_returns"]
        == summary["balance"]
    )
    assert summary["open_payable"] - summary["supplier_credit"] == summary["balance"]
    assert summary["open_payable"] >= D("600.00")


async def test_draft_edit_clearing_vat_freeze_and_auto_approve(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    svc = SettingsService(db, t)
    await svc.set("purchasing.approval_threshold", 500)
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        t,
        supplier_id=sup.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "100.00"}],
        note="ملاحظة",
        supplier_invoice_ref="INV-9",
        supplier_invoice_date=date(2026, 12, 2),
        vat_amount="140.00",
        discount_amount="10.00",
        freight_amount="20.00",
        payment_terms_days=30,
        expected_at=date(2026, 12, 20),
    )
    assert order.status == "draft"  # over threshold
    # Edit lines only: charged VAT amount is frozen, not re-derived.
    edited = await PurchaseService.update_draft(
        db,
        t,
        order.id,
        lines=[{"variant_id": str(var.id), "quantity": 8, "unit_cost": "100.00"}],
    )
    assert edited.vat_amount == D("140.00") and edited.status == "draft"
    # Explicit nulls clear; dropping under threshold auto-approves.
    edited = await PurchaseService.update_draft(
        db,
        t,
        order.id,
        supplier_id=None,
        supplier_name=None,
        note=None,
        supplier_invoice_ref=None,
        supplier_invoice_date=None,
        discount_amount=None,
        freight_amount=None,
        payment_terms_days=None,
        expected_at=None,
        due_date=None,
        lines=[{"variant_id": str(var.id), "quantity": 4, "unit_cost": "100.00"}],
    )
    assert edited.supplier_id is None and edited.note is None
    assert edited.supplier_invoice_ref is None and edited.expected_at is None
    assert edited.discount_amount == D("0.00") and edited.freight_amount == D("0.00")
    assert edited.status == "approved"


async def test_return_good_only_receipt_cost_charges_and_cap(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await PurchaseService.create(
        db,
        t,
        supplier_id=sup.id,
        lines=[{"variant_id": str(var.id), "quantity": 10, "unit_cost": "100.00"}],
        vat_amount="140.00",
        freight_amount="60.00",
    )
    line = (await PurchaseService._lines_in(db, t, order.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        t,
        purchase_order_id=order.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 6,
                "unit_cost": "90.00",
                "condition": "good",
            },
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 2,
                "unit_cost": "90.00",
                "condition": "quarantine",
            },
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 2,
                "unit_cost": "90.00",
                "condition": "reject",
            },
        ],
    )
    await GoodsReceiptService.post(db, t, gr.id)
    # Only the 6 good units are returnable.
    with pytest.raises(ConflictError, match="still returnable|only 6"):
        await SupplierReturnService.create(
            db,
            t,
            supplier_id=sup.id,
            purchase_order_id=order.id,
            settlement="credit",
            lines=[{"variant_id": str(var.id), "quantity": 7}],
        )
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="credit",
        lines=[{"variant_id": str(var.id), "quantity": 3}],
    )
    # Goods at receipt cost 3*90=270 + charges share: returned order
    # value 300/1000 of (140 VAT + 60 freight) = 60. Total credit 330.
    assert ret.total == D("330.00")
    # Pay part of the invoice, then a second pending credit that would
    # pass the remaining payable is refused (pending review credits
    # reserve against the cap: 880 owed - 400 paid - 330 pending = 150).
    await SupplierPaymentService.create(
        db,
        t,
        supplier_id=sup.id,
        amount="400.00",
        method="bank_transfer",
        purchase_order_id=order.id,
    )
    with pytest.raises(ConflictError, match="still owed"):
        await SupplierReturnService.create(
            db,
            t,
            supplier_id=sup.id,
            purchase_order_id=order.id,
            settlement="credit",
            lines=[{"variant_id": str(var.id), "quantity": 3}],
        )


async def test_credit_accept_refused_after_invoice_paid(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=10)
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="credit",
        lines=[{"variant_id": str(var.id), "quantity": 2}],
    )
    await SupplierPaymentService.create(
        db,
        t,
        supplier_id=sup.id,
        amount="1000.00",
        method="bank_transfer",
        purchase_order_id=order.id,
    )
    with pytest.raises(ConflictError, match="still owed"):
        await SupplierReturnService.accept(db, t, ret.id)


async def test_cheque_due_before_payment_and_reverse_drawer_rules(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=10)
    today = datetime.now(UTC).date()
    with pytest.raises(ValidationError, match="cheque_due_date"):
        await SupplierPaymentService.create(
            db,
            t,
            supplier_id=sup.id,
            amount="100.00",
            method="cheque",
            purchase_order_id=order.id,
            paid_on=today,
            cheque_due_date=today - timedelta(days=1),
        )
    # Historical cheque: due after its paid_on is fine even if now past.
    cheque = await SupplierPaymentService.create(
        db,
        t,
        supplier_id=sup.id,
        amount="100.00",
        method="cheque",
        purchase_order_id=order.id,
        paid_on=today - timedelta(days=30),
        cheque_due_date=today - timedelta(days=10),
        reference="CHQ-1",
    )
    assert cheque.reference == "CHQ-1"
    # Reversing a payment that never touched a drawer must not invent
    # drawer cash by naming a session.
    with pytest.raises(ValidationError, match="drawer"):
        await SupplierPaymentService.reverse(db, t, cheque.id, session_id=uuid.uuid4())
