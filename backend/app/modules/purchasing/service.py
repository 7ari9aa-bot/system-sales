"""PURCHASING service: suppliers, purchase orders (create / receive / cancel), supplier payments,
supplier balance, and the moving-average cost.

The rules that matter (each one has a test that breaks if it is removed):
  * Money is Decimal with at most 2 places and is REJECTED, never rounded, past that.
  * Receiving an order is the ONLY thing that moves stock in and changes cost. It runs once
    (status guard + row lock), writes one `purchase` movement per line through
    InventoryService.move(), and updates the moving average in the same transaction.
  * Moving average: new = (on_hand*avg + qty*unit_cost) / (on_hand + qty), kept to 4 places.
    With no stock on hand (or negative stock) the new average IS the incoming cost.
  * Cost rows are locked before stock is read, so two receipts of one variant queue instead of
    both averaging against the same stale quantity.
  * A supplier's balance is DERIVED: received orders - net payments - accepted credit returns.
  * A received order cannot be cancelled once any of its stock has been sold or returned
    (the shelf would no longer hold what the cancel claims to take back).
  * Cash paid from an open shift writes its drawer row in the same
    transaction; every other payment is a record only.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit_row
from app.core.events.writer import add_outbox_event
from app.core.sql import LIKE_ESCAPE, like_pattern
from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.purchasing.catalog_lookup import (
    assign_missing_barcodes,
    create_inline_model,
    existing_variant_ids,
    variant_labels,
)
from app.modules.purchasing.models import (
    GOODS_RECEIPT_CONDITIONS,
    PAYMENT_METHODS,
    PO_ARRIVED_STATUSES,
    SEND_CHANNELS,
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierPayment,
    SupplierReturn,
    VariantCost,
    VariantCostHistory,
)
from app.modules.settings.service import SettingsService


def exact_money(value: object, field: str = "amount") -> Decimal:
    """`orders.money.exact_money`, with its refusals surfaced as a 422 like every other input."""
    # Function-scope on purpose: a module-load import would add an edge to `orders`.
    from app.modules.orders.money import exact_money as _exact_money

    try:
        return _exact_money(value, field)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


_CENT = Decimal("0.01")
_COST_PLACES = Decimal("0.0001")


def _inventory():
    # Lazy on purpose: purchasing -> inventory is a real dependency, but declaring it at module
    # scope would grow the cross-module import ratchet (tests/test_module_boundaries).
    from app.modules.inventory.service import InventoryService

    return InventoryService


def _numbering():
    # Document numbers live with the expenses module (it created document_counters). Lazy for the
    # same reason as the others: a declared, visible dependency without growing the module-scope
    # ratchet.
    from app.modules.expenses.service import NumberingService

    return NumberingService


def money(value: object, field: str = "amount", *, allow_zero: bool = False) -> Decimal:
    """Exactly-2-place money. Zero is allowed only where a free line is legitimate (unit cost)."""
    if allow_zero:
        try:
            if Decimal(str(value).strip()) == 0:
                return Decimal("0.00")
        except Exception:  # noqa: BLE001 - falls through to the strict validator, which names the problem
            pass
    return exact_money(value, field)


def positive_int(value: object, field: str = "quantity") -> int:
    """A quantity typed by a person: plain digits only (optionally ".0").

    "1e3" is refused, not read as 1000.
    """
    text = str(value).strip() if value is not None else ""
    if isinstance(value, bool) or not re.fullmatch(r"\d+(\.0+)?", text):
        raise ValidationError(f"{field} must be a whole number greater than zero")
    number = int(Decimal(text))
    if number <= 0:
        raise ValidationError(f"{field} must be greater than zero")
    if number > 1_000_000:
        raise ValidationError(f"{field} is too large")
    return number


def moving_average(on_hand: int, avg_cost: Decimal, qty: int, unit_cost: Decimal) -> Decimal:
    """The new average cost after receiving `qty` units at `unit_cost`.

    With nothing (or a negative quantity) on hand there is nothing to average against: the
    incoming cost becomes the cost. Never divides by zero and never goes negative.
    """
    if qty <= 0:
        raise ValidationError("received quantity must be positive")
    if on_hand <= 0:
        return Decimal(unit_cost).quantize(_COST_PLACES, rounding=ROUND_HALF_UP)
    total = Decimal(on_hand) * Decimal(avg_cost) + Decimal(qty) * Decimal(unit_cost)
    return (total / Decimal(on_hand + qty)).quantize(_COST_PLACES, rounding=ROUND_HALF_UP)


async def _record(
    session: AsyncSession,
    tenant_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    resource_type: str,
    resource_id: UUID,
    payload: dict[str, Any] | None = None,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """Audit row + outbox event, in the caller's transaction (repo rules 3/§66).

    Purchasing used to do neither: no audit trail for money decisions and no
    event downstream consumers could react to. The action name is the event
    type (`purchase_order.created`, …), registered in core event schemas.
    """
    # supplier_payments.session_id FKs pos_sessions: a service-only caller
    # (worker, script) that never imported POS would fail mapper configure
    # on flush. Registering the models here covers every mutation path.
    _pos_models()
    body = {"id": str(resource_id), **(payload or {})}
    await write_audit_row(
        session,
        tenant_id,
        actor_user_id,
        action,
        resource_type,
        str(resource_id),
        before=before,
        after=after if after is not None else body,
    )
    await add_outbox_event(
        session,
        aggregate_type=resource_type,
        aggregate_id=resource_id,
        event_type=action,
        tenant_id=tenant_id,
        payload=body,
        producer="purchasing",
    )


async def _shop_today(session: AsyncSession, tenant_id: UUID) -> date:
    """Today on the shop's clock (Africa/Cairo for an Egyptian shop), never UTC.

    A return registered at 1am Cairo used to be dated yesterday because the
    default was ``datetime.now(UTC).date()``; the same UTC day drove the
    payable-alert sweep. Declared tenant zone wins, else the country
    profile's zone (core.shop_timezone — the one shared resolution).
    """
    from zoneinfo import ZoneInfo

    from app.core.shop_timezone import shop_timezone

    # Read-only tenant clock fields; a text query keeps purchasing from
    # growing a new cross-module import edge for two columns.
    row = (
        await session.execute(
            text("SELECT timezone, country_code FROM tenants WHERE id = :tid"),
            {"tid": tenant_id},
        )
    ).one_or_none()
    zone = shop_timezone(row[0] if row else None, row[1] if row else None)
    return datetime.now(ZoneInfo(zone)).date()


def _terms_days(value: object, field: str = "payment_terms_days") -> int | None:
    """Payment terms in days: a whole number 0..3650, or None for no terms."""
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not re.fullmatch(r"\d+", str(value).strip()):
        raise ValidationError(f"{field} must be a whole number of days")
    days = int(str(value).strip())
    if days > 3650:
        raise ValidationError(f"{field} is too large")
    return days


def _document_charges(order: PurchaseOrder) -> Decimal:
    """VAT (unless already inside the prices) + freight - discount."""
    vat = Decimal("0") if order.vat_included else Decimal(order.vat_amount or 0)
    return vat + Decimal(order.freight_amount or 0) - Decimal(order.discount_amount or 0)


def _order_snapshot(order: PurchaseOrder) -> dict[str, Any]:
    return {
        "number": order.number,
        "status": order.status,
        "supplier_id": str(order.supplier_id) if order.supplier_id else None,
        "total": str(order.total),
        "due_date": order.due_date.isoformat() if order.due_date else None,
        "supplier_invoice_ref": order.supplier_invoice_ref,
    }


class SupplierService:
    @staticmethod
    def _clean(value: object, field: str, limit: int, *, required: bool = False) -> str | None:
        text = None if value is None else str(value).strip()
        if not text:
            if required:
                raise ValidationError(f"{field} is required")
            return None
        if len(text) > limit:
            raise ValidationError(f"{field} must be at most {limit} characters")
        return text

    @staticmethod
    async def create(session: AsyncSession, tenant_id: UUID, **fields: Any) -> Supplier:
        clean = SupplierService._clean
        actor_user_id = fields.pop("actor_user_id", None)
        row = Supplier(
            tenant_id=tenant_id,
            name=clean(fields.get("name"), "name", 255, required=True),
            company=clean(fields.get("company"), "company", 255),
            contact_name=clean(fields.get("contact_name"), "contact_name", 255),
            phone=clean(fields.get("phone"), "phone", 31),
            city=clean(fields.get("city"), "city", 80),
            address=clean(fields.get("address"), "address", 2000),
            notes=clean(fields.get("notes"), "notes", 2000),
            tax_registration_number=clean(
                fields.get("tax_registration_number"), "tax_registration_number", 31
            ),
            email=clean(fields.get("email"), "email", 255),
            payment_terms_days=_terms_days(fields.get("payment_terms_days")),
            status="active",
        )
        existing = (
            await session.execute(
                select(Supplier.id).where(
                    Supplier.tenant_id == tenant_id, func.lower(Supplier.name) == row.name.lower()
                )
            )
        ).first()
        if existing:
            raise ConflictError(f"a supplier named '{row.name}' already exists")
        session.add(row)
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "supplier.created",
            "supplier",
            row.id,
            {"name": row.name},
        )
        return row

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: UUID, supplier_id: UUID, *, lock: bool = False
    ) -> Supplier:
        """One supplier. `lock=True` takes the row FOR UPDATE: every money
        decision for a supplier (pay, reverse, credit return, deactivate)
        serialises on this row first, so two concurrent payers cannot both
        read the same balance and both pass the cap (double-pay)."""
        q = select(Supplier).where(Supplier.tenant_id == tenant_id, Supplier.id == supplier_id)
        row = (await session.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
        if row is None:
            raise NotFoundError("supplier not found")
        return row

    @staticmethod
    async def update(
        session: AsyncSession, tenant_id: UUID, supplier_id: UUID, **fields: Any
    ) -> Supplier:
        # Locked: deactivating a supplier must serialise with paying them.
        row = await SupplierService.get(session, tenant_id, supplier_id, lock=True)
        clean = SupplierService._clean
        actor_user_id = fields.pop("actor_user_id", None)
        before = {"status": row.status}
        limits = {
            "name": 255, "company": 255, "contact_name": 255, "phone": 31, "city": 80,
            "address": 2000, "notes": 2000, "tax_registration_number": 31, "email": 255,
        }  # fmt: skip
        for key, limit in limits.items():
            if key in fields:
                setattr(row, key, clean(fields[key], key, limit, required=(key == "name")))
        if "name" in fields and row.name:
            existing = (
                await session.execute(
                    select(Supplier.id).where(
                        Supplier.tenant_id == tenant_id,
                        Supplier.id != supplier_id,
                        func.lower(Supplier.name) == row.name.lower(),
                    )
                )
            ).first()
            if existing:
                raise ConflictError(f"a supplier named '{row.name}' already exists")
        if "status" in fields and fields["status"] is not None:
            if fields["status"] not in ("active", "inactive"):
                raise ValidationError("status must be active or inactive")
            row.status = fields["status"]
        if "payment_terms_days" in fields:
            row.payment_terms_days = _terms_days(fields["payment_terms_days"])
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "supplier.updated",
            "supplier",
            row.id,
            {"name": row.name},
            before=before,
            after={"name": row.name, "status": row.status},
        )
        return row

    @staticmethod
    async def list(
        session: AsyncSession, tenant_id: UUID, *, status: str | None = None
    ) -> list[Supplier]:
        q = select(Supplier).where(Supplier.tenant_id == tenant_id)
        if status:
            q = q.where(Supplier.status == status)
        return list((await session.execute(q.order_by(Supplier.name, Supplier.id))).scalars())

    @staticmethod
    async def received_value(
        session: AsyncSession, tenant_id: UUID, order: PurchaseOrder
    ) -> Decimal:
        """What the shop actually owes for goods that ARRIVED on one order.

        Posted goods-receipt lines that entered stock (good/quarantine) at the
        receipt cost are the truth: rejected lines never entered stock and are
        never owed, and a receipt price that differs from the order price is
        what the supplier charged. Quantity received outside a goods receipt
        (the direct full-receive path) is valued at the order line cost.
        Legacy orders received before quantity_received was maintained (status
        received, no receipt, lines still 0) keep their order total.
        """
        if order.status not in PO_ARRIVED_STATUSES:
            return Decimal("0.00")
        lines = await PurchaseService._lines_in(session, tenant_id, order.id)
        gr_rows = (
            await session.execute(
                select(
                    GoodsReceiptLine.purchase_order_line_id,
                    GoodsReceiptLine.condition,
                    func.coalesce(func.sum(GoodsReceiptLine.quantity), 0),
                    func.coalesce(
                        func.sum(GoodsReceiptLine.quantity * GoodsReceiptLine.unit_cost), 0
                    ),
                )
                .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.goods_receipt_id)
                .where(
                    GoodsReceiptLine.tenant_id == tenant_id,
                    GoodsReceipt.tenant_id == tenant_id,
                    GoodsReceipt.purchase_order_id == order.id,
                    GoodsReceipt.status == "posted",
                )
                .group_by(GoodsReceiptLine.purchase_order_line_id, GoodsReceiptLine.condition)
            )
        ).all()
        gr_qty: dict[UUID, int] = {}
        gr_kept_qty: dict[UUID, int] = {}
        gr_value = Decimal("0")
        for pol_id, condition, qty, value in gr_rows:
            gr_qty[pol_id] = gr_qty.get(pol_id, 0) + int(qty)
            if condition in ("good", "quarantine"):
                gr_value += Decimal(value)
                gr_kept_qty[pol_id] = gr_kept_qty.get(pol_id, 0) + int(qty)
        legacy = (
            not gr_rows
            and order.status == "received"
            and all(not (ln.quantity_received or 0) for ln in lines)
        )
        arrived_qty = 0
        arrived_order_value = Decimal("0")
        if legacy:
            goods = Decimal(order.total)
            arrived_qty = sum(ln.quantity for ln in lines)
            arrived_order_value = Decimal(order.total)
        else:
            direct_value = Decimal("0")
            for ln in lines:
                direct_qty = max(0, (ln.quantity_received or 0) - gr_qty.get(ln.id, 0))
                direct_value += Decimal(direct_qty) * Decimal(ln.unit_cost)
                kept_qty = gr_kept_qty.get(ln.id, 0) + direct_qty
                arrived_qty += kept_qty
                arrived_order_value += Decimal(kept_qty) * Decimal(ln.unit_cost)
            goods = gr_value + direct_value
        # Document charges (VAT/freight/discount) are owed in the same
        # proportion as the goods that ARRIVED AND WERE KEPT (good/
        # quarantine), measured at ORDER prices: a half delivery carries
        # half the invoice charges even when the receipt price differs,
        # a full (or over) delivery carries them all, and closing short
        # leaves the un-arrived share un-owed. Free goods (total 0) share
        # by quantity, so half the free cartons owe half the freight —
        # and an all-rejected delivery owes no charges at all: nothing
        # was kept, so there is nothing for freight/VAT to attach to.
        charges = _document_charges(order)
        if charges and arrived_qty > 0:
            total = Decimal(order.total)
            if legacy:
                share = Decimal("1")
            elif total > 0:
                share = min(Decimal("1"), arrived_order_value / total)
            else:
                ordered_qty = sum(ln.quantity for ln in lines)
                share = (
                    min(Decimal("1"), Decimal(arrived_qty) / Decimal(ordered_qty))
                    if ordered_qty
                    else Decimal("0")
                )
            goods = goods + charges * share
        return goods.quantize(_CENT)

    @staticmethod
    async def statement(session: AsyncSession, tenant_id: UUID, supplier_id: UUID) -> dict:
        """Derived figures for one supplier. Nothing here is stored, so it cannot drift.

        Owed = goods that arrived (posted receipt good/quarantine lines at
        receipt cost + direct-received quantity at order cost) - net payments
        - accepted credit returns. A cash refund does NOT reduce what is
        owed: the money is in the drawer, and the invoice is still paid in
        full out of it — subtracting the refund here as well would short the
        supplier by the refunded amount. `cash_returns` is reported so the
        screen can say where the money went, never netted. A `replace`
        return settles nothing until the replacement arrives as its own
        receipt/order. Partial acceptances count at their accepted total.
        """
        await SupplierService.get(session, tenant_id, supplier_id)
        orders = list(
            (
                await session.execute(
                    select(PurchaseOrder).where(
                        PurchaseOrder.tenant_id == tenant_id,
                        PurchaseOrder.supplier_id == supplier_id,
                        PurchaseOrder.status.in_(sorted(PO_ARRIVED_STATUSES)),
                    )
                )
            ).scalars()
        )
        total = Decimal("0")
        for order in orders:
            total += await SupplierService.received_value(session, tenant_id, order)
        paid_rows = (
            await session.execute(
                select(
                    SupplierPayment.reverses_payment_id.is_(None),
                    func.coalesce(func.sum(SupplierPayment.amount), 0),
                )
                .where(
                    SupplierPayment.tenant_id == tenant_id,
                    SupplierPayment.supplier_id == supplier_id,
                )
                .group_by(SupplierPayment.reverses_payment_id.is_(None))
            )
        ).all()
        paid = Decimal("0")
        for is_payment, amount in paid_rows:
            paid += Decimal(amount) if is_payment else -Decimal(amount)
        return_rows = (
            await session.execute(
                select(
                    SupplierReturn.settlement,
                    func.coalesce(func.sum(SupplierReturn.total), 0),
                )
                .where(
                    SupplierReturn.tenant_id == tenant_id,
                    SupplierReturn.supplier_id == supplier_id,
                    SupplierReturn.status.in_(["accepted", "partial"]),
                    SupplierReturn.settlement.in_(["credit", "cash"]),
                )
                .group_by(SupplierReturn.settlement)
            )
        ).all()
        settled = {str(k): Decimal(v) for k, v in return_rows}
        credit = settled.get("credit", Decimal("0")).quantize(_CENT)
        cash = settled.get("cash", Decimal("0")).quantize(_CENT)
        items = (
            await session.execute(
                select(func.count(func.distinct(PurchaseOrderLine.variant_id)))
                .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
                .where(
                    PurchaseOrderLine.removed_at.is_(None),
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.supplier_id == supplier_id,
                    PurchaseOrder.status.in_(sorted(PO_ARRIVED_STATUSES)),
                )
            )
        ).scalar_one()
        last_date = max((o.order_date for o in orders), default=None)
        total = total.quantize(_CENT)
        paid = paid.quantize(_CENT)
        return {
            "total_supplied": total,
            "orders_count": len(orders),
            "last_order_date": last_date,
            "items_count": int(items),
            "paid": paid,
            "credit_returns": credit,
            "cash_returns": cash,
            # What the shop still owes. Negative = the supplier owes the shop
            # (overpaid / credit). Cash refunds are absent on purpose (above).
            "balance": (total - paid - credit).quantize(_CENT),
        }

    @staticmethod
    async def _payable_ledger(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID | None = None,
    ) -> dict:
        """The one payable computation every money screen/cap reads.

        Per document: received value (arrived goods + pro-rated charges)
        minus payments and accepted credit returns NAMED on that document.
        Money settled at supplier level with no document named — and any
        EXCESS named settlement on a document settled past its received
        value (paid in full, then a credit return landed) — forms one pool
        per supplier that settles the oldest due documents first (FIFO).
        Netting the excess is what makes per-document aging, the supplier
        statement and the payment cap agree: without it a credit on
        invoice A left invoice B showing (and payable at) its full amount
        while the statement said less was owed — paying B in full then
        paid the credit twice.

        Returns documents with a positive NET balance (FIFO order),
        `net_by_order` for every arrived document (0 when settled),
        `balance_by_supplier` (the statement balance, may be negative),
        the leftover `unallocated` pool per supplier (supplier credit),
        and the received/paid/credit totals the summary reconciles from.
        """
        q = select(PurchaseOrder).where(
            PurchaseOrder.tenant_id == tenant_id,
            PurchaseOrder.supplier_id.is_not(None),
            PurchaseOrder.status.in_(sorted(PO_ARRIVED_STATUSES)),
        )
        if supplier_id is not None:
            q = q.where(PurchaseOrder.supplier_id == supplier_id)
        orders = list((await session.execute(q)).scalars())
        suppliers = {
            row.id: row
            for row in (
                await session.execute(select(Supplier).where(Supplier.tenant_id == tenant_id))
            ).scalars()
        }

        def _scoped(query, model):
            if supplier_id is not None:
                query = query.where(model.supplier_id == supplier_id)
            return query

        pay_rows = (
            await session.execute(
                _scoped(
                    select(
                        SupplierPayment.supplier_id,
                        SupplierPayment.purchase_order_id,
                        SupplierPayment.reverses_payment_id.is_(None),
                        func.coalesce(func.sum(SupplierPayment.amount), 0),
                    ).where(SupplierPayment.tenant_id == tenant_id),
                    SupplierPayment,
                ).group_by(
                    SupplierPayment.supplier_id,
                    SupplierPayment.purchase_order_id,
                    SupplierPayment.reverses_payment_id.is_(None),
                )
            )
        ).all()
        paid_by_po: dict[UUID, Decimal] = {}
        pool: dict[UUID, Decimal] = {}
        paid_total = Decimal("0")
        for sid, po_id, is_payment, amount in pay_rows:
            signed = Decimal(amount) if is_payment else -Decimal(amount)
            paid_total += signed
            if po_id is None:
                pool[sid] = pool.get(sid, Decimal("0")) + signed
            else:
                paid_by_po[po_id] = paid_by_po.get(po_id, Decimal("0")) + signed
        credit_rows = (
            await session.execute(
                _scoped(
                    select(
                        SupplierReturn.supplier_id,
                        SupplierReturn.purchase_order_id,
                        func.coalesce(func.sum(SupplierReturn.total), 0),
                    ).where(
                        SupplierReturn.tenant_id == tenant_id,
                        SupplierReturn.status.in_(["accepted", "partial"]),
                        SupplierReturn.settlement == "credit",
                    ),
                    SupplierReturn,
                ).group_by(SupplierReturn.supplier_id, SupplierReturn.purchase_order_id)
            )
        ).all()
        credit_by_po: dict[UUID, Decimal] = {}
        credit_total = Decimal("0")
        for sid, po_id, amount in credit_rows:
            credit_total += Decimal(amount)
            if po_id is None:
                pool[sid] = pool.get(sid, Decimal("0")) + Decimal(amount)
            else:
                credit_by_po[po_id] = credit_by_po.get(po_id, Decimal("0")) + Decimal(amount)

        documents: list[dict] = []
        net_by_order: dict[UUID, Decimal] = {}
        received_by_supplier: dict[UUID, Decimal] = {}
        received_total = Decimal("0")
        for order in orders:
            received = await SupplierService.received_value(session, tenant_id, order)
            received_total += received
            received_by_supplier[order.supplier_id] = (
                received_by_supplier.get(order.supplier_id, Decimal("0")) + received
            )
            gross = (
                received
                - paid_by_po.get(order.id, Decimal("0"))
                - credit_by_po.get(order.id, Decimal("0"))
            ).quantize(_CENT)
            net_by_order[order.id] = Decimal("0.00")
            if gross < 0:
                # Settled past its value: the excess is supplier money
                # already in hand, it offsets the supplier's other debts.
                pool[order.supplier_id] = pool.get(order.supplier_id, Decimal("0")) - gross
                continue
            if gross == 0:
                continue
            documents.append(
                {
                    "purchase_order_id": order.id,
                    "number": order.number,
                    "supplier_id": order.supplier_id,
                    "supplier_name": suppliers[order.supplier_id].name
                    if order.supplier_id in suppliers
                    else None,
                    "status": order.status,
                    "order_date": order.order_date,
                    "due_date": order.due_date,
                    "supplier_invoice_ref": order.supplier_invoice_ref,
                    "received_value": received,
                    "balance": gross,
                }
            )
        # FIFO allocation of the pool, oldest due first per supplier.
        documents.sort(
            key=lambda d: (
                str(d["supplier_id"]),
                d["due_date"] is None,
                d["due_date"] or d["order_date"],
                d["order_date"],
                d["number"],
            )
        )
        for doc in documents:
            available = pool.get(doc["supplier_id"], Decimal("0"))
            if available > 0:
                settled = min(available, doc["balance"])
                doc["balance"] = (doc["balance"] - settled).quantize(_CENT)
                pool[doc["supplier_id"]] = available - settled
            net_by_order[doc["purchase_order_id"]] = doc["balance"]
        documents = [d for d in documents if d["balance"] > 0]

        # Statement balance per supplier: received - net paid - credit,
        # over ALL their settlement rows (named or not). Suppliers with
        # payments/credits but no arrived order still carry a balance.
        balance_by_supplier: dict[UUID, Decimal] = {}
        settled_by_supplier: dict[UUID, Decimal] = {}
        for sid, _po_id, is_payment, amount in pay_rows:
            signed = Decimal(amount) if is_payment else -Decimal(amount)
            settled_by_supplier[sid] = settled_by_supplier.get(sid, Decimal("0")) + signed
        for sid, _po_id, amount in credit_rows:
            settled_by_supplier[sid] = settled_by_supplier.get(sid, Decimal("0")) + Decimal(amount)
        for sid in set(received_by_supplier) | set(settled_by_supplier):
            balance_by_supplier[sid] = (
                received_by_supplier.get(sid, Decimal("0"))
                - settled_by_supplier.get(sid, Decimal("0"))
            ).quantize(_CENT)
        return {
            "documents": documents,
            "net_by_order": net_by_order,
            "balance_by_supplier": balance_by_supplier,
            "unallocated_by_supplier": {
                sid: amount.quantize(_CENT) for sid, amount in pool.items() if amount > 0
            },
            "received_total": received_total.quantize(_CENT),
            "paid_total": paid_total.quantize(_CENT),
            "credit_total": credit_total.quantize(_CENT),
        }

    @staticmethod
    async def document_balances(
        session: AsyncSession, tenant_id: UUID, *, supplier_id: UUID | None = None
    ) -> dict[UUID, Decimal]:
        """Net balance per arrived document (named + FIFO pool settled)."""
        ledger = await SupplierService._payable_ledger(session, tenant_id, supplier_id=supplier_id)
        return ledger["net_by_order"]

    @staticmethod
    async def aging(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        as_of: date | None = None,
        supplier_id: UUID | None = None,
    ) -> dict:
        """Payables aging: what is owed, by how late it is.

        Buckets: current (not yet due), 1-30 / 31-60 / 61-90 / 90+ days
        overdue, and no_due_date for documents agreed without terms
        (never silently aged from the order date). Amounts are NET
        document balances from `_payable_ledger`, so the aging total is
        the sum of positive supplier statement balances.
        """
        as_of = as_of or await _shop_today(session, tenant_id)
        ledger = await SupplierService._payable_ledger(session, tenant_id, supplier_id=supplier_id)
        documents = ledger["documents"]

        def bucket_of(doc: dict) -> tuple[str, int | None]:
            if doc["due_date"] is None:
                return "no_due_date", None
            overdue = (as_of - doc["due_date"]).days
            if overdue <= 0:
                return "current", overdue
            if overdue <= 30:
                return "days_1_30", overdue
            if overdue <= 60:
                return "days_31_60", overdue
            if overdue <= 90:
                return "days_61_90", overdue
            return "days_90_plus", overdue

        bucket_names = (
            "current", "days_1_30", "days_31_60", "days_61_90", "days_90_plus", "no_due_date",
        )  # fmt: skip
        totals = {name: Decimal("0.00") for name in bucket_names}
        by_supplier: dict[UUID, dict] = {}
        for doc in documents:
            bucket, overdue = bucket_of(doc)
            doc["bucket"] = bucket
            doc["days_overdue"] = overdue
            totals[bucket] += doc["balance"]
            entry = by_supplier.setdefault(
                doc["supplier_id"],
                {
                    "supplier_id": doc["supplier_id"],
                    "supplier_name": doc["supplier_name"],
                    "buckets": {name: Decimal("0.00") for name in bucket_names},
                    "total": Decimal("0.00"),
                    "documents": [],
                },
            )
            entry["buckets"][bucket] += doc["balance"]
            entry["total"] += doc["balance"]
            entry["documents"].append(doc)
        totals["total"] = sum(totals.values(), Decimal("0.00"))
        totals["unallocated"] = sum(
            ledger["unallocated_by_supplier"].values(), Decimal("0.00")
        ).quantize(_CENT)
        totals["due_next_7_days"] = sum(
            (
                d["balance"]
                for d in documents
                if d["due_date"] is not None and as_of <= d["due_date"] <= as_of + timedelta(days=7)
            ),
            Decimal("0.00"),
        )
        return {
            "as_of": as_of,
            "totals": totals,
            "suppliers": sorted(
                by_supplier.values(), key=lambda e: (-e["total"], e["supplier_name"] or "")
            ),
        }

    @staticmethod
    async def payable_alerts(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        as_of: date | None = None,
        due_soon_days: int = 3,
        partial_stale_days: int = 7,
        return_stale_days: int = 7,
    ) -> list[dict]:
        """What the bell should say about purchases today (scheduler sweep).

        Due soon / overdue from the aging documents (same numbers as the
        aging screen), plus partial receipts whose remainder has been
        pending too long. Dedup keys carry the day, like low-stock: a
        persistent debt reminds once a day, not every sweep. Nothing here
        messages the supplier — alerts are internal, sending is a tap.
        """
        as_of = as_of or datetime.now(UTC).date()
        alerts: list[dict] = []
        aging = await SupplierService.aging(session, tenant_id, as_of=as_of)
        for entry in aging["suppliers"]:
            for doc in entry["documents"]:
                if doc["due_date"] is None:
                    continue
                overdue = doc["days_overdue"] or 0
                if overdue > 0:
                    kind = "supplier_payment_overdue"
                elif doc["due_date"] <= as_of + timedelta(days=due_soon_days):
                    kind = "supplier_payment_due_soon"
                else:
                    continue
                alerts.append(
                    {
                        "kind": kind,
                        "purchase_order_id": doc["purchase_order_id"],
                        "number": doc["number"],
                        "supplier_id": doc["supplier_id"],
                        "supplier_name": doc["supplier_name"],
                        "amount": doc["balance"],
                        "due_date": doc["due_date"],
                        "days_overdue": overdue,
                        "dedup_key": f"{kind}:{doc['purchase_order_id']}:{as_of.isoformat()}",
                        "action_url": "/cashier/purchases",
                    }
                )
        partials = list(
            (
                await session.execute(
                    select(PurchaseOrder).where(
                        PurchaseOrder.tenant_id == tenant_id,
                        PurchaseOrder.status == "partially_received",
                    )
                )
            ).scalars()
        )
        for order in partials:
            last_receipt = (
                await session.execute(
                    select(func.max(GoodsReceipt.received_at)).where(
                        GoodsReceipt.tenant_id == tenant_id,
                        GoodsReceipt.purchase_order_id == order.id,
                        GoodsReceipt.status == "posted",
                    )
                )
            ).scalar_one()
            since = last_receipt.date() if last_receipt else order.order_date
            if (as_of - since).days < partial_stale_days:
                continue
            lines = await PurchaseService._lines_in(session, tenant_id, order.id)
            remaining_qty = sum(
                max(
                    0,
                    ln.quantity - (ln.quantity_received or 0) - (ln.quantity_closed_short or 0),
                )
                for ln in lines
            )
            if not remaining_qty:
                continue
            supplier_name = None
            if order.supplier_id is not None:
                supplier = await SupplierService.get(session, tenant_id, order.supplier_id)
                supplier_name = supplier.name
            alerts.append(
                {
                    "kind": "purchase_partial_pending",
                    "purchase_order_id": order.id,
                    "number": order.number,
                    "supplier_id": order.supplier_id,
                    "supplier_name": supplier_name,
                    "amount": None,
                    "remaining_quantity": remaining_qty,
                    "pending_since": since,
                    "dedup_key": (f"purchase_partial_pending:{order.id}:{as_of.isoformat()}"),
                    "action_url": "/cashier/purchases",
                }
            )
        # A return parked in `review` is goods (and a claim) sitting with the
        # supplier. Past a week the owner hears about it once a day, like a
        # stale partial receipt — nothing messages the supplier.
        stale = list(
            (
                await session.execute(
                    select(SupplierReturn, Supplier.name)
                    .join(Supplier, Supplier.id == SupplierReturn.supplier_id)
                    .where(
                        SupplierReturn.tenant_id == tenant_id,
                        SupplierReturn.status == "review",
                        SupplierReturn.return_date <= as_of - timedelta(days=return_stale_days),
                    )
                )
            ).all()
        )
        for ret, supplier_name in stale:
            alerts.append(
                {
                    "kind": "supplier_return_pending",
                    "purchase_order_id": ret.purchase_order_id,
                    "supplier_return_id": ret.id,
                    "number": ret.number,
                    "supplier_id": ret.supplier_id,
                    "supplier_name": supplier_name,
                    "amount": Decimal(ret.total),
                    "due_date": None,
                    "days_overdue": (as_of - ret.return_date).days,
                    "dedup_key": f"supplier_return_pending:{ret.id}:{as_of.isoformat()}",
                    "action_url": "/cashier/supplier-returns",
                }
            )
        return alerts


class CostService:
    """Moving-average cost per variant. Only receiving writes it."""

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, variant_id: UUID) -> Decimal | None:
        row = (
            await session.execute(
                select(VariantCost.avg_cost).where(
                    VariantCost.tenant_id == tenant_id, VariantCost.variant_id == variant_id
                )
            )
        ).scalar_one_or_none()
        return None if row is None else Decimal(row)

    @staticmethod
    async def _locked(
        session: AsyncSession, tenant_id: UUID, variant_id: UUID
    ) -> VariantCost | None:
        """The cost row FOR UPDATE (creating an empty slot first so there is something to lock)."""
        await session.execute(
            pg_insert(VariantCost)
            .values(id=uuid.uuid4(), tenant_id=tenant_id, variant_id=variant_id, avg_cost=None)
            .on_conflict_do_nothing(constraint="uq_variant_costs_tenant_variant")
        )
        return (
            await session.execute(
                select(VariantCost)
                .where(VariantCost.tenant_id == tenant_id, VariantCost.variant_id == variant_id)
                .with_for_update()
            )
        ).scalar_one()

    @staticmethod
    async def total_on_hand(session: AsyncSession, tenant_id: UUID, variant_id: UUID) -> int:
        return await _inventory().total_on_hand(session, tenant_id, variant_id)

    @staticmethod
    async def apply_receipt(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        *,
        qty: int,
        unit_cost: Decimal,
        purchase_order_id: UUID,
        on_hand_before: int,
    ) -> Decimal:
        """Fold one received line into the average and append the proof. `on_hand_before` is the
        total stock BEFORE this receipt moved it (the caller reads it after taking the lock)."""
        row = await CostService._locked(session, tenant_id, variant_id)
        # avg_cost NULL = unknown: the stock already on the shelf has no recorded price, so there is
        # nothing to
        # average it with. The delivery's price is the best estimate for ALL of it (averaging it in
        # as free
        # would understate every cost from the first delivery on).
        old = None if row.avg_cost is None else Decimal(row.avg_cost)
        new = moving_average(
            on_hand_before if old is not None else 0, old or Decimal(0), qty, unit_cost
        )
        row.avg_cost = new
        session.add(
            VariantCostHistory(
                tenant_id=tenant_id,
                variant_id=variant_id,
                old_avg_cost=old,
                new_avg_cost=new,
                on_hand_before=on_hand_before,
                received_quantity=qty,
                unit_cost=unit_cost,
                purchase_order_id=purchase_order_id,
            )
        )
        await session.flush()
        return new

    @staticmethod
    async def set_opening(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        *,
        unit_cost: Decimal,
    ) -> Decimal | None:
        """Record a cost the shop typed itself, for a variant that has no cost yet.

        The moving average is only born from a receipt, so a product whose opening balance was
        entered by hand sat at ``avg_cost = NULL`` and every profit number for it read "unknown"
        until the first delivery. When the merchant states the cost on the product form we write
        it once here. It never overwrites a computed average, and it is appended to
        ``variant_cost_history`` with ``received_quantity = 0`` and no purchase order, so a typed
        cost can always be told apart from a delivered one.

        A typed ZERO is not a cost: it is the product form's untouched default,
        i.e. UNKNOWN. Recording it as a known-zero average poisoned every
        profit number (100% margin) and, because the average was then "set",
        blocked the real cost typed later. A genuinely free delivery is a
        different fact and still records its known zero through apply_receipt.
        """
        if unit_cost <= 0:
            return None
        row = await CostService._locked(session, tenant_id, variant_id)
        if row.avg_cost is not None:
            # Heal a legacy poisoned zero: an average of exactly 0 that no
            # receipt ever produced was born from a typed opening default.
            # A zero a receipt DID produce is a known free delivery and stays.
            if Decimal(row.avg_cost) != 0:
                return None
            receipt_born = (
                await session.execute(
                    select(func.count())
                    .select_from(VariantCostHistory)
                    .where(
                        VariantCostHistory.tenant_id == tenant_id,
                        VariantCostHistory.variant_id == variant_id,
                        VariantCostHistory.purchase_order_id.is_not(None),
                    )
                )
            ).scalar_one()
            if receipt_born:
                return None
        on_hand = await CostService.total_on_hand(session, tenant_id, variant_id)
        row.avg_cost = unit_cost
        session.add(
            VariantCostHistory(
                tenant_id=tenant_id,
                variant_id=variant_id,
                old_avg_cost=None,
                new_avg_cost=unit_cost,
                on_hand_before=on_hand,
                received_quantity=0,
                unit_cost=unit_cost,
                purchase_order_id=None,
            )
        )
        await session.flush()
        return unit_cost

    @staticmethod
    async def history(
        session: AsyncSession, tenant_id: UUID, variant_id: UUID, *, limit: int = 100
    ) -> list[VariantCostHistory]:
        """Every change to a variant's average cost, newest first, with what it was computed from.

        Newest first by created_at. Two receipts of one variant inside a single transaction
        share that timestamp and then fall back to id, which is stable but not chronological.
        Each row carries on_hand_before, so the true sequence can be re-derived from the rows.
        """
        q = (
            select(VariantCostHistory)
            .where(
                VariantCostHistory.tenant_id == tenant_id,
                VariantCostHistory.variant_id == variant_id,
            )
            .order_by(VariantCostHistory.created_at.desc(), VariantCostHistory.id.desc())
            .limit(limit)
        )
        return list((await session.execute(q)).scalars())


async def _label_rows(
    session: AsyncSession, tenant_id: UUID, copies: dict[UUID, int]
) -> list[dict]:
    """Barcode-label rows for {variant_id: copies}, catalog words attached."""
    labels = await variant_labels(session, tenant_id, list(copies))
    rows = []
    for variant_id, qty in copies.items():
        label = labels.get(str(variant_id), {})
        rows.append(
            {
                "variant_id": variant_id,
                "product_id": label.get("product_id"),
                "product_name": label.get("product_name"),
                "color": label.get("color"),
                "size": label.get("size"),
                "sku": label.get("sku"),
                "barcode": label.get("barcode"),
                "needs_barcode": not label.get("barcode"),
                "selling_price": label.get("selling_price"),
                "copies": qty,
            }
        )
    rows.sort(key=lambda r: (r["product_name"] or "", r["color"] or "", r["size"] or ""))
    return rows


class PurchaseService:
    @staticmethod
    async def _lines_in(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        *,
        include_removed: bool = False,
    ) -> list[PurchaseOrderLine]:
        q = select(PurchaseOrderLine).where(
            PurchaseOrderLine.tenant_id == tenant_id,
            PurchaseOrderLine.purchase_order_id == po_id,
        )
        if not include_removed:
            q = q.where(PurchaseOrderLine.removed_at.is_(None))
        return list((await session.execute(q.order_by(PurchaseOrderLine.position))).scalars())

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, po_id: UUID) -> PurchaseOrder:
        row = (
            await session.execute(
                select(PurchaseOrder).where(
                    PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == po_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("purchase order not found")
        return row

    @staticmethod
    def _clean_lines(raw_lines: list[dict]) -> list[tuple[UUID, int, Decimal, Decimal]]:
        clean: list[tuple[UUID, int, Decimal, Decimal]] = []
        seen: set[UUID] = set()
        for index, raw in enumerate(raw_lines, start=1):
            try:
                variant_id = UUID(str(raw.get("variant_id")))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError(f"line {index}: variant_id is not valid") from exc
            if variant_id in seen:
                raise ValidationError(
                    f"line {index}: the same variant appears twice; merge the quantities"
                )
            seen.add(variant_id)
            qty = positive_int(raw.get("quantity"), f"line {index} quantity")
            cost = money(raw.get("unit_cost"), f"line {index} unit_cost", allow_zero=True)
            clean.append((variant_id, qty, cost, (cost * qty).quantize(_CENT)))
        return clean

    @staticmethod
    def _clean_new_models(raw_models: list[dict] | None) -> list[dict]:
        """Validate inline models BEFORE anything is created.

        A new model at entry: title, variants each with quantity, unit cost
        and a SELLING price (the merchant prices it while the cartons are
        open). Zero-quantity variants are dropped here and never created in
        the catalog (spec default); a model left with none is refused.
        """
        models: list[dict] = []
        for m_index, raw in enumerate(raw_models or [], start=1):
            title = SupplierService._clean(raw.get("title"), f"new model {m_index} title", 200)
            if not title:
                raise ValidationError(f"new model {m_index}: title is required")
            variants: list[dict] = []
            seen_options: set[str] = set()
            for v_index, entry in enumerate(raw.get("variants") or [], start=1):
                qty_raw = entry.get("quantity")
                if qty_raw is not None and str(qty_raw).strip() in ("0", "0.0"):
                    continue  # zero-quantity variant: not created at all
                qty = positive_int(qty_raw, f"new model {m_index} variant {v_index} quantity")
                cost = money(
                    entry.get("unit_cost", raw.get("unit_cost")),
                    f"new model {m_index} variant {v_index} unit_cost",
                    allow_zero=True,
                )
                if entry.get("selling_price") is None:
                    raise ValidationError(
                        f"new model {m_index} variant {v_index}: selling_price is required"
                    )
                price = money(
                    entry.get("selling_price"),
                    f"new model {m_index} variant {v_index} selling_price",
                )
                options = entry.get("option_values") or {}
                if not isinstance(options, dict):
                    raise ValidationError(
                        f"new model {m_index} variant {v_index}: option_values must be an object"
                    )
                options = {str(k): str(v) for k, v in options.items() if str(v).strip()}
                option_key = repr(sorted(options.items()))
                if option_key in seen_options:
                    raise ValidationError(
                        f"new model {m_index}: the same colour/size appears twice; "
                        "merge the quantities"
                    )
                seen_options.add(option_key)
                variants.append(
                    {
                        "option_values": options,
                        "sku": SupplierService._clean(entry.get("sku"), "sku", 63),
                        "selling_price": price,
                        "barcode": SupplierService._clean(entry.get("barcode"), "barcode", 64),
                        "auto_barcode": bool(entry.get("auto_barcode")),
                        "quantity": qty,
                        "unit_cost": cost,
                    }
                )
            if not variants:
                raise ValidationError(
                    f"new model {m_index} ({title}): every variant has zero quantity"
                )

            def _uuid_or_none(value: object, field: str, _m: int = m_index) -> UUID | None:
                if value is None or value == "":
                    return None
                try:
                    return UUID(str(value))
                except (ValueError, TypeError) as exc:
                    raise ValidationError(f"new model {_m}: {field} is not valid") from exc

            models.append(
                {
                    "title": title,
                    "slug": SupplierService._clean(raw.get("slug"), "slug", 200),
                    "category_id": _uuid_or_none(raw.get("category_id"), "category_id"),
                    "brand_id": _uuid_or_none(raw.get("brand_id"), "brand_id"),
                    "season": SupplierService._clean(raw.get("season"), "season", 64),
                    "material": SupplierService._clean(raw.get("material"), "material", 64),
                    "variants": variants,
                }
            )
        return models

    @staticmethod
    def _document_fields(
        *,
        total: Decimal,
        supplier_invoice_ref: object = None,
        supplier_invoice_date: date | None = None,
        vat_rate: object = None,
        vat_amount: object = None,
        vat_included: bool = False,
        discount_amount: object = None,
        freight_amount: object = None,
    ) -> dict:
        """Invoice/VAT/charges, validated once for create and draft edit.

        VAT amount is the truth as charged; a rate without an amount
        computes it on (goods - discount). Both given: the amount wins and
        the rate is recorded as stated (invoices round their own way).
        """
        ref = SupplierService._clean(supplier_invoice_ref, "supplier_invoice_ref", 64)
        discount = (
            money(discount_amount, "discount_amount", allow_zero=True)
            if discount_amount is not None
            else Decimal("0.00")
        )
        freight = (
            money(freight_amount, "freight_amount", allow_zero=True)
            if freight_amount is not None
            else Decimal("0.00")
        )
        rate: Decimal | None = None
        if vat_rate is not None and str(vat_rate).strip() != "":
            try:
                rate = Decimal(str(vat_rate).strip())
            except Exception as exc:
                raise ValidationError("vat_rate must be a percent like 14") from exc
            if rate < 0 or rate > 100:
                raise ValidationError("vat_rate must be between 0 and 100")
            if rate != rate.quantize(_CENT):
                raise ValidationError("vat_rate must have at most 2 decimal places")
            rate = rate.quantize(_CENT)
        if vat_amount is not None:
            vat = money(vat_amount, "vat_amount", allow_zero=True)
        elif rate is not None:
            # Included VAT is extracted from the gross, not added on top:
            # gross 114 at 14% carries 14, not 15.96.
            base = total - discount
            vat = (
                base * rate / (Decimal("100") + rate)
                if vat_included
                else base * rate / Decimal("100")
            ).quantize(_CENT, rounding=ROUND_HALF_UP)
            if vat < 0:
                vat = Decimal("0.00")
        else:
            vat = Decimal("0.00")
        if discount > total + freight + (Decimal("0") if vat_included else vat):
            raise ValidationError("discount_amount is more than the document total")
        return {
            "supplier_invoice_ref": ref,
            "supplier_invoice_date": supplier_invoice_date,
            "vat_rate": rate,
            "vat_amount": vat,
            "vat_included": bool(vat_included),
            "discount_amount": discount,
            "freight_amount": freight,
        }

    @staticmethod
    async def _assert_invoice_ref_free(
        session: AsyncSession,
        tenant_id: UUID,
        supplier_id: UUID | None,
        ref: str | None,
        *,
        exclude_po_id: UUID | None = None,
    ) -> None:
        if supplier_id is None or not ref:
            return
        q = select(PurchaseOrder.id).where(
            PurchaseOrder.tenant_id == tenant_id,
            PurchaseOrder.supplier_id == supplier_id,
            func.lower(PurchaseOrder.supplier_invoice_ref) == ref.lower(),
        )
        if exclude_po_id is not None:
            q = q.where(PurchaseOrder.id != exclude_po_id)
        if (await session.execute(q)).first():
            raise ConflictError(f"supplier invoice '{ref}' is already recorded for this supplier")

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID | None = None,
        supplier_name: str | None = None,
        lines: list[dict],
        new_models: list[dict] | None = None,
        order_date: date | None = None,
        warehouse_id: UUID | None = None,
        note: str | None = None,
        receive_now: bool = False,
        created_by: UUID | None = None,
        expected_at: date | None = None,
        supplier_invoice_ref: str | None = None,
        supplier_invoice_date: date | None = None,
        vat_rate: object = None,
        vat_amount: object = None,
        vat_included: bool = False,
        discount_amount: object = None,
        freight_amount: object = None,
        payment_terms_days: object = None,
        due_date: date | None = None,
    ) -> PurchaseOrder:
        # «وصلت بضاعة» names a supplier three ways, all optional: an existing
        # supplier, a quick name typed at receiving time (found or created in
        # this same transaction, so a retry can never mint a second supplier
        # with the same name), or nobody at all. Both an id and a name is a
        # contradiction the caller must resolve, not a merge to guess at.
        quick_name = SupplierService._clean(supplier_name, "supplier_name", 255)
        if supplier_id is not None and quick_name:
            raise ValidationError("name the supplier once: supplier_id or supplier_name, not both")
        supplier: Supplier | None = None
        if quick_name:
            existing = (
                await session.execute(
                    select(Supplier).where(
                        Supplier.tenant_id == tenant_id,
                        func.lower(Supplier.name) == quick_name.lower(),
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                if existing.status != "active":
                    raise ConflictError("this supplier is inactive")
                supplier = existing
                supplier_id = existing.id
            else:
                supplier = await SupplierService.create(
                    session, tenant_id, name=quick_name, actor_user_id=created_by
                )
                supplier_id = supplier.id
        elif supplier_id is not None:
            supplier = await SupplierService.get(session, tenant_id, supplier_id)
            if supplier.status != "active":
                raise ConflictError("this supplier is inactive")
        # Validate EVERYTHING before creating inline models: a refused entry
        # must not leave a catalog model behind (same transaction would roll
        # back anyway, but the error should name the real problem first).
        clean = PurchaseService._clean_lines(lines or [])
        models = PurchaseService._clean_new_models(new_models)
        if not clean and not models:
            raise ValidationError("a purchase order needs at least one line")
        total_lines = len(clean) + sum(len(m["variants"]) for m in models)
        if total_lines > 200:
            raise ValidationError("a purchase order is limited to 200 lines")
        note = (note or "").strip() or None
        if note and len(note) > 255:
            raise ValidationError("note must be at most 255 characters")
        found = await existing_variant_ids(session, tenant_id, {c[0] for c in clean})
        missing = {c[0] for c in clean} - found
        if missing:
            raise NotFoundError(
                "variant not found",
                details={"variant_id": sorted(str(m) for m in missing)[0]},
            )
        goods_total = sum((c[3] for c in clean), Decimal("0")) + sum(
            (v["unit_cost"] * v["quantity"] for m in models for v in m["variants"]),
            Decimal("0"),
        )
        goods_total = goods_total.quantize(_CENT)
        doc = PurchaseService._document_fields(
            total=goods_total,
            supplier_invoice_ref=supplier_invoice_ref,
            supplier_invoice_date=supplier_invoice_date,
            vat_rate=vat_rate,
            vat_amount=vat_amount,
            vat_included=vat_included,
            discount_amount=discount_amount,
            freight_amount=freight_amount,
        )
        await PurchaseService._assert_invoice_ref_free(
            session, tenant_id, supplier_id, doc["supplier_invoice_ref"]
        )
        terms = _terms_days(payment_terms_days)
        if terms is None and supplier is not None:
            terms = supplier.payment_terms_days
        when = order_date or datetime.now(UTC).date()
        if due_date is None and terms is not None:
            due_date = (supplier_invoice_date or when) + timedelta(days=terms)

        # Inline models, same transaction, zero stock: the purchase lines
        # below are the only quantity that ever arrives.
        for model in models:
            variant_ids = await create_inline_model(
                session,
                tenant_id,
                title=model["title"],
                slug=model["slug"],
                category_id=model["category_id"],
                brand_id=model["brand_id"],
                season=model["season"],
                material=model["material"],
                variants=model["variants"],
            )
            for variant_id, entry in zip(variant_ids, model["variants"], strict=True):
                clean.append(
                    (
                        variant_id,
                        entry["quantity"],
                        entry["unit_cost"],
                        (entry["unit_cost"] * entry["quantity"]).quantize(_CENT),
                    )
                )

        warehouse = (
            await _inventory().get_warehouse(session, tenant_id, warehouse_id)
            if warehouse_id
            else await _inventory().get_default_warehouse(session, tenant_id)
        )
        order = PurchaseOrder(
            tenant_id=tenant_id,
            number=await _numbering().next_number(session, tenant_id, "PO", on=when),
            supplier_id=supplier_id,
            warehouse_id=warehouse.id,
            order_date=when,
            status="draft",
            total=goods_total,
            note=note,
            created_by_user_id=created_by,
            expected_at=expected_at,
            payment_terms_days=terms,
            due_date=due_date,
            **doc,
        )
        session.add(order)
        try:
            async with session.begin_nested():
                await session.flush()
        except IntegrityError as exc:
            # The (supplier, invoice ref) unique index is the arbiter when
            # two entries race; surface it as the conflict it is.
            if "uq_purchase_orders_supplier_invoice" in str(exc):
                raise ConflictError(
                    "that supplier invoice is already recorded for this supplier"
                ) from exc
            raise
        for position, (variant_id, qty, cost, line_total) in enumerate(clean, start=1):
            session.add(
                PurchaseOrderLine(
                    tenant_id=tenant_id,
                    position=position,
                    purchase_order_id=order.id,
                    variant_id=variant_id,
                    quantity=qty,
                    unit_cost=cost,
                    line_total=line_total,
                )
            )
        await session.flush()

        centralized = await SettingsService(session, tenant_id).value("purchasing.centralized")
        if centralized:
            order.note = (order.note or "") + " [centralized]"
            await session.flush()
            allow_independent = await SettingsService(session, tenant_id).value(
                "branch.allow_independent_purchasing"
            )
            if not allow_independent:
                order.note = (order.note or "").replace(
                    " [centralized]", ""
                ) + " [requires HQ approval]"

        await _record(
            session,
            tenant_id,
            created_by,
            "purchase_order.created",
            "purchase_order",
            order.id,
            _order_snapshot(order),
        )
        if receive_now:
            await PurchaseService.receive(session, tenant_id, order.id, created_by)
        return order

    @staticmethod
    async def create_from_reorder_suggestion(
        session: AsyncSession,
        tenant_id: UUID,
        suggestion_id: UUID,
        *,
        user_id: UUID | None = None,
        unit_cost: str | None = None,
        supplier_id: UUID | None = None,
    ) -> PurchaseOrder:
        """Approve an open reorder suggestion and create its draft PurchaseOrder (D9).

        The supplier is the caller's choice when named, else the policy's
        preferred supplier, else nobody yet: a supplier-less draft the
        merchant completes on the purchases page beats refusing the approval
        outright. The unit cost is the variant's known average cost when the
        caller states none — a draft priced at zero would understate the
        order the merchant is about to send. Everything that can refuse is
        checked BEFORE the suggestion flips to accepted, so a failed approval
        never leaves an accepted suggestion with no order behind it.
        """
        replenish = _inventory().ReplenishmentService
        suggestion = await replenish.get_suggestion(session, tenant_id, suggestion_id)
        if suggestion.status != "open":
            raise ConflictError(
                "suggestion was already approved"
                if suggestion.status == "accepted"
                else "suggestion was already dismissed"
            )
        if suggestion.source != "purchase":
            raise ValidationError("a transfer suggestion approves into a transfer, not an order")
        policy = await replenish.get_policy(
            session,
            tenant_id,
            variant_id=suggestion.variant_id,
            warehouse_id=suggestion.warehouse_id,
        )
        chosen_supplier = supplier_id or (policy.preferred_supplier_id if policy else None)
        if chosen_supplier is not None:
            supplier = await SupplierService.get(session, tenant_id, chosen_supplier)
            if supplier.status != "active":
                raise ConflictError("this supplier is inactive")
        if unit_cost is None:
            avg_cost = (
                await session.execute(
                    select(VariantCost.avg_cost).where(
                        VariantCost.tenant_id == tenant_id,
                        VariantCost.variant_id == suggestion.variant_id,
                    )
                )
            ).scalar_one_or_none()
            unit_cost = str(avg_cost) if avg_cost is not None else "0.00"
        sugg = await replenish.approve_suggestion(
            session, tenant_id, suggestion_id, user_id=user_id
        )
        return await PurchaseService.create(
            session,
            tenant_id,
            supplier_id=chosen_supplier,
            warehouse_id=sugg.warehouse_id,
            lines=[
                {
                    "variant_id": str(sugg.variant_id),
                    "quantity": sugg.suggested_quantity,
                    "unit_cost": unit_cost,
                }
            ],
            note="أمر شراء إعادة تموين من اقتراح معتمد",
            created_by=user_id,
        )

    @staticmethod
    async def update_draft(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        *,
        actor_user_id: UUID | None = None,
        **fields: Any,
    ) -> PurchaseOrder:
        """Edit a DRAFT order: lines, supplier, dates, invoice, terms.

        Draft only — once sent the document is what the supplier
        was told, and once goods arrive it is history. Lines, when given,
        replace the whole set (with inline new models allowed, same rules
        as create); the total and document charges are recomputed.
        """
        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == po_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise NotFoundError("purchase order not found")
        if order.status != "draft":
            raise ConflictError(f"only a draft purchase order can be edited (it is {order.status})")
        before = _order_snapshot(order)

        if "supplier_name" in fields or "supplier_id" in fields:
            quick_name = SupplierService._clean(fields.get("supplier_name"), "supplier_name", 255)
            supplier_id = fields.get("supplier_id")
            if supplier_id is not None and quick_name:
                raise ValidationError(
                    "name the supplier once: supplier_id or supplier_name, not both"
                )
            if quick_name:
                existing = (
                    await session.execute(
                        select(Supplier).where(
                            Supplier.tenant_id == tenant_id,
                            func.lower(Supplier.name) == quick_name.lower(),
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    if existing.status != "active":
                        raise ConflictError("this supplier is inactive")
                    order.supplier_id = existing.id
                else:
                    order.supplier_id = (
                        await SupplierService.create(
                            session, tenant_id, name=quick_name, actor_user_id=actor_user_id
                        )
                    ).id
            elif "supplier_id" in fields:
                if supplier_id is not None:
                    supplier = await SupplierService.get(session, tenant_id, supplier_id)
                    if supplier.status != "active":
                        raise ConflictError("this supplier is inactive")
                order.supplier_id = supplier_id
        if "warehouse_id" in fields and fields["warehouse_id"] is not None:
            warehouse = await _inventory().get_warehouse(session, tenant_id, fields["warehouse_id"])
            order.warehouse_id = warehouse.id
        if "order_date" in fields and fields["order_date"] is not None:
            order.order_date = fields["order_date"]
        if "expected_at" in fields:
            order.expected_at = fields["expected_at"]
        if "note" in fields:
            note = (fields["note"] or "").strip() or None
            if note and len(note) > 255:
                raise ValidationError("note must be at most 255 characters")
            order.note = note

        if "lines" in fields or "new_models" in fields:
            clean = PurchaseService._clean_lines(fields.get("lines") or [])
            models = PurchaseService._clean_new_models(fields.get("new_models"))
            if not clean and not models:
                raise ValidationError("a purchase order needs at least one line")
            if len(clean) + sum(len(m["variants"]) for m in models) > 200:
                raise ValidationError("a purchase order is limited to 200 lines")
            found = await existing_variant_ids(session, tenant_id, {c[0] for c in clean})
            missing = {c[0] for c in clean} - found
            if missing:
                raise NotFoundError(
                    "variant not found",
                    details={"variant_id": sorted(str(m) for m in missing)[0]},
                )
            for model in models:
                variant_ids = await create_inline_model(
                    session,
                    tenant_id,
                    title=model["title"],
                    slug=model["slug"],
                    category_id=model["category_id"],
                    brand_id=model["brand_id"],
                    season=model["season"],
                    material=model["material"],
                    variants=model["variants"],
                )
                for variant_id, entry in zip(variant_ids, model["variants"], strict=True):
                    clean.append(
                        (
                            variant_id,
                            entry["quantity"],
                            entry["unit_cost"],
                            (entry["unit_cost"] * entry["quantity"]).quantize(_CENT),
                        )
                    )
            # DELETE is revoked on purchase_order_lines (append-only
            # hardening): reuse the existing rows in place and tombstone
            # the surplus (removed_at), resurrecting tombstones when the
            # draft grows again. Positions are parked first so the unique
            # (order, position) never collides mid-rewrite.
            existing_rows = await PurchaseService._lines_in(
                session, tenant_id, order.id, include_removed=True
            )
            for row in existing_rows:
                row.position = row.position + 10000
            await session.flush()
            for position, (variant_id, qty, cost, line_total) in enumerate(clean, start=1):
                if position <= len(existing_rows):
                    row = existing_rows[position - 1]
                    row.variant_id = variant_id
                    row.quantity = qty
                    row.quantity_received = 0
                    row.quantity_closed_short = 0
                    row.unit_cost = cost
                    row.line_total = line_total
                    row.position = position
                    row.removed_at = None
                else:
                    session.add(
                        PurchaseOrderLine(
                            tenant_id=tenant_id,
                            position=position,
                            purchase_order_id=order.id,
                            variant_id=variant_id,
                            quantity=qty,
                            unit_cost=cost,
                            line_total=line_total,
                        )
                    )
            for row in existing_rows[len(clean) :]:
                row.removed_at = datetime.now(UTC)
                row.position = row.position - 10000 + 5000
            order.total = sum((c[3] for c in clean), Decimal("0")).quantize(_CENT)
            await session.flush()

        doc_keys = (
            "supplier_invoice_ref", "supplier_invoice_date", "vat_rate", "vat_amount",
            "vat_included", "discount_amount", "freight_amount",
        )  # fmt: skip
        if any(key in fields for key in doc_keys) or "lines" in fields:
            doc = PurchaseService._document_fields(
                total=Decimal(order.total),
                supplier_invoice_ref=fields.get("supplier_invoice_ref", order.supplier_invoice_ref),
                supplier_invoice_date=fields.get(
                    "supplier_invoice_date", order.supplier_invoice_date
                ),
                vat_rate=fields.get("vat_rate", order.vat_rate),
                vat_amount=fields.get("vat_amount"),
                vat_included=fields.get("vat_included", order.vat_included),
                discount_amount=fields.get("discount_amount", order.discount_amount),
                freight_amount=fields.get("freight_amount", order.freight_amount),
            )
            # VAT freeze: the amount as charged on the supplier invoice is
            # a document fact. Editing lines/discount/freight does NOT
            # recompute it from the rate — only an explicit new amount, an
            # explicit rate change, or toggling VAT-included (with a rate
            # to extract from) re-derives it. Clearing the rate explicitly
            # (vat_rate: null, no amount restated) clears the derived VAT;
            # clearing the amount with the rate still named recomputes
            # from that rate (handled in _document_fields above).
            if "vat_amount" not in fields:
                old_rate = None if order.vat_rate is None else Decimal(order.vat_rate)
                rate_changed = "vat_rate" in fields and doc["vat_rate"] != old_rate
                included_changed = "vat_included" in fields and bool(
                    fields["vat_included"]
                ) != bool(order.vat_included)
                if not rate_changed and not (included_changed and doc["vat_rate"] is not None):
                    doc["vat_amount"] = Decimal(order.vat_amount or 0)
            for key, value in doc.items():
                setattr(order, key, value)
        await PurchaseService._assert_invoice_ref_free(
            session,
            tenant_id,
            order.supplier_id,
            order.supplier_invoice_ref,
            exclude_po_id=order.id,
        )
        if "payment_terms_days" in fields:
            order.payment_terms_days = _terms_days(fields["payment_terms_days"])
        if "due_date" in fields:
            order.due_date = fields["due_date"]
        elif "payment_terms_days" in fields and order.payment_terms_days is not None:
            base = order.supplier_invoice_date or order.order_date
            order.due_date = base + timedelta(days=order.payment_terms_days)
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "purchase_order.updated",
            "purchase_order",
            order.id,
            _order_snapshot(order),
            before=before,
            after=_order_snapshot(order),
        )
        return order

    @staticmethod
    async def mark_sent(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        *,
        channel: str = "manual",
        actor_user_id: UUID | None = None,
    ) -> PurchaseOrder:
        """Record that a person sent the order document to the supplier.

        The system never sends by itself (spec): the screen previews the
        document, the merchant taps WhatsApp/print, and this records the
        fact. Re-sending an already-sent order is a new send, counted.
        """
        if channel not in SEND_CHANNELS:
            raise ValidationError(f"channel must be one of {sorted(SEND_CHANNELS)}")
        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == po_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise NotFoundError("purchase order not found")
        if order.status not in ("draft", "sent"):
            raise ConflictError(f"a {order.status} purchase order cannot be sent")
        order.status = "sent"
        order.sent_at = datetime.now(UTC)
        order.sent_channel = channel
        order.sent_count = (order.sent_count or 0) + 1
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "purchase_order.sent",
            "purchase_order",
            order.id,
            {**_order_snapshot(order), "channel": channel},
        )
        return order

    @staticmethod
    async def close_short(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        *,
        reason: str,
        actor_user_id: UUID | None = None,
    ) -> PurchaseOrder:
        """Close an order whose remainder will never arrive.

        The gap is written on each line (quantity_closed_short), not erased
        by editing the ordered quantity: history still shows what was
        ordered, what arrived, and what was given up on, with a reason.
        Only arrived goods are owed; draft receipts are cancelled so
        nothing can post against the closed document afterwards.
        """
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError("closing short needs a reason")
        if len(reason) > 255:
            raise ValidationError("reason must be at most 255 characters")
        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == po_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise NotFoundError("purchase order not found")
        if order.status == "closed_short":
            raise ConflictError("this purchase order is already closed short")
        if order.status in ("draft", "cancelled", "received"):
            raise ConflictError(
                f"a {order.status} purchase order cannot be closed short"
                + ("; cancel it instead" if order.status == "draft" else "")
            )
        lines = await PurchaseService._lines_in(session, tenant_id, order.id)
        closed_qty = 0
        for line in lines:
            short = max(0, line.quantity - (line.quantity_received or 0))
            line.quantity_closed_short = short
            closed_qty += short
        if not closed_qty:
            raise ConflictError("nothing is short on this purchase order")
        draft_receipts = list(
            (
                await session.execute(
                    select(GoodsReceipt).where(
                        GoodsReceipt.tenant_id == tenant_id,
                        GoodsReceipt.purchase_order_id == order.id,
                        GoodsReceipt.status == "draft",
                    )
                )
            ).scalars()
        )
        for receipt in draft_receipts:
            receipt.status = "cancelled"
        order.status = "closed_short"
        order.closed_short_at = datetime.now(UTC)
        order.closed_short_by_user_id = actor_user_id
        order.close_short_reason = reason
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "purchase_order.closed_short",
            "purchase_order",
            order.id,
            {**_order_snapshot(order), "reason": reason, "closed_quantity": closed_qty},
        )
        return order

    @staticmethod
    async def document(session: AsyncSession, tenant_id: UUID, po_id: UUID) -> dict:
        """The order document, as data: print it, preview it, WhatsApp it.

        One read model for every channel so paper and message can never
        disagree. `whatsapp_url` is a tap target for the merchant, built
        from the supplier's phone — building it sends nothing.
        """
        from urllib.parse import quote

        order = await PurchaseService.get(session, tenant_id, po_id)
        lines = await PurchaseService._lines_in(session, tenant_id, order.id)
        labels = await variant_labels(session, tenant_id, [ln.variant_id for ln in lines])
        supplier = None
        if order.supplier_id is not None:
            row = await SupplierService.get(session, tenant_id, order.supplier_id)
            supplier = {
                "id": str(row.id),
                "name": row.name,
                "company": row.company,
                "contact_name": row.contact_name,
                "phone": row.phone,
                "email": row.email,
                "address": row.address,
                "tax_registration_number": row.tax_registration_number,
            }
        doc_lines = []
        for ln in lines:
            label = labels.get(str(ln.variant_id), {})
            doc_lines.append(
                {
                    "variant_id": str(ln.variant_id),
                    "product_id": label.get("product_id"),
                    "product_name": label.get("product_name"),
                    "color": label.get("color"),
                    "size": label.get("size"),
                    "sku": label.get("sku"),
                    "barcode": label.get("barcode"),
                    "quantity": ln.quantity,
                    "quantity_received": ln.quantity_received or 0,
                    "quantity_closed_short": ln.quantity_closed_short or 0,
                    "unit_cost": Decimal(ln.unit_cost),
                    "line_total": Decimal(ln.line_total),
                    "selling_price": label.get("selling_price"),
                }
            )
        grand_total = (Decimal(order.total) + _document_charges(order)).quantize(_CENT)
        message_lines = [
            f"طلب شراء {order.number}",
            f"التاريخ: {order.order_date.isoformat()}",
        ]
        if order.expected_at:
            message_lines.append(f"التسليم المتوقع: {order.expected_at.isoformat()}")
        for item in doc_lines:
            name = item["product_name"] or item["sku"] or "صنف"
            detail = " / ".join(x for x in (item["color"], item["size"]) if x)
            message_lines.append(
                f"- {name}{f' ({detail})' if detail else ''}: "
                f"{item['quantity']} × {item['unit_cost']:.2f} = {item['line_total']:.2f}"
            )
        message_lines.append(f"الإجمالي: {grand_total:.2f}")
        if order.due_date:
            message_lines.append(f"الاستحقاق: {order.due_date.isoformat()}")
        message_text = "\n".join(message_lines)
        whatsapp_url = None
        if supplier and supplier["phone"]:
            digits = re.sub(r"\D", "", supplier["phone"])
            if digits.startswith("0"):
                # Egyptian local format (0100…) -> international for wa.me.
                digits = "20" + digits[1:]
            if digits:
                whatsapp_url = f"https://wa.me/{digits}?text={quote(message_text)}"
        return {
            "id": str(order.id),
            "number": order.number,
            "status": order.status,
            "order_date": order.order_date.isoformat(),
            "expected_at": order.expected_at.isoformat() if order.expected_at else None,
            "due_date": order.due_date.isoformat() if order.due_date else None,
            "payment_terms_days": order.payment_terms_days,
            "supplier": supplier,
            "supplier_invoice_ref": order.supplier_invoice_ref,
            "supplier_invoice_date": (
                order.supplier_invoice_date.isoformat() if order.supplier_invoice_date else None
            ),
            "lines": doc_lines,
            "goods_total": Decimal(order.total),
            "vat_rate": Decimal(order.vat_rate) if order.vat_rate is not None else None,
            "vat_amount": Decimal(order.vat_amount or 0),
            "vat_included": bool(order.vat_included),
            "discount_amount": Decimal(order.discount_amount or 0),
            "freight_amount": Decimal(order.freight_amount or 0),
            "grand_total": grand_total,
            "note": order.note,
            "sent_at": order.sent_at.isoformat() if order.sent_at else None,
            "sent_channel": order.sent_channel,
            "sent_count": order.sent_count or 0,
            "message_text": message_text,
            "whatsapp_url": whatsapp_url,
        }

    @staticmethod
    async def barcode_labels(session: AsyncSession, tenant_id: UUID, po_id: UUID) -> list[dict]:
        """Barcode handoff for an order: copies = GOOD quantity received.

        Posted receipt good lines plus direct-received quantity (received
        outside a receipt). Damaged/quarantined/ordered-but-not-arrived
        units get no label — a label for goods not on the shelf is a lie
        waiting to be scanned.
        """
        order = await PurchaseService.get(session, tenant_id, po_id)
        lines = await PurchaseService._lines_in(session, tenant_id, order.id)
        gr_rows = (
            await session.execute(
                select(
                    GoodsReceiptLine.purchase_order_line_id,
                    GoodsReceiptLine.condition,
                    func.coalesce(func.sum(GoodsReceiptLine.quantity), 0),
                )
                .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.goods_receipt_id)
                .where(
                    GoodsReceiptLine.tenant_id == tenant_id,
                    GoodsReceipt.tenant_id == tenant_id,
                    GoodsReceipt.purchase_order_id == order.id,
                    GoodsReceipt.status == "posted",
                )
                .group_by(GoodsReceiptLine.purchase_order_line_id, GoodsReceiptLine.condition)
            )
        ).all()
        good_by_line: dict[UUID, int] = {}
        gr_total_by_line: dict[UUID, int] = {}
        for pol_id, condition, qty in gr_rows:
            gr_total_by_line[pol_id] = gr_total_by_line.get(pol_id, 0) + int(qty)
            if condition == "good":
                good_by_line[pol_id] = good_by_line.get(pol_id, 0) + int(qty)
        # Legacy fully-received orders predate quantity_received: their
        # ordered quantity is what arrived good (same rule as payable).
        legacy = (
            not gr_rows
            and order.status == "received"
            and all(not (ln.quantity_received or 0) for ln in lines)
        )
        copies: dict[UUID, int] = {}
        for ln in lines:
            direct = max(0, (ln.quantity_received or 0) - gr_total_by_line.get(ln.id, 0))
            qty = ln.quantity if legacy else good_by_line.get(ln.id, 0) + direct
            if qty:
                copies[ln.variant_id] = copies.get(ln.variant_id, 0) + qty
        return await _label_rows(session, tenant_id, copies)

    @staticmethod
    async def assign_missing_barcodes(
        session: AsyncSession, tenant_id: UUID, po_id: UUID, actor_user_id: UUID | None = None
    ) -> list[dict]:
        """Assign shop barcodes to this order's received-good variants."""
        labels = await PurchaseService.barcode_labels(session, tenant_id, po_id)
        missing = [row["variant_id"] for row in labels if row["needs_barcode"]]
        if missing:
            await assign_missing_barcodes(session, tenant_id, missing)
            await _record(
                session,
                tenant_id,
                actor_user_id,
                "purchase_order.barcodes_assigned",
                "purchase_order",
                po_id,
                {"variant_ids": [str(v) for v in missing], "count": len(missing)},
            )
            labels = await PurchaseService.barcode_labels(session, tenant_id, po_id)
        return labels

    @staticmethod
    async def summary(session: AsyncSession, tenant_id: UUID) -> dict:
        """The purchases screen header, reconciled with the statements.

        Money figures come from the one payable ledger, so they tie out:
        total_received - paid - credit_returns = balance (sum of supplier
        statement balances), and open_payable - supplier_credit = balance
        (open_payable sums only suppliers still owed; supplier_credit is
        what overpaid/credited suppliers hold for the shop). The screen
        must read these, never re-sum a page of orders client-side.
        """
        today = datetime.now(UTC).date()
        status_rows = (
            await session.execute(
                select(PurchaseOrder.status, func.count())
                .where(PurchaseOrder.tenant_id == tenant_id)
                .group_by(PurchaseOrder.status)
            )
        ).all()
        counts = {str(k): int(v) for k, v in status_rows}
        aging = await SupplierService.aging(session, tenant_id, as_of=today)
        totals = aging["totals"]
        ledger = await SupplierService._payable_ledger(session, tenant_id)
        overdue = (
            totals["days_1_30"]
            + totals["days_31_60"]
            + totals["days_61_90"]
            + totals["days_90_plus"]
        )
        balance = (
            ledger["received_total"] - ledger["paid_total"] - ledger["credit_total"]
        ).quantize(_CENT)
        partial_orders = list(
            (
                await session.execute(
                    select(PurchaseOrder).where(
                        PurchaseOrder.tenant_id == tenant_id,
                        PurchaseOrder.status == "partially_received",
                    )
                )
            ).scalars()
        )
        pending_value = Decimal("0.00")
        pending_qty = 0
        for order in partial_orders:
            for ln in await PurchaseService._lines_in(session, tenant_id, order.id):
                remaining = max(
                    0,
                    ln.quantity - (ln.quantity_received or 0) - (ln.quantity_closed_short or 0),
                )
                pending_qty += remaining
                pending_value += Decimal(remaining) * Decimal(ln.unit_cost)
        # Pieces that arrived and were kept (good/quarantine/direct), all
        # arrived orders including supplier-less ones: quantity_received
        # counts every condition, so rejected/quarantined receipt units
        # come back off; legacy received orders count their ordered qty.
        line_rows = (
            await session.execute(
                select(
                    PurchaseOrder.id,
                    PurchaseOrder.status,
                    PurchaseOrderLine.quantity,
                    PurchaseOrderLine.quantity_received,
                )
                .join(
                    PurchaseOrderLine,
                    PurchaseOrderLine.purchase_order_id == PurchaseOrder.id,
                )
                .where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrderLine.tenant_id == tenant_id,
                    PurchaseOrderLine.removed_at.is_(None),
                    PurchaseOrder.status.in_(sorted(PO_ARRIVED_STATUSES)),
                )
            )
        ).all()
        not_kept = (
            await session.execute(
                select(
                    GoodsReceipt.purchase_order_id,
                    func.coalesce(func.sum(GoodsReceiptLine.quantity), 0),
                )
                .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.goods_receipt_id)
                .where(
                    GoodsReceiptLine.tenant_id == tenant_id,
                    GoodsReceipt.tenant_id == tenant_id,
                    GoodsReceipt.status == "posted",
                    GoodsReceiptLine.condition.in_(["reject", "quarantine"]),
                )
                .group_by(GoodsReceipt.purchase_order_id)
            )
        ).all()
        not_kept_by_order = {oid: int(qty) for oid, qty in not_kept}
        gr_orders = {
            oid
            for (oid,) in (
                await session.execute(
                    select(GoodsReceipt.purchase_order_id).where(
                        GoodsReceipt.tenant_id == tenant_id,
                        GoodsReceipt.status == "posted",
                    )
                )
            ).all()
        }
        by_order: dict[UUID, list] = {}
        for oid, status, qty, received in line_rows:
            by_order.setdefault(oid, []).append((status, qty, received or 0))
        pieces_received = 0
        for oid, rows in by_order.items():
            if (
                rows[0][0] == "received"
                and oid not in gr_orders
                and all(received == 0 for _st, _q, received in rows)
            ):
                pieces_received += sum(qty for _st, qty, _r in rows)
            else:
                pieces_received += max(
                    0,
                    sum(received for _st, _q, received in rows) - not_kept_by_order.get(oid, 0),
                )
        return {
            "counts_by_status": counts,
            "invoices_total": sum(counts.values()),
            "open_payable": totals["total"],
            "overdue": overdue.quantize(_CENT),
            "due_next_7_days": totals["due_next_7_days"],
            "unallocated": totals["unallocated"],
            "total_received": ledger["received_total"],
            "paid": ledger["paid_total"],
            "credit_returns": ledger["credit_total"],
            "balance": balance,
            "supplier_credit": (totals["total"] - balance).quantize(_CENT),
            "unpaid_count": sum(len(e["documents"]) for e in aging["suppliers"]),
            "pieces_received": pieces_received,
            "partial_pending_orders": len(partial_orders),
            "partial_pending_quantity": pending_qty,
            "partial_pending_value": pending_value.quantize(_CENT),
        }

    @staticmethod
    async def receive(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> PurchaseOrder:
        """Put the goods on the shelf and fold their cost into the average. Runs exactly once."""
        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == po_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise NotFoundError("purchase order not found")
        if order.status == "received":
            raise ConflictError("this purchase order is already received")
        if order.status == "cancelled":
            raise ConflictError("a cancelled purchase order cannot be received")
        if order.status == "closed_short":
            raise ConflictError("a closed-short purchase order cannot receive more goods")

        lines = await PurchaseService._lines_in(session, tenant_id, order.id)
        # INV-01: a partially received order (goods receipt) still owes only
        # the REMAINING quantity per line. Moving the full ordered quantity
        # again double-counted stock, average cost and FIFO layers for units
        # already on the shelf.
        remaining = {
            ln.id: max(
                0,
                ln.quantity - (ln.quantity_received or 0) - (ln.quantity_closed_short or 0),
            )
            for ln in lines
        }
        if lines and not any(remaining.values()):
            raise ConflictError("this purchase order is already fully received")
        # When quality check on receipt is enabled, a goods receipt must be
        # posted through the quality inspection flow, not applied directly here.
        quality_required = await SettingsService(session, tenant_id).value(
            "inventory.quality_check_on_receipt"
        )
        if quality_required:
            raise ValidationError(
                "quality check on receipt is enabled; receive through a goods receipt "
                "with a quality inspection instead"
            )
        # Variants in a stable order: two receipts that share variants lock them in the same order,
        # so they queue instead of deadlocking.
        for line in sorted(lines, key=lambda x: str(x.variant_id)):
            qty = remaining[line.id]
            if qty <= 0:
                continue
            await CostService._locked(session, tenant_id, line.variant_id)
            before = await CostService.total_on_hand(session, tenant_id, line.variant_id)
            await _inventory().move(
                session,
                tenant_id,
                line.variant_id,
                order.warehouse_id,
                direction="in",
                quantity=qty,
                reason="purchase",
                reference_type="purchase_order",
                reference_id=order.id,
                actor_user_id=actor_user_id,
            )
            await CostService.apply_receipt(
                session,
                tenant_id,
                line.variant_id,
                qty=qty,
                unit_cost=Decimal(line.unit_cost),
                purchase_order_id=order.id,
                on_hand_before=before,
            )
            # A receipt without its FIFO layer would later sell at the wrong cost, so a failure
            # here must fail the whole receipt, not be swallowed.
            await _inventory().ValuationService.create_cost_layer(
                session,
                tenant_id,
                variant_id=line.variant_id,
                warehouse_id=order.warehouse_id,
                quantity=qty,
                unit_cost=Decimal(line.unit_cost),
                source_type="purchase_order",
                source_id=order.id,
            )
            line.quantity_received = (line.quantity_received or 0) + qty
        order.status = "received"
        order.received_at = datetime.now(UTC)
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "purchase_order.received",
            "purchase_order",
            order.id,
            _order_snapshot(order),
        )
        return order

    @staticmethod
    async def cancel(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> PurchaseOrder:
        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == po_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise NotFoundError("purchase order not found")
        if order.status == "cancelled":
            raise ConflictError("this purchase order is already cancelled")
        if order.status == "closed_short":
            raise ConflictError(
                "a closed-short purchase order cannot be cancelled: goods arrived on it"
            )
        if order.status in ("received", "partially_received"):
            # Cancelling a received order would have to take its stock back off the shelf and unwind
            # the average cost. That is only honest while nothing else has touched those variants;
            # the correct, auditable way once stock moved is a supplier return. A PARTIALLY
            # received order is the same: cancelling it kept the stock and erased the payable
            # from the supplier statement (INV-03).
            raise ConflictError(
                "a received purchase order cannot be cancelled: register a supplier return instead"
            )
        cancel_lines = await PurchaseService._lines_in(session, tenant_id, order.id)
        if any((ln.quantity_received or 0) > 0 for ln in cancel_lines):
            raise ConflictError(
                "goods have already arrived on this purchase order: "
                "register a supplier return instead of cancelling it"
            )
        paid = await PurchaseService.paid_for(session, tenant_id, order.id)
        if paid > 0:
            raise ConflictError(
                "this purchase order has payments: reverse them before cancelling it"
            )
        # Draft receipts against a cancelled order must not stay postable.
        draft_receipts = list(
            (
                await session.execute(
                    select(GoodsReceipt).where(
                        GoodsReceipt.tenant_id == tenant_id,
                        GoodsReceipt.purchase_order_id == order.id,
                        GoodsReceipt.status == "draft",
                    )
                )
            ).scalars()
        )
        for receipt in draft_receipts:
            receipt.status = "cancelled"
        order.status = "cancelled"
        order.cancelled_at = datetime.now(UTC)
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "purchase_order.cancelled",
            "purchase_order",
            order.id,
            _order_snapshot(order),
        )
        return order

    @staticmethod
    async def paid_for(session: AsyncSession, tenant_id: UUID, po_id: UUID) -> Decimal:
        rows = (
            await session.execute(
                select(
                    SupplierPayment.reverses_payment_id.is_(None),
                    func.coalesce(func.sum(SupplierPayment.amount), 0),
                )
                .where(
                    SupplierPayment.tenant_id == tenant_id,
                    SupplierPayment.purchase_order_id == po_id,
                )
                .group_by(SupplierPayment.reverses_payment_id.is_(None))
            )
        ).all()
        net = Decimal("0")
        for is_payment, amount in rows:
            net += Decimal(amount) if is_payment else -Decimal(amount)
        return net.quantize(_CENT)

    @staticmethod
    def payment_state(total: Decimal, paid: Decimal) -> str:
        if paid <= 0:
            return "unpaid"
        return "paid" if paid >= total else "partial"

    @staticmethod
    async def list(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID | None = None,
        status: str | None = None,
        search: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        overdue_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[PurchaseOrder]:
        q = select(PurchaseOrder).where(PurchaseOrder.tenant_id == tenant_id)
        if supplier_id:
            q = q.where(PurchaseOrder.supplier_id == supplier_id)
        if status:
            q = q.where(PurchaseOrder.status == status)
        if date_from is not None:
            q = q.where(PurchaseOrder.order_date >= date_from)
        if date_to is not None:
            q = q.where(PurchaseOrder.order_date <= date_to)
        if overdue_only:
            q = q.where(
                PurchaseOrder.due_date.is_not(None),
                PurchaseOrder.due_date < datetime.now(UTC).date(),
                PurchaseOrder.status.in_(sorted(PO_ARRIVED_STATUSES)),
            )
        if search and search.strip():
            needle = like_pattern(search.strip())
            q = q.outerjoin(
                Supplier,
                (Supplier.id == PurchaseOrder.supplier_id)
                & (Supplier.tenant_id == PurchaseOrder.tenant_id),
            ).where(
                PurchaseOrder.number.ilike(needle, escape=LIKE_ESCAPE)
                | PurchaseOrder.supplier_invoice_ref.ilike(needle, escape=LIKE_ESCAPE)
                | Supplier.name.ilike(needle, escape=LIKE_ESCAPE)
            )
        q = q.order_by(
            PurchaseOrder.order_date.desc(), PurchaseOrder.created_at.desc(), PurchaseOrder.id
        )
        return list((await session.execute(q.limit(limit).offset(offset))).scalars())


class SupplierPaymentService:
    @staticmethod
    async def list(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID | None = None,
        purchase_order_id: UUID | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[SupplierPayment]:
        """Payments newest first. A reversal is its own row, pointing at the payment it cancels."""
        q = select(SupplierPayment).where(SupplierPayment.tenant_id == tenant_id)
        if supplier_id:
            q = q.where(SupplierPayment.supplier_id == supplier_id)
        if purchase_order_id:
            q = q.where(SupplierPayment.purchase_order_id == purchase_order_id)
        q = q.order_by(
            SupplierPayment.paid_on.desc(), SupplierPayment.created_at.desc(), SupplierPayment.id
        )
        return list((await session.execute(q.limit(limit).offset(offset))).scalars())

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID,
        amount: object,
        method: str,
        purchase_order_id: UUID | None = None,
        paid_on: date | None = None,
        session_id: UUID | None = None,
        note: str | None = None,
        reference: str | None = None,
        cheque_due_date: date | None = None,
        created_by: UUID | None = None,
    ) -> SupplierPayment:
        # Lock the supplier row FIRST: the cap below reads the whole
        # payable ledger, so every payer (named, unallocated, reversal,
        # credit return) must queue on the same row or two concurrent
        # payments both pass against the same balance.
        supplier = await SupplierService.get(session, tenant_id, supplier_id, lock=True)
        if supplier.status != "active":
            raise ConflictError("an inactive supplier cannot be paid")
        today = datetime.now(UTC).date()
        if paid_on is not None and paid_on > today:
            raise ValidationError("paid_on cannot be in the future")
        if method not in PAYMENT_METHODS:
            raise ValidationError(f"method must be one of {sorted(PAYMENT_METHODS)}")
        if cheque_due_date is not None and method != "cheque":
            raise ValidationError("cheque_due_date only belongs to a cheque payment")
        if method == "cheque" and cheque_due_date is None:
            raise ValidationError("a cheque payment needs its cheque_due_date")
        if cheque_due_date is not None and cheque_due_date < (paid_on or today):
            # A cheque cannot fall due before it was handed over; a due
            # date in the past relative to the payment day is a typo that
            # would age the cheque as already bounced/overdue.
            raise ValidationError("cheque_due_date cannot be before the payment date")
        reference = SupplierService._clean(reference, "reference", 64)
        value = exact_money(amount)
        note = (note or "").strip() or None
        if note and len(note) > 255:
            raise ValidationError("note must be at most 255 characters")

        ledger = await SupplierService._payable_ledger(session, tenant_id, supplier_id=supplier_id)
        if purchase_order_id is not None:
            order = await PurchaseService.get(session, tenant_id, purchase_order_id)
            if order.supplier_id is None:
                raise ValidationError(
                    "that purchase order names no supplier: there is nobody to pay"
                )
            if order.supplier_id != supplier_id:
                raise ValidationError("that purchase order belongs to another supplier")
            if order.status not in PO_ARRIVED_STATUSES:
                raise ConflictError("only a purchase order with goods received can be paid")
            await session.execute(
                select(PurchaseOrder.id)
                .where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.id == order.id,
                )
                .with_for_update()
            )
            # NET owed on this document: received value minus named
            # payments/credits minus the FIFO share of unallocated money
            # and excess settlement from the supplier's other documents.
            # Capping at the named-only figure let an unallocated payment
            # settle the invoice and a named payment settle it again.
            owed = ledger["net_by_order"].get(order.id, Decimal("0.00"))
            if value > owed:
                raise ConflictError(
                    f"the payment ({value}) is more than what is still owed on the order ({owed})"
                )
        else:
            balance = ledger["balance_by_supplier"].get(supplier_id, Decimal("0.00"))
            if value > balance:
                raise ConflictError(
                    f"the payment ({value}) is more than the supplier balance ({balance})"
                )

        # Paying a supplier in cash out of the till must leave the drawer ledger in the SAME
        # transaction, or the close reports a shortage equal to the payment and nobody can explain
        # it. Only cash touches the drawer: a card or bank transfer names no shift.
        drawer_session = None
        if session_id is not None:
            if method != "cash":
                raise ValidationError(
                    "only a cash payment comes out of a cash drawer: "
                    f"record this {method} payment without a shift"
                )
            drawer_session = await _open_drawer(session, tenant_id, session_id)

        payment = SupplierPayment(
            tenant_id=tenant_id,
            supplier_id=supplier_id,
            purchase_order_id=purchase_order_id,
            amount=value,
            method=method,
            paid_on=paid_on or datetime.now(UTC).date(),
            session_id=drawer_session.id if drawer_session is not None else None,
            note=note,
            reference=reference,
            cheque_due_date=cheque_due_date,
            created_by_user_id=created_by,
        )
        session.add(payment)
        await session.flush()
        if drawer_session is not None:
            await _drawer_row(
                session,
                tenant_id,
                drawer_session.id,
                direction="out",
                amount=value,
                reference_type="supplier_payment",
                reference_id=payment.id,
                notes=(note or "supplier payment")[:255],
                actor_user_id=created_by,
            )
            await session.flush()
        await _record(
            session,
            tenant_id,
            created_by,
            "supplier_payment.created",
            "supplier_payment",
            payment.id,
            {
                "supplier_id": str(supplier_id),
                "purchase_order_id": str(purchase_order_id) if purchase_order_id else None,
                "amount": str(value),
                "method": method,
            },
        )
        return payment

    @staticmethod
    async def reverse(
        session: AsyncSession,
        tenant_id: UUID,
        payment_id: UUID,
        *,
        session_id: UUID | None = None,
        created_by: UUID | None = None,
        note: str | None = None,
    ) -> SupplierPayment:
        """Undo a mistaken payment with its own reversing row (INV-10).

        The model/statement always supported reversal rows and PO cancel told
        the shop to "reverse them first", but nothing could create one.
        Cash that left a drawer comes back into a drawer: name the open shift
        it returns to (the original shift may be closed by now).
        """
        # No FOR UPDATE: supplier_payments is append-only (UPDATE revoked
        # from the app role). The unique (tenant, reverses_payment_id)
        # constraint is the concurrency guard against a double reversal.
        original = (
            await session.execute(
                select(SupplierPayment).where(
                    SupplierPayment.tenant_id == tenant_id,
                    SupplierPayment.id == payment_id,
                )
            )
        ).scalar_one_or_none()
        if original is None:
            raise NotFoundError("supplier payment not found")
        # Serialise with payments/credit returns for this supplier, then
        # re-check the reversal under that lock (the unique constraint
        # remains the backstop).
        await SupplierService.get(session, tenant_id, original.supplier_id, lock=True)
        if original.reverses_payment_id is not None:
            raise ConflictError("a reversal cannot itself be reversed")
        existing = (
            await session.execute(
                select(SupplierPayment.id).where(
                    SupplierPayment.tenant_id == tenant_id,
                    SupplierPayment.reverses_payment_id == payment_id,
                )
            )
        ).first()
        if existing:
            raise ConflictError("this payment has already been reversed")
        drawer_session = None
        if session_id is not None:
            if original.session_id is None:
                # The original never touched a drawer: putting the reversal
                # into one invents cash in the till that never left it.
                raise ValidationError(
                    "this payment did not come out of a cash drawer: "
                    "its reversal does not go into one"
                )
            if original.method != "cash":
                raise ValidationError("only a cash payment reversal returns money to a cash drawer")
            drawer_session = await _open_drawer(session, tenant_id, session_id)
        elif original.session_id is not None:
            raise ValidationError(
                "this payment left a cash drawer: name the open shift the cash returns to"
            )
        reversal = SupplierPayment(
            tenant_id=tenant_id,
            supplier_id=original.supplier_id,
            purchase_order_id=original.purchase_order_id,
            amount=original.amount,
            method=original.method,
            paid_on=datetime.now(UTC).date(),
            session_id=drawer_session.id if drawer_session is not None else None,
            reverses_payment_id=original.id,
            reference=original.reference,
            cheque_due_date=original.cheque_due_date,
            note=(note or "reversal of mistaken payment")[:255],
            created_by_user_id=created_by,
        )
        session.add(reversal)
        await session.flush()
        if drawer_session is not None:
            await _drawer_row(
                session,
                tenant_id,
                drawer_session.id,
                direction="in",
                amount=exact_money(original.amount),
                reference_type="supplier_payment_reversal",
                reference_id=reversal.id,
                notes="supplier payment reversal",
                actor_user_id=created_by,
            )
            await session.flush()
        await _record(
            session,
            tenant_id,
            created_by,
            "supplier_payment.reversed",
            "supplier_payment",
            reversal.id,
            {
                "supplier_id": str(original.supplier_id),
                "reverses_payment_id": str(original.id),
                "amount": str(original.amount),
                "method": original.method,
            },
        )
        return reversal


