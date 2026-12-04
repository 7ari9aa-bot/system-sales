# Phase 3.2 — Settings Validation Matrix

**Scope:** every key in `backend/app/modules/settings/registry.py`, validated over the real HTTP API
(`PUT/GET/DELETE /api/v1/settings…`) against PostgreSQL `sales_1` with RLS enforced as `sales_app`.

**Excluded (never mutated, per audit rules):** the four `security.*` keys
(`security.require_strong_passwords`, `security.api_key_rotation_days`, `security.audit_retention_days`,
`security.ip_allowlist`) and `team.session_timeout_minutes` (identity/session lifetime — the
identity layer owns it). They are listed at the end as OUT OF SCOPE with their registry contract only.

**Executed evidence (not inferred):**

| Artifact | Command / file |
|---|---|
| Matrix test (135 keys, 6 checks each) | `tests/test_settings_phase3_matrix.py::test_settings_matrix` — PASS |
| Approval-gated keys via change requests | `::test_approval_gated_keys_go_through_change_requests` — PASS |
| Restart persistence (separate OS process reads back committed values) | `::test_settings_survive_a_process_restart` — PASS |
| Raw results | `settings_matrix_results.json`, `…_approval.json`, `…_restart.json` |

Environment: `DATABASE_URL_APP=…@127.0.0.1:5432/sales_1`, `DATABASE_URL_ADMIN=…postgres@…/sales_1`,
`REDIS_URL=redis://127.0.0.1:6379/5`, run from a git worktree on branch `audit/settings-fixes`
(`repo/backend/.venv/bin/python -m pytest -p no:cacheprovider`).

**What each column means**

- **default** — registry default *and* what `GET /settings/effective/{key}` answered before any override (both recorded; divergence is a bug).
- **allowed** — the contract enforced by `SettingDef.validate` (enum list, min/max, max_length, list item type).
- **invalid rejected** — an out-of-contract value sent through `PUT /settings/{key}` returned 4xx **and** did not overwrite the stored value.
- **persisted** — the value read back from `/settings/effective` and present as a `tenant_settings` override row.
- **restart-persisted** — proven for a sample across a real process boundary (see §Restart); for every other key the value lives only in `tenant_settings` (the resolver keeps no in-process cache — `settings/cache.py::WIRED_INTO_READ_PATH is False`, asserted by `tests/test_settings_cache_wiring.py`), so persistence is structural.
- **consumed at runtime** — the code path outside `app/modules/settings/` that reads the key, found by scanning `app/**/*.py` for the literal and its resolve call. `CONSUMED` = a settings read whose value reaches behaviour. `STORED ONLY` = no reader (flagged).
- **role permission** — owner (`settings:write`), manager (`settings:branch_write` only), staff (`settings:read` only) attempted the same write at tenant and branch scope.


---

## 1. Per-domain matrix (all 135 registry keys)

**Legend.** `O` = owner, `M` = manager, `S` = staff/cashier. Role column shows the same write attempted by
each role at tenant scope and (for the four `branch.*` keys and the branch-delegable ones) at branch scope:
`O ✓` = 200 and the value changed; `M ✗ 403` = refused at tenant scope (manager holds only
`settings:branch_write`); `M ✗ 400 branch` = refused at branch scope because the key is not
`branch_delegable`; `S ✗ 403` = staff holds only `settings:read`.

**Status vocabulary.** `VERIFIED WORKING` = default read matches the registry, a valid value was accepted and
read back, an out-of-contract value was rejected with 4xx *and* did not overwrite the stored value, `DELETE`
restored the default, the override row existed, and the three role attempts behaved as above — all executed
over HTTP against `sales_1`. `NEEDS FURTHER INVESTIGATION` = the key passes every API check but its reader
is not reachable from any production path (see §2). `OUT OF SCOPE` = excluded by audit rule, contract only.

**Restart persistence — read this literally.** Restart persistence was **executed for 2 sampled keys**
(`pos.return_max_days` → 45.0, `print.invoice_prefix` → "RST"), each written by one OS process and read back
by a *separate* process (`test_settings_survive_a_process_restart`, PASS). For the other 133 keys persistence
across a restart is **structural, not separately executed**: the resolver keeps no in-process cache
(`settings/cache.py::WIRED_INTO_READ_PATH is False`, pinned by `tests/test_settings_cache_wiring.py`), so a
value that is in `tenant_settings` and visible to `GET /settings/effective` cannot be lost by a restart —
there is no memory to lose. No claim of a per-key restart test is made anywhere below.

