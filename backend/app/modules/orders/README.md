# orders

ORDERS domain — orders, order_items, status_history, shipments, payments, refunds, draft carts.

## Where things are

- `deposit.py`
- `deposit_service.py`
- `draft_carts.py` — merchant draft baskets + the public checkout link
- `errors.py`
- `models.py`
- `money.py`
- `returns.py`
- `router.py`
- `routers/`
- `service.py`
- `website_orders.py` — storefront orders (incl. BOPIS pickup)

## HTTP

26 endpoints. Route prefixes: see `router.py`. Registered in `app/main.py`.

## Tables

- `deposit_policies`
- `draft_carts`
- `order_items`
- `order_payments`
- `order_status_history`
- `orders`
- `refunds`
- `shipments`

## Depends on

Other modules imported from here: `catalog`, `customer_accounts`, `customers`, `identity`, `inventory`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `orders` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
