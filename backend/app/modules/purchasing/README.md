# purchasing

PURCHASING domain: suppliers, purchase orders, supplier payments/returns, moving-average cost.

## Where things are

- `catalog_lookup.py`
- `models.py`
- `router.py`
- `service.py`

## HTTP

37 endpoints. Route prefixes: see `router.py`. Registered in `app/main.py`.

Purchases 100% (2026-12-23): supplier invoice ref/date (unique per supplier),
VAT rate/amount/included, discount/freight document charges (payable pro-rated
by arrived goods), payment terms + stored due date, draft edit (PO + GR),
send record + order document data (print/WhatsApp tap, never auto-send),
close-short, payables aging (FIFO allocation of unallocated payments),
inline new model/variants with selling price in the entry transaction,
barcode-label handoff per good received quantity, audit + outbox on every
mutation, payable alerts sweep, and `purchasing:pay` separate from
`inventory:write` (owner-only by default).

## Tables

- `goods_receipt_lines`
- `goods_receipts`
- `purchase_order_lines`
- `purchase_orders`
- `supplier_payments`
- `supplier_return_lines`
- `supplier_returns`
- `suppliers`
- `variant_cost_history`
- `variant_costs`

## Depends on

Other modules imported from here: `applications`, `catalog`, `expenses`, `identity`, `inventory`, `orders`, `pos`, `settings`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Receiving («وصلت بضاعة») may name no supplier, an existing supplier, or a
  quick name found-or-created in the same transaction. A supplierless order
  records stock and cost with no payable: no payment or return can name it.
  A draft order («طلبت من مورد») moves nothing; a goods receipt may be
  partial and may carry good + damaged (`reject`) lines for one order line
  in a single receipt.
- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `purchasing` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
