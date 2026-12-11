# Capability Registry + thin Execution Kernel (FIHRIST v2, Team C)

One registry, deterministic policy, **no write execution yet**.

- `contract.py` — every capability declares owner, risk L1–L5, reversibility,
  idempotency, verification, UNKNOWN probe, compensation/point-of-no-return,
  closed input/output schemas, permission, allowed skills, branch scope, and a
  rollout flag (default OFF; shadow = prepare-only; pilot = tenant allowlist;
  OFF again = kill switch). Cross-field invariants fail registration closed:
  external/money/irreversible is never L3, external without provider
  idempotency auto-classifies L4, L5 can never roll out.
- `registry.py` — single catalog shared by gateway and kernel, frozen at
  startup, small per-skill views (L5 never listed), generated snapshot for
  system knowledge so docs cannot drift from code.
- `policy.py` — blocking, fail-closed authorization in fixed order (known →
  not L5 → flag → authenticated context → skill → permission → branch →
  closed-schema args → approval). Tenant/workspace/user/permissions are
  server-injected; model-supplied copies are rejected as injection. Approvals
  bind to the argument fingerprint with L3 60m / L4 15m TTL; L4 on voice needs
  screen confirmation; bulk impact escalates L3 to explicit approval.
  `prepare()` returns the exact would-be effect (fingerprint, kernel
  idempotency key derived from task+step+fingerprint, verification/probe/
  compensation plan) with status `prepared_not_executed`. There is
  deliberately **no `execute` method**: execution waits for Plan store +
  Task checkpoint over JobRunner + test environment.
- `unknown.py` — UNKNOWN resolution machine: kernel owns the state, the
  capability defines the probe, the task layer schedules attempts with capped
  exponential backoff, escalation alerts ops and asks the merchant one clear
  decision. Only a found probe claims success; only a conclusive not-found
  claims not-applied; the model never retries an effect.
- `seed.py` — first contracts, all OFF: an L1 analytics read,
  `settings.set_single` (L3, best first Execute candidate), `tenant.delete`
  (L5 explicit refusal).

Phase 2A wired the READ path (`read_gateway.py`): the 18 read-only `si_*`
tools are re-registered as L1 capabilities derived from their ToolSpecs
(owner/readers/`requires`/strict args schema, so registry and tool surface
cannot drift) and authorized through this kernel before their handler runs.
Flag `AI_V2_READ_KERNEL` (default `off` = old path, handlers not even
wrapped; `shadow` = authorize + audit, never block; `on` = denial blocks).
L1 only: no Plan, no approval, no extra model round -- voice latency is
unchanged apart from one in-process deterministic check. `si_memory` is
never registered L1: it writes the asking owner's notes (core risk
MEDIUM, kernel L3 internal write) and stays on the old inline path,
unwrapped in every read-flag mode, until the flag-gated write kernel
routes it through Plan prepare + L3 grouped approval. Audit seam is
`AuditHook`/`ReadAuditRecord` (structured log by default; Team C persists).
Team B reuses `build_caller_context` + `ExecutionKernel.authorize/prepare`
and the decision fingerprint for approval binding.

## Phase 2 (Team B): Plan / Approval / Execution / Shadow

- `plan.py` — immutable Plan (plan_id, tenant/workspace/task, capability +
  workflow versions, scope, exact operand changes, summary, changes_hash,
  snapshot-hash/data_version, risk L2–L4, reversibility, exceptions,
  idempotency key, expiry L3 60m/L4 15m, status). Content never edits; an
  edit is a new plan superseding the old. `PlanStore` protocol +
  in-memory store (tenant-scoped reads, immutable put, status edges only).
- `approval.py` — ApprovalManager: approval bound to user + task + plan +
  changes_hash, TTL by risk, L4 screen-confirm only (never voice-only),
  strict re-approval on money/stock/price/record-set/snapshot drift.
- `execution.py` — ExecutionRecord PREPARED→APPROVED→SUBMITTED→
  CONFIRMED/FAILED/UNKNOWN. Timeout = UNKNOWN; no retry before probe
  verification (`unknown.resolve`); retry only after conclusive not-found.
  Idempotency-key uniqueness per tenant; shadow records can never submit.
- `shadow.py` — Shadow Mode: per-capability/tenant flags + kill switch,
  default shadow ON for `settings.set_single` prepare-only. Produces a real
  stored Plan + shadow record through kernel authorization, executes
  nothing (no executor exists; not wired into the live assistant yet). Interfaces for Teams A/C: `ShadowPreparer`,
  `PlanStore`, `ApprovalManager.validate`, `InMemoryExecutionStore`.
- `models.py` + migration `fe2026121102` — `ai_plans`, `ai_plan_approvals`,
  `ai_execution_records` in `public`, FORCE RLS + tenant_isolation, grants,
  offboarding DELETION_MANIFEST entries in the same change. DB-backed store
  implementations plug into the same protocols at integration; RLS proof is
  CI's real-Postgres census, not claimed from local runs.

## Phase 2 integration (A+B+C on `feat/v2-phase2`)

- Migrations: `fe2026121102` (Team B plan/approval/execution tables,
  down `fe2026121101`) then `fe2026121103` (Team C assistant task
  tables, down `fe2026121102`) -- one alembic head. Both teams'
  offboarding entries are preserved child-first.
- Plan <-> task: `task_link.py` -- `Plan.task_id` is
  `str(AssistantTask.id)`; `link_plan_to_task` tenant/task-checks then
  delegates to `AssistantTaskService.link_plan`; the inverse is
  `create_task(plan_id=...)`. No FK between the tables (deliberate).
