# Documentation index / فهرس الوثائق

Start here. Files are grouped by what they are for, not by when they were written.
**Status** says whether a file describes the system as it is (`live`), a decision record that
still binds (`decision`), or a snapshot of a moment that has passed (`history`).

> **Never put a credential in this folder.** The repository is public.
> `backend/tests/test_no_committed_secrets.py` fails CI if one is committed.
> Tokens and keys live in Railway variables / the secret store only.

## 1. Read first

| File | What it is | Status |
|---|---|---|
| [../AGENTS.md](../AGENTS.md) | Start here: map of the repository, the rules, how to run it. Also read [../backend/AGENTS.md](../backend/AGENTS.md) for backend work. | live |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The canonical architecture. | live |
| [ARCHITECTURE_MAP.md](ARCHITECTURE_MAP.md) | Module-by-module map (Arabic/English). | live |
| [AGENT_BRIEF.md](AGENT_BRIEF.md) | Rules for anyone (human or AI) changing the code. | live |
| [RUNBOOK.md](RUNBOOK.md) | Operating the system in production. | live |

## 2. Decisions (ADRs): two numbering systems

`ADR-013` alone names **two different documents**. Always use the prefix.
[ADRS.md](ADRS.md) is the single index for both.

| Folder | Cite as | Contents |
|---|---|---|
| [adr/](adr/) | `SPEC ADR-0NN` | The baseline ADRs bundled with the spec (001 to 041). |
| [adrs/](adrs/) | `ADR-0NN` / `D16` | This project's own decision records, one file per decision. |

## 3. Product areas

| Area | Files |
|---|---|
| Channels (WhatsApp, Instagram, Messenger, Telegram, web chat) | [CHANNELS.md](CHANNELS.md), [META_SETUP.md](META_SETUP.md), [META_CHANNELS_REVIEW.md](META_CHANNELS_REVIEW.md), [facebook-parity.md](facebook-parity.md), [MESSENGER_API_INVENTORY.md](MESSENGER_API_INVENTORY.md), [channels/](channels/), [channels/facebook-scopes.md](channels/facebook-scopes.md), [channels/page-activity.md](channels/page-activity.md), [channels/messenger-profile.md](channels/messenger-profile.md), [channels/messenger-policy-and-labels.md](channels/messenger-policy-and-labels.md), [channels/facebook-page-fields.md](channels/facebook-page-fields.md), [channels/instagram-insights.md](channels/instagram-insights.md), [channels/whatsapp-coexistence.md](channels/whatsapp-coexistence.md), [channels/whatsapp-coexistence-limits.md](channels/whatsapp-coexistence-limits.md), [channels/whatsapp-flows.md](channels/whatsapp-flows.md), [channels/whatsapp-structured-payloads.md](channels/whatsapp-structured-payloads.md), [channels/whatsapp-gated-features.md](channels/whatsapp-gated-features.md), [channels/linking-layer.md](channels/linking-layer.md), [channels/reconciliation.md](channels/reconciliation.md) |
| Cashier / POS | [POS_IMPLEMENTATION_PLAN.md](POS_IMPLEMENTATION_PLAN.md), [POS_EXPANSION_PLAN.md](POS_EXPANSION_PLAN.md), [POS_ERPNEXT_STUDY.md](POS_ERPNEXT_STUDY.md), [COMMERCE_CORE_ARCHITECTURE.md](COMMERCE_CORE_ARCHITECTURE.md), [EGYPT_PAYMENT_CASH_DESIGN.md](EGYPT_PAYMENT_CASH_DESIGN.md) (proposal: payment, drawer and shop profiles for Egypt), [CUSTOMERS_PAGE_100.md](CUSTOMERS_PAGE_100.md) (customers page spec: profile-as-account, installments, segments, import/export) |
| Customer commerce (deposits, orders, payments) | [COMMERCE_FIT_REPORT.md](COMMERCE_FIT_REPORT.md) — Phase 0: what the commerce spec asks for vs what the code already owns, the real gaps, and the blocking decisions. |
| Customer AI agent | [design/](design/) (core design, M1 handoff, red team), [VOICE_LIVE_PROOF.md](VOICE_LIVE_PROOF.md) |
| Page control files | [pages/dashboard-home.md](pages/dashboard-home.md), [pages/customers.md](pages/customers.md), [pages/orders.md](pages/orders.md), [pages/inbox.md](pages/inbox.md) — approved scope, rules and current status per main surface; read before touching the page. The status line at the top wins over the history below it. |
| Design system | [design/page-archetypes.md](design/page-archetypes.md) (every routed page → its archetype, unrouted-page debt, baseline measurement) |
| Desktop app | [DESKTOP_ARCH_REVIEW.md](DESKTOP_ARCH_REVIEW.md), and `desktop/docs/` in the repo root |
| Inventory & Supply Chain | [INVENTORY_PROGRAM.md](INVENTORY_PROGRAM.md) |
| Settings (configuration control plane) | [settings/center-map.md](settings/center-map.md) (the 20-section navigation contract and its build status), [settings/master-specification.md](settings/master-specification.md), [settings/domain-specification.md](settings/domain-specification.md), [settings/registry-specification.md](settings/registry-specification.md) (auto-generated), [settings/database-api-specification.md](settings/database-api-specification.md), [settings/frontend-specification.md](settings/frontend-specification.md), [settings/runtime-testing-specification.md](settings/runtime-testing-specification.md), [settings/compliance-matrix.md](settings/compliance-matrix.md), [settings/rls-migration-proposal.md](settings/rls-migration-proposal.md) |

