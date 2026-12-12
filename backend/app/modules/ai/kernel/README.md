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

## Phase 4 (Team A): async approval / shadow runtime

- `approval_runtime.py` — the async lifecycle the sync Phase-2
  `ApprovalManager` could not serve over the Phase-3 async DB stores:
  park a prepared plan awaiting decision (`request_approval`, idempotent
  per plan), decide later from any turn/channel (`decide`, bound to the
  exact `changes_hash` the card rendered; L4 screen-confirm on every
  channel, never voice-only; same-decision replay returns the stored
  approval, conflicting decision after terminal raises), expiry
  (`expire_due` tenant sweep, bounded; approved-but-unused expires too),
  re-approval policy (`check_still_approved`: material drift or expiry
  revokes the approval and supersedes/expires the plan; `supersede_with`
  parks the re-prepared plan, which must name the old plan and stay in
  tenant/task/capability scope), shadow recording/comparison
  (`record_shadow`, `compare_shadow` vs the human's actual change set,
  idempotent per actual hash, hashes/reasons only), and UNKNOWN hooks
  (`on_execution_timeout` = UNKNOWN never FAILED/retried;
  `apply_probe_result` through the kernel resolution machine, merchant
  hears only "verifying" until a conclusive probe; no probe defined =
  fail closed/escalate, never guess). Flag `AI_V2_APPROVAL_RUNTIME`
  (`Settings.ai_v2_approval_runtime`), default `off` = zero behaviour
  change (entry points return `None`/`()` before touching stores, audit,
  or lookups; also the kill switch, plus `kill_switch=True`).
  `shadow` runs the lifecycle against the injected async store protocols
  and executes NOTHING — no submit/execute method exists, shadow records
  can never be submitted, approvals granted here cover shadow records
  only. Any other flag value, including `on`, raises.
- Fail-closed identity: server-injected `CallerContext`, known
  user+workspace in the plan's own workspace, capability permission via
  injected lookup (unwired = refuse), cross-tenant ids read as
  not-found. Audit hook failure propagates. Approval TTL single-sourced
  in `approval.approval_ttl_seconds` (L4 15m / L3 60m) for sync+async.
- Integration hooks still needed (not claimed here): DB implementations
  of `ApprovalRequestStore`/`ShadowComparisonStore` (tenant-scoped, RLS,
  unique live (tenant, plan), offboarding manifest — migration number to
  be assigned at integration, none taken here); runtime/task wiring
  (park on prepare, card render, decide endpoint, expiry-sweep worker
  looping tenants, probe scheduling from `next_probe_delay_seconds`);
  permission/probe lookups from the capability registry at the call
  site. Nothing is wired into the assistant yet and no flag flips.

## Phase 5 (Team A): assistant runtime wiring, shadow only

- `runtime_wiring.py` — the assistant runtime now actually calls the
  kernel shadow path. The one call site is
  `AgentRunner._prepare_tool_call`, the choke point every owner-assistant
  tool call passes exactly once (chat and voice one system; early-streamed
  and parallel reads prepare through it, deduped/idempotent-replay calls
  prepare once). `channel` (`chat` | `voice`, from the spoken turn in
  `run_sales_analysis`) is recorded, never branched on. Flag
  `AI_V2_RUNTIME_WIRING` (`Settings.ai_v2_runtime_wiring`), default `off`
  = zero behaviour change (returns `None` before touching registry,
  contextvars, or audit; also the kill switch, plus `kill_switch=True`).
  `shadow` authorizes each prepared `sales_intelligence` read through
  `ReadGateway.authorize` on a SHADOW-stage registry derived from the live
  ToolSpecs (process-cached, keyed by the spec set) and records the
  decision (`allow` / `shadow_denied` with reasons + fingerprint, no
  argument values); it never blocks, alters, or executes anything, and a
  wiring/audit failure is logged while the turn proceeds. Any other flag
  value, including `on`, raises before the model call — no execute mode
  exists. Identity is server-injected (tenant argument + asker/scope
  contextvars), never model arguments; model-supplied server-injected
  fields record as shadow denials.
- `si_memory` (the one owner write, L3, never L1) is recorded as
  `shadow_refused` / `write_capability_not_shadow_wired` instead of
  silently bypassing the seam; its Plan-prepare path is not wired yet and
  the old inline path is unchanged. If `AI_V2_READ_KERNEL` already wraps
  the handler, the record is `already_gated` — one call is never
  double-counted. Every other agent kind/tool is untouched: the customer
  agent is a separate trust domain.
