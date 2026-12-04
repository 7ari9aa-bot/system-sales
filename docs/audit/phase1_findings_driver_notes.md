# Driver notes — Phase 1 findings confirmed directly by the driver run

Written 2026-12-03T21:40Z. Repo commit 8c5057f. These are read-only observations for the
triage/review workers; nothing in the repo was modified.

## F-B-001 — `POST /api/v1/ai/sales-chat/threads/{thread_id}/messages/stream` publishes an open response object
- Severity: P3 (contract/test gate, not a runtime failure)
- Evidence: `backend/app/modules/ai/routers/sales.py:372` declares
  `async def stream_sales_chat_message(...) -> StreamingResponse:` and returns an SSE stream
  (`event: delta|done|error`). The contract gate `backend/tests/test_ai_contract.py:161`
  (`test_no_ai_route_answers_through_an_untyped_body`) treats any route whose response model is
  not a pydantic model as untyped, and `StreamingResponse` is not one.
- Root cause: the gate has no concept of a streaming response. A streaming route legitimately
  has no JSON response model, so the rule as written cannot be satisfied by a correct route.
- Proposed fix: teach the gate that a route declaring `response_class=StreamingResponse` (or a
  `text/event-stream` response) is exempt from the JSON body contract, and instead assert the
  SSE frame schema (delta/done/error) in a dedicated test. Do not delete or weaken the gate.
- Status: CONFIRMED by reading both files.

## F-B-002 — `test_the_ai_surface_has_55_routes_to_cover` fails: 56 routes
- Severity: P3
- Evidence: same file, `test_the_ai_surface_has_55_routes_to_cover` asserts `len(_routes()) == 55`
  and reports 56.
- Root cause: a 56th AI route was added without the documented count update. The count is a
  deliberate "keeps the gate honest" tripwire, so the correct action is to identify the new
  route, confirm it is covered by the typed-body and no-open-object checks, then bump the count
  with a comment naming it (as the docstring already does for earlier additions).
- Status: CONFIRMED (count mismatch), the identity of the 56th route still to be pinned by the
  worker.

## F-B-003 — `test_the_openapi_document_publishes_no_open_object_for_ai` fails
- Severity: P3
- Consequence of F-B-001: the OpenAPI document publishes `{}` for the stream route, so the
  externally visible half of the gate fails on the same route. One fix closes both.
