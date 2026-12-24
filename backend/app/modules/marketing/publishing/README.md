# publishing — governed Publish Gate

The only caller of platform publish adapters for marketing content.
Facebook uses Meta's native scheduling (submitted by the gate inside
the last hour before the approved time, re-checked before going
live); Instagram has no native scheduling, so the internal scheduler
sweep submits at the approved time.

## Where things are

- `states.py` — pure state machine: SCHEDULED / GATE_PENDING /
  BLOCKED / PUBLISHING / PUBLISHED / VERIFIED / AMBIGUOUS / FAILED /
  CANCELLED / EXPIRED. Illegal transitions are refused.
- `contracts.py` — content/fact snapshots, hash-bound approval,
  pre-publish fact re-check (price, availability, offer, account,
  pause, window), provider boundary protocols and the three honest
  provider outcomes (rejected / not-submitted / outcome-unknown).
- `gate.py` — `PublishGate`: idempotent schedule, claim, re-check,
  submit, read-back verify, AMBIGUOUS reconciliation probe (kernel
  UNKNOWN machine, `app.modules.ai.kernel.unknown`), operator
  resolution, cancel, explicit retry, `run_due` sweep.
- `adapters.py` — wrappers over the existing
  `conversations.gateway` Facebook/Instagram clients; structured
  outcome classification only, never message prose.
- `store.py` — persistence protocol + DB store
  (`marketing_publish_records`/`marketing_publish_events`, RLS,
  migration `fe2026121206`) + in-memory store with identical
  semantics. Optimistic version checks make the publish claim
  single-winner across workers.
- `effects.py` — every submit is registered in the Effect Ledger.
- `platform_specs.py` — Instagram/Facebook format table (feed /
  carousel 2..10 ordered slides / story 9:16 with no caption or link
  field, caption/hashtag/mention/aspect limits). Spec compile and
  the gate check the same table; `media_format` is part of the
  approval hash (migration `fe2026121212`). A story has no caption
  probe key, so its AMBIGUOUS probe escalates to a human.
- `flags.py` — `MARKETING_PUBLISH_GATE` = off (default) / shadow /
  on. The v2 kill switch also forces it off.

## Rules

- A timeout after submit is AMBIGUOUS, never FAILED, never retried.
  Meta publish has no provider idempotency key, so a not-found probe
  cannot prove non-application: probing escalates to a human.
- The PUBLISHING claim is checkpoint-committed BEFORE the adapter
  call. In ON mode the gate refuses to submit without a checkpoint.
- Approval is hash-bound to content + facts + account + schedule.
  Any drift at re-check blocks; the merchant re-approves.
- Credentials are carried in memory only, never persisted or logged.
- Manual inbox publishing routes still call the channel clients
  directly; this gate governs marketing/scheduled publishing.
  Rerouting manual publish is a separate decision (the flag is off
  by default and must not break the inbox).
- The worker composition (`app/workers/marketing_publish.py`) wires
  the real catalog fact provider (`marketing/fact_provider.py`,
  variant-level price/stock) with the platform credentials resolver:
  unreadable facts still block with `facts_unavailable`, and nothing
  publishes on approval-time facts alone.

## Tables

- `marketing_publish_records`
- `marketing_publish_events`

## Depends on

Other modules imported from here: `ai` (kernel UNKNOWN machine),
`conversations` (gateway clients, function-scope in adapters),
`effects` (ledger service, function-scope), `identity` is not
imported (offboarding manifest names the tables).
Import boundaries are ratcheted by `tests/test_module_boundaries.py`.