- Still not wired (not claimed here): a settings/write tool surface
  calling `ShadowWriteWiring.maybe_prepare` with the real
  `SettingsService` snapshot reader, approval park/decide/card/expiry
  over DB stores, and audit persistence (structured log + injectable hook
  today). Nothing executes; no flag flips.

## Phase 5 (Team B): DB store hardening

- The Phase-3 DB stores already existed (with direct tests in
  `tests/test_kernel_db_stores.py`); Phase 5 audits and hardens them
  instead of duplicating. Session boundary stays the Phase-3 contract:
  every operation binds the tenant GUC first (rebinding a stale GUC is
  the #311/#340 recovery), then queries with an explicit tenant filter.
- Idempotency is full immutable-content equality (workspace/task/step/
  summary/data_version/risk/reversibility/exceptions included), not
  hash-only, for plan replay, live-key re-prepare, approval replay
  (revoked replay returns the revoked row, never resurrects) and
  execution create (task/hash/capability/shadow). In-memory stores mirror
  the same rules so tests cannot pass on semantics production refuses.
- Approval kind by risk is enforced at persistence: L4 = EXPLICIT +
  screen-confirmed only (GROUPED refused), L2 takes no approval.
  Execution create locks the plan row and approve/submit lock the
  approval row, so expire/supersede/revoke serialize with the transition
  that depends on them instead of racing past the check.
- UNKNOWN resolves only via `apply_probe`: `mark_confirmed` and
  `mark_failed_before_submit` both refuse UNKNOWN (previously either
  could manufacture an outcome for an unproven submitted effect), probe
  elapsed time must be non-negative, escalation is monotonic, and
  `list_unknown(tenant, limit<=500)` is the bounded tenant-scoped
  listing the probe scheduler consumes. No retry method exists.
- No migration, no flag flips, nothing wired into the assistant yet.

## Phase 5C (Team C): flag registry, kill switch, shadow eval, adversarial review

- `app/core/v2_flags.py` — the single registry for all seven `AI_V2_*`
  flags (env name, Settings field, allowed modes, surface, wired?).
  Every default is `off`, pinned by `tests/test_v2_phase5_flags_eval.py`
  against the Settings fields themselves, so a new flag shipping
  non-off (or unregistered) fails CI. All seven surface mode functions
  resolve through it; `on` exists only for read-kernel + analytics
  evidence (the only enforce/attach paths), everywhere else it raises.
  Registry lives in `core` because analytics resolves flags too and
  the dependency direction is ai -> analytics, never the reverse.
- `AI_V2_KILL_SWITCH` (`Settings.ai_v2_kill_switch`, default `false` =
  not engaged) — one emergency stop for all of v2. Engaged, it forces
  every mode `off` at resolution (even over `shadow`/`on`/an invalid
  value, so the emergency path cannot crash on the misconfiguration
  it is stopping) and is re-checked at every guard, because modes are
  captured at construction/registration: approval runtime, shadow
  write, purchase draft, import staging, `ShadowConfig.allows`, and
  per-call in the read gateway (an ON gateway would otherwise keep
  blocking reads after the kill). Settings are process-cached, so
  engaging it in production is env change + restart/redeploy, same as
  every flag — there is no runtime flag service yet.
- Shadow eval harness (`tests/agent_eval/shadow_harness.py` +
  `golden_shadow_seeds.json`, 49 seeds = 7 flags x default/shadow/
  kill-over-shadow/kill-over-invalid/invalid/on/kill-over-on) executes
  the seeds against the real resolver, and `compare_shadow_run`
  grades a live shadow run vs flags-off over the golden merchant
  cases: shadow must be merchant-invisible (same tools/facts/answer),
  execute zero writes, regress no golden case, keep the latency
  budget. The live run (real model, seeded shop) remains the shipping
  gate; CI pins the harness so that gate means something. No model
  judge, no canned answers — scoring only.

### Adversarial review of Phase 4 wiring (findings, 2026-12-12)

Fixed in this phase:

1. **No single kill switch.** Six flags, six parsers, "kill" meant
   finding and flipping each one. Now one registry + one switch.
2. **`ShadowConfig` defaulted shadow-ON** for `settings.set_single`,
   all tenants (`tenant_allowlist=None`). Anyone constructing a
   `ShadowPreparer` directly bypassed every `AI_V2_*` flag. Default
   is now empty (opt-in per capability); gated callers already passed
   explicit configs, tests updated to opt in explicitly.
3. **Captured modes ignored a later kill.** Objects constructed in
   `shadow` (and the ON read gateway) kept acting. Guards now
   re-check the global switch per call.
4. **`.env.example` documented none of the flags.** All eight vars
   (seven flags + kill switch) now listed at their off defaults.

Open gaps — flipping a flag today does NOT do what its name suggests:

5. **Four of seven surfaces have no production caller.** Shadow-write,
   approval runtime, import staging, and purchase draft are built +
   tested but nothing in the live assistant constructs or calls them
   (verified by grep over `app/`: only definitions, `__init__`
   re-exports, seed registration). Their flags are inert until the
   runtime wiring lands; the registry's `wired` pin fails CI when
   that changes so this list cannot go stale silently. Wired today:
   read-kernel (tool registration), analytics evidence
   (`metric_tools.dispatch`, chat+voice shared), and runtime wiring
   (`AgentRunner._prepare_tool_call`, chat+voice shared, Team A).
6. **Approval runtime has no durable request/comparison store, no
   decide endpoint, no expiry-sweep worker.** Defaults are in-memory:
   a restart loses parked approvals and shadow comparisons. DB
   stores + migration + offboarding entries are still owed before
   `shadow` means anything across processes.
7. **No pilot tenant allowlist by default.** Every shadow surface
   defaults `tenant_allowlist=None` = all tenants the moment its flag
   flips to `shadow`. First flip should pass an explicit allowlist
   (test tenants first) until shadow volume/cost is measured.
8. **Dual rollout truth.** Capability contracts carry their own
   `RolloutStage` (seed: OFF; staging/purchase local registries:
   SHADOW) independent of the env flags. The env flag gates the
   entry point, the stage gates policy — flipping one without the
   other yields prepare-refused or unreachable-shadow, both safe but
   confusing to operate. Wiring phase should derive stage from the
   resolved flag in one place.
9. **Evidence envelope covers only the assistant metric dispatch.**
   Analytics pages/`numbers.py` do not attach envelopes, so flag `on`
   does not make page numbers evidence-carrying; assistant and page
   can still present the same metric with different provenance.
10. **No flag-change audit.** Resolution logs only kill-switch
    forcing; who flipped what, when, is only in the deploy/env
    history. Acceptable while flips are deploys; revisit with any
    runtime flag service.

## Phase 5 integration (A + B + C on `feat/v2-phase5`)

- Team A's `AI_V2_RUNTIME_WIRING` is registered in the Team C
  `v2_flags` registry (allowed `off|shadow`, default `off`,
  `wired=True`): `runtime_wiring_mode` resolves through the registry,
  the global `AI_V2_KILL_SWITCH` forces it off at resolution and is
  re-checked per `observe()` call (an already-constructed shadow
  wiring stops), `.env.example` lists it `off`, and the golden flag
  seeds cover it (49 = 7 flags x 7). No flag flips; nothing executes.

## Phase 6 (Team C): approval DB wiring + async audit

- `approval_runtime.build_db_approval_runtime(session, permission_lookup,
  probe_lookup, mode=None)` — factory injecting `DbPlanStore` /
  `DbApprovalStore` / `DbExecutionStore` (`.db_stores`) plus
  `DbApprovalRequestStore` / `DbShadowComparisonStore` /
  `DbKernelAuditStore` (`.db_request_stores`, Team B) over ONE
  caller-owned `AsyncSession`: same session = same transaction for the
  decision and its audit row; the factory/runtime never commit or roll
  back (caller owns the boundary). DB imports are lazy.
- Flag: `mode=None` resolves `Settings.ai_v2_approval_runtime`, default
  `off` — the factory then constructs no DB store and touches neither
  session nor lookups (entry points no-op). `shadow` wires the DB
  stores and still executes nothing. `on`/typos raise; no execute mode,
  no task-worker registration, no frontend, nothing called from the
  assistant yet.
- Async audit: `async_audit_hook` (the audit store's async `record`) is
  awaited inline before any entry point returns, fail-closed — a
  failing audit propagates so the caller rolls the decision back with
  it; never fire-and-forget. Sync `audit_hook` compat kept (both set =
  both run, async first; neither = structured log).
- `expire_due` prefers the request store's optional
  `list_due(tenant_id, *, now, limit)` (open + due at `now`, oldest
  first, at most `limit`; approved counts its approval expiry) and
  re-bounds the result to `limit`; stores without it fall back to
  `list_open`. `limit <= 0` sweeps nothing.

## Phase 7A (Team A): plan-approval decide surface + task waiting + expiry worker

- Flag `AI_V2_DECIDE_SURFACE` (`Settings.ai_v2_decide_surface`, registry
  `app/core/v2_flags.py`, allowed `off|shadow`, default `off`, wired):
  composes with `AI_V2_APPROVAL_RUNTIME` — BOTH must be `shadow` for
  anything to list/decide/park/expire. Off (or kill switch): routes
  answer 404, the expiry worker registers nothing, service entry
  points refuse/no-op before touching a store. `on` raises; no execute
  mode, `executed: false` on every payload.
- API (`routers/plan_approvals.py`, `ai:approve` + capability
  permission, tenant/workspace scoped, cross-tenant reads as 404):
  `GET /api/v1/ai/v2/plan-approvals?limit=50`,
  `GET /api/v1/ai/v2/plan-approvals/{request_id}`,
  `POST /api/v1/ai/v2/plan-approvals/{request_id}/decide` with
  `{decision: approve|reject, expected_changes_hash, screen_confirmed}`.
  Hash-bound (echo the card's `changes_hash`), L4 approve needs
  `screen_confirmed: true` (never voice-only), expiry enforced at
  decide (410) and by the sweep, decide idempotent per approver
  (`idempotent_replay`), conflicting decision 409, hash mismatch 409.
  Distinct from the legacy `/ai/approvals` queue, untouched.
- Service (`kernel/decide_surface.py`): list/get/decide/park/expire
  over the Phase-6 DB runtime (one session/transaction, DB audit hook
  records parked/approved/rejected/expired); capability permission
  from the one registry, unknown capability hidden + undecidable.
- Task wiring (`AssistantTaskService.park_waiting_approval` /
  `exit_waiting_approval`): park moves PLANNING/RUNNING/EXECUTING ->
  WAITING_APPROVAL keyed by `request_id` (idempotent same request,
  conflict on a different one); approve -> QUEUED (step back to
  PENDING, NO job enqueued — no executor handler is registered yet,
  the executor phase sweeps QUEUED approved tasks); reject ->
  CANCELLED; expire -> EXPIRED (incl. approved-but-unused from
  QUEUED). Decision recorded on `result.approval_decision` + event;
  replay of the same outcome/request is a no-op.
- Expiry worker (`workers/plan_approval_expiry.py`, scheduler job
  `ai.v2.plan_approval_expiry`, 5m): registered at scheduler import
  ONLY when both flags are shadow; handler also no-ops when off, so a
  row outliving a flag flip expires nothing. Bounded per tenant.

## Phase 8 (Team A): L3 settings executor core

- `executor_core.py` — execution infrastructure for exactly one
  capability, `settings.set_single` (L3). It does NOT implement the
  settings domain write: Team B registers a `CapabilityExecutor`
  (`check_concurrency` / `execute` / `verify` / `probe`, session-bound,
  never commits) via `register_capability_executor`. Registering any
  non-settings capability raises; non-settings / L4 / L5 plans refuse
  at enqueue and again in the worker.
- Flag `AI_V2_SETTINGS_EXECUTOR` (default `off`): off = approve queues
  no job, worker handler unregistered, handler no-ops if a job row
  outlives a flip; `shadow` = would-execute audit on approve, queues
  and executes nothing; `on` = approve queues ONE task job only when
  the full gate passes (decide + approval-runtime `shadow`, L3
  settings plan, live hash-bound approval, registered executor).
  `on` alone queues nothing. Kill switch forces off and is re-checked
  before submit. Decide payloads report `execution_queued` /
  `execution_reason`; `executed` stays false (queuing != executing).
- Live execution record is distinct from the shadow record: shadow
  keeps the plan idempotency key, live uses `<plan key>:exec`
  (stable per approved intent, handed to the domain executor).
  PREPARED -> APPROVED -> SUBMITTED -> CONFIRMED | FAILED | UNKNOWN
  (existing `execution.py` machine). Timeout/ambiguous exception =
  UNKNOWN, never FAILED; the next claim probes only
  (verify-before-retry), conclusive not-found = FAILED
  verified-not-applied, found = CONFIRMED. Proven non-application
  (domain OCC rejection) = `mark_failed_not_applied`. Idempotent
  replay of a CONFIRMED record returns without re-executing.
- Concurrency hook: pre-submit `check_concurrency` data_version
  (settings history head) vs plan `data_version`; drift refuses
  before submit (`data_version_mismatch`, re-prepare + re-approve).
  Domain call runs in a savepoint; read-back `verify` must find the
  approved effect before CONFIRMED.
- Task wiring: worker `workers/settings_executor.py` registers
  `assistant.task.*` handlers only behind the full gate; one claim
  advances QUEUED -> RUNNING -> EXECUTING -> VERIFYING ->
  COMPLETED | PARTIALLY_COMPLETED | FAILED. UNKNOWN parks in
  VERIFYING (`StepOutcomeUnknown`, step unconfirmed) and re-queues a
  probe job, bounded by the probe spec; escalated UNKNOWN queues
  nothing. Audit events `execution_*` (migration `fe2026121201`
  widens the audit CHECK vocabulary) record queued/refused/
  submitted/confirmed/failed/unknown/probe in the same transaction.
## Phase 8B (Team B): `settings.set_single` Execute capability

- `settings_capability.py` — self-contained L3 handler for the executor
  registry (Team A plugs in via `register_settings_set_single(registry,
  domain=..., definition_lookup=REGISTRY.get, mode=...)`, which registers
  the contract — owner `system`, reversible, read-back verification,
  UNKNOWN probe — and returns the handler). Contract single-sourced:
  `seed.py` and shadow wiring reuse it plus the closed
  `SAFE_SETTING_KEYS` allowlist (cosmetic/alerting/presentation keys
  only; billing/roles/secrets/permissions/security/tax/pricing/POS
  domains explicitly denied, no raw-key path, no L4).
- Flag `AI_V2_SETTINGS_EXECUTE` (`Settings.ai_v2_settings_execute`,
  registry `app/core/v2_flags.py`, allowed `off|shadow|on`, default
  `off`): off refuses prepare/execute/verify/probe before
  touching the domain; shadow prepares/verifies/probes read-only and
  execute refuses; on allows execute of an APPROVED, unexpired plan in
  the exact tenant/workspace/branch scope it was prepared in, with
  `settings:write`. Kill switch forces off over every mode.
  Integration wires it behind BOTH flags (below); flipping this flag
  alone changes nothing.
- Prepare builds the immutable Plan (before/after, OCC `data_version`
  = expected settings-history id or `no-history`, exceptions) and
  writes nothing. Execute re-reads first (history moved + value not
  intended = `occ_conflict`, plan excluded, no write; value already
  intended = verified idempotent replay), then writes through the
  existing settings domain service ONLY (`SettingsDomainAdapter` over
  an injected `SettingsService`; no SQL/DB/settings imports in the
  kernel module; caller owns the transaction), then verifies by
  re-read. Ambiguous domain failure probes actual vs intended before
  reporting (applied / conclusively not applied / UNKNOWN — never a
  guessed outcome, never a blind retry). Compensation is
  `prepare_compensation`: a NEW correctable PREPARED plan restoring
  the previous value (own approval required; refuses if a third party
  moved the value).

## Phase 8 integration: dual-flag L3 settings execution

- `settings_executor_adapter.py` translates Team B's handler to Team
  A's `CapabilityExecutor` protocol; composition root is
  `workers/settings_executor.ensure_settings_executor_registered`
  (real `SettingsService` domain + approver permission re-resolution
  at execute time, never `None`/bypass/trusted). The decide router
  ensures registration so the enqueue gate sees the same executor.
- Execution requires BOTH `AI_V2_SETTINGS_EXECUTOR=on` AND
  `AI_V2_SETTINGS_EXECUTE=on` (both default `off`), re-checked at
  enqueue, at worker claim, and immediately before submit; the kill
  switch is read fresh at claim and pre-submit. Either flag
  off/shadow = no queue, no domain write; a flip after enqueue defers
  (task parks QUEUED, record stays APPROVED), never false-fails.
- The worker never creates the live execution record: only the
  enqueue gate does, so shadow-era approvals can never become
  executable retroactively. Hash binding (plan = request = approval,
  tenant/workspace/task/capability/risk) is re-checked at execute.
- L3-executable keys are the safe subset `EXECUTABLE_SETTING_KEYS`
  (inventory dead-stock/expiry days, print copies/paper width). The
  other six shadow-preparable keys (print header/footer free text,
  customer-agent formality/language, low-stock alert, analytics
  default period) refuse at execute (`setting_not_executable_l3`)
  pending an L4/screen-confirm design and a HAMED decision.
- Probe honesty: FOUND requires intended value AND history moved past
  the plan OCC head; NOT_FOUND only for exact before-state with
  unchanged history (conclusive non-application); anything else is
  INCONCLUSIVE and stays UNKNOWN. No fabricated `history_id`; a
  manual same-value write is drift, never assistant-CONFIRMED.
  UNKNOWN probes only, never re-executes; `retry_failed` cannot
  re-run a SUBMITTED/UNKNOWN effect (record status is checked first).

## Phase 9A (Team A): product prepare-only capabilities

- `product_prepare.py`: `product.plan_update` (descriptive diff:
  title/description/season/material only -- slug/status/attributes/
  taxonomy are not preparable here) and `product.plan_variant_add`
  (colour x size rows vs the existing matrix; duplicate pair/SKU,
  missing price and variant-cap rows isolate as named exceptions,
  clean rows still prepare). Both L2, registered dark (OFF) in the
  seed registry, owner `product`, requiring `products:read` +
  `products:write`.
- Flag `AI_V2_PRODUCT_PREPARE` is `off` (default) | `shadow` only;
  `on` raises. Off/kill-switch returns `None` before touching
  reader/store/audit. There is NO execute handler: `execute()` raises
  in shadow too, and the Phase-8 executor registry (settings-only)
  refuses these capabilities by construction.
- Reads are injected (`ProductReader` protocol); the real reader
  `app.modules.ai.product_prepare_reader.CatalogProductReader` wraps
  the existing tenant-scoped `CatalogService.get_product` /
  `list_variants` + `catalog.max_variants_per_product` + tenant-wide
  SKU probe. Missing and foreign-tenant products are one
  indistinguishable refusal. No live assistant caller yet
  (`wired=False` in the flag registry, pinned by test).
## Phase 9B (Team B): Operations prepare wiring (L2/shadow, no execute)

- `purchase.plan_draft` (Phase 4C preparer) is now wired to real domain
  reads + `DbPlanStore` in `workers/operations_prepare.py`: branch-scoped
  active warehouses (location = caller branch or unset/tenant-wide per
  §151, workspace unset or caller's), the one low-stock definition
  (`inventory.stock_view`), replenishment policy (target/MOQ/multiple/
  preferred supplier), supplier status, moving-average cost in tenant
  currency minor units, and open incoming (approved/sent/partially-
  received POs + in-transit transfers) so a draft never double-orders.
  No supplier history is read, so no period is assumed: `all_recorded`
  unless the merchant named both bounds, recorded as provenance.
- `stock.adjustment_prepare` (`operations_stock_adjustment.py`, flag
  `AI_V2_OPERATIONS_STOCK_ADJUSTMENT`, off/shadow only): counted
  quantity + closed manual reason {adjustment, damage} against the
  exact branch balance; domain movement rules enforced at prepare
  (counted >= reserved, no-op refused, quarantine clamp named as a
  Plan exception). Ambiguous multi-warehouse branch counts fail closed
  in the reader instead of guessing the shelf.
- Both: immutable Plan, snapshot-hash concurrency (any balance/
  supplier/cost move is a different hash), store-backed idempotency +
  supersede across processes (sync in-memory or async DbPlanStore via
  `plan.store_*` helpers), tenant/workspace/branch isolation re-checked
  per row, audit record per decision, execute refused in every mode
  (`execute_operations_prepare` + preparer `execute()` raise; `on`
  raises at flag resolution). Flags default off; no assistant tool
  calls the entrypoints yet, so both stay `wired=False` honestly.

## Phase 9 integration (A + B + C)

- Union surface: `product.plan_update`, `product.plan_variant_add`
  (flag `AI_V2_PRODUCT_PREPARE`), `purchase.plan_draft` (flag
  `AI_V2_OPERATIONS_PURCHASE_DRAFT`) and `stock.adjustment_prepare`
  (flag `AI_V2_OPERATIONS_STOCK_ADJUSTMENT`) -- all L2 prepare-only,
  registered dark (rollout OFF), both new flags `off` (default) |
  `shadow` only, `on` raises, kill switch forces off, `wired=False`
  (no live assistant caller yet). Golden shadow seeds: 84 = 12 flags x 7.
- No execute path exists for any of the four: preparer `execute()` and
  `execute_operations_prepare()` raise flag-off and shadow alike, and
  the Phase-8 executor registry (settings-only) refuses to register a
  handler for them. A plan prepared in shadow stays `PREPARED` and
  never becomes executable retroactively when flags flip; applying a
  plan is a later L3 capability behind its own approval.
- Team C golden prepare set (`tests/agent_eval/golden_prepare_v2.json`,
  29 cases) capability names for A/B cases are the real registered
  names (`stock.adjustment_prepare`, `product.plan_variant_add`,
  `purchase.plan_draft`); future-capability cases keep their Phase-0
  names until those capabilities exist. Integration pins:
  `tests/test_v2_phase9_integration.py`.

## Phase 10A (Team A): live assistant prepare caller (shadow only)

- `app/modules/ai/prepare_tools.py` wires the owner assistant
  (chat AND voice, one surface, channel recorded only) to the existing
  preparers: `si_prepare_product_update` /
  `si_prepare_product_variant_add` (`AI_V2_PRODUCT_PREPARE`),
  `si_prepare_purchase_draft` (`AI_V2_OPERATIONS_PURCHASE_DRAFT`),
  `si_prepare_stock_adjustment` (`AI_V2_OPERATIONS_STOCK_ADJUSTMENT`)
  and `si_prepare_setting_change` (`AI_V2_SHADOW_WRITE`). Each flag
  defaults off: off/kill = tool not registered, not offered, not
  authorized, handler refuses before touching session/reader/store --
  surface and behaviour exactly as before. Shadow = immutable Plan via
  the existing preparer over `DbPlanStore`, zero domain writes, no
  execute tool/path from the caller, `on` raises. The four flags flip
  to `wired=True` (pinned); golden shadow seeds stay 84 = 12 flags x 7
  (no new flag). Import staging stays `wired=False`: server file
  intake, never model arguments, L4 never voice-approved.
- Server-injected tenant/workspace/user/branch/permissions/channel/run;
  model-supplied scope refused by strict schemas
  (`additionalProperties: false`) and again pre-read; origin fixed to
  the owner turn (`merchant_request`), customer agent excluded.
  Prepared L3 settings plans park an approval request through the
  Phase 6/7 DB runtime when both approval flags are shadow; L2 drafts
  claim no approval request (kind NONE). Results always carry
  `executed: False` + awaiting-screen-approval/review wording.
- Product/settings preparers now store through the async `plan.store_*`
  helpers, so the DB PlanStore the caller injects actually works
  (sync in-memory shape unchanged for tests).

## Phase 10 integration (A caller + B card + C eval/shadow)

- A+B+C merged with merge commits, flags OFF. Wired matrix reconciled
  in Team C's pin: the four prepare flags are `wired=True`, import
  staging stays `wired=False`. Golden caller/card capability names
  for built capabilities already match the registered names 1:1
  (`purchase.plan_draft`, `stock.adjustment_prepare`,
  `import.session.start`); future-capability cases keep Phase-0 names.
- Team B's card is wired into `SalesAssistant.jsx` behind its frontend
  flag (off = renders/fetches nothing) and labels the four L2 prepare
  capabilities + import staging. It renders only parked approval
  requests, which today means L3 settings plans (and L4 import when
  parked by its own path, screen-only).
- RESIDUAL (not forced): L2 draft plans have no card surface. The
  existing approval runtime refuses L2 at every layer by design
  (kind NONE; park/approve raise; DB stores reject L2 requests and
  approvals), and no executor handler exists for the four L2
  capabilities. Parking L2 plans through that runtime would mint a
  real approval record for a draft policy defines as needing no
  approval -- consumable retroactively by a later executor phase.
  A draft-review surface is its own design; until then the merchant
  sees the assistant's prepared-plan message (`executed: False`,
  `not_requested_l2_draft`) and the six golden L2 card cases stay
  unmet live, named in `tests/test_v2_phase10_integration.py`.
