# applications

Application catalog, entitlements, plans, and workspace installation states.

## Where things are

- `access.py`
- `dependencies.py`
- `manifests.py`
- `models.py`
- `repository.py`
- `routing.py`

## Tables

- `plan_application_inclusions`
- `subscription_items`
- `workspace_app_installations`

## Rules for working here

- Business rules live in the service / repository layer.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
