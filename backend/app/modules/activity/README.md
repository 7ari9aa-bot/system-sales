# activity

The operations log (سجل العمليات): a read-only timeline of what happened in the shop,
with an exception view for the owner/admin.

## Where things are

- `router.py` — feed, summary, actors, per-actor exceptions, server-side CSV export.
- `service.py` — the UNION over the real tables (no copy/log table), severity and
  alert-threshold policy, export cap, daily-digest counts.

## HTTP

5 endpoints. Route prefixes: `/activity`. Registered in `app/main.py`.
Gated by `activity:read` (owner/admin default); export needs `activity:export`.
Viewing the first page and exporting write `activity.viewed` / `activity.exported`
rows to `audit_logs`.

## Tables

None of its own. Reads the business tables plus the append-only `audit_logs`
(price/permission/login kinds) and `tenant_settings_history` (settings_change).

## Depends on

Other modules imported from here: `analytics`, `identity`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Detail is structured (subject/before/after/reason/machine token); the frontend
  localizes. The backend emits no Arabic strings in feed rows.
- Tests for this module are in `backend/tests/` (search for `activity` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
