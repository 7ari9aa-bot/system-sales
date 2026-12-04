# Phase 1 Deep Review — Settings / Platform / Applications / Analytics / Activity / Privacy / Authority / Operations

Scope: backend/app/modules/{settings,platform,applications,analytics,activity,privacy,authority,operations}
Read-only review. Identity/auth/security/email internals excluded.
Finding IDs: F-M-300+.

| ID | Title | Category | Severity | file:line | Status |
|----|-------|----------|----------|-----------|--------|
| F-M-300 | Settings defaults diverge from the master specification (25 keys, incl. VAT-inclusive pricing, default tax 14→0, session timeout 60→0, AI agents opt-out→opt-in) | settings registry / spec drift | P1 | settings/registry.py:744, 2259, 2337, 681 | CONFIRMED |
| F-M-301 | Data-subject erasure leaves primary PII (name/phone/email), the channel identity handle and addresses in place; PII map promises a cascade that never runs | privacy / erasure completeness | P1 | privacy/service.py:47-60, 107-118 | CONFIRMED |
| F-M-302 | `/platform/audit-logs` returns raw `before`/`after` with no field_auth redaction, while the sibling `/platform/security-events` route redacts PII/secrets | privacy / authz | P2 | platform/routers/audit.py:305-306 vs 86 | CONFIRMED |
| F-M-303 | `POST /authority/execute` returns `success: true`, redeems the single-use lease and marks the decision EXECUTED while performing no mutation; the "atomic execution boundary" is unreachable dead code | authority / correctness | P2 | authority/executor.py:203-205, authority/router.py:198 | CONFIRMED |
| F-M-304 | Owner console overview is a 2N+1 query N+1: every tenant loaded, then 2 queries + a `bind_tenant` round-trip per tenant (plus a per-tenant user count in `/owner/tenants`) | platform / performance | P2 | platform/routers/owner.py:227, 252, 338 | CONFIRMED |
| F-M-305 | Deletion chain and PII inventory omit `addresses`, `notes`, `customer_events`, `customer_identities` cleanup and marketing recipient rows, violating the PII map's own ADR-017 rule | privacy / erasure completeness | P2 | docs/PII_DATA_MAP.md:1-30, privacy/service.py | CONFIRMED |
| F-M-306 | `SettingDef.enforced` is false for all 8 `capability.*` switches although inventory/POS read them at runtime (guard test excludes the whole settings package) | settings registry / honesty flag | P3 | tests/test_settings_enforced_keys.py:22, settings/registry.py:681 | CONFIRMED |
| F-M-307 | `SettingDef.validate` ignores `item_type` for LIST values (only checks str|int|float), so a list declared NUMBER accepts strings and vice-versa | settings validation | P3 | settings/registry.py:260-266 | CONFIRMED |
| F-M-308 | `feature_requirement` is documented as "the entitlements service is consulted", exposed in the API schema, never consulted and never set on any key | settings / dead contract | P3 | settings/registry.py:173, settings/router.py:137 | CONFIRMED |
| F-M-309 | Activity feed accepts an unbounded date range (no default window, no maximum span) so each of 10 UNION branches can full-scan + sort | activity / unbounded scan | P3 | activity/router.py:124-130, activity/service.py:210-250 | POTENTIAL |
| F-M-310 | `/authority/budgets` list+get are readable by any authenticated member (no permission code); `/authority/grants` accepts free-text `tool_name` and an arbitrary `actor_id`/`actor_type` | authority / authz | P3 | authority/router.py:236-252, authority/service.py:45-60 | CONFIRMED |
| F-M-311 | Settings cache is written but deliberately not wired; every resolve is 2-3 DB queries and `shop_capabilities` pays the history query on every POS sale | settings / performance | P3 | settings/cache.py:1-40, settings/capabilities.py:171-190 | CONFIRMED |
| F-M-312 | Platform owner request leaves the transaction-scoped tenant GUC pointing at the last tenant it iterated | platform / tenancy | P3 | platform/routers/owner.py:119-132 | POTENTIAL |

---

## Detail

### F-M-300 — Settings defaults diverge from `docs/SETTINGS_MASTER_SPECIFICATION.md` (25 keys)

