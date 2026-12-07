# notifications

Notification infrastructure: per-user notifications and digest aggregation (spec section 166).

## Where things are

- `digest.py`
- `models.py`
- `push_tokens.py`
- `providers.py`
- `router.py`
- `schemas.py`
- `service.py`

## HTTP

9 endpoints. Route prefixes: `/notifications`. Registered in `app/main.py`.

Push device tokens: `POST /notifications/push-tokens` and
`DELETE /notifications/push-tokens` — the `push_device_tokens` table does
not exist yet, so registration answers 503 until its migration lands (see
`push_tokens.PUSH_TOKENS_MIGRATION_SPEC`).

## Tables

- `notification_digests`
- `notification_preferences`
- `push_device_tokens` (planned — migration not written yet; see `push_tokens.py`)

## Depends on

Other modules imported from here: `identity`, `platform`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `notifications` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