## 4. Operations and platform

| File | What it is | Status |
|---|---|---|
| [SUPABASE_RUNTIME.md](SUPABASE_RUNTIME.md) | What Supabase is responsible for at runtime. | live |
| [PRODUCT_SEARCH_CONTRACT.md](PRODUCT_SEARCH_CONTRACT.md) | One product-search contract for every surface: Exact Attribute Engine + BM25/RRF behind two closed flags, surface migration state, migration fe2026121211. | integrated, flags off |
| [PIPECAT_VOICE_WORKERS.md](PIPECAT_VOICE_WORKERS.md) | Pipecat live voice inside system-workers (Silero VAD + RNNoise, same assistant turn, Sawtak Arabi TTS): VOICE_RUNTIME=off\|gpt_live\|pipecat, resource contract, enabling/rollback. Default off. | integrated, flag off |
| [PP_OCR_WORKERS.md](PP_OCR_WORKERS.md) | PP-OCRv5 Arabic Mobile logical unit inside system-workers: resource contract, model fetch, enabling/rollback. Flag off. | live |
| [ACCOUNT_RECOVERY.md](ACCOUNT_RECOVERY.md) | Account-recovery email setup. | live |
| [RAILWAY_TOKEN_GUIDE.md](RAILWAY_TOKEN_GUIDE.md), [RAILWAY_ACCOUNT_TOKEN_GUIDE.md](RAILWAY_ACCOUNT_TOKEN_GUIDE.md) | How to call the Railway API. Describe the calls only; the token itself is never written down. | live |
| [platform-reviews/](platform-reviews/) | Per-platform review notes (GitHub, Railway, Supabase, Vercel) and manual steps. | live |

## 5. Governance and audit

| File | What it is | Status |
|---|---|---|
| [COMPLIANCE_MATRIX.md](COMPLIANCE_MATRIX.md) | Spec sections mapped to code. | live |
| [PII_DATA_MAP.md](PII_DATA_MAP.md) | Personal-data lifecycle. | live |
| [RISK_REGISTER.md](RISK_REGISTER.md) | Known risks. | live |
| [GAP_REGISTER.md](GAP_REGISTER.md) | Full-system critique audit. | live |
| [SETTINGS_MASTER_SPECIFICATION.md](SETTINGS_MASTER_SPECIFICATION.md) | Every setting in FIHRIST: keys, types, defaults, scopes, enforcement status, and the roadmap from code to UI. | live |
| [settings/domain-specification.md](settings/domain-specification.md) | Settings domain architecture: scope hierarchy, types, sensitivity, apply modes, storage, read/write paths, change management, events. | live |
| [settings/registry-specification.md](settings/registry-specification.md) | Settings registry: every key with type, default, scopes, sensitivity, apply mode, bounds, allowed values, segments, and storage. | live |
| [settings/center-map.md](settings/center-map.md) | Settings Center information architecture: the 20 sections, the scope model, the page anatomy, and the build status per section. | live |
| [settings/frontend-specification.md](settings/frontend-specification.md) | Settings frontend: screen map, navigation by P1–P3, `/settings/effective` consumption, per-screen implementation status. | live |
| [settings/runtime-testing-specification.md](settings/runtime-testing-specification.md) | Settings runtime: workers, outbox, scheduler, settings→runtime wiring map, testing strategy, CI checks, run commands. | live |
| [settings/rls-migration-proposal.md](settings/rls-migration-proposal.md) | RLS migration proposal for platform & visitor tables (visitor_events, platform_announcements, dismissals, plan_prices, tax_rates). | proposal |
| [CONTRACT_AUDIT.md](CONTRACT_AUDIT.md) | "Defined, then bypassed" audit. | history |
| [ROADMAP_TO_90.md](ROADMAP_TO_90.md), [PATH_BREAKDOWN.md](PATH_BREAKDOWN.md) | Plan and work-package split. | history |

