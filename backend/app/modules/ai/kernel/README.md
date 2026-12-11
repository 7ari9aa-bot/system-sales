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
never registered L1: it writes the asking owner's notes and stays on the
old path until Plan/Approval classifies it. Audit seam is
`AuditHook`/`ReadAuditRecord` (structured log by default; Team C persists).
Team B reuses `build_caller_context` + `ExecutionKernel.authorize/prepare`
and the decision fingerprint for approval binding.
