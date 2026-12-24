# segments

SEGMENTS domain — one shared entity for CRM/Marketing/Analytics/AI (§82).

## Where things are

- `router.py` — CRUD + `/preview` audience preview (count, sample,
  marketing-consented-by-channel; persists nothing)
- `service.py` — DSL whitelist/compiler. Fields: orders_count,
  lifetime_value, last_purchase_days, source, is_blocked, has_email,
  has_phone, marketing_consent (value = channel, latest decision wins),
  channel (identity on channel), purchased_category, purchased_size,
  purchased_colour (apparel axis spellings folded, live orders only)

## HTTP

6 endpoints. Route prefixes: `/segments`. Registered in `app/main.py`.

## Tables

- `segments`

## Depends on

Other modules imported from here: `identity`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `segments` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
