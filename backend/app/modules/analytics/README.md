# analytics

Metrics and findings: the semantic metric layer, retention, evidence-backed answers and the typed capabilities the sales-intelligence agent may call.

## Where things are

- `capabilities.py`
- `compiler.py`
- `confidence.py`
- `contracts.py`
- `decision_report.py` — the decision report: owner envelopes/bands assembled under a completion-stamped `as_of` with ranked actions (stockout and low stock at branch-shelf grain, dead stock, falling margin under the comparison gate); no figure recomputed here. Comparison deltas for the detail pages are server-owned (`metric_service.comparison_deltas`, one 20-order gate) and sell-through product/size×colour aggregates are computed over every variant, never re-aggregated from display rows in the browser
- `coverage.py`
- `drivers.py`
- `engines.py`
- `evaluation/`
- `events.py`
- `evidence.py`
- `evidence_envelope.py` — v2 Phase 4D evidence envelope wiring for governed metric dispatch (definition/period/timezone/freshness/filters/evidence/limitations, finding vs recommendation vs action-proposal, insufficient-data + no-profit-without-cost refusal, tenant fail-closed, read-only L1). Flag `AI_V2_ANALYTICS_EVIDENCE` default `off` (zero behaviour change); `shadow` validates and logs; `on` attaches and needs the shop `timezone_name` server-injected into `metric_tools.dispatch`.
- `findings.py`
- `maturity.py`
- `models.py`
- `numbers.py`
- `persistence.py`
- `registry.py` / `metric_service.py` / `rollups.py` / `metric_tools.py` — governed P0 metric system (registry v2): Arabic definitions, honesty envelope, daily aggregates + inventory snapshot, typed assistant tool definitions (not yet wired into the assistant surface)
- `retention.py`
- `router.py`
- `routers/`
- `schemas.py`
- `semantic.py`
- `service.py`
- `services/`
- `timekit.py`
- `validators.py`

## HTTP

12 endpoints. Route prefixes: `/analytics`. Registered in `app/main.py`.

## Tables

- `analysis_evidence`
- `analysis_findings`
- `analytics_daily_sales` / `analytics_daily_variant` / `analytics_inventory_snapshot_daily` / `analytics_rollup_watermarks`

## Depends on

Other modules imported from here: `identity`, `platform`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `analytics` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