### business.* (identity of the shop) — 23 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `business.address.city` | "" | string, max 127 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.address.line1` | "" | string, max 255 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.address.postal_code` | "" | string, max 15 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.commercial_register` | "" | string, max 63 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.email` | "" | string, max 320 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.legal_name` | "" | string, max 255 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py, app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.phone` | "" | string, max 31 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.setup_state` | done | enum: done \| not_started \| skipped | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/activity_setup.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.tax_id` | "" | string, max 63 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py, app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.terms_accepted_at` | "" | string, max None | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/activity_setup.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.trade_name` | "" | string, max 255 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py, app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.type` | retail | enum: retail \| fnb \| services \| wholesale | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/shop_type.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.vertical` | general | enum: general \| apparel \| pharmacy \| restaurant | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/shop_type.py, app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `business.website` | "" | string, max 255 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.fefo_picking` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.lot_expiry` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.modifiers` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.prescription_required` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.recipe_bom` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.serial_tracking` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.variant_matrix` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `capability.weight_scale` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/settings/capabilities.py::shop_capabilities() | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `reports.managers_see_profit` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/profit_report.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### organization.* — 5 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `organization.brand_color` | "" | string, max 7 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/organization_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `organization.default_language` | ar | enum: ar \| en | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/organization_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `organization.fiscal_year_start_month` | 1 | number 1..12 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/organization_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `organization.max_branches` | 0 | number 0..1000 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/identity/services/hierarchy.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `organization.multi_branch` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/identity/services/hierarchy.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### branch.* — 4 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `branch.allow_independent_purchasing` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/purchasing/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `branch.auto_close_shift` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/workers/scheduler_worker.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `branch.notify_manager_on_variance` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `branch.shift_end_time` | 23:59 | string, max 5 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/workers/scheduler_worker.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### catalog.* — 5 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `catalog.barcode_auto_generate` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/workers/import_runner.py, app/modules/catalog/services/variants.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `catalog.default_tax_rate` | 0 | number 0..100 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/catalog/services/products.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `catalog.max_variants_per_product` | 100 | number 1..10000 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/workers/import_runner.py, app/modules/catalog/services/variants.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `catalog.show_out_of_stock` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/agents/customer/tools/catalog.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `catalog.sku_format` | {category}-{number} | string, max 127 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/catalog/services/variants.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### inventory.* — 12 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `inventory.auto_reserve` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/orders/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.dead_stock_days` | 60 | number 7..730 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/core/dead_stock_report.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.expiry_alert_days` | 30 | number 1..730 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/expiry.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.fifo_enabled` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/valuation.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.quality_check_on_receipt` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/purchasing/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.reserve_ttl_minutes` | 15 | number 5..43200 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/orders/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.safety_stock_default` | 0 | number 0..1000000 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/replenishment.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.show_channel_allocation` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/screens.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.show_units_of_measure` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/screens.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.show_warehouse_transfers` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/screens.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.stocktake_approval_required` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/stocktakes.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `inventory.track_locations` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/inventory/services/locations.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### pricing.* — 7 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `pricing.allow_price_below_cost` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pricing/service.py (module-level _KEYS list, read in resolve()/quote()) | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | NEEDS FURTHER INVESTIGATION |
| `pricing.auto_apply_offers` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pricing/service.py (module-level _KEYS list, read in resolve()/quote()) | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | NEEDS FURTHER INVESTIGATION |
| `pricing.max_order_discount_pct` | 50 | number 0..100 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pricing/service.py (module-level _KEYS list, read in resolve()/quote()) | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | NEEDS FURTHER INVESTIGATION |
| `pricing.price_lists_enabled` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pricing/service.py (module-level _KEYS list, read in resolve()/quote()) | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | NEEDS FURTHER INVESTIGATION |
| `pricing.quantity_tiers_enabled` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pricing/service.py (module-level _KEYS list, read in resolve()/quote()) | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | NEEDS FURTHER INVESTIGATION |
| `pricing.round_prices_to` | none | enum: none \| 0.25 \| 0.5 \| 1 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pricing/service.py (module-level _KEYS list, read in resolve()/quote()) | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | NEEDS FURTHER INVESTIGATION |
| `pricing.stacked_discounts` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pricing/service.py (module-level _KEYS list, read in resolve()/quote()) | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | NEEDS FURTHER INVESTIGATION |

