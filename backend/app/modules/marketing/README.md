# marketing

MARKETING domain — campaigns, ad_sets, ads, touchpoints, leads, conversions, attribution.

## Where things are

- `analytics.py`
- `attribution_service.py`
- `campaign.py` — blast execution: preview/approval hash (single-use, idempotent start), audience snapshot, consent + template-variable + budget/cost-cap preflight, fatigue guardrails (per-customer frequency cap, quiet hours; defaults on, approval-bound)
- `journey.py` — journey definitions + runs: creation validates steps (condition = segment DSL or true/false, template governance at setup), condition steps branch on the evaluated expression
- `fact_provider.py` — catalog facts for studio/publish gate; price/stock/availability from one chosen variant (cheapest in-stock), plus variant_title/size/colour
- `audience.py` — marketing's one door to segments (member ids + journey condition DSL)
- `producer.py` — brain draft -> studio spec producer (idempotent)
- `media_models.py` / `media_probe.py` / `media_service.py` / `readiness.py` — product-image measurement + marketing readiness, behind MARKETING_MEDIA_READINESS (default off)
- `models/` — ORM (`models/orm.py`) + pinned model adapters, flags OFF
- `publishing/` — governed Publish Gate (see `publishing/README.md`); `publishing/platform_specs.py` is the one Instagram/Facebook format table (feed/carousel/story limits) shared by spec compile + gate
- `studio/` — Content Spec + deterministic compiler (carousel slides in author order, story 9:16 no caption, caption assembled in author order)
- `catalog_event_consumer.py` + `opportunities.py` — debounced catalog-event batching, coalesced opportunities (price/stock/offer/season), readiness gate, weekly cap + deferred inventory, approval invalidation
- `chat_control.py` — deep marketing chat (screen/element context, provenance, spec patch, requests, decision/confirmation cards) + assistant Control API (read/request/propose; R4 screen-only; UNKNOWN asks status). One surface for marketing chat and the main assistant (chat + voice via `ai/marketing_control_tool.py`)
- `chat_threads.py` — marketing conversations/recents/search/archive/rename + idempotent free-text sends with bounded history to the brain (migration fe2026121402); separate threads/brain/boundary from the sales assistant, same workspace gate (plan + apparel + shadow)
- `workspace_service.py` / `workspace_models.py` / `routers/workspace.py` — brand workspace, week plan (store timezone, idempotent build, per-item decisions), decisions, scheduling
- `screens_service.py` / `screens_models.py` / `routers/screens.py` — Library (search/filter/pagination), Brand Brain (constitution versions, golden set, feedback ledger), Insights (date/channel/campaign filters, experiments, trust ledger, cost per accepted post, unmeasured platform metrics stay null), Accounts (channels with publish capability factored through mode+gate, revocable assistant grants, A0-A3 step-up autonomy), full approval preview; migration fe2026121213, flags OFF
- `page_read_models.py` — independent Brand Marketing page reads: scheduling calendar/list (range/channel/status, awaiting-schedule, conflicts, store timezone, shadow planned-not-scheduled), campaigns as read-only week-plan grouping + ungrouped content, channels/tools (facebook/instagram formats + honest tool states), settings read (inert autonomy, grants). Reads only; apparel/plan/flag gated at the router
- `capabilities.py` — the one assistant/chat capability source (allowed/forbidden/grantable sets) imported by `workspace_service.py`, `chat_control.py`, and the grants screen
- `router.py`
- `routers/`
- `schemas.py`
- `service.py`

## HTTP

68 endpoints under `/api/v1` (campaigns/blast preview+start, journeys incl. creation, touchpoints/leads/conversions, media/readiness flag-gated off by default, brand workspace/screens, analytics). Route prefixes: `/marketing`, `/campaigns`, `/journeys`, `/analytics`. Registered in `app/main.py`; the whole router is workspace-gated on `growth.marketing`, writes need `marketing:write`.

## Tables

- `ad_sets`
- `ads`
- `attributions`
- `campaign_runs`
- `campaigns`
- `conversions`
- `journey_runs`
- `journeys`
- `leads`
- `marketing_library_assets`
- `marketing_brand_constitutions`
- `marketing_feedback_events`
- `marketing_experiments`
- `marketing_cost_events`
- `marketing_assistant_grants`
- `marketing_media_metadata`
- `marketing_publish_events`
- `marketing_publish_records`
- `marketing_brand_profiles`
- `marketing_catalog_batch_events`
- `marketing_catalog_batches`
- `marketing_chat_messages`
- `marketing_chat_threads`
- `marketing_control_events`
- `marketing_plan_items`
- `marketing_studio_approvals`
- `marketing_studio_artifacts`
- `marketing_studio_revisions`
- `marketing_studio_specs`
- `marketing_week_plans`
- `touchpoints`

## Depends on

Other modules imported from here: `ai`, `analytics`, `billing`, `catalog`, `conversations`, `customers`, `effects`, `identity`, `orders`, `platform`, `segments`.
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

- Business rules live in the service layer. Routers parse and authorise, then call a service.
- Services `flush()` and never `commit()`; the caller owns the transaction.
- Every tenant table has row-level security. Bind the tenant before touching data.
- Emit events through the outbox in the same transaction as the change.
- Tests for this module are in `backend/tests/` (search for `marketing` in the file names and imports).

_The sections above are derived from the code; if you change the structure, update them._
