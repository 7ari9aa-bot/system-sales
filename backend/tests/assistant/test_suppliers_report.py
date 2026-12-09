"""shop-info-coverage item 4: the supplier RECORD, not just its invoices.

`si_finance(report=purchasing)` already answered "what did we buy and what do we owe", and it even
names suppliers inside `owed_by_supplier`. What no read exposed was the record itself: contact
name, phone, city, and whether the supplier is still active — which is exactly what the owner needs
when a delivery is late and he has to call someone.

Design sources checked for this step:

* SourceDay — "Vendor Master Data" (sourceday.com/blog/vendor-master-data/): the record is name,
  location, contacts and STATUS (active / inactive / blocked); contacts are OPERATIONAL data, not
  admin detail ("if the wrong person receives a PO, acknowledgment gets delayed"); and the record
  only becomes useful when execution data sits beside it, so each row carries the last purchase and
  the received-order count.
* Workhint — "Vendor Master Data Management Best Practices" (blog.workhint.com/blog/
  vendor-master-data-management-best-practices/): an inactive supplier must be blocked from new
  work, so an inactive record that still carries a balance is reported as a limitation instead of
  being left for someone to notice.

`owed` uses the same formula as the purchasing report and the supplier statement (received orders
minus payments minus credit returns), so the three can never disagree.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.purchasing.models import PurchaseOrder, Supplier, SupplierPayment
from tests._pos_helpers import till

D = Decimal


async def _seed_suppliers(db, tenant_ctx):
    """One active supplier we owe 3000, and one inactive with no phone we still owe 1000."""
    tid = tenant_ctx.tenant_id
    shift, _, _ = await till(db, tenant_ctx)
    warehouse_id = shift.warehouse_id if hasattr(shift, "warehouse_id") else None
    active = Supplier(
        tenant_id=tid,
        name="مصنع النور",
        company="النور للملابس",
        contact_name="أستاذ سامي",
        phone="01001234567",
        city="المحلة",
        status="active",
    )
    quiet = Supplier(tenant_id=tid, name="ورشة السلام", status="inactive")
    db.add_all([active, quiet])
    await db.flush()

    from app.modules.inventory.models import Warehouse

    wh = (
        await db.execute(
            si_tools._sql("SELECT id FROM warehouses WHERE tenant_id = :t LIMIT 1").bindparams(
                t=tid
            )
        )
    ).scalar_one_or_none()
    if wh is None:
        wh_row = Warehouse(tenant_id=tid, name="المخزن الرئيسي", code="MAIN")
        db.add(wh_row)
        await db.flush()
        wh = wh_row.id
    _ = warehouse_id

    received = datetime.now(UTC)
    db.add_all(
        [
            PurchaseOrder(
                tenant_id=tid,
                number="PO-1",
                supplier_id=active.id,
                warehouse_id=wh,
                order_date=date.today(),
                status="received",
                total=D("5000.00"),
                received_at=received,
            ),
            PurchaseOrder(
                tenant_id=tid,
                number="PO-2",
                supplier_id=quiet.id,
                warehouse_id=wh,
                order_date=date.today(),
                status="received",
                total=D("1000.00"),
                received_at=received,
            ),
        ]
    )
    await db.flush()
    db.add(
        SupplierPayment(
            tenant_id=tid,
            supplier_id=active.id,
            amount=D("2000.00"),
            method="cash",
            paid_on=date.today(),
        )
    )
    await db.flush()
    return active, quiet


@pytest.mark.asyncio
async def test_suppliers_report_gives_the_record_and_the_balance(db, tenant_ctx):
    """Who they are, how to reach them, whether they are active, and what is still owed."""
    tid = tenant_ctx.tenant_id
    await _seed_suppliers(db, tenant_ctx)

    with asking_with({"purchasing:read"}):
        result = await si_tools._finance_read(db, tid, report="suppliers", limit=10)

    assert result["status"] == "ok"
    assert result["report"] == "suppliers"
    totals = result["summary"]["totals"]
    assert totals["suppliers"] == 2
    assert totals["active"] == 1
    assert totals["inactive"] == 1
    assert totals["owed"] == "4000.00", "5000-2000 for one, 1000 for the other"
    assert totals["missing_phone"] == 1

    rows = {row["name"]: row for row in result["summary"]["suppliers"]}
    active = rows["مصنع النور"]
    assert active["phone"] == "01001234567"
    assert active["contact_name"] == "أستاذ سامي"
    assert active["city"] == "المحلة"
    assert active["owed"] == "3000.00"
    assert active["received_orders"] == 1
    assert active["last_purchase_at"] is not None
    assert active["missing_phone"] is False

    quiet = rows["ورشة السلام"]
    assert quiet["status"] == "inactive"
    assert quiet["phone"] is None
    assert quiet["missing_phone"] is True
    # The two things the owner has to act on, said out loud instead of left to be noticed.
    assert quiet["inactive_but_owes"] is True
    assert any("no phone recorded" in text for text in result["limitations"])
    assert any(
        "inactive supplier(s) still carry a balance" in text for text in result["limitations"]
    )


@pytest.mark.asyncio
async def test_a_query_narrows_to_the_supplier_being_asked_about(db, tenant_ctx):
    """«مين مورد النور؟» returns that supplier, not the whole book, and says it narrowed."""
    tid = tenant_ctx.tenant_id
    await _seed_suppliers(db, tenant_ctx)

    with asking_with({"purchasing:read"}):
        result = await si_tools._finance_read(db, tid, report="suppliers", limit=10, query="النور")

    names = [row["name"] for row in result["summary"]["suppliers"]]
    assert names == ["مصنع النور"]
    assert any("narrowed" in text for text in result["limitations"])

    # A phone is a way to find a supplier too: owners search by the number on the invoice.
    with asking_with({"purchasing:read"}):
        by_phone = await si_tools._finance_read(
            db, tid, report="suppliers", limit=10, query="01001234567"
        )
    assert [row["name"] for row in by_phone["summary"]["suppliers"]] == ["مصنع النور"]


@pytest.mark.asyncio
async def test_an_empty_supplier_book_says_no_data(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    with asking_with({"purchasing:read"}):
        result = await si_tools._finance_read(db, tid, report="suppliers", limit=10)
    assert result["status"] == "no_data"
    assert result["summary"]["totals"]["suppliers"] == 0
    assert any("no suppliers are recorded" in text for text in result["limitations"])


@pytest.mark.asyncio
async def test_suppliers_need_the_purchasing_permission(db, tenant_ctx):
    """A supplier's balance is purchasing data, so money permission alone is not enough."""
    with asking_with({"finance:read"}):
        with pytest.raises(ValidationError):
            await si_tools._finance_read(db, tenant_ctx.tenant_id, report="suppliers", limit=10)
