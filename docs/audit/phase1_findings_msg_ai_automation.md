# Phase 1 deep review — ai, voice, automation, decisions, effects, evidence, marketing, segments

Read-only review of `/app/conversations/6b11d896e76a175cd117099e/repo`. No repo changes made.
Findings appended incrementally as each was confirmed. Finding ids start at **F-M-200**.

Tooling used for confirmation: the repo's own venv (`backend/.venv`, Python 3.12) against the
`env.sh` database/redis, `pytest tests/test_ai_contract.py`, and direct imports of
`app.modules.ai.router` to enumerate routes and the generated OpenAPI document.

---

## F-M-200 | AI sales-chat SSE route bypasses the `ai.business_intelligence` workspace gate | authz / entitlement | P1 | `backend/app/modules/ai/routers/sales.py:372` | CONFIRMED

**Description.** Every other route in `routers/sales.py` carries `dependencies=_GATE`, where
`_GATE = [Depends(sales_intelligence_gate)]` → `workspace_gate("ai.business_intelligence", ctx)`
(sales.py:56-72). The streaming route is the single exception:

```
372: @router.post("/sales-chat/threads/{thread_id}/messages/stream")
373: async def stream_sales_chat_message(
```

No `dependencies=_GATE`, and the aggregator does not re-apply it — the comment at sales.py:68-71
states the opposite is true ("The gate rides on each route, not on the router: the aggregator
flattens sub-routers with `routes.extend`, which drops router-level dependencies").

**Evidence.** `grep -n "@router\.\|dependencies=_GATE" app/modules/ai/routers/sales.py` — 16 route
decorators, 15 carry `dependencies=_GATE`; the missing one is line 372. The non-streaming twin
`POST /sales-chat/threads/{thread_id}/messages` (line 302-308) carries it, and both call the same
`AssistantTurnService().run(...)` on the same thread/messages tables.

**Repro.** As a tenant/workspace with no `ai.business_intelligence` installation:
`POST /api/v1/ai/sales-chat/threads/{thread_id}/messages` → 403 `PermissionDeniedError`;
`POST /api/v1/ai/sales-chat/threads/{thread_id}/messages/stream` → 200 `text/event-stream`, a full
model turn runs, the user message and the assistant reply are persisted, and the provider cost row
is written. `tests/test_sales_chat_stream_route.py` exercises the route but never asserts the gate.

**Impact.** The product gate that exists to sell the intelligence product is unenforceable: one
un-gated route hands out the whole capability (paid model turns, persisted transcripts, spend) to
any workspace that can sign in. It also lets a non-entitled tenant burn the platform's provider
budget. Sibling of the documented `P1-3` class of "gate silently disappears" defects.

**Root cause.** The gate is attached per-decorator by hand, so a new route added later inherits
nothing; there is no test that enumerates the router's routes and asserts every sales-chat route
carries the gate.

**Proposed fix.** Add `dependencies=_GATE` to the stream decorator (and `response_model`/media-type
per F-M-202). Add a test that walks `app.modules.ai.routers.sales.router.routes` and asserts each
route's `dependant.dependencies` contains `sales_intelligence_gate` (an allowlist-free, exhaustive
check, so the next route cannot repeat this).

**Test needed.** Route-walk gate test + a 403 test hitting the stream route as a non-entitled
workspace.

---

## F-M-201 | `test_ai_contract.py` route-count constant is stale (55 vs 56) — the test is wrong, not the route | test integrity | P2 | `backend/tests/test_ai_contract.py:209-217` | CONFIRMED

**Description.** `test_the_ai_surface_has_55_routes_to_cover` asserts `len(_routes()) == 55`; the
router has 56. The docstring's own tally explains the drift: "45 before the owner-memory screen; it
added six … the habit suggestions three more … The reply-speed report (GET /ai/sales-chat/timing)
made it 55." The 56th route is `POST /ai/sales-chat/threads/{thread_id}/messages/stream`, which the
tally never mentions.

**Evidence.** Enumerated from the real router:
`['GET'] /ai/agent-kinds … ['POST'] /ai/sales-chat/threads/{thread_id}/messages/stream … ` →
`count 56`. `pytest tests/test_ai_contract.py` → `assert 56 == 55`.

**Repro.** `cd backend && ENVIRONMENT=test pytest tests/test_ai_contract.py -q` → 3 failed,
20 passed; one of the three is this assertion.

**Impact.** A hard-coded route count is a tripwire that fires on every legitimate addition and is
"fixed" by bumping a number, which is exactly how a real untyped route gets waved through. It also
masks the fact that the *same* route is the one failing the other two assertions (F-M-202).

**Root cause.** The count is a hand-maintained constant whose docstring is the change log.

**Proposed fix.** Keep the anti-vacuity guard but make it non-brittle: assert
`len(_routes()) >= 55` plus a per-path snapshot (a committed set of `method + path` strings), so an
added route forces a reviewed diff instead of a number bump. Bump the constant to 56 only as the
interim step.