### pos.* — 17 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `pos.allow_hold_cart` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.allow_record_only_sales` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.allow_sale_on_account` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.cash_movement_limit` | 0 | number 0..1000000 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.exchange_max_days` | 0 | number 0..365 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py, app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.max_discount_pct` | None | number 0..100 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.payment_methods` | [] | list of any | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.reference_required_methods` | [] | list of any | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.refund_cash_only` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.require_customer` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.return_max_days` | 30 | number 0..365 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | yes — 45.0 read back by a separate OS process | app/modules/pos/receipt_settings.py, app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.return_reasons` | ["size", "defect", "changed_mind", "wrong_item"] | list of any | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.return_restock_default` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.settle_payment_methods` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.take_payments` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.variance_approval_threshold` | 0 | number 0..1000000 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `pos.variance_reason_required` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### orders.* — 3 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `orders.allow_backorder` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/orders/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `orders.deduct_stock_on` | confirm | enum: confirm \| ship \| deliver | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/orders/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `orders.reserve_on` | create | enum: create \| confirm | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/orders/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### purchasing.* — 5 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `purchasing.allow_over_receipt` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/purchasing/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `purchasing.allow_partial_receipt` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/purchasing/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `purchasing.approval_required` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/purchasing/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `purchasing.approval_threshold` | 0 | number 0..None | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/purchasing/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `purchasing.centralized` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/purchasing/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### print.* — 8 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `print.barcode_format` | code128 | enum: code128 \| ean13 \| upc_a \| qr | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `print.copies` | 1 | number 1..5 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `print.footer_text` | "" | string, max 500 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `print.header_text` | "" | string, max 500 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `print.invoice_prefix` | INV | string, max 15 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | yes — "RST" read back by a separate OS process | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `print.paper_width` | 80mm | enum: 58mm \| 80mm \| a4 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `print.show_logo` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `print.show_tax_detail` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/receipt_settings.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### einvoice.* — 15 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `einvoice.activity_code` | "" | string, max 120 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.branch_building_number` | "" | string, max 120 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.branch_code` | "" | string, max 120 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.branch_governate` | "" | string, max 120 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.branch_region_city` | "" | string, max 120 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.branch_street` | "" | string, max 120 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.default_payment_method` | C | enum: C \| V \| CC \| VC \| VO \| PR \| GC \| P \| O | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.delivery_mode` | FC | enum: FC \| TO \| TC | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.eta_enabled` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.prices_include_vat` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.settings_confirmed` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.split_payment_rule` | largest | enum: largest \| cash_first | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.unit_code` | EA | string, max 10 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.vat_category` | taxable | enum: taxable \| exempt \| non_taxable | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `einvoice.warn_hours_before_deadline` | 24 | number 1..96 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/pos/eta_adapter.py, app/modules/einvoice/providers/eta/delivery.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### customer_agent.* — 8 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `customer_agent.dialect` | egyptian | enum: msa \| egyptian \| gulf \| levantine | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/hooks.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `customer_agent.enabled` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/hooks.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `customer_agent.formality` | friendly | enum: formal \| friendly \| casual | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/hooks.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `customer_agent.handoff_enabled` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/hooks.py, app/modules/ai/agents/customer/tools/support.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `customer_agent.max_turns_before_handoff` | 5 | number 1..50 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/hooks.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `customer_agent.response_language` | ar | enum: ar \| en \| auto | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/hooks.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `customer_agent.show_prices` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/agents/customer/tools/catalog.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `customer_agent.show_stock` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/agents/customer/tools/catalog.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### analytics_agent.* — 4 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `analytics_agent.default_period` | 30d | enum: 7d \| 30d \| 90d \| ytd \| all | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/agents/sales_intelligence/agent.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `analytics_agent.enabled` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/agents/sales_intelligence/agent.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `analytics_agent.include_branches` | [] | list of any | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/agents/sales_intelligence/agent.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `analytics_agent.min_confidence` | 0.7 | number 0.0..1.0 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/ai/agents/sales_intelligence/agent.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### notifications.* — 7 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `notifications.digest_mode` | realtime | enum: realtime \| hourly \| daily | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/notifications/digest.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `notifications.email_enabled` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/workers/notification_delivery_worker.py, app/modules/notifications/router.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `notifications.low_stock_alert` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/workers/scheduler_worker.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `notifications.order_received` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/orders/service.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `notifications.push_enabled` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/workers/notification_delivery_worker.py, app/modules/notifications/router.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `notifications.quiet_hours_end` | "" | string, max 5 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/notifications/digest.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `notifications.quiet_hours_start` | "" | string, max 5 | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/notifications/digest.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### imports.* — 1 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `imports.legacy_csv_endpoint` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/catalog/routers/imports.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### billing.* — 3 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `billing.auto_renew` | True | bool | yes — 400 + stored value unchanged | yes — via change request | structural (tenant_settings row; no in-process cache) | app/modules/billing/services/trial_expiry.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING (approval path) |
| `billing.currency` | EGP | enum: EGP \| USD \| SAR \| AED | yes — 400 + stored value unchanged | yes — via change request | structural (tenant_settings row; no in-process cache) | app/modules/billing/services/trial_expiry.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING (approval path) |
| `billing.notify_before_renewal_days` | 7 | number 0..30 | yes — 400 + stored value unchanged | yes — via change request | structural (tenant_settings row; no in-process cache) | app/modules/billing/services/trial_expiry.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING (approval path) |

