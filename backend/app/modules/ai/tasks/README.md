# Assistant task checkpoint layer (v2 Phase 2, Team C)

Thin durable-task layer over the existing Postgres JobRunner. No parallel
executor, no Temporal/DBOS (re-evaluate DBOS in Phase 3 per Phase 0).

## Contract

- **One JobRunner claim advances one step.** The runner executes handlers
  in one transaction/savepoint, so multi-step handlers would lose every
  checkpoint on crash. One step per claim: the checkpoint commits with the
  job; a crash loses at most the in-flight unconfirmed step.
- **Resume only from the last confirmed step.** Confirmed steps are
  terminal and never re-run. An unconfirmed `running` step is reset and
  re-run under its stable idempotency key (`assistant-task:{task}:{step}`).
  A confirmed step after an unconfirmed one (checkpoint gap) raises.
- **Duplicate submission is a no-op.** Unique `(tenant_id,
  idempotency_key)`; same key + different request fingerprint = conflict.
- **Waiting parks, never polls.** `StepWaitingApproval` / `StepWaitingInput`
  from the executor park task+step with a `waiting` payload; the job
  completes. `resume_from_waiting(decision=...)` re-queues with a fresh job.
- **Lanes isolate resources.** `interactive` / `bulk` enqueue under
  different job kinds (`assistant.task.interactive` / `.bulk`) so worker
  pools can split without a schema change.
- **Progress is events.** Append-only `assistant_task_events`, sequenced by
  task version; `list_events(after_seq=...)` is the replay interface and
  `progress_snapshot()` the merchant-facing shape. No frontend wiring here.

## Interfaces for other teams

- **Team B (Plan/Approval):** `create_task(..., plan_id=...)` /
  `link_plan(task_id, plan_id)`; the plan executor is the injected
  `StepExecutor` — return only after verifying the effect, raise
  `StepWaitingApproval(waiting_payload)` to park. The worker handler is
  `app/workers/settings_executor.py` (Phase 8): it registers the lane
  kinds only behind the full dual-flag gate and re-checks the flags and
  kill switch at claim time. The Phase-2 `job_handler` adapter was
  deleted once that handler superseded it — it had no caller and no
  flag gate.
- **Team A (read path):** `progress_snapshot()` + `list_events()` for
  task-status answers; read-only, tenant-filtered, RLS-backed.
- **Kernel:** step `capability` names the registry capability; the step
  idempotency key is the stable key kernel `prepare()` should derive from
  (task + step + fingerprint).

## States

Task: `created → planning → queued → running → executing → verifying →
completed`, with `waiting_input` / `waiting_approval` / `paused` /
`cancelling → cancelled` / `expired` / `failed` / `partially_completed`.
Illegal transitions raise in the service and are CHECK-constrained in DB.
Step: `pending → running → confirmed | failed | waiting_*`, `skipped`,
`cancelled`; confirmed is terminal.

## Persistence

Migration `fe2026121103` (down `fe2026121102`, after Team B plan tables): three tenant tables in
`public`, FORCE RLS `tenant_isolation`, grants to `sales_app`, added to
the offboarding `DELETION_MANIFEST` child-first before `jobs` in the same
change. `plan_id`/`conversation_id` are plain UUIDs (no FK) until those
stores exist.