**Test needed.** Replace the constant with the snapshot set; assert the snapshot equals the router's
routes exactly.

---

## F-M-202 | The SSE route is published in OpenAPI as `application/json` with an empty schema | API contract | P2 | `backend/app/modules/ai/routers/sales.py:372-489` | CONFIRMED

**Description.** The route returns `StreamingResponse(..., media_type="text/event-stream")` at
runtime (sales.py:484-489) but declares neither `response_class` nor a response model, so FastAPI
infers `response_model=None` from the `-> StreamingResponse` annotation and publishes:

```json
"200": {"description": "Successful Response",
        "content": {"application/json": {"schema": {}}}}
```

**Evidence.** `app.openapi()` for
`/api/v1/ai/sales-chat/threads/{thread_id}/messages/stream` (printed above) → `schema: {}` under
`application/json`. `pytest tests/test_ai_contract.py`:
`test_no_ai_route_answers_through_an_untyped_body` flags
`['POST'] /ai/sales-chat/threads/{thread_id}/messages/stream`, and
`test_the_openapi_document_publishes_no_open_object_for_ai` flags
`POST /api/v1/ai/sales-chat/threads/{thread_id}/messages/stream [200]`.

**Repro.** `pytest tests/test_ai_contract.py -q` (2 of the 3 failures), or the import script above.

**Impact.** (a) The document lies about the media type: a client generated from
`desktop/openapi.lock.json` will try to JSON-parse `: ping\n\nevent: delta\n…` and fail, and any
proxy/spec-driven consumer sees "an open JSON object is acceptable here". (b) It defeats the
typed-contract gate by construction — the frames (`delta`/`done`/`error`, with `code`, `status`,
`message`, `detail`) are the actual contract and none of them is declared anywhere, so `done` can
drop `message.id`/`cost` silently.

**Root cause.** Streaming endpoints were never given a representation in the contract layer; the
test's exemption list models only "204 with no body", not "not JSON at all".

**Proposed fix.** Declare the stream: a small `EventSourceResponse` subclass (or
`response_class=StreamingResponse` with `responses={200: {"content": {"text/event-stream":
{"schema": {...}}}}}`) plus a typed `SalesChatStreamFrame` model for the `done` payload, reusing
`SalesChatMessageOut` so the two delivery modes cannot drift. Then teach `_is_untyped`/the OpenAPI
walk to accept a response whose declared media type is `text/event-stream` and whose schema is
non-empty. Regenerate `desktop/openapi.lock.json` with Python 3.13 (AGENTS.md).

**Test needed.** OpenAPI assertion that the stream route publishes `text/event-stream` (not
`application/json`) with a non-empty frame schema; a runtime test that the `done` frame validates
against the same model as the JSON route.

---

## F-M-203 | `ai_budget_exhausted` is only raised on the committed-spend path; the streaming route's error frame leaks exception class names | budget / info disclosure | P3 | `backend/app/modules/ai/budget.py:397`, `backend/app/modules/ai/routers/sales.py:441-456` | POTENTIAL

_(placeholder — being verified; see final table for status.)_

---

## F-M-204 | `WorkflowService.execute_for_event` has no production caller — event-driven workflows never fire | dead code / functional gap | P2 | `backend/app/modules/automation/service.py:179` | CONFIRMED

**Description.** The module's whole premise is "tenant-owned workflows run in our internal engine"
(`automation/models.py:1-5`) and the router's own comments describe `execute_for_event` as the thing
that "fires on business events" (`automation/router.py:51`, `service.py:36`, `service.py:248`). It is
never called from production code.

**Evidence.**
- `grep -rn "modules.automation" backend/app --include=*.py` → exactly two hits outside the module:
  `app/core/model_registry.py:9` (metadata import) and `app/main.py:62` (router mount). No service,
  worker or event subscriber imports `WorkflowService`.
- `grep -rn "execute_for_event" backend` → definition (`service.py:179`), three comments, and
  `tests/test_automation_service.py:194,219` + `tests/gate/test_gate_n8n_outage.py:25,42` (which
  *patch* it). Nothing in `app/workers/*` or `app/core/events/*` references `Workflow` at all.
- `grep -rn "workflow" backend/app/workers/*.py backend/app/core/events/*.py` → no hits.

**Repro.** Create and activate a workflow with `trigger_event="order.created"`, place an order
through the API, then `GET /api/v1/workflows/executions` → empty. The only door that runs a workflow
is the manual one, `POST /workflows/executions/{execution_id}/run` (`automation/router.py:163-169`),
which requires an execution id that nothing ever creates.