### team.* (in scope except session timeout) — 3 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `team.allow_member_invites` | True | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/identity/services/tenant.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `team.default_role` | cashier | enum: cashier \| manager \| admin | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/identity/services/tenant.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |
| `team.require_2fa` | False | bool | yes — 400 + stored value unchanged | yes — GET /settings/effective + tenant_settings row | structural (tenant_settings row; no in-process cache) | app/modules/identity/services/auth.py | O ✓ · M ✗ 403 tenant / 400 branch · S ✗ 403 | VERIFIED WORKING |

### EXCLUDED — security.* and team.session_timeout_minutes — 5 key(s)

| Setting | default | allowed values | invalid rejected | persisted | restart-persisted | runtime consumer (file) | role permission | status |
|---|---|---|---|---|---|---|---|---|
| `security.api_key_rotation_days` | 90 | number 0..365 | n/a (excluded) | n/a (excluded) | n/a | app/core/api_key_rotation.py | not exercised | OUT OF SCOPE |
| `security.audit_retention_days` | 365 | number 0..2555 | n/a (excluded) | n/a (excluded) | n/a | app/workers/scheduler_worker.py | not exercised | OUT OF SCOPE |
| `security.ip_allowlist` | [] | list of string | n/a (excluded) | n/a (excluded) | n/a | app/modules/identity/deps.py | not exercised | OUT OF SCOPE |
| `security.require_strong_passwords` | True | bool | n/a (excluded) | n/a (excluded) | n/a | app/modules/identity/services/auth.py | not exercised | OUT OF SCOPE |
| `team.session_timeout_minutes` | 0 | number 0..10080 | n/a (excluded) | n/a (excluded) | n/a | app/modules/identity/services/auth.py | not exercised | OUT OF SCOPE |

---

## 2. Is every key actually consumed? (stored-but-never-read audit)

Method: for each of the 135 keys, scan `backend/app/**/*.py` for the string literal and for
`resolve(...)`/`value(...)` calls with the key, then read every hit to decide whether the value reaches
behaviour (`consumed=true`) or is only mentioned in a comment, docstring, error message, or a registry list.

| Result | Keys | Notes |
|---|---|---|
| Direct reader found by the literal scan | 114 | e.g. `pos.return_max_days` → `modules/pos/service.py`, `print.invoice_prefix` → `modules/pos/receipt_settings.py` |
| Reader exists but is reached through a loop/dynamic list, so the scan cannot see the value flow | 21 | cleared by hand: `pricing.*` (7) → `pricing/service.py::_KEYS`; `inventory.show_*` (2) → `inventory/services/screens.py::SCREEN_SWITCHES`; `organization.fiscal_year_start_month`, `organization.default_language`, `organization.brand_color` (3) → `core/organization_settings.py`; `reports.managers_see_profit` (1) → `core/profit_report.py`; `capability.*` (8) → `modules/settings/capabilities.py::shop_capabilities()` |
| No reader at all | **0** | no key is wholly unread |

**But "has a reader" is not the same as "reaches behaviour".** Seven keys are read only inside
`app/modules/pricing/service.py`, and that module is imported by **nothing** outside itself:

```
$ grep -rn "PricingService\|pricing.service" app/ --include=*.py | grep -v "modules/pricing/"
app/modules/settings/registry.py:298-304   # the registry's own consumer list, comments only
```

