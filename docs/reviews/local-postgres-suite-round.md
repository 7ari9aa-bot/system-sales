# Local Postgres suite — round 2026-12-04 01:40

## Environment (verified)
- Test DB: **PG17 on 127.0.0.1:5433**, database `sales`, roles `postgres` (admin) and `sales_app`.
- PG15 on 5432 has no `sales` database and must not be used.
- `/tmp/tstenv2.sh` now points every URL at `postgres:postgres_dev_pw@127.0.0.1:5433/sales`, so
  `session_replication_role` is settable. Repo at `origin/main` `dc33bd1`.

## Slice `tests/test_sales_*` (`pytest -q --tb=line -n 6`)
`56 passed, 2 failed, 3 errors in 10.30s` (previous round: 70 passed / 17 failed / 17 errors).

All 17 previous errors in `test_sales_chat_titles_real.py` are gone: they were the harness
fixture needing superuser for `session_replication_role`, not a product defect.

### The 3 errors — one shared cause, classified **harness/environment**
`app/modules/imports/lookup.py:72` uses PEP 695 generics (`def _chunks[T](...)`), which needs
Python 3.12; the sandbox interpreter is 3.11. `backend/pyproject.toml` declares
`requires-python = ">=3.12"`, so the code is correct for its declared runtime and the sandbox
interpreter is stale. Blocks collection of:
- `tests/test_sales_chat_api.py`
- `tests/test_sales_chat_real_transaction.py`
- `tests/test_sales_chat_titles_real.py`

Fix: install Python 3.12 (uv/pyenv) and re-run; no product change needed.

### The 2 failures — classified **product, needs investigation**
1. `tests/test_sales_gate_wiring.py::test_the_storefront_router_is_not_on_the_gated_object`
   `orders_deps._sales_gate` resolves to the same object as `website_orders._storefront_gate`,
   so the final guard (`_sales_gate not in gates`) fails. Suspect a wrong alias in
   `app/modules/orders/website_orders.py`.
2. `tests/test_sales_chat_rls.py::test_thread_policy_hides_other_tenant_rows_as_app_role`
   A cross-tenant thread row is still readable when `DATABASE_URL_APP` is the `sales_app` role
   (`cross-tenant thread must be invisible`). Check the RLS policy on the chat thread table
   (`SET ROLE sales_app` by hand to confirm whether the policy is missing).

## Next round starts with
1. Python 3.12 install, re-run the three blocked modules.
2. Gate-alias inspection in `orders/website_orders.py`.
3. Manual `SET ROLE sales_app` RLS probe on the chat-thread table.
4. Then `tests/test_finance_*` and `tests/test_reporting_*` slices.