- Audit seam: `ReadGateway(audit_hook=...)` / `ReadAuditRecord`
  (structured log by default; persistence plugs in there, write-path
  audit failure must fail closed).
- Defaults change nothing live: `AI_V2_READ_KERNEL=off`, shadow is
  prepare-only and executes nothing, assistant-task job handlers are
  not registered in the worker entrypoint until an executor exists
  behind a flag.

## Phase 3 (Team A): DB-backed stores

- `db_stores.py` — `DbPlanStore` / `DbApprovalStore` / `DbExecutionStore`
  over `ai_plans` / `ai_plan_approvals` / `ai_execution_records`, async
  mirrors of the Phase-2 sync protocols (`AsyncPlanStore` /
  `AsyncApprovalStore` / `AsyncExecutionStore`): the backend is async-only
  (`AsyncSession` + async `bind_tenant`), so a sync DB store would need a
  second engine or block the event loop. Same method names/semantics,
  awaited. `ApprovalManager`/`ShadowPreparer` stay sync over the in-memory
  stores until the wiring phase converts them -- not faked here.
- Session contract: caller owns the transaction (stores flush, never
  commit); every operation binds the tenant GUC first, then queries with an
  explicit `tenant_id` filter (RLS + filter as independent guards; lessons
  #311/#340 -- an unbound GUC hides existing rows). Mutations fetch
  `FOR UPDATE`. Cross-tenant/malformed ids read as not-found.
- Plan content immutable (hash re-verified on every read; a tampered row
  raises), status only along domain edges. Approval rows are accepted only
  bound to the stored plan (tenant/task/`changes_hash`, expiry inside the
  plan's expiry, L4 screen-confirm, one approved decision per plan);
  `revoke()` is APPROVED -> REVOKED. Execution keeps the full
  PREPARED/APPROVED/SUBMITTED/CONFIRMED/FAILED/UNKNOWN machine, unique
  `(tenant_id, idempotency_key)`, shadow can never submit, UNKNOWN resolves
  only via probe -- no retry method exists. `mark_approved`/`mark_submitted`
  re-check the approval is still live and covering this plan/hash.
- Migration `fe2026121104` (down `fe2026121103`): plan idempotency becomes
  a partial unique index over live statuses (`prepared`/`approved`). The
  plain constraint from `fe2026121102` would refuse re-preparing the same
  task+step+content after expiry/rejection forever -- expiry must force a
  fresh approval, not deadlock the step. Execution-record uniqueness stays
  plain/permanent. Flagged for integration: parallel Phase-3 teams may
  also claim `fe2026121104`; renumber at integration if needed.
- Defaults unchanged: no flag flips, no executor, shadow still
  prepare-only, nothing wired into the assistant yet. A shadow execution
  record and a live one cannot share an idempotency key (the store raises
  instead of silently promoting shadow); the shadow->live transition rule
  is a wiring-phase decision.
## Phase 3 (Team B): shadow wiring, `settings.set_single` prepare-only

- `shadow_wiring.py` — the flag-gated seam between an assistant
  write-intent and shadow prepare. Flag `AI_V2_SHADOW_WRITE`
  (`Settings.ai_v2_shadow_write`), default `off` = zero behaviour change
  (returns `None` before touching reader/stores/audit; also the kill
  switch, plus `ShadowWriteWiring.kill_switch`). `shadow` prepares the
  exact immutable L3 Plan for ONE allowlisted setting key (scope,
  before/after operands, OCC `expected_history_id` as `data_version`
  with a `no-history` first-write sentinel + exception note,
  changes/snapshot hash, reversibility, 60m expiry), stores it through
  the injected `PlanStore`/`ExecutionStore` protocols with a shadow
  execution record, records the shadow decision (no operand values;
  audit-hook failure fails closed), and executes NOTHING — no execute
  method, no approval-UI execution path. Any other flag value,
  including `on`, raises: no execute mode exists in this phase.
- Allowlist `SAFE_SETTING_KEYS` is a closed hand-picked list (print
  header/footer/copies/paper width, low-stock alert, expiry/dead-stock
  alert windows, customer-agent formality/language, analytics default
  period). Billing/security/team-role and every other key are refused
  by name; a test pins each allowlisted key against the real settings
  registry (NORMAL, `settings:write`, low impact, rollback supported,
  not approval-required, enforced). Proposed values are validated and
  coerced by the registry's own `SettingDef.validate`, via an injected
  definition lookup (`REGISTRY.get` at the call site) so the kernel
  never imports the settings domain; unwired lookup fails closed.
- Tenant/workspace/user/permissions/channel are server-injected
  (`CallerContext`); model-supplied copies are refused as injection.
  Current value + OCC history id come from the injected
  `SettingsSnapshotReader`, never from the model. Intent `origin` is
  server-set: only `merchant_request` may prepare; attachment /
  customer-message content is data and is refused + recorded.
  Voice and chat share the identical path; L4 is refused outright in
  this phase on every channel (never voice-confirmed). The
  `settings.set_single` contract now allows the `orchestrator` skill
  (one brain; `system_admin` is the logical specialty inside it).
- Not yet called by the live assistant runtime: the model tool surface
  is unchanged until the coordinator wires the runtime call behind the
  same flag. DB-backed store implementations are Team A's — this
  module depends on the protocols only (in-memory defaults).