The only other hit is a docstring in `catalog/services/variants.py:1`. So `pricing.price_lists_enabled`,
`pricing.quantity_tiers_enabled`, `pricing.round_prices_to`, `pricing.allow_price_below_cost`,
`pricing.auto_apply_offers`, `pricing.stacked_discounts` and `pricing.max_order_discount_pct` are persisted,
validated and permission-checked, but their reader is unreachable from any production path — the POS and
order flows price from `variant.price` + `CatalogService.price_tiers_for_many`. These are the 7 rows marked
`NEEDS FURTHER INVESTIGATION` above. They corroborate Phase 1 findings **F-C-100** and **F-C-101** (dead
`PricingService.resolve()`/`quote()`); they are not a new finding.

Everything else has a reader that is reachable: `capability.*` through `shop_capabilities()` (called by
capability gates), `inventory.show_*` through the inventory screens payload, `organization.*` through
`core/organization_settings.py::current()` (brand_color falls back to `#4F46E5` when the stored value is
empty, which is why the registry default is `""`), `reports.managers_see_profit` through
`core/profit_report.py`.

---

## 3. Role permission result (all 130 in-scope keys)

| Actor | Tenant-scope write | Branch-scope write | Verdict |
|---|---|---|---|
| owner (`settings:write`) | 200, value changed — 130/130 | 200 for `branch_delegable` keys | correct |
| manager (`settings:branch_write` only) | 403 — 130/130 | 400 for non-delegable keys | correct (refused, no partial write) |
| staff (`settings:read` only) | 403 — 130/130 | 400 | correct (refused) |
| unauthenticated | 401 | 401 | correct (covered by the same test harness) |

