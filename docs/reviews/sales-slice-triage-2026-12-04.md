# Sales / Reports slice triage — 2026-12-04 02:20 Cairo

Repo: `5207515` (= `origin/main`, clean tree). Env: `/tmp/tstenv2.sh`, PG17 on `127.0.0.1:5433`, app role `sales_app`, `DATABASE_URL_ADMIN` = `postgres` superuser.

## 1. The reported 17 failures + 17 errors: gone

| Run | Command | Result |
|---|---|---|
| serial | `pytest tests/test_sales_* -q --tb=line` | **87 passed, 0 failed, 0 error** (79.0s) |
| parallel | same with `-n 6` (the exact run that returned 70/17/17) | **87 passed, 0 failed** (40.6s) |

**Cause of the earlier 70/17/17:** harness/environment only, not product.

- Named first failure: `permission denied to set parameter session_replication_role` in the `tests/test_sales_chat_titles_real.py` fixture.
- That fixture (and `_pos_helpers.py:118`, `test_pos_*_concurrency.py:84-85`, `test_purchasing_concurrency.py:89`, `test_imports_crash_recovery.py:45`, `test_sales_chat_real_transaction.py:116`) runs `SET LOCAL session_replication_role = replica`, which only a **superuser** may set.
- Once `DATABASE_URL_ADMIN` points at the `postgres` superuser (current `/tmp/tstenv2.sh`), the condition disappears. No code change needed in `titles_real`, so no fixture rewrite was required this round.
- Classification: **17 failures + 17 errors = harness (admin-role misconfiguration)**, 0 product defects.

## 2. Finance / reporting slices

`tests/test_finance_*` and `tests/test_reporting_*` **do not exist** as file prefixes (`exit=5, no tests ran`). The real equivalents were run instead:

`pytest tests/test_*report*.py tests/test_*finance*.py -q --tb=line -n 6` → **260 passed, 0 failed** (57.7s).

Covers `test_profit_report*`, `test_dead_stock_report`, `test_expiry_report`, `test_pos_sales_report*`, `test_pos_daily_report`, `test_sell_through_report`, `test_shelf_reports_query_count`, `test_si_finance_tool*`, `test_report_routes_share_the_window`, `test_report_end_date_is_inclusive`, `test_inventory_reporting`, `test_daily_report_parameter_contract`, `test_si_money_metrics_need_finance`, `test_si_why_reports_a_real_drop`.

## 3. Next round starts with

Fix the xdist collection mismatch that blocks the full suite: `tests/security/test_customer_accounts_authz.py:17-18` builds `CUSTOMER = uuid.uuid4()` / `ENTRY = uuid.uuid4()` at module level, so each worker collects different parametrize IDs and `pytest tests/ -q -n 6` aborts with "Different tests were collected between gw0 and gwN". Replace with fixed UUIDs, then run the whole suite once and record the numbers here.