- **Category:** settings registry / specification drift
- **Severity:** P1 (money, tax and session-lifetime defaults)
- **Location:** `backend/app/modules/settings/registry.py:744` (`einvoice.prices_include_vat`), `:2259` (`catalog.default_tax_rate`), `:2337` (`team.session_timeout_minutes`), `:681` (`capability.*`); spec rows `docs/SETTINGS_MASTER_SPECIFICATION.md:295, 350, 407, 384, 372`
- **Description:** The registry is the single source of truth for defaults, and the spec is the document reviewers and the UI contract are written against. Parsing every ``| `key` | type | `default` |`` row of the spec (127 rows) and comparing with `list_definitions()` shows **25 keys whose declared default or declared type differs from the code**.
- **Evidence:** script over the repo (`.venv/bin/python`, `list_definitions()` vs regex over the spec):

  | key | spec | registry |
  |---|---|---|
  | `einvoice.prices_include_vat` | `False` | `True` |
  | `catalog.default_tax_rate` | `14` | `0` |
  | `team.session_timeout_minutes` | `60` | `0` (docstring: "Zero means no limit") |
  | `analytics_agent.enabled` | `False` | `True` |
  | `customer_agent.show_prices` | `False` | `True` |
  | `customer_agent.show_stock` | `False` | `True` |
  | `organization.max_branches` | `1` | `0` |
  | `catalog.barcode_auto_generate` | `True` | `False` |
  | `catalog.max_variants_per_product` | `50` | `100` |
  | `print.invoice_prefix` | `""` | `"INV"` |
  | `organization.brand_color` | `#4F46E5` | `""` |
  | `pos.reference_required_methods` | `["card",...]` | `[]` |
  | `einvoice.default_payment_method` | `cash` | `C` |
  | `einvoice.split_payment_rule` | `auto` | `largest` |
  | `einvoice.vat_category` | `standard` | `taxable` |
  | `einvoice.delivery_mode` | `supply` | `FC` |
  | `catalog.sku_format` | `{brand}-{seq}` | `{category}-{number}` |
  | `customer_agent.dialect` | `generic` | `egyptian` |
  | `customer_agent.formality` | `standard` | `friendly` |
  | `analytics_agent.default_period` | `month` | `30d` |
  | type drift: `analytics_agent.include_branches` | bool | list |
  | type drift: `notifications.digest_mode` | bool | enum(`realtime/hourly/daily`) |
  | `pos.return_reasons`, `business.vertical`, `security.ip_allowlist` | literal notation in spec | list/default name |

  Consumers confirm the code values are live, not decorative: `pos/eta_adapter.py:67` reads `einvoice.prices_include_vat` for every e-invoice; `catalog/services/products.py:136` stamps `catalog.default_tax_rate` on every new product; `identity/services/auth.py:1120` turns `team.session_timeout_minutes` into the access-token TTL and returns `None` (= no expiry) when it is 0.
- **Repro:** `cd repo/backend && .venv/bin/python -c "from app.modules.settings.registry import get_definition as g; print(g('catalog.default_tax_rate').default, g('einvoice.prices_include_vat').default, g('team.session_timeout_minutes').default)"` → `0 True 0`; compare with the spec rows above.
- **Impact:** A tenant that never opens Settings gets 0 % tax on new products (VAT under-collection, under-declared e-invoices) and VAT-inclusive shelf prices where the spec says exclusive — the two together silently change every invoice total. `team.session_timeout_minutes=0` means a staff access token never expires, so a leaked token is valid indefinitely. `analytics_agent.enabled=True` / `customer_agent.show_prices=True` switch on customer-facing AI behaviour the spec says must be opt-in.
- **Root cause:** the spec was written first and the registry evolved separately; nothing in CI compares the two, and `tests/test_settings_registry_decisions.py` only asserts individual decisions, not the spec table.
- **Proposed fix:** decide per key which side is authoritative (the code values look deliberate for `print.invoice_prefix`/`sku_format`, the money/security ones look like drift), correct the loser, and add `tests/test_settings_spec_parity.py` that parses the spec table and fails on any default/type divergence. Regenerate the spec table from the registry for the 8 registry keys missing from it (`pricing.*`, `pos.payment_methods`).
- **Test needed:** parity test (parse spec → compare `default` and `type` for all 127 rows) plus explicit default assertions for the five high-impact keys.
- **Status:** CONFIRMED (defaults and types read from the live registry; consumers traced).

---

### F-M-301 — Data-subject erasure leaves the primary PII in place

