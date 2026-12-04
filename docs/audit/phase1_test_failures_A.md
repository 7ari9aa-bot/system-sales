# Phase 1 — Backend test triage, part A (shard_1.txt + shard_2.txt)

Method (read-only; repo not modified):
1. `shard_1.txt` / `shard_2.txt` are single `pytest -q` runs over the file lists `runshard.sh`
   derives (`find tests -name "test_*.py" | sort`, `NR%4==n%4`). With `-q` every progress
   character is exactly one collected test, in collection order.
2. So the failing character positions are converted to node IDs without re-running the suite:
   `pytest --collect-only -q <same file list>` gives the ordered node IDs, and position *n* in
   the progress stream is node *n*. Verified against shard_2's timeout traceback (below).
3. Every failing file is then re-run alone with
   `.venv/bin/python -m pytest <file> -x -q --tb=short -p no:cacheprovider` and
   `DATABASE_URL_APP(_ADMIN)=DATABASE_URL=…sales_app@127.0.0.1:5432/sales_1`,
   `DATABASE_URL_ADMIN=…postgres@127.0.0.1:5432/sales_1`, `REDIS_URL=redis://127.0.0.1:6379/5`.
4. Identity / auth / mfa / security / email / mail tests are OUT-OF-SCOPE and are only listed,
   never analysed.

## Mapping validation (why the position→test conversion can be trusted)
- shard_2 progress: 8 full lines (72 chars) + a 24-char partial line = **600 tests executed,
  `[ 18%]`** ⇒ 3200 collected for shard_2's 260 files.
- The run then died inside `test_contract_reachability.py` (Timeout traceback, last frame
  `tests/test_contract_reachability.py:666 test_no_table_is_written_but_never_read_beyond_the_recorded_baseline`).
- `--collect-only` on the first 60 files of the shard_2 list gives 606 nodes, and node **#601**
  is exactly `test_contract_reachability.py::test_no_table_is_written_but_never_read_beyond_the_recorded_baseline`.
  Position 600 executed + 1 = 601. **Mapping confirmed to the test.**
- shard_1 is still growing (`[ 65%]`, 2195 tests executed at time of writing); positions below
  are mapped with the same method against its own file list, and each one is confirmed by
  re-running the file.

## Shard-level summary

| shard | state | executed | failing chars | distinct failing files |
|---|---|---|---|---|
| shard_1 | still running, `[ 65%]` | 2195 | 73 | 12 (to be confirmed) |
| shard_2 | died on `--timeout=120` inside `test_contract_reachability.py`, then `done` | 600 / ~3200 | 21 | 5 |

shard_2 failing files (position → file):
| positions | file | F |
|---|---|---|
| 185-187 | tests/test_ai_contract.py | 3 |
| 359-369 | tests/test_apparel_barcode_routes.py | 11 |
| 405-406 | tests/test_assistant_turn_service.py | 2 |
| 467-469 | tests/test_catalog_identifier_remove_http.py | 3 |
| 513-514 | tests/test_chat_budget_failure_names_the_budget.py | 2 |

Note on IDs: part A uses **F-B-1nn**; the driver's `F-B-001..003` (tests/test_ai_contract.py) and
part B's `F-B-0nn` (shard_3/4) keep their own ranges so nothing collides.

## Out of scope (listed only, not analysed)
- shard_2 positions 68-89 `tests/security/test_customer_accounts_authz.py` — no F (all passed).
- shard_2 position 90 `tests/security/test_schema_wide_rls_policies.py` — no F.
- shard_2 positions 412-419 `tests/test_auth_error_messages_arabic.py`, 420-436
  `tests/test_auth_tables_isolation.py` — no F in shard_2. shard_1 auth/security files that do
  contain F are listed at the bottom as OUT-OF-SCOPE.

---

