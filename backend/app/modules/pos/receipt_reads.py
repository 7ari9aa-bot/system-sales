"""POS receipt reads: fetching, listing and searching issued receipts.

Split out of ``service.py`` so that file stays navigable. These methods only read: they
call no other ``PosService`` method and do no date arithmetic, so moving them cannot change
behaviour or the clock that tests freeze on ``app.modules.pos.service.datetime``.
``PosService`` inherits this class, so every caller still writes ``PosService.get_receipt(...)``.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import String, and_, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.customers.models import Customer
from app.modules.errors import NotFoundError, ValidationError
from app.modules.orders.models import Order, OrderItem, OrderPayment
from app.modules.orders.money import to_money
from app.modules.pos.models import PosReceipt, PosReturnLine, PosSession
from app.modules.pos.receipt_settings import receipt_settings


def _einvoice_document():
    from app.modules.einvoice.models import EInvoiceDocument

    return EInvoiceDocument


def _user_model():
    from app.modules.identity.models import User

    return User


class PosReceiptReads:
    """Read-only receipt queries; static methods taking (session, tenant_id)."""

    @staticmethod
    async def get_receipt(session: AsyncSession, tenant_id: UUID, receipt_id: UUID) -> dict:
        """The printed artifact: receipt header + order lines (+ payments an OLD sale recorded).

        Read-only and assembled from the owning modules' tables through this
        one parameter-bound read model (§137) — the till never writes them.
        """
        from app.modules.catalog.apparel.matrix import color_of, extra_axes, size_of
        from app.modules.catalog.models import ProductVariant

        receipt = (
            await session.execute(
                select(PosReceipt).where(
                    PosReceipt.tenant_id == tenant_id, PosReceipt.id == receipt_id
                )
            )
        ).scalar_one_or_none()
        if receipt is None:
            raise NotFoundError(f"pos receipt {receipt_id} not found")
        order = (
            await session.execute(
                select(Order).where(Order.tenant_id == tenant_id, Order.id == receipt.order_id)
            )
        ).scalar_one_or_none()
        lines = (
            (
                await session.execute(
                    select(OrderItem).where(
                        OrderItem.tenant_id == tenant_id,
                        OrderItem.order_id == receipt.order_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        tenders = (
            (
                await session.execute(
                    select(OrderPayment).where(
                        OrderPayment.tenant_id == tenant_id,
                        OrderPayment.order_id == receipt.order_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        # The till this receipt was issued on decides the shop's receipt wording and paper.
        register_id = (
            await session.execute(
                select(PosSession.register_id).where(
                    PosSession.tenant_id == tenant_id, PosSession.id == receipt.session_id
                )
            )
        ).scalar_one_or_none()
        shop = await receipt_settings(session, tenant_id, register_id=register_id)
        # Return state of the ORDER, derived from the return lines — the
        # derived equivalent of ERPNext's "Credit Note Issued" marker.
        returned_by_variant: dict[UUID, int] = dict(
            (
                await session.execute(
                    select(
                        PosReturnLine.variant_id,
                        func.coalesce(func.sum(PosReturnLine.quantity), 0),
                    )
                    .where(
                        PosReturnLine.tenant_id == tenant_id,
                        PosReturnLine.order_id == receipt.order_id,
                    )
                    .group_by(PosReturnLine.variant_id)
                )
            ).all()
        )
        if receipt.kind == "return":
            # A return receipt shows what THIS return gave back, priced at the
            # original sale's lines.
            return_rows = (
                (
                    await session.execute(
                        select(PosReturnLine).where(
                            PosReturnLine.tenant_id == tenant_id,
                            PosReturnLine.receipt_id == receipt.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            item_by_variant = {item.variant_id: item for item in lines}
            lines_payload = [
                {
                    "variant_id": row.variant_id,
                    "title": (
                        item_by_variant[row.variant_id].title
                        if row.variant_id in item_by_variant
                        else None
                    ),
                    "sku": (
                        item_by_variant[row.variant_id].sku
                        if row.variant_id in item_by_variant
                        else None
                    ),
                    "quantity": row.quantity,
                    "unit_price": str(row.unit_price),
                    "total": str(row.refund_total),
                    "returned_qty": row.quantity,
                    "serial_codes": list(row.serial_codes or []),
                    "lot_id": str(row.lot_id) if row.lot_id else None,
                }
                for row in return_rows
            ]
        else:
            lines_payload = [
                {
                    "variant_id": line.variant_id,
                    "title": line.title,
                    "sku": line.sku,
                    "quantity": line.quantity,
                    "unit_price": str(line.unit_price),
                    # The line's own discount: a client prices a return the way the server does
                    # (the customer paid gross minus THIS, not a share of the basket discount).
                    "discount_pct": str(
                        Decimal(str(line.discount_pct or 0)).quantize(Decimal("0.01"))
                    ),
                    "total": str(line.total),
                    "returned_qty": int(returned_by_variant.get(line.variant_id, 0)),
                    "serial_codes": list(line.serial_codes or []),
                    "lot_id": str(line.lot_id) if line.lot_id else None,
                }
                for line in lines
            ]
        fully_returned = bool(lines) and all(
            int(returned_by_variant.get(item.variant_id, 0)) >= item.quantity for item in lines
        )
        # The returns screen verifies the piece coming back against the variant that was sold
        # (size M, colour black — not just the SKU) and names the buyer, so each line carries
        # the variant's size/colour and the order carries its customer. A variant without
        # options reads blank, never invented; a walk-in reads as the shared walk-in customer.
        variant_ids = {row["variant_id"] for row in lines_payload if row.get("variant_id")}
        variants = {}
        if variant_ids:
            variants = {
                v.id: v
                for v in (
                    await session.execute(
                        select(ProductVariant).where(
                            ProductVariant.tenant_id == tenant_id,
                            ProductVariant.id.in_(list(variant_ids)),
                        )
                    )
                )
                .scalars()
                .all()
            }
        for row in lines_payload:
            variant = variants.get(row["variant_id"]) if row.get("variant_id") else None
            options = variant.option_values if variant is not None else None
            row["size"] = size_of(options)
            row["color"] = color_of(options)
            # A third axis (length, fit, pack) rides along, so the receipt
            # line can say which length was sold, not just its size/colour.
            row["extra"] = extra_axes(options)
        # Who sold it, resolved server-side: the detail page used to guess from
        # the shift's employee and read «غير معروف» for anyone else's sale.
        sold_by_name = None
        if receipt.sold_by_user_id is not None:
            User = _user_model()

            sold_by_name = (
                await session.execute(
                    select(User.full_name).where(User.id == receipt.sold_by_user_id)
                )
            ).scalar_one_or_none()
        customer_name = None
        customer_phone = None
        if order is not None and order.customer_id is not None:
            customer = (
                await session.execute(
                    select(Customer).where(
                        Customer.tenant_id == tenant_id,
                        Customer.id == order.customer_id,
                    )
                )
            ).scalar_one_or_none()
            customer_name = customer.name if customer is not None else None
            customer_phone = customer.phone if customer is not None else None
        # A credit sale's receipt must not hide the balance: paid-vs-total
        # alone left the customer holding paper that never said what went on
        # account or what they owe in total. The ledger owner derives both.
        account = {"on_account": "0.00", "deposit_used": "0.00", "customer_balance": None}
        if order is not None and order.customer_id is not None:
            from app.modules.customer_accounts.service import CustomerAccountService

            facts = await CustomerAccountService.order_account_facts(
                session, tenant_id, order.customer_id, order.id
            )
            account = {
                "on_account": str(facts["on_account"]),
                "deposit_used": str(facts["deposit_used"]),
                "customer_balance": (
                    str(facts["customer_balance"])
                    if facts["customer_balance"] is not None
                    else None
                ),
            }
        # E-receipt state at the authority, for this receipt and for any
        # return/void document against the same sale: the log must show a
        # stuck return e-receipt, never claim the cancellation reached ETA.
        EInvoiceDocument = _einvoice_document()

        eta_rows = list(
            (
                await session.execute(
                    select(EInvoiceDocument)
                    .where(
                        EInvoiceDocument.tenant_id == tenant_id,
                        EInvoiceDocument.order_id == receipt.order_id,
                    )
                    .order_by(EInvoiceDocument.created_at)
                )
            ).scalars()
        )
        eta_own = next((d for d in eta_rows if d.receipt_id == receipt.id), None)
        eta_return = next(
            (d for d in reversed(eta_rows) if d.document_type.startswith("return")), None
        )
        sibling_receipts = list(
            (
                await session.execute(
                    select(PosReceipt).where(
                        PosReceipt.tenant_id == tenant_id,
                        PosReceipt.order_id == receipt.order_id,
                        PosReceipt.id != receipt.id,
                    )
                )
            ).scalars()
        )
        void_receipt = next((r for r in sibling_receipts if r.kind == "void"), None)
        exchange_receipt = None
        if receipt.exchange_return_receipt_id:
            exchange_receipt = (
                await session.execute(
                    select(PosReceipt).where(
                        PosReceipt.tenant_id == tenant_id,
                        PosReceipt.id == receipt.exchange_return_receipt_id,
                    )
                )
            ).scalar_one_or_none()
        return {
            "receipt": {
                "id": receipt.id,
                "number": receipt.number,
                "kind": receipt.kind,
                "exchange_return_receipt_id": receipt.exchange_return_receipt_id,
                "sold_by_user_id": (
                    str(receipt.sold_by_user_id) if receipt.sold_by_user_id else None
                ),
                "sold_by_name": sold_by_name,
                "issued_at": receipt.issued_at.isoformat(),
                "tendered_amount": (
                    str(receipt.tendered_amount) if receipt.tendered_amount is not None else None
                ),
                "change_amount": (
                    str(receipt.change_amount) if receipt.change_amount is not None else None
                ),
            },
            "order": {
                "id": order.id if order else receipt.order_id,
                "number": order.number if order else None,
                # A void cancels the ORDER; without its status the till showed the
                # voided invoice as a live sale and counted it in the log totals.
                "status": order.status if order else None,
                "grand_total": str(order.grand_total) if order else None,
                "discount_total": str(order.discount_total) if order else None,
                # The tax frozen on the order, so the receipt can print its
                # tax line (finding 7): tax_total was added on top of the
                # grand total, tax_included is already inside it.
                "tax_total": str(order.tax_total) if order else None,
                "tax_included": str(order.tax_included) if order else None,
                # What came back against this sale, from the return lines:
                # the log shows gross / returns / net apart (finding 10).
                "returned_total": str(
                    (
                        await session.execute(
                            select(func.coalesce(func.sum(PosReturnLine.refund_total), 0)).where(
                                PosReturnLine.tenant_id == tenant_id,
                                PosReturnLine.order_id == receipt.order_id,
                            )
                        )
                    ).scalar_one()
                ),
                "currency": order.currency if order else None,
                "note": (order.extra or {}).get("note") if order else None,
                "fully_returned": fully_returned if receipt.kind == "sale" else None,
                "customer_name": customer_name,
                "customer_id": str(order.customer_id) if order and order.customer_id else None,
                "customer_phone": customer_phone,
                "account": account,
                "eta_status": eta_own.status if eta_own else None,
                "eta_return_status": eta_return.status if eta_return else None,
                "void_receipt_number": void_receipt.number if void_receipt else None,
                "exchange_receipt_number": (exchange_receipt.number if exchange_receipt else None),
            },
            "lines": lines_payload,
            "tenders": [
                {
                    "method": t.method,
                    "amount": str(t.amount),
                    "status": t.status,
                    # "exchange_credit" = value moved from the returned
                    # invoice, not money taken on this tender today.
                    "provider": t.provider,
                    "reference_last4": (
                        str(t.provider_ref)[-4:] if getattr(t, "provider_ref", None) else None
                    ),
                }
                for t in tenders
            ],
            "shop": shop,
        }

    @staticmethod
    async def list_receipts(
        session: AsyncSession,
        tenant_id: UUID,
        session_id: UUID,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        """The shift's receipts with their return state — the refund picker.

        ``returned_units``/``refunded_total`` come from the return lines of
        the order (our derived equivalent of ERPNext's "Credit Note Issued"
        marker): a sale whose units all came back shows as fully returned
        without anyone flipping a status column. Paged: a busy shift passes
        100 receipts, and the old hard cap silently dropped the rest.
        """
        if limit < 1 or limit > 500:
            raise ValidationError("limit must be between 1 and 500")
        if offset < 0:
            raise ValidationError("offset must not be negative")
        rows = (
            (
                await session.execute(
                    select(PosReceipt)
                    .where(
                        PosReceipt.tenant_id == tenant_id,
                        PosReceipt.session_id == session_id,
                    )
                    .order_by(PosReceipt.issued_at.desc(), PosReceipt.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return await PosReceiptReads._receipt_rows(session, tenant_id, list(rows))

    @staticmethod
    async def list_all_receipts(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict]:
        """Every receipt of every shift, newest first, one page at a time.

        The sales/returns/exchanges logs used to fan out one request per shift
        (and silently stop at the sessions endpoint's 50-row default, so older
        returns vanished while the screen claimed «كل الورديات»). One paged
        tenant-wide read replaces both the fan-out and the truncation.
        """
        if limit < 1 or limit > 500:
            raise ValidationError("limit must be between 1 and 500")
        if offset < 0:
            raise ValidationError("offset must not be negative")
        rows = (
            (
                await session.execute(
                    select(PosReceipt)
                    .where(PosReceipt.tenant_id == tenant_id)
                    .order_by(PosReceipt.issued_at.desc(), PosReceipt.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return await PosReceiptReads._receipt_rows(session, tenant_id, list(rows))

    @staticmethod
    async def search_receipts(
        session: AsyncSession, tenant_id: UUID, *, q: str, limit: int = 20
    ) -> list[dict]:
        """Find an original SALE receipt across every shift — the refund picker's search.

        By receipt/order number, customer name/phone, or a sold line's item
        name, SKU/barcode or variant colour/size: the screen promises all of
        those, and a cashier holding the garment often knows only its name
        and colour, not the invoice number.

        A return does not have to happen on the shift that made the sale, so the picker cannot be
        limited to the open drawer. The return state (``returned_units`` / ``refunded_total``) is
        read from the order's whole return history, never from one shift, so the quantity still
        returnable is right whichever drawer took the earlier returns. The refund itself is still
        settled on the CURRENT shift by ``return_sale``.
        """
        term = (q or "").strip()
        if len(term) < 3:
            raise ValidationError("search needs at least 3 characters")
        if limit < 1 or limit > 50:
            raise ValidationError("limit must be between 1 and 50")
        from app.core.sql import arabic_regex
        from app.modules.catalog.models import ProductVariant

        def _matches(pattern):
            line_match = exists(
                select(OrderItem.id)
                .join(
                    ProductVariant,
                    (ProductVariant.tenant_id == OrderItem.tenant_id)
                    & (ProductVariant.id == OrderItem.variant_id),
                )
                .where(
                    OrderItem.tenant_id == tenant_id,
                    OrderItem.order_id == PosReceipt.order_id,
                    or_(
                        OrderItem.title.op("~*")(pattern),
                        OrderItem.sku.op("~*")(pattern),
                        ProductVariant.sku.op("~*")(pattern),
                        ProductVariant.title.op("~*")(pattern),
                        # Colour/size live in option_values JSONB ({"color": "بيج"}).
                        cast(ProductVariant.option_values, String).op("~*")(pattern),
                    ),
                )
            )
            return or_(
                PosReceipt.number.op("~*")(pattern),
                Order.number.op("~*")(pattern),
                Customer.name.op("~*")(pattern),
                Customer.phone.op("~*")(pattern),
                line_match,
            )

        # Whole term (an invoice number typed with spaces/dashes) OR every
        # word matching somewhere («قميص بيج»: name on the line, colour in
        # option_values) — whole-phrase-only returned nothing for name+colour.
        term_match = or_(
            _matches(arabic_regex(term)),
            and_(*[_matches(arabic_regex(tok)) for tok in term.split()]),
        )
        rows = (
            (
                await session.execute(
                    select(PosReceipt)
                    .join(
                        Order,
                        (Order.tenant_id == PosReceipt.tenant_id)
                        & (Order.id == PosReceipt.order_id),
                    )
                    .outerjoin(
                        Customer,
                        (Customer.tenant_id == PosReceipt.tenant_id)
                        & (Customer.id == Order.customer_id),
                    )
                    .where(
                        PosReceipt.tenant_id == tenant_id,
                        PosReceipt.kind == "sale",
                        # A voided sale is terminal: never offer it for a return.
                        Order.status != "cancelled",
                        term_match,
                    )
                    .order_by(PosReceipt.issued_at.desc(), PosReceipt.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return await PosReceiptReads._receipt_rows(session, tenant_id, list(rows))

    @staticmethod
    async def _receipt_rows(
        session: AsyncSession, tenant_id: UUID, rows: list[PosReceipt]
    ) -> list[dict]:
        """Receipts as picker rows, with return state from the order's whole return history.

        Each row also carries the sales-log facts (grand total, pieces,
        customer, payment methods, line titles/skus) in batched queries.
        The log used to complete every row with its own GET
        /pos/receipts/{id} — one request per invoice, in sequential batches
        of six, on top of one list request per shift — which made it the
        slowest screen in the shop. The detail endpoint stays for the
        printed receipt itself, fetched when the owner actually prints.
        """

        order_ids = [r.order_id for r in rows]
        returned: dict[UUID, tuple[int, Decimal]] = {}
        orders: dict[UUID, Order] = {}
        pieces: dict[UUID, int] = {}
        lines: dict[UUID, list[dict]] = {}
        payment_methods: dict[UUID, list[str]] = {}
        payments_detail: dict[UUID, list[dict]] = {}
        customer_names: dict[UUID, str] = {}
        customer_phones: dict[UUID, str] = {}
        sold_by_names: dict[UUID, str] = {}
        remaining_by_order: dict[UUID, Decimal] = {}
        eta_by_receipt: dict[UUID, str] = {}
        eta_return_by_order: dict[UUID, str] = {}
        void_number_by_order: dict[UUID, str] = {}
        return_lines: dict[UUID, list[dict]] = {}
        returned_by_order_variant: dict[tuple[UUID, UUID], int] = {}
        if order_ids:
            for order_id, qty, total in (
                await session.execute(
                    select(
                        PosReturnLine.order_id,
                        func.coalesce(func.sum(PosReturnLine.quantity), 0),
                        func.coalesce(func.sum(PosReturnLine.refund_total), 0),
                    )
                    .where(
                        PosReturnLine.tenant_id == tenant_id,
                        PosReturnLine.order_id.in_(order_ids),
                    )
                    .group_by(PosReturnLine.order_id)
                )
            ).all():
                returned[order_id] = (int(qty), to_money(total, "refunded"))
            orders = {
                o.id: o
                for o in (
                    await session.execute(
                        select(Order).where(Order.tenant_id == tenant_id, Order.id.in_(order_ids))
                    )
                )
                .scalars()
                .all()
            }
            order_items = list(
                (
                    await session.execute(
                        select(OrderItem).where(
                            OrderItem.tenant_id == tenant_id,
                            OrderItem.order_id.in_(order_ids),
                        )
                    )
                ).scalars()
            )
            for item in order_items:
                pieces[item.order_id] = pieces.get(item.order_id, 0) + int(item.quantity)
                lines.setdefault(item.order_id, []).append(
                    {
                        "sku": item.sku,
                        "title": item.title,
                        "quantity": int(item.quantity),
                        "unit_price": str(item.unit_price),
                        "total": str(item.total),
                        "discount_pct": str(
                            Decimal(str(item.discount_pct or 0)).quantize(Decimal("0.01"))
                        ),
                        "serial_codes": list(item.serial_codes or []),
                        "lot_id": str(item.lot_id) if item.lot_id else None,
                        "_variant_id": item.variant_id,
                    }
                )
            for order_id, variant_id, qty in (
                await session.execute(
                    select(
                        PosReturnLine.order_id,
                        PosReturnLine.variant_id,
                        func.coalesce(func.sum(PosReturnLine.quantity), 0),
                    )
                    .where(
                        PosReturnLine.tenant_id == tenant_id,
                        PosReturnLine.order_id.in_(order_ids),
                    )
                    .group_by(PosReturnLine.order_id, PosReturnLine.variant_id)
                )
            ).all():
                returned_by_order_variant[(order_id, variant_id)] = int(qty)
            # Size/colour per variant, so the return screen can verify the piece
            # from the list row alone (no detail fetch per invoice).
            from app.modules.catalog.apparel.matrix import color_of, size_of
            from app.modules.catalog.models import ProductVariant

            variant_ids = {item.variant_id for item in order_items if item.variant_id}
            options_by_variant = {}
            if variant_ids:
                options_by_variant = {
                    v.id: v.option_values
                    for v in (
                        await session.execute(
                            select(ProductVariant).where(
                                ProductVariant.tenant_id == tenant_id,
                                ProductVariant.id.in_(list(variant_ids)),
                            )
                        )
                    )
                    .scalars()
                    .all()
                }
            for order_id, order_lines in lines.items():
                for line in order_lines:
                    variant_id = line.pop("_variant_id", None)
                    line["variant_id"] = str(variant_id) if variant_id else None
                    line["returned_qty"] = returned_by_order_variant.get((order_id, variant_id), 0)
                    options = options_by_variant.get(variant_id)
                    line["size"] = size_of(options)
                    line["color"] = color_of(options)
            # A RETURN receipt's own lines (what THIS return gave back), keyed by
            # receipt: the returns/exchanges logs read quantity and amount from
            # here instead of fetching every return's detail one by one. Titles
            # come from the original sale's lines, as in get_receipt.
            receipt_ids = [r.id for r in rows if r.kind == "return"]
            if receipt_ids:
                item_by_order_variant = {
                    (item.order_id, item.variant_id): item for item in order_items
                }
                for row in (
                    await session.execute(
                        select(PosReturnLine).where(
                            PosReturnLine.tenant_id == tenant_id,
                            PosReturnLine.receipt_id.in_(receipt_ids),
                        )
                    )
                ).scalars():
                    item = item_by_order_variant.get((row.order_id, row.variant_id))
                    return_lines.setdefault(row.receipt_id, []).append(
                        {
                            "sku": item.sku if item else None,
                            "title": item.title if item else None,
                            "quantity": int(row.quantity),
                            "unit_price": str(row.unit_price),
                            "total": str(row.refund_total),
                            # The log answers why/what-state without a detail fan-out.
                            "reason": row.reason,
                            "condition": row.condition,
                            "serial_codes": list(row.serial_codes or []),
                            "lot_id": str(row.lot_id) if row.lot_id else None,
                        }
                    )
            for payment in (
                await session.execute(
                    select(OrderPayment).where(
                        OrderPayment.tenant_id == tenant_id,
                        OrderPayment.order_id.in_(order_ids),
                    )
                )
            ).scalars():
                methods = payment_methods.setdefault(payment.order_id, [])
                if payment.method not in methods:
                    methods.append(payment.method)
                payments_detail.setdefault(payment.order_id, []).append(
                    {
                        "method": payment.method,
                        "amount": str(payment.amount),
                        "status": payment.status,
                        "provider": payment.provider,
                        "reference_last4": (
                            str(payment.provider_ref)[-4:] if payment.provider_ref else None
                        ),
                    }
                )
            # What each invoice still owes on the customer's account (the same
            # per-order ledger sum unpaid_on_order reads), batched.
            from app.modules.customer_accounts.models import CustomerLedgerEntry

            for order_id, total in (
                await session.execute(
                    select(
                        CustomerLedgerEntry.order_id,
                        func.coalesce(func.sum(CustomerLedgerEntry.amount), 0),
                    )
                    .where(
                        CustomerLedgerEntry.tenant_id == tenant_id,
                        CustomerLedgerEntry.order_id.in_(order_ids),
                    )
                    .group_by(CustomerLedgerEntry.order_id)
                )
            ).all():
                remaining_by_order[order_id] = max(to_money(total, "remaining"), Decimal("0.00"))
            EInvoiceDocument = _einvoice_document()

            for doc in (
                await session.execute(
                    select(EInvoiceDocument)
                    .where(
                        EInvoiceDocument.tenant_id == tenant_id,
                        EInvoiceDocument.order_id.in_(order_ids),
                    )
                    .order_by(EInvoiceDocument.created_at)
                )
            ).scalars():
                if doc.receipt_id:
                    eta_by_receipt[doc.receipt_id] = doc.status
                if doc.document_type.startswith("return"):
                    eta_return_by_order[doc.order_id] = doc.status
            for void_row in (
                await session.execute(
                    select(PosReceipt).where(
                        PosReceipt.tenant_id == tenant_id,
                        PosReceipt.order_id.in_(order_ids),
                        PosReceipt.kind == "void",
                    )
                )
            ).scalars():
                void_number_by_order[void_row.order_id] = void_row.number
            seller_ids = {r.sold_by_user_id for r in rows if r.sold_by_user_id}
            if seller_ids:
                User = _user_model()

                sold_by_names = {
                    u.id: u.full_name
                    for u in (
                        await session.execute(select(User).where(User.id.in_(list(seller_ids))))
                    ).scalars()
                    if u.full_name
                }
            customer_ids = {o.customer_id for o in orders.values() if o.customer_id}
            if customer_ids:
                customers = list(
                    (
                        await session.execute(
                            select(Customer).where(
                                Customer.tenant_id == tenant_id,
                                Customer.id.in_(list(customer_ids)),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                customer_names = {c.id: c.name for c in customers}
                customer_phones = {c.id: c.phone for c in customers if c.phone}
        out: list[dict] = []
        for r in rows:
            units, refunded = returned.get(r.order_id, (0, Decimal("0")))
            order = orders.get(r.order_id)
            sold_pieces = pieces.get(r.order_id, 0)
            out.append(
                {
                    "id": r.id,
                    "number": r.number,
                    "kind": r.kind,
                    "exchange_return_receipt_id": r.exchange_return_receipt_id,
                    "order_id": r.order_id,
                    "session_id": r.session_id,
                    "issued_at": r.issued_at.isoformat(),
                    "tendered_amount": (
                        str(r.tendered_amount) if r.tendered_amount is not None else None
                    ),
                    "change_amount": (
                        str(r.change_amount) if r.change_amount is not None else None
                    ),
                    "returned_units": units if r.kind == "sale" else 0,
                    "refunded_total": str(refunded) if r.kind == "sale" else None,
                    # A void cancels the ORDER: the log must show «ملغاة» and keep
                    # the invoice out of sales totals, not count it as a sale.
                    "order_status": order.status if order else None,
                    "sold_by_user_id": (str(r.sold_by_user_id) if r.sold_by_user_id else None),
                    "sold_by_name": sold_by_names.get(r.sold_by_user_id),
                    # Sales-log facts, so the log never fans out per invoice.
                    "grand_total": str(order.grand_total) if order else None,
                    "discount_total": str(order.discount_total) if order else None,
                    "currency": order.currency if order else None,
                    "customer_name": (
                        customer_names.get(order.customer_id)
                        if order and order.customer_id
                        else None
                    ),
                    "pieces": (
                        sum(line["quantity"] for line in return_lines.get(r.id, []))
                        if r.kind == "return"
                        else sold_pieces
                    ),
                    "fully_returned": bool(sold_pieces) and units >= sold_pieces,
                    "payment_methods": payment_methods.get(r.order_id, []),
                    "payments": payments_detail.get(r.order_id, []),
                    "customer_id": (
                        str(order.customer_id) if order and order.customer_id else None
                    ),
                    "customer_phone": (
                        customer_phones.get(order.customer_id)
                        if order and order.customer_id
                        else None
                    ),
                    "remaining": str(remaining_by_order.get(r.order_id, Decimal("0.00"))),
                    "eta_status": eta_by_receipt.get(r.id),
                    "eta_return_status": eta_return_by_order.get(r.order_id),
                    "void_receipt_number": void_number_by_order.get(r.order_id),
                    # A return receipt carries its OWN lines; a sale/void carries
                    # the order's. Mixing them priced returns at the full sale.
                    "lines": (
                        return_lines.get(r.id, [])
                        if r.kind == "return"
                        else lines.get(r.order_id, [])
                    ),
                }
            )
        return out
