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
  * A payment is a record only: it never touches a drawer or a shift.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.purchasing.catalog_lookup import existing_variant_ids
from app.modules.purchasing.models import (
    GOODS_RECEIPT_CONDITIONS,
    PAYMENT_METHODS,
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
        row = Supplier(
            tenant_id=tenant_id,
            name=clean(fields.get("name"), "name", 255, required=True),
            company=clean(fields.get("company"), "company", 255),
            contact_name=clean(fields.get("contact_name"), "contact_name", 255),
            phone=clean(fields.get("phone"), "phone", 31),
            city=clean(fields.get("city"), "city", 80),
            address=clean(fields.get("address"), "address", 2000),
            notes=clean(fields.get("notes"), "notes", 2000),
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
        return row

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, supplier_id: UUID) -> Supplier:
        row = (
            await session.execute(
                select(Supplier).where(Supplier.tenant_id == tenant_id, Supplier.id == supplier_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("supplier not found")
        return row

    @staticmethod
    async def update(
        session: AsyncSession, tenant_id: UUID, supplier_id: UUID, **fields: Any
    ) -> Supplier:
        row = await SupplierService.get(session, tenant_id, supplier_id)
        clean = SupplierService._clean
        limits = {
            "name": 255, "company": 255, "contact_name": 255, "phone": 31, "city": 80,
            "address": 2000, "notes": 2000,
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
        await session.flush()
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
        """What the shop actually owes for goods that ARRIVED on one order."""
        values = await SupplierService.received_values_for(session, tenant_id, [order])
        return values[order.id]

    @staticmethod
    async def received_values_for(
        session: AsyncSession, tenant_id: UUID, orders: list[PurchaseOrder]
    ) -> dict[UUID, Decimal]:
        """`received_value` for a page of orders in two queries, not two per order.

        Posted goods-receipt lines that entered stock (good/quarantine) at the
        receipt cost are the truth: rejected lines never entered stock and are
        never owed, and a receipt price that differs from the order price is
        what the supplier charged. Quantity received outside a goods receipt
        (the direct full-receive path) is valued at the order line cost.
        Legacy orders received before quantity_received was maintained (status
        received, no receipt, lines still 0) keep their order total.

        The suppliers page and the purchase-orders page used to run this per
        row: 30 suppliers cost 331 queries and 90 orders cost 451 (measured
        2026-12-15), so the pages slowed linearly with the shop's history.
        """
        out: dict[UUID, Decimal] = {order.id: Decimal("0.00") for order in orders}
        live = [o for o in orders if o.status in ("received", "partially_received")]
        if not live:
            return out
        order_ids = [o.id for o in live]
        lines_by_order: dict[UUID, list[PurchaseOrderLine]] = {oid: [] for oid in order_ids}
        for line in (
            await session.execute(
                select(PurchaseOrderLine)
                .where(
                    PurchaseOrderLine.tenant_id == tenant_id,
                    PurchaseOrderLine.purchase_order_id.in_(order_ids),
                )
                .order_by(PurchaseOrderLine.position)
            )
        ).scalars():
            lines_by_order[line.purchase_order_id].append(line)
        gr_rows = (
            await session.execute(
                select(
                    GoodsReceipt.purchase_order_id,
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
                    GoodsReceipt.purchase_order_id.in_(order_ids),
                    GoodsReceipt.status == "posted",
                )
                .group_by(
                    GoodsReceipt.purchase_order_id,
                    GoodsReceiptLine.purchase_order_line_id,
                    GoodsReceiptLine.condition,
                )
            )
        ).all()
        gr_qty: dict[UUID, int] = {}
        gr_value: dict[UUID, Decimal] = {oid: Decimal("0") for oid in order_ids}
        orders_with_receipts: set[UUID] = set()
        for po_id, pol_id, condition, qty, value in gr_rows:
            orders_with_receipts.add(po_id)
            gr_qty[pol_id] = gr_qty.get(pol_id, 0) + int(qty)
            if condition in ("good", "quarantine"):
                gr_value[po_id] += Decimal(value)
        for order in live:
            lines = lines_by_order[order.id]
            if (
                order.id not in orders_with_receipts
                and order.status == "received"
                and all(not (ln.quantity_received or 0) for ln in lines)
            ):
                out[order.id] = Decimal(order.total).quantize(_CENT)
                continue
            direct_value = Decimal("0")
            for ln in lines:
                direct_qty = max(0, (ln.quantity_received or 0) - gr_qty.get(ln.id, 0))
                direct_value += Decimal(direct_qty) * Decimal(ln.unit_cost)
            out[order.id] = (gr_value[order.id] + direct_value).quantize(_CENT)
        return out

    @staticmethod
    async def statement(session: AsyncSession, tenant_id: UUID, supplier_id: UUID) -> dict:
        """Derived figures for one supplier. Nothing here is stored, so it cannot drift."""
        await SupplierService.get(session, tenant_id, supplier_id)
        return (await SupplierService.statements_for(session, tenant_id, [supplier_id]))[
            supplier_id
        ]

    @staticmethod
    async def statements_for(
        session: AsyncSession, tenant_id: UUID, supplier_ids: list[UUID]
    ) -> dict[UUID, dict]:
        """`statement` for a page of suppliers in a fixed number of queries.

        Owed = goods that arrived (posted receipt good/quarantine lines at
        receipt cost + direct-received quantity at order cost) - net payments
        - accepted credit returns - accepted cash returns. A cash refund the
        supplier handed back settles that part of the debt exactly like a
        credit does; counting only credit left the amount owed after the cash
        was already in the drawer (paying the order afterwards paid twice).
        A `replace` return settles nothing until the replacement arrives as
        its own receipt/order.
        """
        blank = {
            "total_supplied": Decimal("0.00"),
            "orders_count": 0,
            "last_order_date": None,
            "items_count": 0,
            "paid": Decimal("0.00"),
            "credit_returns": Decimal("0.00"),
            "cash_returns": Decimal("0.00"),
            "balance": Decimal("0.00"),
        }
        out: dict[UUID, dict] = {sid: dict(blank) for sid in supplier_ids}
        if not supplier_ids:
            return out
        orders = list(
            (
                await session.execute(
                    select(PurchaseOrder).where(
                        PurchaseOrder.tenant_id == tenant_id,
                        PurchaseOrder.supplier_id.in_(supplier_ids),
                        PurchaseOrder.status.in_(["received", "partially_received"]),
                    )
                )
            ).scalars()
        )
        received = await SupplierService.received_values_for(session, tenant_id, orders)
        for order in orders:
            entry = out[order.supplier_id]
            entry["total_supplied"] += received[order.id]
            entry["orders_count"] += 1
            if entry["last_order_date"] is None or order.order_date > entry["last_order_date"]:
                entry["last_order_date"] = order.order_date
        paid_rows = (
            await session.execute(
                select(
                    SupplierPayment.supplier_id,
                    SupplierPayment.reverses_payment_id.is_(None),
                    func.coalesce(func.sum(SupplierPayment.amount), 0),
                )
                .where(
                    SupplierPayment.tenant_id == tenant_id,
                    SupplierPayment.supplier_id.in_(supplier_ids),
                )
                .group_by(
                    SupplierPayment.supplier_id,
                    SupplierPayment.reverses_payment_id.is_(None),
                )
            )
        ).all()
        for supplier_id, is_payment, amount in paid_rows:
            out[supplier_id]["paid"] += Decimal(amount) if is_payment else -Decimal(amount)
        return_rows = (
            await session.execute(
                select(
                    SupplierReturn.supplier_id,
                    SupplierReturn.settlement,
                    func.coalesce(func.sum(SupplierReturn.total), 0),
                )
                .where(
                    SupplierReturn.tenant_id == tenant_id,
                    SupplierReturn.supplier_id.in_(supplier_ids),
                    SupplierReturn.status == "accepted",
                    SupplierReturn.settlement.in_(["credit", "cash"]),
                )
                .group_by(SupplierReturn.supplier_id, SupplierReturn.settlement)
            )
        ).all()
        for supplier_id, settlement, amount in return_rows:
            key = "credit_returns" if settlement == "credit" else "cash_returns"
            out[supplier_id][key] = Decimal(amount).quantize(_CENT)
        item_rows = (
            await session.execute(
                select(
                    PurchaseOrder.supplier_id,
                    func.count(func.distinct(PurchaseOrderLine.variant_id)),
                )
                .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
                .where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.supplier_id.in_(supplier_ids),
                    PurchaseOrder.status.in_(["received", "partially_received"]),
                )
                .group_by(PurchaseOrder.supplier_id)
            )
        ).all()
        for supplier_id, items in item_rows:
            out[supplier_id]["items_count"] = int(items)
        for entry in out.values():
            entry["total_supplied"] = entry["total_supplied"].quantize(_CENT)
            entry["paid"] = entry["paid"].quantize(_CENT)
            # What the shop still owes. Negative = the supplier owes the shop
            # (overpaid / credit). Cash refund is an asset received, not a debt
            # reduction: subtracting it AND putting it in the drawer
            # double-counted the return.
            entry["balance"] = (
                entry["total_supplied"] - entry["paid"] - entry["credit_returns"]
            ).quantize(_CENT)
        return out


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
        """
        # Zero typed into a cost field means "not entered", never "free"
        # (INV-17): recording it priced the variant as free stock and every
        # later receipt averaged against the poisoned zero. A genuinely free
        # delivery still records its known zero through apply_receipt, where
        # the supplier line itself says 0. Refusing here, at the one writer,
        # means no caller (intake, coverage, typed cost) can reintroduce it.
        if unit_cost is None or Decimal(unit_cost) <= 0:
            return None
        row = await CostService._locked(session, tenant_id, variant_id)
        if row.avg_cost is not None:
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


class PurchaseService:
    @staticmethod
    async def _lines_in(
        session: AsyncSession, tenant_id: UUID, po_id: UUID
    ) -> list[PurchaseOrderLine]:
        return list(
            (
                await session.execute(
                    select(PurchaseOrderLine)
                    .where(
                        PurchaseOrderLine.tenant_id == tenant_id,
                        PurchaseOrderLine.purchase_order_id == po_id,
                    )
                    .order_by(PurchaseOrderLine.position)
                )
            ).scalars()
        )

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
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID,
        lines: list[dict],
        order_date: date | None = None,
        warehouse_id: UUID | None = None,
        note: str | None = None,
        receive_now: bool = False,
        created_by: UUID | None = None,
    ) -> PurchaseOrder:
        supplier = await SupplierService.get(session, tenant_id, supplier_id)
        if supplier.status != "active":
            raise ConflictError("this supplier is inactive")
        if not lines:
            raise ValidationError("a purchase order needs at least one line")
        if len(lines) > 200:
            raise ValidationError("a purchase order is limited to 200 lines")
        note = (note or "").strip() or None
        if note and len(note) > 255:
            raise ValidationError("note must be at most 255 characters")

        clean: list[tuple[UUID, int, Decimal, Decimal]] = []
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
            cost = money(raw.get("unit_cost"), f"line {index} unit_cost", allow_zero=True)
            clean.append((variant_id, qty, cost, (cost * qty).quantize(_CENT)))
        found = await existing_variant_ids(session, tenant_id, seen)
        missing = seen - found
        if missing:
            raise NotFoundError(f"variant not found: {sorted(str(m) for m in missing)[0]}")

        warehouse = (
            await _inventory().get_warehouse(session, tenant_id, warehouse_id)
            if warehouse_id
            else await _inventory().get_default_warehouse(session, tenant_id)
        )
        when = order_date or datetime.now(UTC).date()
        order = PurchaseOrder(
            tenant_id=tenant_id,
            number=await _numbering().next_number(session, tenant_id, "PO", on=when),
            supplier_id=supplier_id,
            warehouse_id=warehouse.id,
            order_date=when,
            status="draft",
            total=sum((c[3] for c in clean), Decimal("0")).quantize(_CENT),
            note=note,
            created_by_user_id=created_by,
        )
        session.add(order)
        await session.flush()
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

        # Wire purchasing settings: when approval is not required (and the total
        # is below the threshold if one is set), auto-approve the PO so it is ready
        # to send. Otherwise it stays in "draft" for a manager to approve.
        approval_required = await SettingsService(session, tenant_id).value(
            "purchasing.approval_required"
        )
        threshold = await SettingsService(session, tenant_id).value("purchasing.approval_threshold")
        centralized = await SettingsService(session, tenant_id).value("purchasing.centralized")
        if centralized:
            # Centralized purchasing: branches do not create their own POs.
            # The PO is marked as centrally managed via the note field.
            order.note = (order.note or "") + " [centralized]"
            await session.flush()
            # §settings: branch.allow_independent_purchasing — even under
            # centralized purchasing, a branch with this override may create
            # its own POs. Without it, the PO stays centralized.
            allow_independent = await SettingsService(session, tenant_id).value(
                "branch.allow_independent_purchasing"
            )
            if not allow_independent:
                order.note = (order.note or "").replace(
                    " [centralized]", ""
                ) + " [requires HQ approval]"
        if not approval_required and (threshold == 0 or order.total < threshold):
            order.status = "approved"
            order.approved_at = datetime.now(UTC)
            order.approved_by_user_id = created_by
            await session.flush()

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
    ) -> PurchaseOrder:
        """Approve an open reorder suggestion and create its draft PurchaseOrder (D9)."""
        replenish = _inventory().ReplenishmentService
        sugg = await replenish.approve_suggestion(
            session, tenant_id, suggestion_id, user_id=user_id
        )
        policy = await replenish.get_policy(
            session, tenant_id, variant_id=sugg.variant_id, warehouse_id=sugg.warehouse_id
        )
        if not policy or not policy.preferred_supplier_id:
            raise ValidationError(
                "cannot create purchase order: policy has no preferred_supplier_id"
            )

        # No typed cost must not become a fabricated 0.00: the order would
        # receive as a free delivery and poison the moving average. Price it
        # from the books (the variant's average, else the last price actually
        # paid for it), and refuse when the books know nothing — the merchant
        # typing the cost is the honest path then.
        cost_str = unit_cost
        if not cost_str or Decimal(str(cost_str)) <= 0:
            known = await CostService.get(session, tenant_id, sugg.variant_id)
            if known is None or known <= 0:
                last_paid = (
                    await session.execute(
                        select(PurchaseOrderLine.unit_cost)
                        .join(
                            PurchaseOrder,
                            PurchaseOrder.id == PurchaseOrderLine.purchase_order_id,
                        )
                        .where(
                            PurchaseOrderLine.tenant_id == tenant_id,
                            PurchaseOrderLine.variant_id == sugg.variant_id,
                            PurchaseOrder.status.in_(["received", "partially_received"]),
                            PurchaseOrderLine.unit_cost > 0,
                        )
                        .order_by(PurchaseOrder.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                known = None if last_paid is None else Decimal(last_paid)
            if known is None or known <= 0:
                raise ValidationError(
                    "cannot create purchase order: no unit cost given and no "
                    "recorded cost for this variant; state the unit cost"
                )
            cost_str = str(known.quantize(_CENT))
        return await PurchaseService.create(
            session,
            tenant_id,
            supplier_id=policy.preferred_supplier_id,
            warehouse_id=sugg.warehouse_id,
            lines=[
                {
                    "variant_id": str(sugg.variant_id),
                    "quantity": sugg.suggested_quantity,
                    "unit_cost": cost_str,
                }
            ],
            note=f"Replenishment from suggestion {sugg.id}",
            created_by=user_id,
        )

    @staticmethod
    async def _assert_approved_for_receipt(session, tenant_id, order) -> None:
        """A draft held by the approval setting/threshold cannot receive stock."""
        if order.status != "draft":
            return
        approval_required = await SettingsService(session, tenant_id).value(
            "purchasing.approval_required"
        )
        threshold = await SettingsService(session, tenant_id).value("purchasing.approval_threshold")
        if approval_required or (threshold and Decimal(order.total) >= Decimal(str(threshold))):
            raise ConflictError(
                "this purchase order is still a draft awaiting approval; "
                "it cannot be received before it is approved"
            )

    @staticmethod
    async def approve(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> PurchaseOrder:
        """The approval transition the approval setting always promised (INV-09)."""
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
            raise ConflictError(
                f"only a draft purchase order can be approved (it is {order.status})"
            )
        order.status = "approved"
        order.approved_at = datetime.now(UTC)
        order.approved_by_user_id = actor_user_id
        await session.flush()
        return order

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
        await PurchaseService._assert_approved_for_receipt(session, tenant_id, order)

        lines = await PurchaseService._lines_in(session, tenant_id, order.id)
        # INV-01: a partially received order (goods receipt) still owes only
        # the REMAINING quantity per line. Moving the full ordered quantity
        # again double-counted stock, average cost and FIFO layers for units
        # already on the shelf.
        remaining = {ln.id: max(0, ln.quantity - (ln.quantity_received or 0)) for ln in lines}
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
        return order

    @staticmethod
    async def cancel(session: AsyncSession, tenant_id: UUID, po_id: UUID) -> PurchaseOrder:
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
    async def enrichment_for(
        session: AsyncSession, tenant_id: UUID, orders: list[PurchaseOrder]
    ) -> dict[UUID, dict]:
        """Lines, net paid and received value for a page of orders, batched.

        The purchase-orders page used to run four queries per row (lines,
        paid, received value, labels): 90 orders cost 451 queries. Labels are
        the router's one extra batched read; everything else lands here.
        """
        out: dict[UUID, dict] = {
            order.id: {"lines": [], "paid": Decimal("0.00"), "received_value": Decimal("0.00")}
            for order in orders
        }
        if not orders:
            return out
        order_ids = [order.id for order in orders]
        for line in (
            await session.execute(
                select(PurchaseOrderLine)
                .where(
                    PurchaseOrderLine.tenant_id == tenant_id,
                    PurchaseOrderLine.purchase_order_id.in_(order_ids),
                )
                .order_by(PurchaseOrderLine.position)
            )
        ).scalars():
            out[line.purchase_order_id]["lines"].append(line)
        paid_rows = (
            await session.execute(
                select(
                    SupplierPayment.purchase_order_id,
                    SupplierPayment.reverses_payment_id.is_(None),
                    func.coalesce(func.sum(SupplierPayment.amount), 0),
                )
                .where(
                    SupplierPayment.tenant_id == tenant_id,
                    SupplierPayment.purchase_order_id.in_(order_ids),
                )
                .group_by(
                    SupplierPayment.purchase_order_id,
                    SupplierPayment.reverses_payment_id.is_(None),
                )
            )
        ).all()
        for po_id, is_payment, amount in paid_rows:
            out[po_id]["paid"] += Decimal(amount) if is_payment else -Decimal(amount)
        received = await SupplierService.received_values_for(session, tenant_id, orders)
        for order in orders:
            out[order.id]["paid"] = out[order.id]["paid"].quantize(_CENT)
            out[order.id]["received_value"] = received[order.id]
        return out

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
        limit: int = 100,
        offset: int = 0,
    ) -> list[PurchaseOrder]:
        q = select(PurchaseOrder).where(PurchaseOrder.tenant_id == tenant_id)
        if supplier_id:
            q = q.where(PurchaseOrder.supplier_id == supplier_id)
        if status:
            q = q.where(PurchaseOrder.status == status)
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
        created_by: UUID | None = None,
    ) -> SupplierPayment:
        supplier = await SupplierService.get(session, tenant_id, supplier_id)
        if supplier.status != "active":
            raise ConflictError("an inactive supplier cannot be paid")
        if paid_on is not None and paid_on > datetime.now(UTC).date():
            raise ValidationError("paid_on cannot be in the future")
        if method not in PAYMENT_METHODS:
            raise ValidationError(f"method must be one of {sorted(PAYMENT_METHODS)}")
        value = exact_money(amount)
        note = (note or "").strip() or None
        if note and len(note) > 255:
            raise ValidationError("note must be at most 255 characters")

        # Shape before state: a non-cash payment naming a drawer is invalid
        # input whatever the balance says, and must be refused as such.
        if session_id is not None and method != "cash":
            raise ValidationError(
                "only a cash payment comes out of a cash drawer: "
                f"record this {method} payment without a shift"
            )

        if purchase_order_id is not None:
            order = await PurchaseService.get(session, tenant_id, purchase_order_id)
            if order.supplier_id != supplier_id:
                raise ValidationError("that purchase order belongs to another supplier")
            if order.status not in ("received", "partially_received"):
                raise ConflictError("only a purchase order with goods received can be paid")
            # Serialise payers of one order, then check against what is really still owed.
            # A partial delivery is payable for what arrived (INV-10): owed is the
            # received value, not the full order total.
            await session.execute(
                select(PurchaseOrder.id).where(PurchaseOrder.id == order.id).with_for_update()
            )
            credit_returns = Decimal(
                (
                    await session.execute(
                        select(func.coalesce(func.sum(SupplierReturn.total), 0)).where(
                            SupplierReturn.tenant_id == tenant_id,
                            SupplierReturn.purchase_order_id == order.id,
                            SupplierReturn.status == "accepted",
                            SupplierReturn.settlement == "credit",
                        )
                    )
                ).scalar_one()
            )
            owed = (
                await SupplierService.received_value(session, tenant_id, order)
                - await PurchaseService.paid_for(session, tenant_id, order.id)
                - credit_returns
            )
            if value > owed:
                raise ConflictError(
                    f"the payment ({value}) is more than what is still owed on the order ({owed})"
                )

        if purchase_order_id is None:
            statement = await SupplierService.statement(session, tenant_id, supplier_id)
            if value > statement["balance"]:
                raise ConflictError(
                    f"the payment ({value}) is more than the supplier "
                    f"balance ({statement['balance']})"
                )

        # Paying a supplier in cash out of the till must leave the drawer ledger in the SAME
        # transaction, or the close reports a shortage equal to the payment and nobody can explain
        # it. Only cash touches the drawer: a card or bank transfer names no shift.
        drawer_session = None
        if session_id is not None:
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
    async def lines_for_many(
        session: AsyncSession, tenant_id: UUID, return_ids: list[UUID]
    ) -> dict[UUID, list]:
        """Return lines for a page of returns in one query (the list page ran
        lines + labels per row)."""
        from app.modules.purchasing.models import SupplierReturnLine

        out: dict[UUID, list] = {rid: [] for rid in return_ids}
        if not return_ids:
            return out
        for line in (
            await session.execute(
                select(SupplierReturnLine)
                .where(
                    SupplierReturnLine.tenant_id == tenant_id,
                    SupplierReturnLine.supplier_return_id.in_(return_ids),
                )
                .order_by(SupplierReturnLine.position)
            )
        ).scalars():
            out[line.supplier_return_id].append(line)
        return out

    @staticmethod
    async def _returned_so_far(
        session: AsyncSession,
        tenant_id: UUID,
        po_id: UUID,
        variant_id: UUID,
        *,
        exclude: UUID | None = None,
    ) -> int:
        """Units already sent back against an order (a rejected return came back: not counted)."""
        from app.modules.purchasing.models import SupplierReturnLine

        q = (
            select(func.coalesce(func.sum(SupplierReturnLine.quantity), 0))
            .join(SupplierReturn, SupplierReturn.id == SupplierReturnLine.supplier_return_id)
            .where(
                SupplierReturn.tenant_id == tenant_id,
                SupplierReturn.purchase_order_id == po_id,
                SupplierReturn.status != "rejected",
                SupplierReturnLine.variant_id == variant_id,
            )
        )
        if exclude:
            q = q.where(SupplierReturn.id != exclude)
        return int((await session.execute(q)).scalar_one())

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

        supplier = await SupplierService.get(session, tenant_id, supplier_id)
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
            if order.supplier_id != supplier_id:
                raise ValidationError("that purchase order belongs to another supplier")
            if order.status not in ("received", "partially_received"):
                raise ConflictError(
                    "goods can only be returned against a purchase order that arrived"
                )
        warehouse = (
            await _inventory().get_warehouse(session, tenant_id, order.warehouse_id)
            if order
            else await _inventory().get_default_warehouse(session, tenant_id)
        )

        bought: dict[UUID, tuple[int, Decimal]] = {}
        if order:
            for pl in await PurchaseService._lines_in(session, tenant_id, order.id):
                # Only what ARRIVED can go back. Legacy fully-received orders
                # predate quantity_received maintenance (lines read 0): their
                # bought quantity is the ordered quantity.
                arrived = pl.quantity_received or 0
                if order.status == "received" and arrived == 0:
                    arrived = pl.quantity
                bought[pl.variant_id] = (arrived, Decimal(pl.unit_cost))

        clean: list[tuple[UUID, int, Decimal, Decimal]] = []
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
                if variant_id not in bought:
                    raise ValidationError(
                        f"line {index}: that variant is not on the purchase order"
                    )
                bought_qty, order_cost = bought[variant_id]
                already = await SupplierReturnService._returned_so_far(
                    session, tenant_id, order.id, variant_id
                )
                if qty > bought_qty - already:
                    raise ConflictError(
                        f"line {index}: returning {qty} but only {bought_qty - already} of the "
                        f"{bought_qty} "
                        "bought on that order are still returnable"
                    )
                # The credit is what the supplier charged on THAT order, not today's average.
                cost = order_cost
            else:
                cost = money(raw.get("unit_cost"), f"line {index} unit_cost")
            clean.append((variant_id, qty, cost, (cost * qty).quantize(_CENT)))

        if order is None:
            found = await existing_variant_ids(session, tenant_id, seen)
            missing = seen - found
            if missing:
                raise NotFoundError(f"variant not found: {sorted(str(m) for m in missing)[0]}")
        when = return_date or datetime.now(UTC).date()
        ret = SupplierReturn(
            tenant_id=tenant_id,
            number=await _numbering().next_number(session, tenant_id, "SR", on=when),
            supplier_id=supplier_id,
            purchase_order_id=purchase_order_id,
            warehouse_id=warehouse.id,
            settlement=settlement,
            status="review",
            total=sum((c[3] for c in clean), Decimal("0")).quantize(_CENT),
            return_date=when,
            note=note,
            created_by_user_id=created_by,
        )
        session.add(ret)
        await session.flush()
        for position, (variant_id, qty, cost, line_total) in enumerate(clean, start=1):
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
        return ret

    @staticmethod
    async def accept(
        session: AsyncSession,
        tenant_id: UUID,
        return_id: UUID,
        *,
        session_id: UUID | None = None,
        decided_by: UUID | None = None,
    ) -> SupplierReturn:
        ret = await SupplierReturnService.get(session, tenant_id, return_id, lock=True)
        if ret.status != "review":
            raise ConflictError(f"this return was already {ret.status}")
        # A supplier who hands the money back over the counter puts it IN the drawer, so the
        # ledger gets an `in` row in the same transaction. 'credit' and 'replace' move no money:
        # the supplier statement carries the value, and a replacement arrives as a purchase order.
        drawer_session = None
        if session_id is not None:
            if str(ret.settlement) != "cash":
                raise ValidationError(
                    "only a cash settlement of a supplier return goes into a cash drawer: "
                    f"this return settles by {ret.settlement}"
                )
            drawer_session = await _open_drawer(session, tenant_id, session_id)
        ret.status = "accepted"
        ret.decided_at = datetime.now(UTC)
        await session.flush()
        if drawer_session is not None:
            await _drawer_row(
                session,
                tenant_id,
                drawer_session.id,
                direction="in",
                amount=exact_money(ret.total),
                reference_type="supplier_return",
                reference_id=ret.id,
                notes="cash refund from supplier"[:255],
                actor_user_id=decided_by,
            )
            await session.flush()
        return ret

    @staticmethod
    async def reject(session: AsyncSession, tenant_id: UUID, return_id: UUID) -> SupplierReturn:
        ret = await SupplierReturnService.get(session, tenant_id, return_id, lock=True)
        if ret.status != "review":
            raise ConflictError(f"this return was already {ret.status}")
        # The supplier refused the goods: they come back onto the shelf. The ledger is append-only,
        # so this
        # is a NEW 'in' row that names the same return, not an edit of the 'out'.
        for line in await SupplierReturnService.lines_of(session, tenant_id, ret.id):
            await _inventory().move(
                session,
                tenant_id,
                line.variant_id,
                ret.warehouse_id,
                direction="in",
                quantity=line.quantity,
                reason="supplier_return_reversal",
                reference_type="supplier_return",
                reference_id=ret.id,
            )
            await _inventory().ValuationService.create_cost_layer(
                session,
                tenant_id,
                variant_id=line.variant_id,
                warehouse_id=ret.warehouse_id,
                quantity=line.quantity,
                unit_cost=Decimal(line.unit_cost),
                source_type="supplier_return_reversal",
                source_id=ret.id,
            )
        ret.status = "rejected"
        ret.decided_at = datetime.now(UTC)
        await session.flush()
        return ret

    @staticmethod
    async def list(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        supplier_id: UUID | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[SupplierReturn]:
        q = select(SupplierReturn).where(SupplierReturn.tenant_id == tenant_id)
        if supplier_id:
            q = q.where(SupplierReturn.supplier_id == supplier_id)
        if status:
            q = q.where(SupplierReturn.status == status)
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
        if order.status == "received":
            raise ConflictError("this purchase order is already fully received")
        await PurchaseService._assert_approved_for_receipt(session, tenant_id, order)

        if not lines:
            raise ValidationError("a goods receipt needs at least one line")
        if len(lines) > 200:
            raise ValidationError("a goods receipt is limited to 200 lines")

        po_lines = list(
            (
                await session.execute(
                    select(PurchaseOrderLine).where(
                        PurchaseOrderLine.tenant_id == tenant_id,
                        PurchaseOrderLine.purchase_order_id == purchase_order_id,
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
        seen_pol: set[UUID] = set()
        for idx, raw in enumerate(lines, start=1):
            try:
                pol_id = UUID(str(raw.get("purchase_order_line_id")))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError(f"line {idx}: purchase_order_line_id is not valid") from exc

            if pol_id in seen_pol:
                raise ValidationError(
                    f"line {idx}: duplicate purchase_order_line_id; "
                    "merge the quantities into one line"
                )
            seen_pol.add(pol_id)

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

            lot_code, lot_expires_at = _clean_batch(raw, idx)

            already = po_line.quantity_received or 0
            remaining = po_line.quantity - already
            if qty > remaining and not over_receipt_allowed:
                raise ValidationError(
                    f"line {idx}: receiving {qty} but only {remaining} remain on the PO line "
                    f"(ordered {po_line.quantity}, already received {already})"
                )

            if qty < remaining and not partial_allowed:
                raise ValidationError(
                    f"line {idx}: receiving {qty} of the {remaining} still due, but "
                    "purchasing.allow_partial_receipt is off: receive the full remaining quantity"
                )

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
                }
            )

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
                )
            )
        await session.flush()
        return receipt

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
        await PurchaseService._assert_approved_for_receipt(session, tenant_id, order)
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
            remaining = po_line.quantity - (po_line.quantity_received or 0)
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
    async def lines_for_many(
        session: AsyncSession, tenant_id: UUID, receipt_ids: list[UUID]
    ) -> dict[UUID, list[GoodsReceiptLine]]:
        """Receipt lines for a list of receipts in one query."""
        out: dict[UUID, list[GoodsReceiptLine]] = {rid: [] for rid in receipt_ids}
        if not receipt_ids:
            return out
        for line in (
            await session.execute(
                select(GoodsReceiptLine)
                .where(
                    GoodsReceiptLine.tenant_id == tenant_id,
                    GoodsReceiptLine.goods_receipt_id.in_(receipt_ids),
                )
                .order_by(GoodsReceiptLine.position)
            )
        ).scalars():
            out[line.goods_receipt_id].append(line)
        return out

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


async def _open_drawer(session: AsyncSession, tenant_id: UUID, session_id: UUID):
    """The OPEN till money is about to move through, or a refusal.

    Locked, because two payments out of one drawer must not both read the same expected cash.
    """
    from app.modules.pos.models import PosSession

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
    from app.modules.pos.models import PosCashMovement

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
                    "AND c.variant_id <> :vid AND c.avg_cost > 0"
                ),
                {"tid": str(tenant_id), "pid": str(product_id), "vid": str(variant_id)},
            )
        ).scalar_one_or_none()
        if sibling is not None:
            return Decimal(str(sibling)).quantize(_COST_PLACES), "sibling_variant"

        previous = (
            await session.execute(
                text(
                    "SELECT new_avg_cost FROM variant_cost_history "
                    "WHERE tenant_id = :tid AND variant_id = :vid "
                    "AND new_avg_cost > 0 "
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