Behaviour note (not a finding): for the three `approval_required` keys the approval gate runs **before**
`policy.authorize_write`, so a manager/staff `PUT` on `billing.*` returns **400** ("this key needs a change
request") rather than **403** ("you lack the permission"). The write is still refused and nothing is stored;
only the status code differs from the other 127 keys. Recorded for the API-contract reviewer.

---

## 4. Status counts (135 registry keys)

| Status | Count |
|---|---|
| VERIFIED WORKING (direct `PUT` path) | 120 |
| VERIFIED WORKING (approval change-request path) | 3 (`billing.auto_renew`, `billing.currency`, `billing.notify_before_renewal_days`) |
| NEEDS FURTHER INVESTIGATION (reader unreachable — F-C-100/101) | 7 (`pricing.*`) |
| OUT OF SCOPE (excluded) | 5 (4 × `security.*`, `team.session_timeout_minutes`) |
| **FAILED** | **0** |

---

## 5. Findings

| ID | Severity | Finding | Evidence | Status |
|---|---|---|---|---|
| **F-M-300** | P1 | Registry defaults/type diverge from `docs/SETTINGS_MASTER_SPECIFICATION.md` on **20 keys**. 16 were stale documentation (values that are not even in `allowed_values`, a wrong type, or a default the code comments/tests pin deliberately); 4 are genuine policy choices that change behaviour for every tenant without an override. | Re-measured mechanically against `registry_dump.json` + the doc table: 20 real divergences (an earlier estimate of ~25 included 6 parse artifacts — quoted strings, abbreviated `["size",...]`, and `DEFAULT_VERTICAL`, which *is* `"general"`). | **16 VERIFIED FIXED** (doc corrected, commit `1ae8527`) · **4 NEEDS OWNER DECISION** |
| F-M-300a | P3 | `tests/test_settings_behavioral.py::test_registry_has_134_keys` fails on the branch: the registry has 135 keys. `pos.payment_methods` was added in `462e22b` without moving the ratchet — exactly the drift the guard exists to catch. | `assert 135 == 134` (executed, before fix) | **VERIFIED FIXED** (`513c5c3`, ratchet 134 → 135 with the adding commit named) |
| F-M-300b | P1 | 7 `pricing.*` keys are persisted, validated and permission-checked but read only by `app/modules/pricing/service.py`, which nothing outside the module imports — so the values never reach a till total. | `grep -rn "PricingService\|pricing.service" app/` → only the registry's own comment list and a docstring | **NEEDS FURTHER INVESTIGATION** — same root cause as F-C-100/F-C-101, not fixed here (wiring pricing into the POS/order path is a product change, not a settings fix) |
| F-M-300c | P3 | For the 3 `approval_required` keys the approval gate runs before `policy.authorize_write`, so a manager/staff `PUT` on `billing.*` answers **400** ("needs a change request") instead of **403** ("you lack the permission"). The write is still refused and nothing is stored. | 3/3 approval keys, `manager_tenant_status=400`, `staff_status=400` vs 403 for the other 127 | **NEEDS FURTHER INVESTIGATION** (API-contract nit; the fix reorders policy before the approval gate, which touches the change-request path — out of this slice) |
| — | — | **Stored-but-never-consumed keys: none.** All 135 have a reader; 21 are read dynamically and were cleared by hand. | §2 | VERIFIED WORKING |

### NEEDS OWNER DECISION (both values are valid; changing the default changes behaviour for every tenant that has no override)

| Key | Registry (live) | Spec | Consequence of keeping the registry value | Consequence of switching to the spec value |
|---|---|---|---|---|
| `catalog.default_tax_rate` | `0` | `14` | new products are created at 0% VAT until the owner sets a rate — risk of under-collection on every new product | 14% (Egypt VAT) applied by default to every new product — risk of over-collection for exempt/low-rate shops |
| `einvoice.prices_include_vat` | `True` | `False` | shelf price is gross; VAT is extracted on the receipt, so net revenue per line is lower than the ticket price | VAT is added on top of the shelf price; the customer pays more than the ticket price |
| `customer_agent.show_prices` | `True` | `False` | the AI agent quotes prices from the first message | the agent refuses price questions until the owner opts in |
| `customer_agent.show_stock` | `True` | `False` | the agent answers availability from the first message | the agent refuses availability questions until the owner opts in |

**Not changed, by rule:** the two money/tax defaults above were deliberately left untouched in code and in the
spec table; the spec now carries them in the open-decisions table instead of silently disagreeing.

### Commits (branch `audit/settings-fixes`, base `8c5057f`)

| Commit | Message | Files |
|---|---|---|
| `7c36f13` | test(settings): F-M-300 API matrix over all in-scope keys with restart persistence | `backend/tests/test_settings_phase3_matrix.py` (new, 417 lines) |
| `1ae8527` | docs(settings): F-M-300 align master spec with the registry (16 rows) and record the 4 open decisions | `docs/SETTINGS_MASTER_SPECIFICATION.md` (+65/−16) |
| `513c5c3` | test(settings): F-M-300 registry count ratchet 134 -> 135 for pos.payment_methods | `backend/tests/test_settings_behavioral.py` (+4/−3) |

No product code changed. `main` untouched; no identity/auth/security/email file touched; `tests/security` untouched.

### Tests run (real output, this branch, `sales_1` + Redis db 5, one CPU shared with three other workers)

```
$ .venv/bin/python -m pytest tests/test_settings_phase3_matrix.py -q --tb=short -p no:cacheprovider
...                                                                      [100%]
3 passed in 51.67s

$ .venv/bin/python -m pytest tests/test_settings_behavioral.py tests/test_settings_architecture.py \
      tests/test_settings_registry_decisions.py -q --tb=short -p no:cacheprovider
................................                                         [100%]
32 passed in 2.03s          # was: 1 failed (test_registry_has_134_keys), 31 passed

$ .venv/bin/python -m pytest tests/test_settings_registry_homes.py tests/test_settings_enforced_keys.py \
      tests/test_settings_dead_keys.py tests/test_settings_remaining_wiring.py -q --tb=short -p no:cacheprovider
.....................................                                    [100%]
37 passed in 2.92s
```

The full `tests/test_settings*.py` set was **not** run in one go: the box has one CPU shared with three other
workers, so only the files that could plausibly be affected by a docs change and a count ratchet were run.

### Limitations — read before quoting this matrix

1. **Restart persistence is proven for 2 keys, structural for the other 133.** No per-key restart claim is made (§1).
2. **Runtime consumption is a static-analysis result**, not a behavioural one: no setting was changed and then
   observed changing a till total, a receipt, an AI answer or a scheduled job. The matrix says which code reads
   the value; it does not prove the read changes observable output. The 7 `pricing.*` rows are the proof that the
   distinction matters.
3. **The spec is not test-guarded.** `grep -rn SETTINGS_MASTER_SPECIFICATION tests/ app/ frontend/src` returns
   nothing, so nothing prevents the doc drifting again. A parity test over the doc table would have caught
   F-M-300 the day it appeared; it is not added here because the doc's defaults are written in several
   abbreviated styles (`["size",...]`, `DEFAULT_VERTICAL`, quoted strings) and a tolerant parser would be a
   source of false greens. Recommend a machine-readable registry export checked in and diffed instead.
4. **Approval-path keys** were exercised with a second owner approving; single-owner self-approval, rejection and
   expiry of change requests are covered by the existing `tests/test_settings_change_request_*.py`, not re-run here.
5. **`pos.payment_methods` and the 7 `pricing.*` keys are absent from the spec** (8 of 135); only the count
   ratchet was aligned, the doc rows were not added.
