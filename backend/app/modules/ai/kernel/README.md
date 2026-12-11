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

Not wired into the live assistant in this slice (ownership: new modules +
tests only). Coordinator integration step: Phase 1 re-registers the existing
`si_*` reads here with zero behaviour change, then the read path authorizes
through this kernel before any write capability is added.
