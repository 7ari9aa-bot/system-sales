# identity

IDENTITY domain — tenants, users, tenant_users, roles, permissions.

## The workspace model (inversion in progress, migration fe2026120313)

The workspace is the top-level org/billing boundary: it CONTAINS members
(`workspace_memberships` — the one membership table for workspace access),
stores (`tenants.workspace_id` — a workspace owns many stores), branches and
channels. A workspace may exist without a tenant (`workspaces.tenant_id`
NULL, `owner_user_id` set); `tenants.workspace_id` is the store's workspace.

`tenant_users` is deprecated as a source of truth for workspace access
(`resolve_scope` never reads it) but still carries the tenant-level role
that `build_tenant_context` turns into permission codes.

Still open (not in this pass): an HTTP route for creating a standalone
workspace, the `/auth/me` + switcher move from tenant rows to workspace
rows, the role source moving from `tenant_users` to `workspace_memberships`,
and locations becoming workspace-scoped instead of store-scoped. Those need
an OpenAPI lock regeneration (Python 3.13) and frontend switcher work.

## Where things are

- `bootstrap.py`
- `cookies.py`
- `deps.py`
- `email_delivery.py`
- `models.py`
- `router.py`
- `routers/`
- `schemas.py`
- `service.py`
- `services/`

## HTTP

37 endpoints. Route prefixes: `/hierarchy`, `/tenants`, `/users`. Registered in `app/main.py`.

## Tables

- `email_verification_tokens`
- `invitations`
- `locations`
- `password_reset_tokens`
- `permissions`
- `refresh_tokens`
- `roles`
- `tenant_users`
- `tenants`
- `user_location_access`
- `user_mfa_secrets`
- `users`
- `workspaces`

## Depends on

Other modules imported from here: `billing`, `platform`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `identity` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