- **Category:** privacy / erasure completeness
- **Severity:** P1
- **Location:** `backend/app/modules/privacy/service.py:47-60` (tombstone), `:107-118` (message redaction); `backend/app/modules/customers/services/customer.py:86-98` (`get_for_erasure`)
- **Description:** `DeletionService.propagate_customer_deletion` is the only erasure path (`POST /privacy/data-requests/{id}/execute`). It sets `deleted_at/deleted_by/deletion_reason`, hard-deletes `memories`, purges `knowledge_chunks`, redacts `messages.body`, deletes `attachments` rows + storage objects — but never touches the columns that hold the person's identity: `customers.name`, `customers.phone`, `customers.email`, `customer_identities.external_id` (the WhatsApp/Instagram handle), `addresses.*` and `notes.body`.
- **Evidence:** the whole chain is `UPDATE customers SET deleted_at …` + `UPDATE messages SET body='[REDACTED]'`; `grep -n "customer_identities\|addresses\|notes\|SET name" app/modules/privacy/service.py` returns **no hits**. `docs/PII_DATA_MAP.md:9` states `customer_identities` deletion behaviour is "cascade on customer delete", but the erasure path never hard-deletes a customer, so the FK cascade can never fire. The only erasure test (`tests/test_privacy_erasure.py`) asserts `{"domain_tombstone","memories_deleted"}` are present — nothing asserts that PII is gone.
- **Repro:** seed a customer with name/phone + a `customer_identities` row, run the DSR execute endpoint, then `SELECT name, phone, email FROM customers WHERE id=…` and `SELECT external_id FROM customer_identities WHERE customer_id=…` — both still return the subject's real data.
- **Impact:** A GDPR/PDPL "delete my data" request is answered `completed` while the name, phone number, email and messaging handle remain readable forever by every staff member with `customers:read`, and keep feeding search (`customers.search_ts` is a generated column over name/email/phone) and segments. The audited report returned to the merchant claims a complete deletion, which is the worst possible failure mode (false assurance in an audit trail).
- **Root cause:** the tombstone was designed for referential history (§143) and reused as the erasure answer; nobody separated "hide the row" from "destroy the identifying columns".
- **Proposed fix:** in step 1, additionally overwrite the identifying columns (`name='[deleted]'`, `phone=NULL`, `email=NULL`, `extra={}`), delete `customer_identities`, `addresses`, `notes` rows (or redact their bodies), and null `orders.shipping_address`-style copies; keep `id` and the tombstone columns for referential integrity. Report each step with row counts in the same `report["steps"]` shape.
- **Test needed:** extend `tests/test_privacy_erasure.py` with assertions that name/phone/email/handle/address/note content are gone after erasure, and that the report contains the new steps.
- **Status:** CONFIRMED (code read; no PII-clearing statement anywhere in the module).

---

### F-M-302 — Audit-log read returns unredacted `before`/`after`

- **Category:** privacy / authorization
- **Severity:** P2
- **Location:** `backend/app/modules/platform/routers/audit.py:305-306` (audit-logs), contrast `:86` (security-events)
- **Description:** `GET /platform/audit-logs` serialises `AuditLog.before` and `AuditLog.after` verbatim. The sibling route in the same file (`/platform/security-events`) runs `redact_fields(details, permission_codes=ctx.permission_codes)` from `app/core/field_auth.py`, which nulls PII keys without `pii:read` and secret keys always. The audit route has no such call.
- **Evidence:** `"before": entry.before, "after": entry.after` at :305-306, with no `redact_fields` import in the handler; `grep -n redact_fields app/modules/platform/` returns only line 58/86 (security-events). Both routes are gated by the same `settings:read`.
- **Repro:** as a user holding `settings:read` but not `pii:read`, `GET /api/v1/platform/audit-logs?action=settings.restore` — the response contains the restored setting values; `GET /api/v1/platform/security-events` masks the same class of data.
- **Impact:** Inconsistent exposure inside one module: any manager-level holder of `settings:read` can read PII and secret-shaped fields out of the audit trail that the security-event trail deliberately hides. Audit rows are written by 49 call sites across the app (customer, order, integration, secret paths), so the raw payloads are not a narrow set.
- **Root cause:** the redaction helper was added for the security-event surface only; the audit surface predates it and was never retrofitted.
- **Proposed fix:** apply `redact_fields` to `before`/`after` (and to the single-row detail route if one is added) with the caller's permission codes, exactly as the sibling does; add a test asserting a PII key is masked without `pii:read`.
- **Test needed:** `tests/test_audit_log_redaction.py` — write an audit row with `{"phone": "+2010…"}`, read it back without `pii:read`, assert null/masked.
- **Status:** CONFIRMED.

---

### F-M-303 — `POST /authority/execute` reports success without executing anything

