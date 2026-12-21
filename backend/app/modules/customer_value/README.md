# customer_value

CUSTOMER_VALUE domain — store credit, gift cards, loyalty points, RFM,
the consent centre, the consented apparel profile (size / colours /
occasions) and no-receipt returns settled as store credit. Apparel-only
rollout: non-apparel workspaces get 404 from the router gate.

Boundary with `customer_accounts`: that module is credit sales and
deposits (what the customer owes, or paid in advance). Store credit here
is an issued instrument (manager issue, no-receipt return, loyalty
conversion) with its own liability ledger; the two are never netted
automatically.

## Where things are

- `models.py` — account + append-only entry ledgers; gift cards store
  only the SHA-256 hash of the code
- `service.py` — the rules: customer lock first, account/card row locked
  on every money movement, idempotency keys (replay verified against the
  original movement; a mismatched key is a conflict), outbox events
- `app/core/customer_value.py` — the doors orders/customers call without
  closing an import cycle: automatic loyalty earn/clawback on the order
  lifecycle, and the customer-value transfer on merge/undo
- `rfm.py` — pure quintile scoring and segment naming (no I/O)
- `router.py` — HTTP, apparel gate, permission split (manager actions
  require `pos:override`)

## HTTP

Route prefixes: `/customer-value`. Registered in `app/main.py`.

## Tables

- `store_credit_accounts`
- `store_credit_entries`
- `gift_cards`
- `gift_card_entries`
- `loyalty_programs`
- `loyalty_accounts`
- `loyalty_entries`
- `customer_preferences`
- `no_receipt_returns`

## Depends on

Other modules imported from here: `identity`, `applications`,
`customers`, `privacy`, `inventory` (all function-scope service reads
except the router's identity/applications deps).
Import boundaries between modules are ratcheted by
`tests/test_module_boundaries.py`; do not add new cross-module imports
without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- A preference row exists only under a granted `personalization`
  consent; revoking that consent (any path) deletes the row, and DSR
  erasure deletes it too.
- No cash path: a no-receipt return issues store credit only.
- Gift-card issue is a manager action (`pos:override`) with a per-card
  cap and an idempotency key; a replay returns the card without the
  code, which is never stored. Redemption (credit or gift) is bound to
  a verified order and cannot exceed what that order still owes.
- Loyalty points are earned automatically when an order completes and
  clawed back on cancel/return/refund; converted points may leave a
  negative balance that future earnings offset.
- The three entry ledgers are append-only in the database: the app role
  holds SELECT + INSERT only, a trigger refuses UPDATE (and DELETE
  outside tenant offboarding), and offboarding removes them through the
  guarded function.
- Merging customers moves store credit, points, gift-card pointers, the
  profile and no-receipt returns to the survivor; undo reverses it, and
  pre-merge idempotency keys keep replaying against the survivor.
- Money is exact to the cent (sub-cent amounts are refused, never
  rounded) and capped per door; one currency per tenant (§47).
- Tests for this module are in `backend/tests/` (search for
  `customer_value` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
