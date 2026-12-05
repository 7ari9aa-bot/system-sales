# leads

LEADS domain — public sales intake (the contact-sales form on the marketing site).

## Where things are

- `models.py`
- `router.py`
- `service.py`
- `schemas.py`

## HTTP

1 endpoint. Route prefix: `/public/leads`. Registered in `app/main.py`.

## Tables

- `public_leads`

## Depends on

Other modules imported from here: none (only `app.core` and `identity` for the
request session). Import boundaries between modules are ratcheted by
`tests/test_module_boundaries.py`; do not add new cross-module imports without
a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- This table is global, not tenant-scoped: a visitor has no tenant yet. Do not
  confuse it with the marketing module's tenant-scoped `leads` table, which
  belongs to a store's own campaigns.
- The endpoint is public and unauthenticated, so keep the input capped
  (`PublicLeadIn`: email, a topic enum, a 2000-char message).
- Tests for this module are in `backend/tests/test_public_leads.py`.

_The sections above are derived from the code; if you change the structure, update them._