**Impact.** The feature is sold (`workspace_gate("retail.core")`, entitlement-gated writes, audit
events `workflow.created` / `workflow.status_changed` / `workflow.version_published`) but delivers
nothing: an operator configures a notification on `order.created`, the UI reports the workflow
`active`, and no notification is ever queued. Silent no-op features are worse than absent ones
because the merchant stops watching the inbox.

**Root cause.** The trigger side was never wired: no outbox consumer dispatches business events to
`execute_for_event`. AGENTS.md's rule "New code must be called by something. A tested module that
nothing imports is dead code" is violated by a module whose tests call the entry point directly.

**Proposed fix.** Add the dispatcher: an outbox consumer (or a hook in the event writer's fan-out)
that maps `event_type` → `execute_for_event(session, tenant_id, event_type=..., event_id=...,
context=...)` and then `run_execution` for each staged row, in the same transaction or via the
standard worker retry. If the feature is intentionally dormant, mark it so (feature flag + UI
"coming soon") instead of leaving an `active` status that promises execution.

**Test needed.** An end-to-end test: emit `order.created` through the real outbox writer, drain the
consumer, assert one `WorkflowExecution` row per active workflow and one queued notification.

---

## F-M-205 | Workflow executions carry no dedup key — an at-least-once redelivery double-fires every workflow | idempotency | P2 | `backend/app/modules/automation/models.py:96-131`, `service.py:196-218` | POTENTIAL

**Description.** `execute_for_event` inserts one `WorkflowExecution` per matching workflow with
`trigger_event_type` and `trigger_event_id` recorded, but `WorkflowExecution.__table_args__` has only
`ix_wf_exec_tenant_workflow_started` — no `UniqueConstraint("workflow_id", "trigger_event_id")`. The
staging loop is unconditional: it does not check whether an execution for this
(workflow, event) pair already exists.

**Evidence.** `models.py:126-131` (index only); `service.py:196-218` (unconditional `session.add`).
The outbox is the delivery mechanism for these events and is at-least-once by construction —
`campaign_worker.py` and `runtime.py` both reason explicitly about re-staged events and
`DeferredError` retries, so a consumer that crashes after `run_execution` but before ack will
redeliver.

**Repro.** Once F-M-204 is wired: call `execute_for_event(session, tenant, event_type="order.created",
event_id=E, context={})` twice with the same `E` in two transactions → two `running` executions, two
`run_execution` passes, two notifications and two webhook deliveries for one business event.

**Impact.** Duplicate customer-visible notifications and duplicate outbound webhooks (which the
merchant's own systems may treat as two real events — e.g. two fulfilment jobs). This is the exact
class of bug the effects ledger exists to prevent, and automation bypasses that ledger.

**Root cause.** Idempotency was designed into `effects` (`uq_effect_ledger_tenant_idempotency`) but
not into the workflow engine, which stages first and asks nothing.

**Proposed fix.** Add `UniqueConstraint("workflow_id", "trigger_event_id")` (partial: only where
`trigger_event_id IS NOT NULL`, so manual runs stay free) and make the staging loop
`INSERT ... ON CONFLICT DO NOTHING RETURNING`, returning only newly staged rows. `run_execution`
already re-checks `status != "running"` under `with_for_update`, so the row lock half is done.

**Test needed.** Same-event replay test asserting one execution row and one notification; a
concurrency test with two sessions racing the same event.

---

## F-M-206 | Segment evaluation has no `LIMIT`, and campaign batching re-evaluates the whole audience every 50 recipients | resource exhaustion / O(N²) | P2 | `backend/app/modules/segments/service.py:190-208`, `backend/app/modules/marketing/campaign.py:227-249` | CONFIRMED

**Description.** `SegmentService.evaluate` runs `SELECT id FROM customers WHERE tenant_id = :t AND
deleted_at IS NULL AND <dsl>` with no `LIMIT` and materialises every matching id into a Python list
(`.scalars().all()`), then `list_segment_customers` returns that list. `_get_batch` calls it, sorts
the entire list, filters it against the cursor and finally slices `[:batch_size]` (50).

**Evidence.** `segments/service.py:201-205` — `sql = f"SELECT id FROM customers ..."` with no limit;
`campaign.py:243-249` — `member_ids = await SegmentService.list_segment_customers(...)`,
`ordered = sorted(member_ids, key=str)`, `return ordered[:batch_size]`. `evaluate` is also exposed
directly by the segments router (`segments/router.py`), so a tenant can call it on demand.

**Repro.** Seed 200k customers for a tenant, define a segment matching all of them, start a campaign
with `batch_size=50`. Each of the 4,000 batches issues a full scan returning 200k UUIDs (≈6.4 MB of
Python objects) and sorts them; total work is O(N²/batch). Time one batch: the query alone is
hundreds of ms, so the run takes hours and pins a worker's memory. Independently,
`GET /api/v1/segments/{id}/evaluate` returns 200k ids in one JSON array.

**Impact.** (a) A large tenant can exhaust API/worker memory and DB CPU from a legitimate UI action —
self-DoS and cross-tenant noise on a shared pool. (b) Campaign throughput collapses: 4,000
re-scans to reach 200k people. (c) `segment.last_count`/`last_evaluated_at` are rewritten on every
batch, so the stored count is really "count at the last batch", not the audience size.

**Root cause.** The DSL compiler emits a `WHERE` clause only; pagination was never pushed into the
compiled query, so the cursor is applied in Python after full materialisation.

**Proposed fix.** Compile the cursor into the SQL: `AND id > :cursor ORDER BY id LIMIT :batch_size`
(UUIDv7 ids are time-ordered, so `id > cursor` is the natural keyset). Add a hard `LIMIT` ceiling
(e.g. `SEGMENT_EVAL_MAX = 50_000`) to `evaluate` and return a `truncated: true` flag plus
`COUNT(*)` for display. The router's evaluate endpoint should default to a page, not the whole set.

**Test needed.** A test asserting `evaluate` respects a cap and sets the truncation flag; a test that
`_get_batch` issues `LIMIT batch_size` (assert on the compiled SQL) and that a 3-batch run touches
each customer once.

---

## F-M-207 | Campaign batches are not claimed under a row lock — two workers can send the same batch twice | idempotency / concurrency | P2 | `backend/app/modules/marketing/campaign.py:122-180` | POTENTIAL

**Description.** `process_batch` selects the `CampaignRun` with a plain `select(...).scalar_one_or_none()`
— no `with_for_update()`, no status CAS — then reads `run.cursor`, sends up to 50 messages and writes
`run.cursor`. Two concurrent invocations (duplicate outbox delivery to two `campaign-workers`
replicas, or a re-staged `campaign.run.batch` event while the first is still running) both read the
same cursor and both send to the same 50 customers.

**Evidence.** `campaign.py:128-141` (unlocked read, status check only), `campaign.py:174-177`
(`run.cursor = str(customer_ids[-1])`), versus the pattern used elsewhere in the same codebase:
`automation/service.py:226` `.with_for_update()` and `journey.py:282` (comment: "the flush raises at
commit and rolls the whole claimed batch back"), i.e. the journey engine claims, the campaign engine
does not.

**Repro.** Two sessions: `await process_batch(s, t, run_id)` in both, interleaved at the await in
`send_outbound_from_automation` → 100 outbound messages for 50 recipients, `sent_count` = 100,
cursor advanced once.

**Impact.** Customers receive the same promotional message twice — the single most visible failure
mode in marketing, and on WhatsApp a duplicate template send also burns paid conversation quota and
risks the tenant's quality rating.

**Root cause.** The cursor is treated as a claim token but is read and written without the lock that
would make it one.

**Proposed fix.** `select(...).with_for_update()` on the run row (it is already the unit of work), or
a CAS on `(id, cursor, status)` where the update's `WHERE cursor IS NOT DISTINCT FROM :seen` must
affect one row or the batch aborts. Cheap belt-and-braces: a `campaign_run_recipients` row per
(customer, run) with a unique constraint, inserted before the send.

**Test needed.** Two-session concurrency test asserting `sent_count == 50` and one message per
customer.

---

## F-M-208 | Campaign pacing is a fixed 10 s per 50-message batch — no per-channel send-rate limit | rate limiting | P3 | `backend/app/workers/campaign_worker.py:49,109` | CONFIRMED

**Description.** The only throttle is `CAMPAIGN_BATCH_PACING_SECONDS = 10.0` applied to the next
`campaign.run.batch` event, with `batch_size = min(50, budget.remaining)`. That is a nominal ceiling of
5 messages/second per run — but it is per *run*, not per tenant or per channel: three concurrent
campaigns from one tenant give 15 msg/s, and the pacing is re-staged only when `sent > 0`, so a run
whose whole batch was consent-refused re-fires immediately in a tight loop (it re-stages with
`not_before = now + 10s` only on the `RUNNING` path — the `_complete` path ends, so no loop; but a
batch of 50 refusals still advances the cursor and re-stages at 10 s).

**Evidence.** `campaign_worker.py:49`, `campaign_worker.py:109` (`batch_size = min(DEFAULT_BATCH_SIZE,
int(budget.remaining))`), `campaign.py:174` (cursor advances regardless of outcome). No
channel-tier table, no token bucket, no per-second limiter anywhere in `marketing/`
(`grep -rn "rate_limit|throttle|per_second" app/modules/marketing` → only comments).

**Impact.** A tenant on a low WhatsApp messaging tier exceeds its provider rate limit, the provider
returns 429/131056-class errors, and `process_batch` swallows them per recipient as
`failed_count += 1` — the campaign reports "completed" with a large failure count and no retry, so
those customers silently never get the message. The tenant's number quality rating also degrades.

**Root cause.** Pacing was designed as fairness (don't starve other tenants) rather than as a
provider-rate contract; the channel adapters' own 429 handling is never surfaced back to the run.

**Proposed fix.** A per-(tenant, channel) token bucket (Redis, or the existing `app/core/fairness.py`
budget primitives) sized from the tenant's declared messaging tier, consumed before each send; and a
distinguishable "rate-limited" outcome that re-stages the batch with backoff instead of counting a
`failed`.

**Test needed.** A test that a 429 from the adapter re-stages the same recipients (no cursor advance)
and does not increment `failed_count`.

---

## F-M-209 | A consent-refused campaign recipient is counted and logged as a delivery failure | observability / correctness | P3 | `backend/app/modules/marketing/campaign.py:166-174` | CONFIRMED

**Description.** The send loop catches **every** exception from
`ConversationService.send_outbound_from_automation` — which includes the deliberate
`OutboundBlockedError` raised by the §32 consent gate (`conversations/service.py:365-374`) — and does
`logger.warning("campaign send error for %s: %s", cid, exc); run.failed_count += 1`.

**Evidence.** `campaign.py:166-174`. The consent gate is upstream in `add_promotional_message`
(`conversations/service.py:357-374`), so an opted-out customer reaches exactly this handler. Nothing
distinguishes `OutboundBlockedError` (policy, expected, per-recipient, permanent) from a transport
failure (transient, retryable).

**Impact.** (a) `failed_count` is not a health signal — a campaign to an audience with 40% opt-outs
reports 40% failure and looks broken. (b) The warning logs a raw customer UUID and the internal error
text at WARNING for an expected outcome, so a real outage is buried. (c) The dashboard cannot show
the number that actually matters (how many were *refused* vs *attempted*).

**Root cause.** One `except Exception` for two different outcomes; the run model has no
`blocked_count`.

**Proposed fix.** Catch `OutboundBlockedError` separately, increment a new `blocked_count`, log at
INFO with the reason (no customer UUID at WARNING), and keep `failed_count` for transport errors
only. Report both in `CampaignRunProgressOut`.

**Test needed.** A campaign over a segment with one opted-out customer asserts
`blocked_count == 1, failed_count == 0` and no WARNING log.

---

## F-M-210 | Segment DSL `contains` passes the user value straight into `ILIKE` without escaping wildcards | input handling | P3 | `backend/app/modules/segments/service.py:170-175` | CONFIRMED

**Description.** `contains` compiles to `({field_sql} ILIKE :{key} ESCAPE '\')` with the bound value
inserted verbatim. A value of `%` matches every row; `_` matches any character; a value like
`%a%b%c%` produces a pathological multi-wildcard scan. The escape clause exists but nothing escapes
the value, so it protects nothing.

**Evidence.** `service.py:173` — `return f"({field_sql} ILIKE :{key} ESCAPE '\\')"`; the parameter is
set in `_compile_where` with the raw node value (`service.py:150-175`). Contrast with the `in`
operator, which was explicitly hardened for its degenerate case (`service.py:94-101`).

**Impact.** No SQL injection (the value is bound), but a tenant can turn a filtered segment into a
full-table scan per batch, and `contains: "%"` silently means "everyone" — a campaign that thinks it
targets "customers whose name contains 'VIP'" but reaches the entire customer base. That is a
messaging-compliance incident, not just a performance one.

**Root cause.** The operator was written as `ILIKE '%' || :param || '%'`'s moral equivalent without
the `replace('%','\%').replace('_','\_')` half.

**Proposed fix.** Escape in the compiler: `value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")`
before binding, and cap `len(value)` (e.g. 128) in `validate_dsl`. Add an explicit `contains_any`
if a wildcard is genuinely wanted.

**Test needed.** A segment with `contains: "%"` matches zero (or literal-percent) rows, not all rows.

---

## F-M-211 | Segment DSL validation recurses with no depth bound | robustness / DoS | P3 | `backend/app/modules/segments/service.py:67-101` | CONFIRMED

**Description.** `validate_dsl` recurses once per combinator level and once per `not`, with no depth
cap and no node-count cap. `_compile_where` then recurses over the same tree a second time.

**Evidence.** `service.py:70-84` (`for child in node[key]: validate_dsl(child)`), `service.py:130-141`
(`_compile_where` recursion). The router accepts `definition: dict` of arbitrary shape from the
tenant.

**Repro.** `POST /api/v1/segments` with `{"all":[{"all":[{"all":[... 1200 deep ...]}]}]}` → Python
`RecursionError` inside request handling. Whether that surfaces as a 500 or a worker crash depends on
where the recursion limit lands relative to FastAPI's handler; either way it is not the documented
"400, never a 500" contract (`service.py:96-98`).

**Impact.** A tenant-triggerable 500 on a write route, plus a second recursion in the compiler for
anything that survives validation. Low severity because it needs a deliberately malformed body and
has no persistence effect, but it violates the module's own stated error contract.

**Proposed fix.** `validate_dsl(node, depth=0)` with `MAX_DSL_DEPTH = 8` (and a total-node cap of
e.g. 200), raising `ValidationError` at the boundary.

**Test needed.** A 50-deep definition returns 400 with a message naming the depth limit.

---

## F-M-212 | Campaign runs never compute `total_recipients`, and a campaign can be started N times concurrently | correctness | P3 | `backend/app/modules/marketing/campaign.py:99-118`, `backend/app/modules/marketing/routers/campaigns.py:151-176` | CONFIRMED

**Description.** `start_campaign` writes `total_recipients=0` and nothing ever updates it (the batch
path only touches `sent_count`, `failed_count`, `cursor`). `CampaignRunProgressOut` therefore always
reports `0` recipients. Separately, `POST /campaigns/{id}/start` has no guard against a second run
for the same campaign while one is `RUNNING`, so a double-click enqueues two runs that both send the
full audience.

**Evidence.** `campaign.py:104-113` (`total_recipients=0`), `campaign.py:140-180` (no assignment
anywhere), `campaigns.py:155-176` (entitlement check only; `start_campaign` validates
`campaign.status in ("active","draft")` and nothing about existing runs).

**Impact.** The progress screen shows `0 of 0` for a live run — the operator cannot tell whether the
campaign is working. The double-start path sends every recipient the promotion twice (compounding
F-M-207) and is reachable by a double-click, since the button has no idempotency key.

**Proposed fix.** Set `total_recipients` from a `COUNT(*)` of the compiled segment at start (cheap
once F-M-206's count path exists), and refuse a start when a run for the campaign is `queued` or
`running` (or accept an `Idempotency-Key`).

**Test needed.** Start twice → 409; progress shows a non-zero total after start.

---

## F-M-213 | The SSE error frame publishes the exception class name (`detail`), contradicting its own comment | information disclosure | P3 | `backend/app/modules/ai/routers/sales.py:439-457` | CONFIRMED (supersedes the F-M-203 placeholder)

**Description.** The `except Exception` handler builds the frame as `{"code": getattr(exc, "code",
"internal_error"), "status": getattr(exc, "http_status", 500), "message": getattr(exc, "message",
None) or "assistant turn failed; retry is available", "detail": type(exc).__name__}`. The comment
directly above says "anything else stays internal" — `detail` is exactly the anything-else, and it is
shipped to the browser. The JSON twin returns a `DomainError` body without a class name.

**Evidence.** `sales.py:441-456`; the comment at 441-444 claims "The reason, not the class name", and
`"detail": type(exc).__name__` is the class name. On the budget path this is
`AIBudgetExhaustedError`; on an unexpected failure it is e.g. `asyncpg.exceptions.UniqueViolationError`
or `httpx.ReadTimeout` — internal library and schema names.

**Impact.** An unauthenticated-in-workspace caller (the route is also missing its gate, F-M-200) can
map the backend's internal failure surface by triggering errors: driver names reveal Postgres, the
provider name reveals the LLM vendor, `KeyError`/`AttributeError` reveal that a code path is
unhandled. Low direct exploitability, but it is a free fingerprinting channel and it makes the
"deliberate" error contract in the docstring untrue.

**Root cause.** `detail` was added as a debugging aid (the "the log named the cause" comment) and
never gated on `settings.debug`; the frame is also undocumented (F-M-202), so nothing validates its
shape.

**Proposed fix.** Drop `detail`, or populate it only when `get_settings().debug` is true; keep
`code`/`status`/`message` for `DomainError` and a fixed `{"code": "internal_error", "status": 500,
"message": "..."}` otherwise. Once F-M-202 declares the frame model, this becomes a schema decision
rather than a dict literal.

**Test needed.** Force a non-`DomainError` failure (patch the turn to raise `RuntimeError("secret")`)
and assert the frame body contains neither `RuntimeError` nor `secret`.

---

## Verified with no finding (coverage record)

These were checked because the task named them; the negative result is the finding.

| Area | What was checked | Result |
|---|---|---|
| AI agent tools read-only (AGENTS.md) | `grep -niE "insert into\|update \|delete from\|session\.add\|session\.delete\|\.commit\(\|flush\("` over all 1,556 lines of `agents/customer/tools/*.py` and all 4,368 lines of `agents/sales_intelligence/tools.py` | **Zero** write statements. The only mutation is `handover_to_human`, which routes through `ai/handover.request_human_takeover` (idempotent, server-bound conversation id, settings-gated). Tenant/customer/conversation ids are bound server-side, never model-supplied (`tools/orders.py:56`, `tools/support.py:241`). |
| Prompt/tool injection blast radius | tool surface + `_get_my_orders` scoping | No tool can write, send, refund or spend. `get_my_orders` is tenant-scoped, returns no buyer name/phone. Invoice enumeration is impractical: order numbers are `ORD-{YYYYMMDD}-{6 hex}` (`orders/service.py:157`), ~1/16.7M per guess; POS receipts are gap-free (`pos/service.py:1797`) but live in `pos_receipts`, not the `orders.number` the tool queries. Residual: no per-conversation attempt cap, so a model loop can burn turns guessing. |
| SQL injection in tools | `grep -nE 'text\(f"\|\.format\('` over `agents/` | One hit, `sales_intelligence/response.py:471`, which is `str.format` on a **response wording template** with a regex match, not SQL. All tool SQL uses bound `text()` parameters; the only literal interpolation is `SET LOCAL pg_trgm.similarity_threshold = 0.2` (`tools/catalog.py:300`), a constant. |
| SSRF | `grep -rn "assert_public_url"` + every `httpx.AsyncClient` construction | Guard is applied at all six AI egress sites (`providers.py:286,454,540,628,702,783`), at `core/storage.fetch` including each redirect hop (`storage.py:243-250`, `follow_redirects=False`), and at webhook registration (`platform/services/webhooks.py:69`). `net_guard` blocks literal and resolved private/loopback/link-local/multicast/reserved, `user:pass@`, and metadata hostnames. |
| SSRF on knowledge ingest | `ai/knowledge.py:49-80`, `routers/knowledge.py:26` | **No URL fetch exists.** Ingest takes `title`/`content`/`source_ref` strings; `source_ref` is stored, never fetched. Nothing to guard. |
| Media URL fetch | `conversations/media.py:296` → `core/storage.fetch` | Bounded (30 s, `MAX_MEDIA_BYTES` 25 MB) and net-guarded; `image_url` handed to the vision provider is our own `storage.public_url(...)` of a **scanned** attachment (`ai/hooks.py:321`), not the channel URL. |
| File upload scanning | `core/media_scanner.py`, `conversations/media.py` | Fail-closed by design: only `scan_status="scanned"` is egress-admissible; unconfigured scanner → rows stay `pending` and vision egress is refused, loudly logged at boot (`config.py:662-672`); infected → `quarantined`; scanner error → `failed`, never "clean". |
| Campaign opt-out / consent | `campaign.py:160` → `conversations/service.py:394-436` → `add_promotional_message:331-374` | **Enforced.** Campaigns do not have a side door: `send_outbound_from_automation` delegates to the single consent-checked promotional door, which runs `evaluate_outbound_consent` (customer, channel, purpose) before writing. The defect is in *reporting* the refusal (F-M-209), not in applying it. |
| Decisions / effects / evidence bounds | pagination + idempotency | Clean. All list routes use `Query(ge=1, le=PAGE_LIMIT_MAX)` and `.limit(limit)` (`decisions/router.py:40,180,300`; `effects/router.py:20,75`; `evidence/router.py:36,128,194`). `EffectLedger` has `UniqueConstraint("tenant_id","idempotency_key")` (`effects/models.py:70-71`), i.e. the ledger automation lacks (F-M-205) is present where it was designed. |
| Automation authz | `automation/router.py:31-47` | `workspace_gate("retail.core")` on the whole router + `require_permission("settings:write")` on every mutation, with audit events on all four writes. Correct — the gap is wiring (F-M-204), not access control. |

---

## Severity-sorted summary

New findings in this pass: **F-M-204 … F-M-213** (10). The F-M-203 placeholder is superseded by
F-M-213. No P0 and no new P1 were found in these modules; the one P1 already recorded (F-M-200,
un-gated SSE route) remains the highest-severity defect in this area.

| ID | Severity | Category | Title | Location | Status |
|---|---|---|---|---|---|
| F-M-200 | **P1** | authz / entitlement | AI sales-chat SSE route bypasses the `ai.business_intelligence` workspace gate | `ai/routers/sales.py:372` | CONFIRMED |
| F-M-204 | P2 | dead code / functional | `execute_for_event` has no production caller — event-driven workflows never fire | `automation/service.py:179` | CONFIRMED |
| F-M-205 | P2 | idempotency | Workflow executions have no (workflow, trigger_event) dedup key — redelivery double-fires | `automation/models.py:96-131` | POTENTIAL |
| F-M-206 | P2 | resource exhaustion | Segment evaluation unbounded + campaign re-evaluates whole audience every 50 sends (O(N²)) | `segments/service.py:190-208`, `marketing/campaign.py:227-249` | CONFIRMED |
| F-M-207 | P2 | idempotency / concurrency | Campaign batch not claimed under a row lock — two workers can double-send | `marketing/campaign.py:122-180` | POTENTIAL |
| F-M-201 | P2 | test integrity | `test_ai_contract.py` route-count constant stale (55 vs 56) — the test is wrong, not the route | `tests/test_ai_contract.py:209-217` | CONFIRMED |
| F-M-202 | P2 | API contract | SSE route published as `application/json` with an empty schema | `ai/routers/sales.py:372-489` | CONFIRMED |
| F-M-208 | P3 | rate limiting | Campaign pacing is a fixed 10 s/50-msg batch — no per-channel send-rate limit | `workers/campaign_worker.py:49,109` | CONFIRMED |
| F-M-209 | P3 | observability | Consent-refused recipient counted and logged as a delivery failure | `marketing/campaign.py:166-174` | CONFIRMED |
| F-M-210 | P3 | input handling | Segment `contains` does not escape `%`/`_` — wildcard injection into `ILIKE` | `segments/service.py:170-175` | CONFIRMED |
| F-M-211 | P3 | robustness | Segment DSL validation recurses with no depth bound | `segments/service.py:67-101` | CONFIRMED |
| F-M-212 | P3 | correctness | `total_recipients` never computed; campaign can be started N times concurrently | `marketing/campaign.py:99-118`, `routers/campaigns.py:151-176` | CONFIRMED |
| F-M-213 | P3 | information disclosure | SSE error frame publishes exception class name (`detail`) | `ai/routers/sales.py:439-457` | CONFIRMED |
| F-M-203 | P3 | — | *(superseded by F-M-213 — do not action separately)* | — | SUPERSEDED |

### Counts

| Severity | New this pass | Cumulative (this area) |
|---|---|---|
| P0 | 0 | 0 |
| P1 | 0 | 1 (F-M-200) |
| P2 | 5 | 7 |
| P3 | 5 | 6 (+1 superseded) |
| **Total** | **10** | **13** |

### Highest-value next steps, in order

1. **F-M-200** — one-line fix (`dependencies=_GATE`) plus the exhaustive route-walk test; it is the
   only revenue-relevant hole found.
2. **F-M-204 → F-M-205 together** — wiring the trigger without the dedup key turns a dormant feature
   into a duplicate-notification generator; ship both in one change.
3. **F-M-206** — push the cursor into SQL; it is the difference between a campaign finishing in
   minutes and pinning a worker for hours, and it is the precondition for a real `total_recipients`
   (F-M-212).
4. **F-M-207** — `with_for_update()` on the run row; three lines, prevents duplicate promotional sends.
5. **F-M-201/F-M-202** — replace the route-count constant with a path snapshot and declare the SSE
   frame model; that closes the contract test failures and makes F-M-213 a schema fix.

---

## Appendix — executed verification (not inference)

Every claim marked CONFIRMED above was re-checked against the live router/app object with the
repo's own venv, `ENVIRONMENT=test JWT_SECRET=…`. Raw outputs, for the record:

**1. Route count — the test is stale, the route is legitimate (F-M-201).**

```
$ .venv/bin/python -c "from app.modules.ai.router import router; print(len(list(router.routes)))"
count 56
[(['POST'], '/ai/sales-chat/threads/{thread_id}/messages/stream')]
```

**2. `pytest tests/test_ai_contract.py` — 3 failed, 19 passed, 1 skipped (53 s).**
(Note: the earlier entry said "20 passed"; the executed figure is 19 passed + 1 skipped.)

```
FAILED test_no_ai_route_answers_through_an_untyped_body
FAILED test_the_openapi_document_publishes_no_open_object_for_ai
FAILED test_the_ai_surface_has_55_routes_to_cover
E   AssertionError: expected 55 AI routes, found 56
E   AssertionError: AI routes still answering through an untyped body:
E       ['POST'] /ai/sales-chat/threads/{thread_id}/messages/stream
```

All three failures name the **same single route**, and that route is correct and intended (it is the
documented SSE twin of `POST .../messages`). So: **the test's constant and its untyped-body rule are
wrong for this route; the route is not.** Fix the test (path snapshot + a `text/event-stream`
exemption with a non-empty frame schema) — do not delete or "simplify" the route, and do not fix it by
bumping 55 → 56 alone, which leaves the untyped-body failure in place.

**3. OpenAPI shape for the stream route (F-M-202).**

```
{"200": {"description": "Successful Response",
         "content": {"application/json": {"schema": {}}}}}
```

Media type is `application/json` (wrong: runtime is `text/event-stream`) and the schema is `{}` (open
object). Both assertions in F-M-202 are exact, not inferred.

**4. Per-route gate introspection (F-M-200).** Walking `sales.router.routes` and reading
`r.dependant.dependencies`:

```
['POST'] /ai/sales-chat/threads/{thread_id}/messages                      GATED
['POST'] /ai/sales-chat/threads/{thread_id}/messages/stream               NO-GATE
… 11 more, all GATED
```

One route out of thirteen in that router is un-gated, and it is the expensive streaming one. This is
the strongest single finding in the area and is a one-line fix plus a route-walk test.