class SupplierReturnService:
    """Goods going back to a supplier.

    Two moments, on purpose: REGISTERING takes the goods off the shelf (they physically left) and
    parks the return in `review`; the supplier's ACCEPTANCE records its value on the supplier
    statement (credit, cash or replacement) without touching a drawer. A rejection brings the
    goods back to the shelf.
    """

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: UUID, return_id: UUID, *, lock: bool = False
    ) -> SupplierReturn:
        q = select(SupplierReturn).where(
            SupplierReturn.tenant_id == tenant_id, SupplierReturn.id == return_id
        )
        row = (await session.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
        if row is None:
            raise NotFoundError("supplier return not found")
        return row

    @staticmethod
    async def lines_of(session: AsyncSession, tenant_id: UUID, return_id: UUID) -> list:
        from app.modules.purchasing.models import SupplierReturnLine

        return list(
            (
                await session.execute(
                    select(SupplierReturnLine)
                    .where(
                        SupplierReturnLine.tenant_id == tenant_id,
                        SupplierReturnLine.supplier_return_id == return_id,
                    )
                    .order_by(SupplierReturnLine.position)
                )
            ).scalars()
        )

    @staticmethod
    async def _returned_so_far(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        variant_id: UUID,
        *,
        exclude: UUID | None = None,
    ) -> int:
        """Units already sent back against an order and still gone.

        Rejected/cancelled returns came back to the shelf: not counted. A
        partial acceptance counts only its accepted units — the refused
        remainder is back on the shelf and may be returned again.
        """
        from sqlalchemy import case

        from app.modules.purchasing.models import SupplierReturnLine

        gone = case(
            (
                SupplierReturn.status == "partial",
                func.coalesce(SupplierReturnLine.accepted_quantity, 0),
            ),
            else_=SupplierReturnLine.quantity,
        )
        q = (
            select(func.coalesce(func.sum(gone), 0))
            .join(SupplierReturn, SupplierReturn.id == SupplierReturnLine.supplier_return_id)
            .where(
                SupplierReturn.tenant_id == tenant_id,
                SupplierReturn.purchase_order_id == po_id,
                SupplierReturn.status.not_in(["rejected", "cancelled"]),
                SupplierReturnLine.variant_id == variant_id,
            )
        )
        if exclude:
            q = q.where(SupplierReturn.id != exclude)
        return int((await session.execute(q)).scalar_one())

    @staticmethod
    async def _pending_credit(
        session: AsyncSession,
        tenant_id: UUID,
        supplier_id: UUID,
        *,
        purchase_order_id: UUID | None = None,
    ) -> Decimal:
        """Credit returns registered but not yet accepted: they reserve
        payable, so a second return cannot promise the same money."""
        q = select(func.coalesce(func.sum(SupplierReturn.total), 0)).where(
            SupplierReturn.tenant_id == tenant_id,
            SupplierReturn.supplier_id == supplier_id,
            SupplierReturn.status == "review",
            SupplierReturn.settlement == "credit",
        )
        if purchase_order_id is not None:
            q = q.where(SupplierReturn.purchase_order_id == purchase_order_id)
        return Decimal((await session.execute(q)).scalar_one())

    @staticmethod
    async def _assert_credit_within_payable(
        session: AsyncSession,
        tenant_id: UUID,
        supplier_id: UUID,
        purchase_order_id: UUID | None,
        amount: Decimal,
        *,
        reserve_pending: bool,
    ) -> None:
        """A credit return settles payable; it cannot exceed it.

        Capped by BOTH the document's net balance (named + FIFO pool)
        and the supplier's statement balance. At registration pending
        review credits reserve their share; at acceptance the ledger
        itself is the cap (money may have been paid since registration).
        Caller must hold the supplier row lock.
        """
        ledger = await SupplierService._payable_ledger(session, tenant_id, supplier_id=supplier_id)
        balance = ledger["balance_by_supplier"].get(supplier_id, Decimal("0.00"))
        cap = max(balance, Decimal("0.00"))
        if reserve_pending:
            cap -= await SupplierReturnService._pending_credit(session, tenant_id, supplier_id)
        if purchase_order_id is not None:
            doc_cap = ledger["net_by_order"].get(purchase_order_id, Decimal("0.00"))
            if reserve_pending:
                doc_cap -= await SupplierReturnService._pending_credit(
                    session,
                    tenant_id,
                    supplier_id,
                    purchase_order_id=purchase_order_id,
                )
            cap = min(cap, doc_cap)
        if amount > cap:
            raise ConflictError(
                f"the credit return ({amount}) is more than what is still owed ({cap}): "
                "settle the excess in cash or against another document"
            )

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID,
        lines: list[dict],
        settlement: str,
        purchase_order_id: UUID | None = None,
        return_date: date | None = None,
        note: str | None = None,
        created_by: UUID | None = None,
    ) -> SupplierReturn:
        from app.modules.purchasing.models import (
            RETURN_SETTLEMENTS,
            SupplierReturnLine,
        )

        # Supplier row first (same lock order as payments), then the order.
        supplier = await SupplierService.get(session, tenant_id, supplier_id, lock=True)
        if supplier.status != "active":
            raise ConflictError("this supplier is inactive")
        if settlement not in RETURN_SETTLEMENTS:
            raise ValidationError(f"settlement must be one of {sorted(RETURN_SETTLEMENTS)}")
        if not lines:
            raise ValidationError("a supplier return needs at least one line")
        note = (note or "").strip() or None
        if note and len(note) > 255:
            raise ValidationError("note must be at most 255 characters")

        order = None
        if purchase_order_id is not None:
            # Lock the order row BEFORE the returned-so-far cap is read, or two
            # concurrent returns both pass the cap (INV-08).
            order = (
                await session.execute(
                    select(PurchaseOrder)
                    .where(
                        PurchaseOrder.tenant_id == tenant_id,
                        PurchaseOrder.id == purchase_order_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if order is None:
                raise NotFoundError("purchase order not found")
            if order.supplier_id is None:
                raise ValidationError(
                    "that purchase order names no supplier: there is nobody to return to"
                )
            if order.supplier_id != supplier_id:
                raise ValidationError("that purchase order belongs to another supplier")
            if order.status not in PO_ARRIVED_STATUSES:
                raise ConflictError(
                    "goods can only be returned against a purchase order that arrived"
                )
        warehouse = (
            await _inventory().get_warehouse(session, tenant_id, order.warehouse_id)
            if order
            else await _inventory().get_default_warehouse(session, tenant_id)
        )

        # GOOD quantity only, at RECEIPT cost, in arrival segments.
        # quantity_received counts rejected/quarantined units too: letting
        # those "return" credited the shop for goods it never kept, at the
        # order price even when the receipt charged a different one.
        # Segments are consumed FIFO after skipping units already returned,
        # so a return's goods value is exactly what those units cost.
        segments: dict[UUID, list[list]] = {}
        charges_owed = Decimal("0.00")
        ordered_qty_total = 0
        if order:
            po_lines = await PurchaseService._lines_in(session, tenant_id, order.id)
            ordered_qty_total = sum(pl.quantity for pl in po_lines)
            line_by_id = {pl.id: pl for pl in po_lines}
            gr_lines = list(
                (
                    await session.execute(
                        select(GoodsReceiptLine)
                        .join(
                            GoodsReceipt,
                            GoodsReceipt.id == GoodsReceiptLine.goods_receipt_id,
                        )
                        .where(
                            GoodsReceiptLine.tenant_id == tenant_id,
                            GoodsReceipt.tenant_id == tenant_id,
                            GoodsReceipt.purchase_order_id == order.id,
                            GoodsReceipt.status == "posted",
                        )
                        .order_by(
                            GoodsReceipt.received_at,
                            GoodsReceipt.created_at,
                            GoodsReceiptLine.position,
                        )
                    )
                ).scalars()
            )
            gr_total_by_line: dict[UUID, int] = {}
            kept_goods_value = Decimal("0")
            for gl in gr_lines:
                gr_total_by_line[gl.purchase_order_line_id] = (
                    gr_total_by_line.get(gl.purchase_order_line_id, 0) + gl.quantity
                )
                if gl.condition in ("good", "quarantine"):
                    kept_goods_value += Decimal(gl.quantity) * Decimal(gl.unit_cost)
                if gl.condition == "good" and gl.purchase_order_line_id in line_by_id:
                    pl = line_by_id[gl.purchase_order_line_id]
                    segments.setdefault(gl.variant_id, []).append(
                        [gl.quantity, Decimal(gl.unit_cost), Decimal(pl.unit_cost)]
                    )
            legacy = (
                not gr_lines
                and order.status == "received"
                and all(not (pl.quantity_received or 0) for pl in po_lines)
            )
            for pl in po_lines:
                if legacy:
                    segments.setdefault(pl.variant_id, []).append(
                        [pl.quantity, Decimal(pl.unit_cost), Decimal(pl.unit_cost)]
                    )
                    kept_goods_value += Decimal(pl.quantity) * Decimal(pl.unit_cost)
                else:
                    direct_qty = max(
                        0, (pl.quantity_received or 0) - gr_total_by_line.get(pl.id, 0)
                    )
                    if direct_qty:
                        segments.setdefault(pl.variant_id, []).append(
                            [direct_qty, Decimal(pl.unit_cost), Decimal(pl.unit_cost)]
                        )
                        kept_goods_value += Decimal(direct_qty) * Decimal(pl.unit_cost)
            received = await SupplierService.received_value(session, tenant_id, order)
            charges_owed = (received - kept_goods_value).quantize(_CENT)

        # clean entries: (variant, qty, goods unit cost, goods value, order-value basis)
        clean: list[tuple[UUID, int, Decimal, Decimal, Decimal]] = []
        seen: set[UUID] = set()
        for index, raw in enumerate(lines, start=1):
            try:
                variant_id = UUID(str(raw.get("variant_id")))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError(f"line {index}: variant_id is not valid") from exc
            if variant_id in seen:
                raise ValidationError(
                    f"line {index}: the same variant appears twice; merge the quantities"
                )
            seen.add(variant_id)
            qty = positive_int(raw.get("quantity"), f"line {index} quantity")
            if order:
                if variant_id not in {pl.variant_id for pl in po_lines}:
                    raise ValidationError(
                        f"line {index}: that variant is not on the purchase order"
                    )
                good_qty = sum(seg[0] for seg in segments.get(variant_id, []))
                already = await SupplierReturnService._returned_so_far(
                    session, tenant_id, order.id, variant_id
                )
                if qty > good_qty - already:
                    raise ConflictError(
                        f"line {index}: returning {qty} but only {good_qty - already} of the "
                        f"{good_qty} good units received on that order are still returnable"
                    )
                # Skip units already returned, then take this return's
                # units from the arrival segments at their receipt cost.
                skip = already
                take = qty
                goods_value = Decimal("0")
                order_basis = Decimal("0")
                for seg_qty, receipt_cost, order_cost in segments.get(variant_id, []):
                    if skip >= seg_qty:
                        skip -= seg_qty
                        continue
                    usable = seg_qty - skip
                    skip = 0
                    used = min(usable, take)
                    goods_value += Decimal(used) * receipt_cost
                    order_basis += Decimal(used) * order_cost
                    take -= used
                    if not take:
                        break
                unit_cost = (goods_value / qty).quantize(_COST_PLACES) if qty else Decimal("0")
                clean.append((variant_id, qty, unit_cost, goods_value, order_basis))
            else:
                cost = money(raw.get("unit_cost"), f"line {index} unit_cost", allow_zero=True)
                clean.append((variant_id, qty, cost, (cost * qty).quantize(_CENT), Decimal("0")))

        # Document-charges share: returning goods also returns their share
        # of the invoice VAT/freight (and gives back their share of the
        # discount), in the same proportion the charges were owed —
        # order-value share, or quantity share for free goods. Cumulative
        # charges credit never exceeds the charges actually owed.
        charges_credit = Decimal("0.00")
        if order:
            charges = _document_charges(order)
            if charges:
                total = Decimal(order.total)
                if total > 0:
                    share = sum((c[4] for c in clean), Decimal("0")) / total
                elif ordered_qty_total:
                    share = Decimal(sum(c[1] for c in clean)) / Decimal(ordered_qty_total)
                else:
                    share = Decimal("0")
                charges_credit = (charges * min(Decimal("1"), share)).quantize(_CENT)
                from app.modules.purchasing.models import SupplierReturnLine

                prior_rows = (
                    await session.execute(
                        select(
                            SupplierReturn.total,
                            SupplierReturnLine.quantity,
                            SupplierReturnLine.unit_cost,
                            SupplierReturn.status,
                            SupplierReturnLine.accepted_quantity,
                        )
                        .join(
                            SupplierReturnLine,
                            SupplierReturnLine.supplier_return_id == SupplierReturn.id,
                        )
                        .where(
                            SupplierReturn.tenant_id == tenant_id,
                            SupplierReturn.purchase_order_id == order.id,
                            SupplierReturn.status.not_in(["rejected", "cancelled"]),
                        )
                    )
                ).all()
                prior_goods = Decimal("0")
                for _ret_total, line_qty, line_cost, ret_status, accepted_qty in prior_rows:
                    # A partial acceptance kept only its accepted goods (and
                    # their charges share); the refused remainder's charges
                    # are still owed and must not read as already credited.
                    kept_qty = accepted_qty if ret_status == "partial" else line_qty
                    prior_goods += Decimal(kept_qty or 0) * Decimal(line_cost)
                seen_totals = (
                    await session.execute(
                        select(func.coalesce(func.sum(SupplierReturn.total), 0)).where(
                            SupplierReturn.tenant_id == tenant_id,
                            SupplierReturn.purchase_order_id == order.id,
                            SupplierReturn.status.not_in(["rejected", "cancelled"]),
                        )
                    )
                ).scalar_one()
                prior_charges = (Decimal(seen_totals) - prior_goods).quantize(_CENT)
                low = min(Decimal("0.00"), charges_owed)
                high = max(Decimal("0.00"), charges_owed)
                charges_credit = min(
                    max(charges_credit, low - prior_charges), high - prior_charges
                ).quantize(_CENT)
                goods_total = sum((c[3] for c in clean), Decimal("0"))
                if charges_credit < -goods_total:
                    charges_credit = -goods_total.quantize(_CENT)
        # Allocate the charges share across lines by basis (qty for free
        # goods); the last line takes the rounding remainder.
        line_totals: list[Decimal] = []
        if clean:
            weights = [c[4] if c[4] > 0 else Decimal(c[1]) for c in clean]
            weight_total = sum(weights, Decimal("0")) or Decimal("1")
            allocated = Decimal("0.00")
            for i, entry in enumerate(clean):
                if i == len(clean) - 1:
                    share_amount = charges_credit - allocated
                else:
                    share_amount = (charges_credit * weights[i] / weight_total).quantize(_CENT)
                    allocated += share_amount
                line_totals.append(max(Decimal("0.00"), entry[3] + share_amount).quantize(_CENT))
        return_total = sum(line_totals, Decimal("0.00")).quantize(_CENT)
        if settlement == "credit":
            await SupplierReturnService._assert_credit_within_payable(
                session,
                tenant_id,
                supplier_id,
                purchase_order_id,
                return_total,
                reserve_pending=True,
            )

        if order is None:
            found = await existing_variant_ids(session, tenant_id, seen)
            missing = seen - found
            if missing:
                raise NotFoundError(
                    "variant not found",
                    details={"variant_id": sorted(str(m) for m in missing)[0]},
                )
        when = return_date or await _shop_today(session, tenant_id)
        ret = SupplierReturn(
            tenant_id=tenant_id,
            number=await _numbering().next_number(session, tenant_id, "SR", on=when),
            supplier_id=supplier_id,
            purchase_order_id=purchase_order_id,
            warehouse_id=warehouse.id,
            settlement=settlement,
            status="review",
            total=return_total,
            return_date=when,
            note=note,
            created_by_user_id=created_by,
        )
        session.add(ret)
        await session.flush()
        for position, ((variant_id, qty, cost, _goods, _basis), line_total) in enumerate(
            zip(clean, line_totals, strict=True), start=1
        ):
            session.add(
                SupplierReturnLine(
                    tenant_id=tenant_id,
                    position=position,
                    supplier_return_id=ret.id,
                    variant_id=variant_id,
                    quantity=qty,
                    unit_cost=cost,
                    line_total=line_total,
                )
            )
            # The goods leave the shelf NOW. move() refuses to go below zero
            # (InsufficientStockError).
            await _inventory().move(
                session,
                tenant_id,
                variant_id,
                warehouse.id,
                direction="out",
                quantity=qty,
                reason="supplier_return",
                reference_type="supplier_return",
                reference_id=ret.id,
                actor_user_id=created_by,
            )
            # The FIFO layers leave with the goods (INV-08): leaving them
            # valued returned stock and let later sales consume ghost layers.
            # Partial: legacy stock may have no layers to consume.
            await _inventory().ValuationService.consume_fifo(
                session,
                tenant_id,
                variant_id=variant_id,
                warehouse_id=warehouse.id,
                quantity=qty,
                allow_partial=True,
            )
        await session.flush()
        await _record(
            session,
            tenant_id,
            created_by,
            "supplier_return.created",
            "supplier_return",
            ret.id,
            {
                "number": ret.number,
                "supplier_id": str(supplier_id),
                "settlement": settlement,
                "total": str(ret.total),
            },
        )
        return ret

    @staticmethod
    async def _restock(session, tenant_id, ret, lines_with_qty) -> None:
        """Goods the supplier refused (or the shop took back) return to the shelf.

        Append-only ledger: a NEW 'in' row naming the same return, plus its
        cost layer — never an edit of the original 'out'.
        """
        for line, qty in lines_with_qty:
            if qty <= 0:
                continue
            await _inventory().move(
                session,
                tenant_id,
                line.variant_id,
                ret.warehouse_id,
                direction="in",
                quantity=qty,
                reason="supplier_return_reversal",
                reference_type="supplier_return",
                reference_id=ret.id,
            )
            await _inventory().ValuationService.create_cost_layer(
                session,
                tenant_id,
                variant_id=line.variant_id,
                warehouse_id=ret.warehouse_id,
                quantity=qty,
                unit_cost=Decimal(line.unit_cost),
                source_type="supplier_return_reversal",
                source_id=ret.id,
            )

    @staticmethod
    async def accept(
        session: AsyncSession,
        tenant_id: UUID,
        return_id: UUID,
        *,
        session_id: UUID | None = None,
        decided_by: UUID | None = None,
        accepted_lines: list[dict] | None = None,
    ) -> SupplierReturn:
        """The supplier's decision: all of it, or part of it.

        ``accepted_lines`` names the accepted quantity per variant (the
        supplier took the damaged pieces and refused the rest); omitted
        means everything. The refused remainder returns to the shelf, the
        return total becomes the accepted value, and the settlement applies
        to that value only. Accepting nothing is a rejection.
        """
        ret = await SupplierReturnService.get(session, tenant_id, return_id, lock=True)
        if ret.status != "review":
            raise ConflictError(f"this return was already {ret.status}")
        lines = await SupplierReturnService.lines_of(session, tenant_id, ret.id)
        accepted: dict[UUID, int] = {ln.variant_id: ln.quantity for ln in lines}
        if accepted_lines is not None:
            accepted = {ln.variant_id: 0 for ln in lines}
            for index, raw in enumerate(accepted_lines, start=1):
                try:
                    variant_id = UUID(str(raw.get("variant_id")))
                except (ValueError, AttributeError, TypeError) as exc:
                    raise ValidationError(f"line {index}: variant_id is not valid") from exc
                if variant_id not in accepted:
                    raise ValidationError(f"line {index}: that variant is not on the return")
                qty = raw.get("accepted_quantity")
                if isinstance(qty, bool) or not isinstance(qty, int) or qty < 0:
                    raise ValidationError(
                        f"line {index}: accepted_quantity must be a whole number from 0"
                    )
                sent = next(ln.quantity for ln in lines if ln.variant_id == variant_id)
                if qty > sent:
                    raise ValidationError(
                        f"line {index}: accepting {qty} but only {sent} were sent"
                    )
                accepted[variant_id] = qty
        # Accepted value per line: pro-rata share of the line total (which
        # carries its document-charges share), quantized per line; the
        # return total is exactly the sum of those shares.
        accepted_total = Decimal("0.00")
        shares: list[Decimal] = []
        for ln in lines:
            take = accepted[ln.variant_id]
            share = (
                (Decimal(ln.line_total) * take / ln.quantity).quantize(_CENT)
                if take
                else Decimal("0.00")
            )
            shares.append(share)
            accepted_total += share
        # Serialise with payments for this supplier, then re-check the
        # credit cap against TODAY's payable: the invoice may have been
        # paid since the return was registered, and accepting the credit
        # on top would settle the same money twice.
        await SupplierService.get(session, tenant_id, ret.supplier_id, lock=True)
        if str(ret.settlement) == "credit" and accepted_total > 0:
            await SupplierReturnService._assert_credit_within_payable(
                session,
                tenant_id,
                ret.supplier_id,
                ret.purchase_order_id,
                accepted_total,
                reserve_pending=False,
            )
        # A supplier who hands the money back over the counter puts it IN the
        # drawer, so the ledger gets an `in` row in the same transaction.
        # 'credit' and 'replace' move no money: the supplier statement
        # carries the value, and a replacement arrives as a purchase order.
        drawer_session = None
        if session_id is not None:
            if str(ret.settlement) != "cash":
                raise ValidationError(
                    "only a cash settlement of a supplier return goes into a cash drawer: "
                    f"this return settles by {ret.settlement}"
                )
            drawer_session = await _open_drawer(session, tenant_id, session_id)
        refused = [(ln, ln.quantity - accepted[ln.variant_id]) for ln in lines]
        for ln in lines:
            ln.accepted_quantity = accepted[ln.variant_id]
        await SupplierReturnService._restock(session, tenant_id, ret, refused)
        full = all(accepted[ln.variant_id] == ln.quantity for ln in lines)
        none = all(accepted[ln.variant_id] == 0 for ln in lines)
        ret.status = "rejected" if none else "accepted" if full else "partial"
        ret.total = accepted_total
        ret.decided_at = datetime.now(UTC)
        if drawer_session is not None and accepted_total > 0:
            ret.refund_session_id = drawer_session.id
        await session.flush()
        action = {
            "accepted": "supplier_return.accepted",
            "partial": "supplier_return.partially_accepted",
            "rejected": "supplier_return.rejected",
        }[ret.status]
        await _record(
            session,
            tenant_id,
            decided_by,
            action,
            "supplier_return",
            ret.id,
            {
                "number": ret.number,
                "settlement": ret.settlement,
                "total": str(ret.total),
                "accepted_quantity": sum(accepted.values()),
                "sent_quantity": sum(ln.quantity for ln in lines),
            },
        )
        if drawer_session is not None and accepted_total > 0:
            await _drawer_row(
                session,
                tenant_id,
                drawer_session.id,
                direction="in",
                amount=exact_money(accepted_total),
                reference_type="supplier_return",
                reference_id=ret.id,
                notes="cash refund from supplier"[:255],
                actor_user_id=decided_by,
            )
            await session.flush()
        return ret

    @staticmethod
    async def reject(
        session: AsyncSession,
        tenant_id: UUID,
        return_id: UUID,
        decided_by: UUID | None = None,
    ) -> SupplierReturn:
        ret = await SupplierReturnService.get(session, tenant_id, return_id, lock=True)
        if ret.status != "review":
            raise ConflictError(f"this return was already {ret.status}")
        lines = await SupplierReturnService.lines_of(session, tenant_id, ret.id)
        for ln in lines:
            ln.accepted_quantity = 0
        await SupplierReturnService._restock(
            session, tenant_id, ret, [(ln, ln.quantity) for ln in lines]
        )
        ret.status = "rejected"
        ret.decided_at = datetime.now(UTC)
        await session.flush()
        await _record(
            session,
            tenant_id,
            decided_by,
            "supplier_return.rejected",
            "supplier_return",
            ret.id,
            {"number": ret.number, "settlement": ret.settlement, "total": str(ret.total)},
        )
        return ret

    @staticmethod
    async def cancel(
        session: AsyncSession,
        tenant_id: UUID,
        return_id: UUID,
        cancelled_by: UUID | None = None,
    ) -> SupplierReturn:
        """The shop takes the goods back before the supplier decides.

        Distinct from a supplier rejection so the record never claims the
        supplier refused goods they never saw. Only while in review.
        """
        ret = await SupplierReturnService.get(session, tenant_id, return_id, lock=True)
        if ret.status != "review":
            raise ConflictError(f"this return was already {ret.status}")
        lines = await SupplierReturnService.lines_of(session, tenant_id, ret.id)
        await SupplierReturnService._restock(
            session, tenant_id, ret, [(ln, ln.quantity) for ln in lines]
        )
        ret.status = "cancelled"
        ret.decided_at = datetime.now(UTC)
        await session.flush()
        await _record(
            session,
            tenant_id,
            cancelled_by,
            "supplier_return.cancelled",
            "supplier_return",
            ret.id,
            {"number": ret.number, "settlement": ret.settlement, "total": str(ret.total)},
        )
        return ret

    @staticmethod
    async def link_replacement(
        session: AsyncSession,
        tenant_id: UUID,
        return_id: UUID,
        *,
        purchase_order_id: UUID | None,
        linked_by: UUID | None = None,
    ) -> SupplierReturn:
        """Name the purchase order a `replace` return's goods arrived on.

        The replacement itself entered through purchasing (the sole goods
        entry); this only closes the tracking loop. ``None`` unlinks.
        """
        ret = await SupplierReturnService.get(session, tenant_id, return_id, lock=True)
        if str(ret.settlement) != "replace":
            raise ValidationError("only a replacement return tracks a replacement order")
        if ret.status not in ("accepted", "partial"):
            raise ConflictError("the supplier has not accepted this replacement yet")
        if purchase_order_id is not None:
            order = (
                await session.execute(
                    select(PurchaseOrder).where(
                        PurchaseOrder.tenant_id == tenant_id,
                        PurchaseOrder.id == purchase_order_id,
                    )
                )
            ).scalar_one_or_none()
            if order is None:
                raise NotFoundError("purchase order not found")
            if order.supplier_id != ret.supplier_id:
                raise ValidationError("that purchase order belongs to another supplier")
        ret.replacement_purchase_order_id = purchase_order_id
        await session.flush()
        await _record(
            session,
            tenant_id,
            linked_by,
            "supplier_return.replacement_linked",
            "supplier_return",
            ret.id,
            {
                "number": ret.number,
                "replacement_purchase_order_id": (
                    str(purchase_order_id) if purchase_order_id else None
                ),
            },
        )
        return ret

    @staticmethod
    async def list(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID | None = None,
        status: str | None = None,
        settlement: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[SupplierReturn]:
        q = select(SupplierReturn).where(SupplierReturn.tenant_id == tenant_id)
        if supplier_id:
            q = q.where(SupplierReturn.supplier_id == supplier_id)
        if status:
            q = q.where(SupplierReturn.status == status)
        if settlement:
            q = q.where(SupplierReturn.settlement == settlement)
        # return_date is a shop-clock date; the range is inclusive both ends.
        if date_from:
            q = q.where(SupplierReturn.return_date >= date_from)
        if date_to:
            q = q.where(SupplierReturn.return_date <= date_to)
        q = q.order_by(
            SupplierReturn.return_date.desc(), SupplierReturn.created_at.desc(), SupplierReturn.id
        )
        return list((await session.execute(q.limit(limit).offset(offset))).scalars())


def _clean_batch(raw: dict[str, Any], idx: int) -> tuple[str | None, datetime | None]:
    """The batch a receipt line names, validated. No code means no batch: nothing else changes."""
    code = str(raw.get("lot_code") or "").strip()[:64] or None
    expires = raw.get("lot_expires_at")
    if expires in (None, ""):
        return code, None
    if code is None:
        raise ValidationError(f"line {idx}: lot_expires_at needs a lot_code")
    try:
        when = expires if isinstance(expires, datetime) else datetime.fromisoformat(str(expires))
    except ValueError as exc:
        raise ValidationError(f"line {idx}: lot_expires_at is not a valid date") from exc
    return code, when if when.tzinfo else when.replace(tzinfo=UTC)


async def _batch_for(
    session: AsyncSession, tenant_id: UUID, gr_line: GoodsReceiptLine
) -> UUID | None:
    """The batch this line names (found or made by inventory), or None when it names none."""
    if not gr_line.lot_code:
        return None
    return await _inventory().find_or_create_lot(
        session,
        tenant_id,
        variant_id=gr_line.variant_id,
        lot_code=gr_line.lot_code,
        expires_at=gr_line.lot_expires_at,
    )


class GoodsReceiptService:
    """Create, post, and cancel goods receipts (partial receiving for POs, D5).

    A purchase order says what was ORDERED. A goods receipt says what ARRIVED.
    Only a posted receipt writes stock (`in` / `purchase` movements).

    Receipt lines carry a `condition` (good | quarantine | reject):
      * good        → `in` movement → sellable stock
      * quarantine  → `in` movement + `quarantined` counter bump → not sellable
      * reject      → NO movement → never entered inventory
    """

    @staticmethod
    async def _validate_lines(
        session: AsyncSession,
        tenant_id: UUID,
        order: PurchaseOrder,
        lines: list[dict[str, Any]],
    ) -> list[dict]:
        """Receipt lines validated against the order (create + draft edit)."""
        if not lines:
            raise ValidationError("a goods receipt needs at least one line")
        if len(lines) > 200:
            raise ValidationError("a goods receipt is limited to 200 lines")

        po_lines = list(
            (
                await session.execute(
                    select(PurchaseOrderLine).where(
                        PurchaseOrderLine.tenant_id == tenant_id,
                        PurchaseOrderLine.purchase_order_id == order.id,
                        PurchaseOrderLine.removed_at.is_(None),
                    )
                )
            ).scalars()
        )
        po_line_map: dict[UUID, PurchaseOrderLine] = {pl.id: pl for pl in po_lines}

        over_receipt_allowed = bool(
            await SettingsService(session, tenant_id).value("purchasing.allow_over_receipt")
        )
        partial_allowed = bool(
            await SettingsService(session, tenant_id).value("purchasing.allow_partial_receipt")
        )

        clean: list[dict] = []
        # One order line may arrive in several conditions in ONE receipt —
        # 60 good + 10 damaged is a single delivery, not two documents.
        # The same line in the SAME condition twice is still a duplicate to
        # merge; the remaining-quantity checks below run on the summed total.
        seen_pol: set[tuple[UUID, str]] = set()
        summed_pol: dict[UUID, int] = {}
        for idx, raw in enumerate(lines, start=1):
            try:
                pol_id = UUID(str(raw.get("purchase_order_line_id")))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError(f"line {idx}: purchase_order_line_id is not valid") from exc

            if pol_id not in po_line_map:
                raise NotFoundError(
                    f"line {idx}: purchase_order_line_id {pol_id} "
                    "does not belong to this purchase order"
                )
            po_line = po_line_map[pol_id]

            try:
                variant_id = UUID(str(raw.get("variant_id")))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError(f"line {idx}: variant_id is not valid") from exc

            if variant_id != po_line.variant_id:
                raise ValidationError(
                    f"line {idx}: variant_id does not match the purchase order line"
                )

            qty = positive_int(raw.get("quantity"), f"line {idx} quantity")
            unit_cost = money(raw.get("unit_cost"), f"line {idx} unit_cost", allow_zero=True)
            condition = str(raw.get("condition", "good")).lower()
            if condition not in GOODS_RECEIPT_CONDITIONS:
                raise ValidationError(
                    f"line {idx}: condition must be one of {sorted(GOODS_RECEIPT_CONDITIONS)}"
                )

            if (pol_id, condition) in seen_pol:
                raise ValidationError(
                    f"line {idx}: duplicate purchase_order_line_id in condition "
                    f"'{condition}'; merge the quantities into one line"
                )
            seen_pol.add((pol_id, condition))
            summed_pol[pol_id] = summed_pol.get(pol_id, 0) + qty

            lot_code, lot_expires_at = _clean_batch(raw, idx)

            line_total = (unit_cost * qty).quantize(Decimal("0.0001"))
            clean.append(
                {
                    "purchase_order_line_id": pol_id,
                    "variant_id": variant_id,
                    "quantity": qty,
                    "unit_cost": unit_cost,
                    "line_total": line_total,
                    "condition": condition,
                    "lot_code": lot_code,
                    "lot_expires_at": lot_expires_at,
                    "note": SupplierService._clean(raw.get("note"), f"line {idx} note", 255),
                }
            )

        # Over/partial are judged on the SUM across conditions for one order
        # line: 60 good + 40 damaged closes a line of 100, it is not a
        # partial receipt of 60.
        for pol_id, qty in summed_pol.items():
            po_line = po_line_map[pol_id]
            already = po_line.quantity_received or 0
            remaining = po_line.quantity - already - (po_line.quantity_closed_short or 0)
            if qty > remaining and not over_receipt_allowed:
                raise ValidationError(
                    f"receiving {qty} but only {remaining} remain on the PO line "
                    f"(ordered {po_line.quantity}, already received {already})"
                )
            if qty < remaining and not partial_allowed:
                raise ValidationError(
                    f"receiving {qty} of the {remaining} still due, but "
                    "purchasing.allow_partial_receipt is off: receive the full remaining quantity"
                )
        return clean

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        purchase_order_id: UUID,
        lines: list[dict[str, Any]],
        note: str | None = None,
        actor_user_id: UUID | None = None,
    ) -> GoodsReceipt:
        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.id == purchase_order_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise NotFoundError("purchase order not found")
        if order.status in ("cancelled",):
            raise ConflictError("cannot receive against a cancelled purchase order")
        if order.status == "closed_short":
            raise ConflictError("cannot receive against a closed-short purchase order")
        if order.status == "received":
            raise ConflictError("this purchase order is already fully received")

        clean = await GoodsReceiptService._validate_lines(session, tenant_id, order, lines)

        note_clean = (note or "").strip()[:255] or None
        receipt = GoodsReceipt(
            tenant_id=tenant_id,
            number=await _numbering().next_number(
                session, tenant_id, "GR", on=datetime.now(UTC).date()
            ),
            purchase_order_id=purchase_order_id,
            warehouse_id=order.warehouse_id,
            status="draft",
            note=note_clean,
        )
        session.add(receipt)
        await session.flush()

        for position, cl in enumerate(clean, start=1):
            session.add(
                GoodsReceiptLine(
                    tenant_id=tenant_id,
                    goods_receipt_id=receipt.id,
                    purchase_order_line_id=cl["purchase_order_line_id"],
                    variant_id=cl["variant_id"],
                    quantity=cl["quantity"],
                    unit_cost=cl["unit_cost"],
                    line_total=cl["line_total"],
                    position=position,
                    condition=cl["condition"],
                    lot_code=cl["lot_code"],
                    lot_expires_at=cl["lot_expires_at"],
                    note=cl.get("note"),
                )
            )
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "goods_receipt.created",
            "goods_receipt",
            receipt.id,
            {"number": receipt.number, "purchase_order_id": str(purchase_order_id)},
        )
        return receipt

    @staticmethod
    async def update_draft(
        session: AsyncSession,
        tenant_id: UUID,
        receipt_id: UUID,
        *,
        lines: list[dict[str, Any]] | None = None,
        note: str | None = None,
        actor_user_id: UUID | None = None,
    ) -> GoodsReceipt:
        """Edit a DRAFT receipt's lines/note. Posted is history."""
        receipt = (
            await session.execute(
                select(GoodsReceipt)
                .where(GoodsReceipt.tenant_id == tenant_id, GoodsReceipt.id == receipt_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if receipt is None:
            raise NotFoundError("goods receipt not found")
        if receipt.status != "draft":
            raise ConflictError(
                f"only a draft goods receipt can be edited (it is {receipt.status})"
            )
        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.id == receipt.purchase_order_id,
                )
                .with_for_update()
            )
        ).scalar_one()
        if lines is not None:
            clean = await GoodsReceiptService._validate_lines(session, tenant_id, order, lines)
            for old in await GoodsReceiptService.lines_of(session, tenant_id, receipt.id):
                await session.delete(old)
            await session.flush()
            for position, cl in enumerate(clean, start=1):
                session.add(
                    GoodsReceiptLine(
                        tenant_id=tenant_id,
                        goods_receipt_id=receipt.id,
                        purchase_order_line_id=cl["purchase_order_line_id"],
                        variant_id=cl["variant_id"],
                        quantity=cl["quantity"],
                        unit_cost=cl["unit_cost"],
                        line_total=cl["line_total"],
                        position=position,
                        condition=cl["condition"],
                        lot_code=cl["lot_code"],
                        lot_expires_at=cl["lot_expires_at"],
                        note=cl.get("note"),
                    )
                )
        if note is not None:
            receipt.note = (note or "").strip()[:255] or None
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "goods_receipt.updated",
            "goods_receipt",
            receipt.id,
            {"number": receipt.number, "purchase_order_id": str(receipt.purchase_order_id)},
        )
        return receipt

    @staticmethod
    async def barcode_labels(
        session: AsyncSession, tenant_id: UUID, receipt_id: UUID
    ) -> list[dict]:
        """Barcode handoff for one receipt: copies = GOOD quantity only."""
        receipt = await GoodsReceiptService.get(session, tenant_id, receipt_id)
        if receipt.status != "posted":
            raise ConflictError(
                "barcode labels come from a posted receipt: draft goods have not arrived"
            )
        copies: dict[UUID, int] = {}
        for ln in await GoodsReceiptService.lines_of(session, tenant_id, receipt.id):
            if ln.condition == "good":
                copies[ln.variant_id] = copies.get(ln.variant_id, 0) + ln.quantity
        return await _label_rows(session, tenant_id, copies)

    @staticmethod
    async def assign_missing_barcodes(
        session: AsyncSession, tenant_id: UUID, receipt_id: UUID, actor_user_id: UUID | None = None
    ) -> list[dict]:
        """Assign shop barcodes to this receipt's good variants lacking one."""
        labels = await GoodsReceiptService.barcode_labels(session, tenant_id, receipt_id)
        missing = [row["variant_id"] for row in labels if row["needs_barcode"]]
        if missing:
            await assign_missing_barcodes(session, tenant_id, missing)
            await _record(
                session,
                tenant_id,
                actor_user_id,
                "goods_receipt.barcodes_assigned",
                "goods_receipt",
                receipt_id,
                {"variant_ids": [str(v) for v in missing], "count": len(missing)},
            )
            labels = await GoodsReceiptService.barcode_labels(session, tenant_id, receipt_id)
        return labels

    @staticmethod
    async def post(
        session: AsyncSession,
        tenant_id: UUID,
        receipt_id: UUID,
        *,
        actor_user_id: UUID | None = None,
    ) -> GoodsReceipt:
        receipt = (
            await session.execute(
                select(GoodsReceipt)
                .where(GoodsReceipt.tenant_id == tenant_id, GoodsReceipt.id == receipt_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if receipt is None:
            raise NotFoundError("goods receipt not found")
        if receipt.status == "posted":
            raise ConflictError("this goods receipt is already posted")
        if receipt.status in ("rejected", "cancelled"):
            raise ConflictError(f"cannot post a {receipt.status} goods receipt")

        order = (
            await session.execute(
                select(PurchaseOrder)
                .where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.id == receipt.purchase_order_id,
                )
                .with_for_update()
            )
        ).scalar_one()

        gr_lines = list(
            (
                await session.execute(
                    select(GoodsReceiptLine)
                    .where(
                        GoodsReceiptLine.tenant_id == tenant_id,
                        GoodsReceiptLine.goods_receipt_id == receipt_id,
                    )
                    .order_by(GoodsReceiptLine.position)
                )
            ).scalars()
        )

        # INV-02: a draft does not reserve its quantity, so EVERYTHING create
        # checked is re-checked here, under the order lock, at the moment
        # stock and money move. Two drafts for the full remaining quantity
        # used to both post (double stock/cost); a receipt drafted before the
        # order was cancelled posted against the cancelled order.
        if order.status == "cancelled":
            raise ConflictError("cannot receive against a cancelled purchase order")
        if order.status == "closed_short":
            raise ConflictError("cannot receive against a closed-short purchase order")
        over_receipt_allowed = bool(
            await SettingsService(session, tenant_id).value("purchasing.allow_over_receipt")
        )
        partial_allowed = bool(
            await SettingsService(session, tenant_id).value("purchasing.allow_partial_receipt")
        )
        po_lines_locked = {
            pl.id: pl
            for pl in (
                await session.execute(
                    select(PurchaseOrderLine)
                    .where(
                        PurchaseOrderLine.tenant_id == tenant_id,
                        PurchaseOrderLine.purchase_order_id == order.id,
                        PurchaseOrderLine.removed_at.is_(None),
                    )
                    .with_for_update()
                )
            ).scalars()
        }
        wanted: dict[UUID, int] = {}
        for gr_line in gr_lines:
            wanted[gr_line.purchase_order_line_id] = (
                wanted.get(gr_line.purchase_order_line_id, 0) + gr_line.quantity
            )
        for pol_id, qty in wanted.items():
            po_line = po_lines_locked.get(pol_id)
            if po_line is None:
                raise NotFoundError("goods receipt line does not belong to this purchase order")
            remaining = (
                po_line.quantity
                - (po_line.quantity_received or 0)
                - (po_line.quantity_closed_short or 0)
            )
            if qty > remaining and not over_receipt_allowed:
                raise ConflictError(
                    f"receiving {qty} but only {remaining} remain on the purchase order line "
                    f"(ordered {po_line.quantity}, already received "
                    f"{po_line.quantity_received or 0}); another receipt may have posted first"
                )
            if qty < remaining and not partial_allowed:
                raise ConflictError(
                    "purchasing.allow_partial_receipt is off: receive the full remaining quantity"
                )

        for gr_line in sorted(gr_lines, key=lambda x: str(x.variant_id)):
            if gr_line.condition == "reject":
                po_line = (
                    await session.execute(
                        select(PurchaseOrderLine)
                        .where(
                            PurchaseOrderLine.tenant_id == tenant_id,
                            PurchaseOrderLine.id == gr_line.purchase_order_line_id,
                        )
                        .with_for_update()
                    )
                ).scalar_one()
                po_line.quantity_received = (po_line.quantity_received or 0) + gr_line.quantity
                continue

            await CostService._locked(session, tenant_id, gr_line.variant_id)
            before = await CostService.total_on_hand(session, tenant_id, gr_line.variant_id)

            # Pin the pre-transaction baseline before the receipt lands:
            # goods received straight into quarantine on an empty shelf
            # never raised sellable at a commit boundary, so no stockout
            # episode may start here.
            _bal = await _inventory()._locked_balance(
                session, tenant_id, gr_line.variant_id, receipt.warehouse_id
            )
            previous_sellable = _inventory().note_stockout_baseline(session, tenant_id, _bal)

            await _inventory().move(
                session,
                tenant_id,
                gr_line.variant_id,
                receipt.warehouse_id,
                direction="in",
                quantity=gr_line.quantity,
                reason="purchase",
                reference_type="goods_receipt",
                reference_id=receipt.id,
                actor_user_id=actor_user_id,
            )

            if gr_line.condition == "quarantine":
                bal = await _inventory()._locked_balance(
                    session, tenant_id, gr_line.variant_id, receipt.warehouse_id
                )
                bal.quarantined = (bal.quarantined or 0) + gr_line.quantity
                # Received straight into quarantine: sellable never rose at
                # a commit boundary, so an open stockout episode continues
                # and an empty shelf gains no invented start.
                # previous_sellable is the pinned pre-transaction baseline.
                await _inventory().sync_stockout(
                    session,
                    tenant_id,
                    bal,
                    previous_sellable=previous_sellable,
                    cause="quarantine",
                )

            await CostService.apply_receipt(
                session,
                tenant_id,
                gr_line.variant_id,
                qty=gr_line.quantity,
                unit_cost=Decimal(gr_line.unit_cost),
                purchase_order_id=order.id,
                on_hand_before=before,
            )

            await _inventory().ValuationService.create_cost_layer(
                session,
                tenant_id,
                variant_id=gr_line.variant_id,
                warehouse_id=receipt.warehouse_id,
                quantity=gr_line.quantity,
                unit_cost=Decimal(gr_line.unit_cost),
                source_type="goods_receipt",
                source_id=receipt.id,
                lot_id=await _batch_for(session, tenant_id, gr_line),
            )

            po_line = (
                await session.execute(
                    select(PurchaseOrderLine)
                    .where(
                        PurchaseOrderLine.tenant_id == tenant_id,
                        PurchaseOrderLine.id == gr_line.purchase_order_line_id,
                    )
                    .with_for_update()
                )
            ).scalar_one()
            po_line.quantity_received = (po_line.quantity_received or 0) + gr_line.quantity

        all_po_lines = list(
            (
                await session.execute(
                    select(PurchaseOrderLine).where(
                        PurchaseOrderLine.tenant_id == tenant_id,
                        PurchaseOrderLine.purchase_order_id == order.id,
                        PurchaseOrderLine.removed_at.is_(None),
                    )
                )
            ).scalars()
        )
        total_ordered = sum(pl.quantity for pl in all_po_lines)
        total_received = sum(pl.quantity_received or 0 for pl in all_po_lines)

        if total_received >= total_ordered:
            order.status = "received"
            order.received_at = datetime.now(UTC)
        elif total_received > 0:
            order.status = "partially_received"
            order.received_at = None

        receipt.status = "posted"
        receipt.received_at = datetime.now(UTC)
        receipt.received_by_user_id = actor_user_id

        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "goods_receipt.posted",
            "goods_receipt",
            receipt.id,
            {
                "number": receipt.number,
                "purchase_order_id": str(order.id),
                "purchase_order_status": order.status,
            },
        )
        if order.status == "partially_received":
            await _record(
                session,
                tenant_id,
                actor_user_id,
                "purchase_order.partially_received",
                "purchase_order",
                order.id,
                _order_snapshot(order),
            )
        elif order.status == "received":
            await _record(
                session,
                tenant_id,
                actor_user_id,
                "purchase_order.received",
                "purchase_order",
                order.id,
                _order_snapshot(order),
            )
        return receipt

    @staticmethod
    async def cancel(
        session: AsyncSession,
        tenant_id: UUID,
        receipt_id: UUID,
        *,
        actor_user_id: UUID | None = None,
    ) -> GoodsReceipt:
        receipt = (
            await session.execute(
                select(GoodsReceipt)
                .where(GoodsReceipt.tenant_id == tenant_id, GoodsReceipt.id == receipt_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if receipt is None:
            raise NotFoundError("goods receipt not found")
        if receipt.status == "posted":
            raise ConflictError("a posted goods receipt cannot be cancelled")
        if receipt.status == "cancelled":
            raise ConflictError("this goods receipt is already cancelled")
        receipt.status = "cancelled"
        await session.flush()
        await _record(
            session,
            tenant_id,
            actor_user_id,
            "goods_receipt.cancelled",
            "goods_receipt",
            receipt.id,
            {"number": receipt.number, "purchase_order_id": str(receipt.purchase_order_id)},
        )
        return receipt

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, receipt_id: UUID) -> GoodsReceipt:
        receipt = (
            await session.execute(
                select(GoodsReceipt).where(
                    GoodsReceipt.tenant_id == tenant_id, GoodsReceipt.id == receipt_id
                )
            )
        ).scalar_one_or_none()
        if receipt is None:
            raise NotFoundError("goods receipt not found")
        return receipt

    @staticmethod
    async def lines_of(
        session: AsyncSession, tenant_id: UUID, receipt_id: UUID
    ) -> list[GoodsReceiptLine]:
        return list(
            (
                await session.execute(
                    select(GoodsReceiptLine)
                    .where(
                        GoodsReceiptLine.tenant_id == tenant_id,
                        GoodsReceiptLine.goods_receipt_id == receipt_id,
                    )
                    .order_by(GoodsReceiptLine.position)
                )
            ).scalars()
        )

    @staticmethod
    async def list_for_po(
        session: AsyncSession, tenant_id: UUID, po_id: UUID
    ) -> list[GoodsReceipt]:
        return list(
            (
                await session.execute(
                    select(GoodsReceipt)
                    .where(
                        GoodsReceipt.tenant_id == tenant_id,
                        GoodsReceipt.purchase_order_id == po_id,
                    )
                    .order_by(GoodsReceipt.created_at.desc())
                )
            ).scalars()
        )


def _pos_models():
    from app.modules.pos.models import PosCashMovement, PosSession

    return PosSession, PosCashMovement


async def _open_drawer(session: AsyncSession, tenant_id: UUID, session_id: UUID):
    """The OPEN till money is about to move through, or a refusal.

    Locked, because two payments out of one drawer must not both read the same expected cash.
    """
    PosSession, _movement = _pos_models()

    pos_session = (
        await session.execute(
            select(PosSession)
            .where(PosSession.tenant_id == tenant_id, PosSession.id == session_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if pos_session is None:
        raise NotFoundError("pos session not found")
    if pos_session.status != "OPEN":
        raise ConflictError("this shift is closed; money cannot move through it")
    return pos_session


async def _drawer_row(
    session: AsyncSession,
    tenant_id: UUID,
    session_id: UUID,
    *,
    direction: str,
    amount: object,
    reference_type: str,
    reference_id: UUID,
    notes: str,
    actor_user_id: UUID | None,
) -> None:
    """One row on the drawer ledger, naming the document it belongs to.

    A row is never edited or deleted: a mistake is corrected by its own reversing row, so the
    drawer's history explains itself.
    """
    _session_model, PosCashMovement = _pos_models()

    session.add(
        PosCashMovement(
            tenant_id=tenant_id,
            session_id=session_id,
            direction=direction,
            reason="pay_out" if direction == "out" else "pay_in",
            amount=exact_money(amount),
            reference_type=reference_type,
            reference_id=reference_id,
            notes=notes,
            created_by_user_id=actor_user_id,
        )
    )


class CostCoverage:
    """Give every stocked variant a cost it can defend, from evidence already in the books.

    The moving average is only born at a receipt, so stock that arrived by intake, opening
    balance or adjustment sat at ``avg_cost = NULL``: the shop held goods it had paid for and
    the profit report called them free (a 93% margin that never happened). This walks the
    variants that have stock and no cost and prices each one from the strongest evidence it
    has, in this order:

    1. the last received purchase line for that exact variant — a real price the shop paid;
    2. the moving average of its sibling variants on the same product — a shop prices a
       product, not a size, so the other sizes are the best statement about this one;
    3. the last cost ever recorded for it in ``variant_cost_history``.

    A variant with none of those stays unknown and is reported by name. Nothing is ever
    valued at a made-up zero.
    """

    @staticmethod
    async def missing(session: AsyncSession, tenant_id: UUID) -> list[dict[str, Any]]:
        """Stocked variants with no usable cost, with the evidence each one would use."""
        rows = (
            await session.execute(
                text(
                    "SELECT b.variant_id, SUM(b.on_hand) AS on_hand, v.product_id "
                    "FROM inventory_balances b "
                    "JOIN product_variants v ON v.id = b.variant_id "
                    "WHERE b.tenant_id = :tid AND b.on_hand > 0 "
                    "GROUP BY b.variant_id, v.product_id "
                    "HAVING NOT EXISTS ("
                    "  SELECT 1 FROM variant_costs c"
                    "  WHERE c.tenant_id = :tid AND c.variant_id = b.variant_id"
                    "  AND c.avg_cost IS NOT NULL)"
                ),
                {"tid": str(tenant_id)},
            )
        ).all()
        out: list[dict[str, Any]] = []
        for variant_id, on_hand, product_id in rows:
            out.append(
                {
                    "variant_id": variant_id,
                    "product_id": product_id,
                    "on_hand": int(on_hand or 0),
                }
            )
        return out

    @staticmethod
    async def _evidence(
        session: AsyncSession, tenant_id: UUID, variant_id: UUID, product_id: UUID
    ) -> tuple[Decimal | None, str | None]:
        """The cost this variant can defend, and where it came from."""
        last_paid = (
            await session.execute(
                text(
                    # What actually came through the door, at what price. The receipt line is
                    # the arrival; the order line only says what was asked for.
                    # The price the shop actually paid for this variant on an order that
                    # arrived. Drafts and cancelled orders are not evidence of anything.
                    "SELECT l.unit_cost FROM purchase_order_lines l "
                    "JOIN purchase_orders o ON o.id = l.purchase_order_id "
                    "WHERE l.tenant_id = :tid AND l.variant_id = :vid "
                    "AND o.status IN ('received', 'partially_received') "
                    "AND l.unit_cost > 0 "
                    "ORDER BY o.created_at DESC, l.created_at DESC LIMIT 1"
                ),
                {"tid": str(tenant_id), "vid": str(variant_id)},
            )
        ).scalar_one_or_none()
        if last_paid is not None:
            return Decimal(str(last_paid)), "last_purchase"

        sibling = (
            await session.execute(
                text(
                    "SELECT AVG(c.avg_cost) FROM variant_costs c "
                    "JOIN product_variants v ON v.id = c.variant_id "
                    "WHERE c.tenant_id = :tid AND v.product_id = :pid "
                    "AND c.variant_id <> :vid AND c.avg_cost IS NOT NULL"
                ),
                {"tid": str(tenant_id), "pid": str(product_id), "vid": str(variant_id)},
            )
        ).scalar_one_or_none()
        if sibling is not None:
            return Decimal(str(sibling)).quantize(_CENT), "sibling_variant"

        previous = (
            await session.execute(
                text(
                    "SELECT new_avg_cost FROM variant_cost_history "
                    "WHERE tenant_id = :tid AND variant_id = :vid "
                    "ORDER BY created_at DESC LIMIT 1"
                ),
                {"tid": str(tenant_id), "vid": str(variant_id)},
            )
        ).scalar_one_or_none()
        if previous is not None:
            return Decimal(str(previous)), "cost_history"
        return None, None

    @staticmethod
    async def cover(
        session: AsyncSession, tenant_id: UUID, *, apply: bool = True
    ) -> dict[str, Any]:
        """Price every stocked variant that has no cost. Returns what was found and what it did."""
        priced: list[dict[str, Any]] = []
        still_unknown: list[dict[str, Any]] = []
        units_priced = 0
        units_unknown = 0
        for item in await CostCoverage.missing(session, tenant_id):
            cost, source = await CostCoverage._evidence(
                session, tenant_id, item["variant_id"], item["product_id"]
            )
            if cost is None:
                still_unknown.append({**item, "reason": "no_purchase_no_sibling_no_history"})
                units_unknown += item["on_hand"]
                continue
            if apply:
                # set_opening never overwrites a computed average and records the write in
                # variant_cost_history with received_quantity = 0, so a derived cost is always
                # distinguishable from a delivered one.
                await CostService.set_opening(
                    session, tenant_id, item["variant_id"], unit_cost=cost
                )
            priced.append(
                {
                    "variant_id": item["variant_id"],
                    "on_hand": item["on_hand"],
                    "unit_cost": str(cost),
                    "source": source,
                }
            )
            units_priced += item["on_hand"]
        if apply:
            await session.flush()
        return {
            "variants_priced": len(priced),
            "units_priced": units_priced,
            "variants_unknown": len(still_unknown),
            "units_unknown": units_unknown,
            "priced": priced,
            "unknown": still_unknown,
            "applied": apply,
        }