- **Category:** authority / correctness (false success, dead execution plane)
- **Severity:** P2
- **Location:** `backend/app/modules/authority/executor.py:203-205`, `backend/app/modules/authority/router.py:198`
- **Description:** The "canonical 15-step atomic execution boundary for all domain mutations" performs the domain mutation only through the optional `mutation_fn` callback. The router never passes one, and no other caller in the app calls `AtomicExecutionService.execute_command` (`grep -rn "AtomicExecutionService" app/` → executor + router only; `grep -rn mutation_fn` → definition and the `if mutation_fn is not None` guard only). With `mutation_fn=None` the service skips step 11, transitions the lease to `EXECUTED`, calls `DecisionService.mark_executed` (terminal), emits the outbox event, and returns `success=True, mutation_result={}`.
- **Evidence:**
  ```python
  mutation_result: dict[str, Any] = {}
  if mutation_fn is not None:
      mutation_result = await mutation_fn(session)
  ...
  lease.state = "EXECUTED"; lease.redeemed_at = redeemed_at
  await DecisionService.mark_executed(session, tenant_id, decision.decision_id)
  return ExecutionResultOut(success=True, ...)
  ```
- **Repro:** create an APPROVED decision, mint a lease for it, `POST /api/v1/authority/execute` with the lease token → `200 {"success": true, "mutation_result": {}}`; nothing in the domain changed and the lease/decision are now unredeemable.
- **Impact:** (a) Any client that trusts this endpoint believes a money/stock mutation happened — a false success on the path that is supposed to be the *most* audited; (b) the single-use lease and the decision are burned, so the operation cannot be retried; (c) every real domain mutation bypasses the 15-step boundary entirely, so the authority plane's guarantees (version checks, budget commit, effect ledger) do not apply to any production write. This is the repo's own "built, tested in isolation, never called" pattern on its most safety-critical component.
- **Root cause:** the boundary was built as a library with an injectable callback for tests; the HTTP surface was added without a handler registry, so the only reachable path is the no-op.
- **Proposed fix:** either register a real action→handler map and refuse (`ValidationError("no handler for action")`) when `mutation_fn` is absent, or remove `POST /authority/execute` from the router until a handler exists so no client can receive a false `success`. Do not leave a route that answers `success: true` with no effect.
- **Test needed:** `tests/test_authority_execute_contract.py` — executing without a handler must 4xx and leave the decision/lease state untouched.
- **Status:** CONFIRMED.

---

### F-M-304 — Owner console overview: N+1 across every tenant

- **Category:** platform / performance
- **Severity:** P2
- **Location:** `backend/app/modules/platform/routers/owner.py:227` (`for tenant in tenants` in `_subsystems`), `:252` (same in `_channel_summary`), `:338` (per-tenant user count in `owner_tenants`), `:119-132` (`_tenant_integrations` = `bind_tenant` + query)
- **Description:** `owner_overview` loads **all** tenants with no limit, then `_subsystems` and `_channel_summary` each loop over them calling `_tenant_integrations`, which issues `SELECT set_config('app.tenant_id', …)` plus a query per tenant. `owner_tenants` repeats the pattern per row for user counts.
- **Evidence:** `select(Tenant).order_by(...)` with no `.limit()`; two separate `for tenant in tenants:` loops each awaiting `_tenant_integrations(session, tenant.id)`; `_tenant_integrations` starts with `await bind_tenant(session, tenant_id)`.
- **Repro:** with N tenants, count statements on `GET /api/v1/owner/overview` (SQLAlchemy echo or `pg_stat_statements`): ≈ `2N + 10` round-trips; at 1 000 tenants the owner console issues ~2 000 queries and 2 000 `set_config` calls for one page.
- **Impact:** The operator console — the screen used during an incident — degrades linearly with customer count and will time out on a real deployment; each round-trip also costs a pool checkout on the same pool the API serves.
- **Root cause:** per-tenant helper reused inside a cross-tenant loop instead of one grouped query (`SELECT tenant_id, provider, status FROM integrations WHERE kind='channel' AND tenant_id = ANY(:ids)`).
- **Proposed fix:** replace both loops with one grouped query over `tenant_id = ANY(:ids)` and aggregate in Python; cap the overview to active tenants or add a `limit`. Same for `owner_tenants` (one `GROUP BY tenant_id` count).
- **Test needed:** `tests/perf/test_owner_overview_queries.py` — assert a bounded statement count (e.g. ≤ 12) for 50 tenants.
- **Status:** CONFIRMED.

---

## COVERAGE NOTE (driver, 2026-12-03T21:56Z)

The findings table above is complete for F-M-300..F-M-312, but only F-M-300..F-M-304
have full detail blocks. Detail blocks for **F-M-305..F-M-312 are NOT present in this
file** — the table rows are the authoritative record for those eight findings (each row
carries title, category, severity, file:line and CONFIRMED/POTENTIAL).

Also not reviewed by this pass (state as a limitation, do not mark as clean):
analytics query correctness, platform monitors, SLO service, config migrations,
evaluation code, and platform admin route permissions beyond `audit.py` and `owner.py`.