| [assistant-critical-review.md](assistant-critical-review.md) | Audit / simulation report snapshot. | history |
| [cashier-audit-gaps.md](cashier-audit-gaps.md) | Audit / simulation report snapshot. | history |
| [cashier-final-audit.md](cashier-final-audit.md) | Audit / simulation report snapshot. | history |
| [cashier-final-report.md](cashier-final-report.md) | Audit / simulation report snapshot. | history |
| [cashier-fixes.md](cashier-fixes.md) | Audit / simulation report snapshot. | history |
| [cashier-scenarios-run.md](cashier-scenarios-run.md) | Audit / simulation report snapshot. | history |
| [cashier-scenarios.md](cashier-scenarios.md) | Audit / simulation report snapshot. | history |
| [cashier-self-critique.md](cashier-self-critique.md) | Audit / simulation report snapshot. | history |
| [cashier-settings-matrix.md](cashier-settings-matrix.md) | Audit / simulation report snapshot. | history |
| [cashier-ui-review.md](cashier-ui-review.md) | Audit / simulation report snapshot. | history |
| [cashier-ux-live.md](cashier-ux-live.md) | Audit / simulation report snapshot. | history |
| [cashier-verify.md](cashier-verify.md) | Audit / simulation report snapshot. | history |
| [dashboard-taste-audit-2026-12-16.md](dashboard-taste-audit-2026-12-16.md) | Audit / simulation report snapshot. | history |
| [messages-fusha-report.md](messages-fusha-report.md) | Audit / simulation report snapshot. | history |
| [shop-sim-catalog.md](shop-sim-catalog.md) | Audit / simulation report snapshot. | history |
| [shop-sim-leftovers-report.md](shop-sim-leftovers-report.md) | Audit / simulation report snapshot. | history |
| [shop-sim-purchasing.md](shop-sim-purchasing.md) | Audit / simulation report snapshot. | history |
| [shop-sim-selling.md](shop-sim-selling.md) | Audit / simulation report snapshot. | history |
| [shop-simulation-deploy.md](shop-simulation-deploy.md) | Audit / simulation report snapshot. | history |
| [shop-simulation-report.md](shop-simulation-report.md) | Audit / simulation report snapshot. | history |
| [shop-simulation-scenarios.md](shop-simulation-scenarios.md) | Audit / simulation report snapshot. | history |

## 6. Status reports (snapshots)

Kept for context. They describe a moment, not the current system: [reports/](reports/).

## 7. Spec and archive

| Folder | Contents |
|---|---|
| [spec/](spec/) | The original architecture spec and its patches. |
| [archive/](archive/) | Superseded plans. Do not follow them; see [archive/README.md](archive/README.md). |
| [reviews/](reviews/) | Review notes from earlier waves. |
| [superpowers/](superpowers/) | Implementation plans. |
- [WhatsApp coexistence: the manual end-to-end check](channels/whatsapp-coexistence-manual-check.md) — the part fixtures cannot prove, with the expected result per step
- [WhatsApp coexistence: launch readiness](channels/whatsapp-coexistence-launch-readiness.md) — every report item, its commit and its evidence, and what still needs a real number
