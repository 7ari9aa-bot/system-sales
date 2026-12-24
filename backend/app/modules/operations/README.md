# operations

OPERATIONS domain — global search (§45) and the SLA engine (§46).

The tasks/jobs/SLA-admin/SLO HTTP surface was removed as dormant (no UI,
mobile, desktop or agent caller). The SLA engine stays: conversations and
the scheduler sweep call `sla.py` directly, and tenant bootstrap seeds the
default policy/calendar. The `tasks` table remains in the database (no
drop); the customer-360 view still reads it by SQL.

## Where things are

- `models.py` — SLA policies, business calendars, SLA events
- `router.py` — re-exports the search router
- `routers/search.py` — `GET /search`
- `schemas.py` — `SearchHit`
- `sla.py` — business clock + first-response SLA service

## HTTP

1 endpoint. Route prefix: `/search`. Registered in `app/main.py`.

## Tables

- `business_calendars`
- `sla_events`
- `sla_policies`
- `tasks` (dormant; no model, no writer)

## Depends on

Other modules imported from here: `applications`, `identity`, `platform`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `operations` in the file names and imports).
