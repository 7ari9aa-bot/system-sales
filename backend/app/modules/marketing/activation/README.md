# activation — gradual rollout + bakeoff preparation

Preparation only: every flag is OFF by default, the only provider here
is fake (no network), nothing publishes, and no live/paid model call is
made. Plan, thresholds, budget and HAMED decisions:
`docs/MARKETING_ACTIVATION_BAKEOFF.md`.

- `stages.py` — per-store stages in order: `off -> shadow_read ->
  shadow_content_request -> shadow_control (pause/cancel/postpone) ->
  takedown_request`. Global `MARKETING_ACTIVATION=off|shadow` (no `on`
  exists), per-store map `MARKETING_ACTIVATION_STORES`, global +
  per-store + v2 kill switches. Promotion is one step, human-only,
  with shadow evidence; demotion is always allowed.
- `shadow.py` — comparative measurement: shadow proposals vs recorded
  human decisions, gate thresholds, cost per accepted post. One
  would-be incorrect publication fails the gate.
- `cost.py` — per-tenant daily call/cost quotas with reserve/settle,
  run budget hard stop, cost per accepted post. Unverified price =
  unknown cost = fail-closed, never zero.
- `fake_provider.py` — deterministic, labelled fake for plumbing tests.
  Never a production fallback for an off/unconfigured model.
- `takedown.py` — takedown *requests*; a human executes/rejects. The
  assistant never executes, and no Meta verification/review is done here.
- `bakeoff.py` — 44-case live-bakeoff plan (Egyptian products/captions,
  known-error samples), acceptance thresholds, budget estimate from
  registry prices, and the approval gate a live runner must pass.

No tables, no migration: persistence wiring (stage/observation/ledger
rows) is a later step once HAMED approves the rollout; the in-memory
semantics here are the contract that wiring must keep.
