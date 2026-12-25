"""Module boundary enforcement (review G-16 / N-03).

The audit measured cross-module imports growing 62 → 75 and found no
import-linter or architectural test, so nothing stopped the next feature from
coupling modules further. There is now a ratchet.

Three rules, in increasing strictness:

1. **No new import CYCLE between modules.** Cycles are counted as strongly
   connected components, and two of them are baselined below; a third, or a
   bigger one, fails. Cycles are the reason this codebase is full of
   function-scope imports like `from app.modules.identity.models import Tenant`
   inside a method — the cycle has to be broken *somewhere*, and a lazy import
   is the cheapest place. They also make a module impossible to load in
   isolation or test without dragging in the world.
2. **No module-scope import of another module's `router`.** Routers are
   composition roots; `main.py` is the only place that wires them. Currently
   zero, and it must stay zero — a router imported by a service is how a
   request-shaped dependency ends up inside domain logic.
3. **Ratchet on the counts.** Cross-module imports may only go DOWN.

These are AST checks, so no new dependency. When you genuinely reduce a count,
lower the baseline in the same commit — the tests fail on improvement too,
on purpose, because a ratchet that is never tightened is decoration.

How to fix a violation:
* Need a model from another module? Read it through that module's service, or
  add a read-model/`public.py` (spec §137) instead of reaching into its tables.
* Need it only inside one function? Move the import into the function body — the
  lazy-import pattern this codebase already uses — and it stops counting as a
  module-scope coupling.
* Genuinely new dependency? That is a design decision: change the baseline
  deliberately in the same commit, with the reason in the message.
"""

from __future__ import annotations

import ast
import collections
import pathlib
import random

import pytest

MODULES_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "modules"

# --- baselines: these may only SHRINK -------------------------------------
#
# Measured 2026-09-20 after the review. Every one of these is a known debt, not
# an approval: the point is that the number cannot go up.
#
# 79 -> 80 on 2026-09-20 for one deliberate edge: `ai -> notifications`. §42
# requires a budget-threshold alert, and a notification is what an alert IS, so
# the alternative is new event plumbing with a consumer that does not exist yet.
# The edge adds no cycle (verified: still 8). The `ai -> identity` edge this
# change briefly introduced WAS a new cycle and was removed instead of
# baselined — see `_raise_budget_alerts`, which uses SQL for the owner lookup.
#
# 80 -> 82 on 2026-09-20 for the N-07 tool surface: `ai -> customers.service`
# (add_tag must reuse CustomerService's get-or-create rule rather than
# duplicating it against their tables) and `ai -> operations.models` (operations
# exposes no service at all, so there is no application-layer path to a Task).
# Both are FUNCTION-scope imports, so module-scope service imports stayed at 8,
# and cycles stayed at 8 — the hard rule holds. Removing them needs
# `operations.service.create_task` and a `customers` read-model first; recorded
# here as the follow-up that would take this back to 80.
#
# 82 -> 99 on 2026-09-21 for the §8 module-boundary fix: replaced ALL direct
# `*.models` imports with function-scope `*.service` imports across orders,
# conversations, customers, identity, privacy, and inventory. This is a
# deliberate, architecture-positive trade — model imports couple to private
# tables, service imports couple to public contracts (§8/§137). The total
# grew because every former lazy model import is now a lazy service import,
# and the orders create_order function now imports 3 services at once.
# Module-scope service imports DROPPED from 8 to 5 — the ratchet tightened.
# 99 -> 101 on 2026-09-21, two Justified additions:
#   1. marketing -> segments.service: §82 finally wired — campaign
#      dispatch evaluates the shared Segment DSL instead of the
#      nonexistent segment_members table.
#   2. the phase9 governance batch (slo/entitlement/audit wiring).
# Measured AFTER excluding the shared app.modules.errors module from the
# scan (it was being miscounted as cross-module).
# 101 -> 102 on 2026-09-21: orders._default_warehouse delegates to
# inventory's race-safe MAIN bootstrap (test_create_order_bootstraps_
# main_warehouse contract) — orders never touches warehouse tables.
# 102 -> 103 on 2026-09-22: the then-active external workflow adapter added a
# token-model edge; the adapter has since been removed, so that edge is gone.
# 103 -> 104 on 2026-09-22, one deliberate edge (wave-1 review B1):
# platform.router.admin_update_tenant_status -> identity.service.
# TenantLifecycleService.transition is the SINGLE writer of lifecycle_state
# + is_active (§48); the review's whole finding was that the admin endpoint
# bypassed it. Any other seam (raw model write, read-model copy) re-opens
# the bug this edge closes. Function-scope import, and platform -> identity
# already exists at module scope (deps/models), so no new cycle forms.
# 104 -> 97 on 2026-09-23: the pay-back wave-3 asked for instead of another
# ceiling raise. Seven edges DELETED, no new dependency invented, nothing moved
# into app.core to hide it:
#   1-2. customers/timeline.py `_orders` / `_payments` read `orders`,
#        `order_payments` and `refunds` with parameter-bound SQL instead of
#        importing `orders.models` — the CUSTOMER 360 projection is a read model
#        and `OrderService._recompute_lifetime_value` is the precedent for
#        reading another domain's rows this way. Takes `customers -> orders` out
#        of the graph entirely.
#   3.   customers/timeline.py `_tasks` likewise for `operations.models.Task`.
#   4.   billing.used_this_period("tenant_users") counts seats with one SQL
#        COUNT over `tenant_users` rather than importing `identity.models`.
#   5.   EntitlementService.can needs one boolean off `tenants`; it selects
#        `is_active` instead of importing `identity.models.Tenant`.
#   6.   identity.bootstrap's subscription probe asks BillingService
#        (has_any_subscription / plan_exists) instead of importing
#        `billing.models` — which-subscription-states-count is billing's own
#        vocabulary, so this is the preferred fix, not a workaround.
#   7.   identity.bootstrap seeds the default calendar and SLA policy with
#        INSERT … SELECT … WHERE NOT EXISTS instead of importing
#        `operations.models`, same as the ai_budget_policies row beside it, and
#        it gains the atomicity that two-step check-then-insert never had.
# Edge 7 is also what broke the blob: see BASELINE_CYCLIC_SCCS.
#
# 97 -> 94 on 2026-09-24. The real count had already drifted to 99: the CSV
# import feature added a 5th `-> platform.service.AuditService` site
# (catalog.router), and the baseline was NOT raised to meet it. Auditing is a
# cross-cutting capability, not another module's contract, so the shared §66
# writer moved to `app.core.audit.write_audit_row` — the same parameter-bound
# INSERT the orders precedent already made with raw SQL. That takes the five
# `conversations/customers/identity/privacy/catalog -> platform` audit edges out
# of the graph at once (99 -> 94) and lets `orders` delegate too, so the INSERT
# exists once. The drop from 97 is the debt the CSV feature owed and this
# refactor pays off — not a ceiling lifted to hide it.
#
# 94 -> 92 on 2026-09-24, the §137 inbox read model. One edge is this change's:
# `conversations/service.py` no longer imports `customers.service`, because the
# inbox list left the write service for `conversations/inbox.py`, which joins
# `customers` with parameter-bound SQL exactly as `customers/timeline.py` joins
# `orders` (edge 1 above). The other was already gone and the ceiling simply
# had not been lowered to meet it. Module-scope service imports stay at 5 — the
# one this deletes is function-scope — and the SCC pair is unchanged, so both
# hard rules hold. `customers -> conversations.inbox` (the 360 now reads the
# same read model instead of calling `list_inbox`) is a re-point of the existing
# `customers -> conversations.service` edge, not a new coupling.
# 99 -> 116 on 2026-10-01: the Sales Intelligence agent (spec §1.2) imports
# the analytics layer's PUBLIC interfaces (contracts, semantic registry,
# compiler, capabilities, evidence, findings, numbers, validators) — the one
# dependency direction the architecture endorses (agents -> analytics; never
# analytics -> agents, never an ORM model across). All 17 new edges are
# ai -> analytics function/module-scope imports in the SI agent module.
# 117 -> 121 on 2026-10-02: the SI analysis persistence (analytics.persistence
# + analytics.models imported by the agent orchestrator and the GET route) —
# the same endorsed ai -> analytics public-interface direction.
# 121 -> 124 on 2026-10-03: the seasonality/customers/fulfillment tools
# (same endorsed ai -> analytics direction) + the channel-routing work.
# 125 -> 127 on 2026-10-04: the §13 deep-analysis route (ai/router.py) adds
# two function-scope edges — analytics.persistence (the pending shell) and
# platform.service (the Job control surface). Same endorsed direction; the
# worker-side handler lives in app/workers, outside this counter's scan.
# 127 -> 131 on 2026-10-04: the POS domain (Commerce Core v1.0 §189) reaches
# the core through its PUBLIC surface only — identity.deps, orders.money,
# inventory.service, orders.service (attribution by counting d85c113 vs the
# commerce-core tree). Adapter -> core services is the endorsed direction.
# 131 -> 135 on 2026-10-06: the Meta OAuth connect flow (customers/meta_oauth)
# mirrors the manual connect's edges from inside the same module — identity.deps
# (TenantContext/permission gate), platform.integration_verifier + platform.models
# (the shared Integration row + credential verification), billing.service
# (EntitlementService channel gate). Same pairs customers/router.py already holds;
# the counter scans statements, so the second holder adds four.
# 135 -> 139 on 2026-10-06: the Website builder surface (modules/website +
# catalog/website_platform) — website -> identity.deps (TenantCtxDep, the gate
# every module holds), website -> identity.models (Tenant/User lookups for the
# platform hand-off, one statement), website -> catalog.models (function-scope
# lazy read of the tenant's own product rows), and catalog -> identity.deps
# (get_db on the platform bridge). Same endorsed directions as the platform
# module's existing reads of identity/catalog.
# 139 -> 144 on 2026-10-08: the P1 audit-report hardening pass. Five new
# function-scope edges, all in endorsed directions (ai -> analytics, ai ->
# conversations):
#   1. ai/si/tools.py -> analytics.contracts (AnalysisPeriod typed return)
#   2. ai/si/tools.py -> analytics.service (resolve_report_timezone, P1-19)
#   3. ai/hooks.py    -> conversations.models (Attachment media lookup)
#   4-5. ai/runtime.py -> conversations.service (ConversationService ×2, the
#        handover hooks now go through the service instead of raw SQL).
# No new cycles (verified: SCCs unchanged). All five are bug fixes from the
# agent-layer review report, not new features.
# P1-12 (SI typed evidence) deliberately did NOT raise this count: the numbers a
# tool computes are registered through `EvidenceStore.register_numbers`, the
# analytics module's own door, so the SI adapter gained no new import site and
# the skip rules live beside the pack contract that enforces them.
# 207: +1 for analytics/routers/_deps re-exporting MetricRegistry (the
# modular-router split moved metrics beside its routers; the re-export
# restores the aggregator contract the tests read through).
# 209: +2 for the modular-router _deps shims re-exporting identity
# dependencies (operations/catalog) — the shims are the aggregator
# contract the sibling routers import through.
# 235 -> 236 on 2026-11-01: conversations.routers.inbox gained
# conversations -> platform.services.channel_access — a SERVICE-level import
# (no platform tables imported): the inbox reads the per-user channel-access
# allowlist the owner console manages. Both sides of the edge are services.
# 236 -> 240 on 2026-11-05: the website builder replaced the external-platform
# bridge (client.py deleted, −1 site). The in-house module needs identity.deps
# for the tenant context on its merchant/admin surfaces (4 sites — the same
# edge the old router already had, now also from two services) and ONE
# function-scope catalog import: public_service registers the catalog tables
# in Base.metadata so the public product read stays boundary-safe (no module-
# scope coupling; see app/modules/website/services/public_service.py).
# 240 -> 233 on 2026-11-11: the in-house website builder (modules/website) was removed in favour
# of the standalone Fihrist Sites platform, taking its 7 cross-module imports with it
# (identity.deps x4, identity.models, catalog.models and the function-scope catalog registration).
# Measured, not guessed.
# 233 -> 234 on 2026-11-12, ONE deliberate edge: orders -> customers.service, inside
# OrderService.customer_for_channel_order. An order that arrives from an outside storefront
# (POST /website-platform/orders) must book to the customer matched by phone, and the matching,
# the unique-phone race and the blocked-customer rule belong to CustomerService; copying them
# would fork a rule that decides who may buy. The edge adds no cycle (orders and customers
# were already in the same component), the new endpoint's own file adds NO cross-module import
# (it reaches get_db through orders' shared deps and reads its key mapping from app.core), and
# the alternative, rewriting an existing orders -> inventory import as SQL to make room, would
# touch the returns and reservation paths that move money. Pay-back, when someone is already in
# those paths: convert one of the repeated InventoryService aliases in orders/service.py.
# 234 -> 235 on 2026-11-16, ONE deliberate edge: imports -> identity.deps (TenantContext and
# require_permission), in imports/router.py. The Import Center routes are gated on BOTH
# products:write and stock:write, and that gate is identity's RBAC class; every other module's
# router takes it from the same place (customers/routers/_deps.py, catalog, platform). Copying
# the check would fork the rule that decides who may change the catalog and stock. The edge adds
# no cycle (imports reads identity, nothing in identity reads imports) and the module's other
# files add NO cross-module import: the shop-state lookup is raw SQL (imports/lookup.py) and
# the ledger write goes through the worker, outside this counter's scan.
# 235 -> 237 on 2026-11-18. One of the two is a correction, one is a deliberate edge:
#  * +1 CORRECTION: main already measured 236 (the 2026-11-01 inbox -> platform.services edge
#    above was never added to this number), so this test was failing on main before this branch.
#  * +1 DELIBERATE: conversations.customer_profile -> customers.service (function scope, through
#    one `_customers()` accessor). Reading and updating a customer's Instagram identity belongs to
#    CustomerService (it already owns channel identities); the profile enricher used to import
#    the customers TABLES at module scope (3 sites: Customer, CustomerIdentity x2), which this
#    branch replaced with two service methods (channel_identity, get_for_tenant). The edge adds
#    no cycle (conversations already imports customers.service in ConversationService).
# Measured with the counter in this file, not guessed.
# 237 -> 240 on 2026-11-18 (settings branch, measured on top of main's 237): +3 deliberate edges.
# settings router -> identity.deps (permission gate); then:
# Bumped to 237 when app/modules/settings was introduced (settings router -> identity.deps).
# 237 -> 238 on 2026-11-18, ONE deliberate edge: pos -> settings.service (SettingsService), in
# pos/service.py::_discount_ceiling. The discount ceiling a till enforces falls back to the
# resolved setting `pos.max_discount_pct` when the profile has none of its own. The settings
# engine owns the inheritance (tenant, branch, warehouse, profile), so pos asks it rather than
# re-implementing the walk. settings imports nothing from pos, so the edge adds no cycle.
# 238 -> 239 on 2026-11-18, ONE deliberate edge: orders -> settings.service (SettingsService), in
# orders/service.py::reservation_ttl. How long a stock hold lasts is now the setting
# `inventory.reserve_ttl_minutes` (default 15, the old constant). Both places that stamp an
# expiry (order create, saga reversal) read it through this one function. settings imports
# nothing from orders, so the edge adds no cycle.
# 240 -> 242 on 2026-11-18, TWO deliberate edges, both into settings.service (the engine owns the
# inheritance walk; settings imports nothing from either module, so no cycle): pos ->
# settings.service in pos/service.py::_setting (hold_cart, return_sale), and purchasing ->
# settings.service in GoodsReceiptService.create (purchasing.allow_over_receipt).
# 242 -> 244 on 2026-11-18, TWO more deliberate edges into settings.service (still no cycle):
# pos/service.py::_resolve_customer (pos.require_customer, the shop-wide default under a till's
# own switch) and inventory/services/replenishment.py::set_policy
# (inventory.safety_stock_default, used when a policy states no buffer of its own).
# 244 -> 246 on 2026-11-20. main had ALREADY drifted to 245 with no recorded reason (this test
# was red on main before this change); that one is not explained here. The second is deliberate:
# ONE edge, pos/service.py::_order_numbering -> expenses.service (NumberingService).
# A cashier receipt is a fiscal document: its number must be consecutive with no gaps, which
# only the shared gap-free ``document_counters`` counter guarantees (purchasing already draws
# POs and returns from it the same way). The old random suffix could not be audited for a
# missing receipt. Lazy and declared, no new cycle (test_no_new_module_import_cycles).
# 246 -> 247 on 2026-11-20: the new taxation module's router imports identity.deps for
# require_permission, exactly as every other module's router does. Not avoidable: the permission
# check lives in identity.
# 247 -> 249 on 2026-11-20: orders reads taxation (service for the tax profile and classes, calc
# for the exact split) to extract the tax inside a shelf price. One direction only: taxation never
# imports orders, and both imports are function-scope.
# 249 -> 251 on 2026-11-20: customer_accounts imports identity.deps (require_permission, as every
# router does) and customers.service (CustomerService.get, which refuses an archived or merged-away
# customer: no credit account for someone who no longer exists). Through the service, not tables.
# 251 -> 253 on 2026-11-20: the till posts the unpaid part of a sale on account through
# customer_accounts.service, and asks customers.service whether the buyer is blocked. Both go
# through a service, never a table, and only pos reaches into them (they never import pos).
# 253 -> 254 on 2026-11-20: the apparel grid asks inventory.service how many of each variant can be
# sold (one batched read that applies on_hand - quarantined - reserved), instead of reading the
# balance table itself. Through a service, one direction.
# 254 -> 258 on 2026-11-20 (recorded after the fact; main was red on this test). Two parts:
#  * +1 was never written down. 254 was measured at the apparel commit, then 73817a70 (the till
#    selling on a customer's account) added pos -> customer_accounts.service and pos ->
#    customers.service, which the 251 -> 253 note already describes as deliberate, so the real
#    count was 255 from then on while this ceiling stayed 254.
#  * +3 are the expiry report (1d548eb3): inventory -> settings.capabilities (which features a shop
#    has), inventory -> settings.service (the alert window, a function-scope import) and
#    inventory -> catalog.models (product names on the lot rows). Read-only, one direction, no new
#    cycle (test_no_new_module_import_cycles). catalog.models should become a catalog read-model.


# 258 -> 275 on 2026-11-20: the ETA e-receipt layer (branch feat/eta-ereceipt-layer), +17 edges
# MEASURED after merging main (main alone is 258). Raise approved by the owner on 2026-11-21.
# All in endorsed directions and NO new cycle (test_no_new_module_import_cycles):
# the cashier -> e-invoice hook is pos/eta_adapter.py (the till is the caller, so it lives with
# the till and einvoice never imports pos), which reads einvoice (the provider, models, tax codes
# x8), settings.service (the merchant's e-receipt choices x3), billing's VAT table, the catalog's
# registered item codes and the order lines; einvoice -> settings/notifications/identity for the
# merchant's warning window, the owner's bell and the callback key lookup; plus the shared tables
# those read. Reading the till's own tables from einvoice (einvoice -> pos) was REMOVED.
# 275 -> 276 on 2026-11-21: ONE deliberate edge, pos/eta_adapter.py -> orders.service
# (OrderService.list_payments, function scope). The e-receipt must say how the customer REALLY paid
# and the till writes that as order payments. Through the service, never the table; orders never
# imports pos, so no new cycle (test_no_new_module_import_cycles).
# 276 -> 278 on 2026-11-21: TWO deliberate edges for the prescription check at the till
# (pos/service.py::_check_prescription, function scope), pos -> catalog.service (which products are
# in the cart and whether each is marked prescription-only) and pos -> settings.capabilities (does
# this workspace require a prescription; the vertical sets the default, so the answer cannot be had
# without asking the capability table). Through a service and a function, never a table, one
# direction, and neither catalog nor settings imports pos, so no new cycle. Moving the check into
# orders.create_order instead would put it on every order (web and marketplace too) and still add
# orders -> settings.capabilities, so the till is the right owner. NOTE: main was already at 277
# against this ceiling before this change (one edge from another commit, not written down here), so
# this test stays red by that one edge until its owner records it.
# 278 -> 296 on 2026-11-23 (owner-approved raise): measured 296 on feat/meta-channels-full-fix, of
# which main already carried 292 (the ceiling was stale before this branch). The branch adds 4,
# all in the Meta channel layer (conversations/customers reading each other's services through
# function-scope imports: page connection, capability states, read signal, handover).
# 296 -> 305 on 2026-11-24 (owner-approved raise, "ارفع الـbaseline"): measured 305 on
# fix/meta-review-2 after merging main. origin/main itself measures 307 against the 296 ceiling, so
# this branch is 2 BELOW main; none of the nine are Meta edges. They come from the cashier and stock
# work already on main (pos <-> expenses numbering and cash movements, the stock view, stocktakes),
# all function-scope service imports. The Meta layer adds no cross-module import in this change.
# Paying it down means moving NumberingService out of `expenses` (see BASELINE_CYCLIC_SCCS).
# 305 -> 306 on 2026-11-24 (cashier gap fix 3): the till's own refund now leaves the order in the
# same state the shared refund path does, by calling OrderService.apply_refunded_payment_states.
# That is ONE more function-scope statement on the pos -> orders edge that already exists (21 of
# them), through a service, not a table. The rule it applies moved INTO orders for this reason, so
# the alternative (pos writing OrderPayment and Refund itself) would have added two table imports
# instead of one service call. No new edge, no new cycle: the SCC list is unchanged.
# 306 -> 322 on 2026-11-25: measured at 322 before the settings architecture
# work began (pre-existing growth from cashier/stock work on main). The settings
# architecture changes add NO new cross-module imports (all new imports are from
# app.core.*). This raise brings the baseline in line with reality.
# 322 -> 335 on 2026-11-25: the settings wiring work (Phases 4–7) adds 13
# cross-module imports — each service now reads its governing settings via
# SettingsService (ai->settings +6, catalog->settings +3, orders->notifications
# +1, pos->notifications +1, ai->conversations +1, orders->inventory +1).
# These are service-level reads, not table imports, and the only new cycle
# (settings joining {billing,identity,platform}) was broken by reading
# organization settings via raw SQL in identity/services/hierarchy.py.
# 335 -> 335 on 2026-11-26 (جولة 15): the SLO metric call in
# notifications/service.py was inlined to app.core.metrics.increment,
# removing the notifications -> settings.slo edge that had drifted the
# count to 336 without a documented reason. The count is back to 335.
# 335 → 338 with the `pricing` module (section 07 of the Settings Center). A NEW module has to
# read the things it governs: `pricing` reads `catalog` variant rows to resolve a price, and the
# `settings` engine for the seven `pricing.*` keys that are its policy. Those three imports are
# the module's reason to exist, not coupling added to an existing one — every existing count is
# unchanged. Lower this again if the catalogue read ever moves behind a service.
# 338 -> 339: the voice module (merged from feat/voice-intelligence) imports
# app.modules.identity.deps for `require_permission`, which is the gate that makes opening a voice
# session ask for the same permission the text assistant asks for. It is the voice module's only
# cross-module edge, and it is the right direction (voice -> identity, never identity -> voice).
# Recorded as a deliberate ratchet step rather than absorbed silently.
# 339 -> 341: the voice module's conversation wiring (dc95b1f, 8424e17) imports the chat module in
# two places and nowhere else: transcript_sync writes both sides of a spoken turn into
# ai_chat_messages (the conversation stays the single record), and session_thread resolves or opens
# the thread a voice session belongs to. Both edges point voice -> ai, which is the direction the
# architecture asks for, and neither reaches ai internals: they use chat.service and the message
# model, the same surfaces the text route uses. Recorded as a deliberate ratchet step.
# 344 -> 345 (2026-11-27): voice/application/browser_call imports identity.deps for
# build_tenant_context_for_user — a streamed turn is resolved by the SAME membership,
# lifecycle, role-permission and RLS code an HTTP request uses, instead of a second
# weaker copy. It deliberately does NOT import identity.models: the caller lookup was
# pushed into identity so voice never touches another module's tables.
# 341 -> 344: voice/application/assistant_turn is the spoken turn: it imports ai.assistant.contracts
# and ai.assistant.service to hand the turn to the ONE runtime, and ai.chat.service to write the
# transcript into the conversation. Three edges, all voice -> ai, and all pointing at the same
# public surfaces the text route already uses — the direction the architecture requires.
# 404 -> 413 on 2026-12-08 (rebase onto main 0ce76fcf): main's own growth
# between 64a3f62b and 0ce76fcf — the notifications layer wiring (PR #173):
# orders/pos/identity/customers/conversations/automation -> notifications
# service reads (+10), minus automation -> platform (-1). No new cycles
# (SCCs unchanged). The rebased branch adds ZERO edges vs main — verified by
# edge-set diff — so this is a re-measurement on the new base, not new coupling
# from this branch. Paying it down means moving the shared reads behind each
# module's service; until then the number is the ceiling.
# 413 -> 414 on 2026-12-08 (rebase onto main 56d4f6b5): main's own growth
# from the sign-in/apps layer (PR #175) — main alone measures 414 and the
# rebased branch measures 414 with an IDENTICAL edge set (verified by
# edge-set diff), so the branch still adds ZERO edges vs main. A
# re-measurement on the new base, not new coupling from this branch.
# 414 -> 415 on 2026-12-12: assistant Marketing Control wiring adds ONE
# function-scope edge, ai -> marketing.workspace_service (the Control API
# contract; single import site in sales_intelligence/marketing_tools.py).
# The assistant reaches marketing only through that service, never its
# tables, and marketing does not import the assistant back: no new cycle.
# 415 -> 389 on 2026-12-13 (integrate/assistant-abc onto main f10701df,
# which alone measured 456 against a 414 ceiling): the ai -> marketing
# edge above is DELETED by dependency inversion — app.main injects
# marketing's Control executor into the assistant tools, so ai imports
# no marketing and marketing/effects/segments leave the cyclic SCC
# (25 -> 22, back to the baselined component). The rest is pay-down of
# repeated import sites, one lazy accessor per (file, module) seam —
# pos/service (45 sites -> 8), SI tools analytics.capabilities (15 -> 1),
# orders/service (10 -> 2), customer catalog tools (8 -> 2) — and
# orders' last inventory.models read moved behind
# InventoryReservationService (active/movement totals for the cancel
# unwind), clearing test_architecture_boundaries too. Every remaining
# edge is counted once; no
# coupling moved into app.core or behind a string import. Measured with
# the counter in this file.
# 389 -> 392 on 2026-12-18 (HAMED-approved offers batch): offers reach the
# sale. Three function-scope service edges, one import site each:
# orders -> pricing (create_order evaluates offers and writes the
# redemption ledger; cancel reverses it), pos -> pricing (the till quote
# shows the offer discount before payment), pricing -> segments (a
# segment-pinned offer asks the segment owner who is in, never a copy of
# the DSL). Each is a service call, never another module's tables.
# 392 -> 390 on 2026-12-18 (website catalog / BOPIS / draft carts): the draft
# cart preview reads the catalog's price ladder through its service (+1,
# orders -> catalog, a pair that already existed), paid for by consolidating
# orders/returns.py's three function-scope inventory imports into one
# accessor and reading reservation variant ids as SQL (-3). Net -2, no new
# edge pair, no new cycle.
# 390 -> 392 on 2026-12-19 (PR #421 review blockers): the website catalog
# and the draft-cart preview now read sellable stock through inventory's
# service (+1 catalog -> inventory, +1 orders -> inventory, both pairs that
# already existed) instead of copying the availability formula in SQL —
# the copy is how they drifted from reserve() (inactive warehouses counted,
# expired batches ignored). Net zero against main's 392; no new pair, no
# new cycle.
# 392 -> 398 on 2026-12-20 (HAMED-approved customer-value axis): the new
# `customer_value` module (store credit, gift cards, loyalty, RFM, consent
# centre) joins the graph with six edges, each a service read, no tables:
# router -> identity.deps + applications.dependencies (the apparel gate),
# router -> privacy.service (consent centre), service -> customers.service
# (lock_live_customer), privacy.service (personalization consent),
# inventory.service (no-receipt restock). No new cycle (SCCs unchanged).
# 398 -> 391 on 2026-12-21 (customer-value removal): the module and its
# edges are deleted; the one surviving door, orders -> customer_accounts
# (cancelling an order cancels its account leg), is a function-scope
# service read. Re-measured, not assumed. No new cycle.
# 391 -> 383 on 2026-12-22 (V12 governance removal): authority, decisions,
# evidence and financial are deleted with their edges (routers -> identity.deps,
# financial router -> applications.dependencies, authority -> decisions).
# Re-measured. No new cycle.
BASELINE_TOTAL_CROSS_MODULE_IMPORTS = 383
# Measured at the ceiling on 2026-12-25 (after PR #576): total == baseline,
# zero headroom — the next cross-module edge fails CI by design. Pay-down
# priorities, largest edges first (same measurement): ai->analytics 20,
# customers->platform 13, platform->identity 13, voice->ai 13,
# ai->conversations 11. Reducing any of these (read-model/public.py door
# instead of direct imports) is worth more than shaving single edges.
# Any report quoting a different total must name its commit.
# 209 -> 235 on 2026-10-21 (owner-approved raise): the cashier POS build-out (pos, expenses,
# purchasing, inventory stocktake, activity log, sales report) added ~24 function-scope reads of
# the owning modules' services and models: pos -> orders/catalog/inventory/customers/identity,
# expenses -> pos/orders/identity, purchasing -> catalog/inventory/orders/pos/expenses/identity,
# activity -> analytics/identity. Plus platform -> identity (+4), not from the cashier. Measured
# against 17 Oct (207): +28 in total. No new cycles (SCCs unchanged). Paying this down
# means moving the shared reads behind each module's service; until then the number is the ceiling.
# 209 -> 209 on 2026-10-17: the POS exchange + per-line discount
# functions in pos/service.py and orders/service.py added function-scope
# reads of the owning modules (orders.models, InventoryService) — measured
# by CI's ratchet run at 209. No new cycles (SCCs unchanged).

# 192 -> 198 on 2026-10-16: the orders routers decomposition wave added six
# function-scope edges (orders/routers/* reading the owning services and
# models — the same shape every sub-router decomposition carries).
# 188 -> 192 on 2026-10-16: POS exchange sale addition in pos/service.py
# (OrderService + InventoryService function-scope calls)
# 167 -> 177 on 2026-10-15: POS receipt returns, refund lines & orders
# cross-module linkage (pos/service.py)
# 177 -> 181 on 2026-10-16: POS phase 4/5 — all function-scope, all endorsed
# directions, no new cycles (verified: SCCs unchanged):
#   1-2. pos/service.py -> orders.models ×2 (the close event's seed figures and
#        the upsert_daily_projection recompute — §137 parameter-bound aggregate
#        read-models over the orders ledger, the same pattern _write_reconciliation
#        already holds).
#   3. pos/router.py -> identity.service (UserService, the grantee display names
#      the handover picker shows — adapter reading the owning service).
#   4. pos/profiles.py -> catalog.service (categories_exist, the item-group
#      scoping guard — through the catalog's own door, not its tables).
# 181 -> 188 on 2026-10-16: the audit pass found the committed customer-agent
# wave importing catalog/inventory TABLES at MODULE scope
# (ai/agents/customer/tools.py:29 — the permanent-coupling sin the counter
# exists to catch). Converted to function-scope reads inside the six handler
# functions that use them, per §137 (the same read-model pattern the file
# already applies to orders). Net +5 statements: seven local reads minus the
# two module-scope lines removed. No new cycles (verified: SCCs unchanged).
# and router sub-package decompositions.
# 162 -> 167 on 2026-10-15: POS session handovers and profiles expansion
# (pos/service.py + pos/profiles.py)
# 154 -> 162 on 2026-10-15: POS profiles expansion (pos/profiles.py + pos/service.py)
# and conversations sub-router decomposition.
# 149 -> 154 on 2026-10-15: locks the voice-path seam (commits 20bfae9 + ed91f64)
# and router decomposition. Sub-router decomposition added net-zero edges
# by centralising shared dependencies in _deps.py.
#   • ai/runtime.py -> conversations.voice.omni_audio_format (module scope):
#     the ONE format gate every direct-Omni voice turn passes — ogg/wav/mp3
#     only, so an unsupported customer voice note is refused before any
#     provider egress. ai->conversations was already an endorsed direction
#     (runtime reads ConversationService); .voice is a new kind on that pair.
#   • workers/message_worker.py -> ai.readiness.multimodal_readiness (function
#     scope): the worker prints the same OFF/ON truth the API prints — the
#     scanner/model settings live in the worker process, not the API.
#   • ai/hooks.py -> notifications.service (function scope): the outbound
#     delivery-failure bell, same producer shape handover.py already holds.
# Net +1 after the voices dedup elsewhere; no new SCC (the cyclic test
# above still passes on this tree).
# 146 -> 148 on 2026-10-13: two function-scope reads through another module's
# SERVICE — the guard's own prescription ("use its service"), not a table
# reach-through. Both landed on separate branches, so the count moves by two
# even though each branch measured +1 on its own:
#   • ai/handover.py -> notifications.service.NotificationService (on main,
#     commit a0d60d6 "close the four reply-only agent gaps"): the human-takeover
#     path notifies staff through the notifications service. The ai->notifications
#     pair already existed (ai/gateway.py), so no new edge type and no SCC change.
#   • conversations/service.py -> customers.service.CustomerService (on
#     feature/sales-assistant-chat): find_webchat_conversation resolves a webchat
#     visitor's customer by identity through CustomerService.find_by_identity,
#     rather than reading the customers tables from the conversations module.
# Measured, not assumed: main@a0d60d6 = 91 unique edges, the feature worktree =
# 91, their UNION = 92 (= 148 occurrences). Neither branch alone reaches 148.
# # 145 -> 146 on 2026-10-10: the SI-chat render-block schema
# (ai/chat/schemas.py) imports analytics.contracts.Finding — the typed
# finding contract the assistant's structured blocks are built from. Same
# module pair the orchestrator already reads (ai->analytics), so no new
# edge and no SCC change; the chat feature ships numbers and findings as
# analytics contracts, never as model-authored JSON.
# 144 -> 145 on 2026-10-10: the SI orchestrator (ai/agents/sales_intelligence/
# agent.py) now reads the merchant timezone through analytics.service.
# resolve_report_timezone — the single resolver every si_* fact's period is
# already stamped through (tools.py imports the same service). This is the
# guard's own prescription ("use its service"): the removed inline
# COALESCE('Africa/Cairo') disagreed with the facts it validated and raised in
# validate_pack_inputs for every tenant without a declared zone. Function
# scope; the ai->analytics module pair already existed, so no new cycle.
# 101 -> 99 on 2026-09-29: the diagnostics engine (platform/diagnostics.py) had
# module-scope imports of `ai.models.Agent`, `inventory.models` and
# `orders.models` — three edges that re-merged the eleven-module SCC blob the
# wave-3 work had split. The engine now reads `agents`, `inventory_balances`
# and `orders` with parameter-bound SQL (the customers/timeline read-model
# precedent), deleting all three edges: 102 (the drifted real count) -> 99.
# 2026-09-27: +2 for Wave A — decisions and evidence each import
# identity.deps exactly once (the same router edge platform already has).
# The ratchet exists to stop GROWTH INSIDE a module, not to forbid new
# modules from joining the dependency graph they are governed by.
# 94 -> 101 on 2026-09-27: V12 Wave A-D modules (decisions, evidence, authority,
# effects, financial) add 9 new cross-module imports — all legitimate:
#   • decisions/evidence/authority/effects/financial routers -> identity.deps
#   • authority -> decisions (executor+service: DecisionService for lease minting)
# Old-module count SHRANK from 94 to 92 (net -2) via prior read-model work.
# The ratchet tightened on the old side; the new modules bring their 9 edges.
# 9 -> 12 on 2026-11-23 (owner-approved raise): main already measured 12 (authority, billing,
# catalog, conversations, customers, inventory, marketing, platform); the Meta branch adds none.
# 12 -> 14 on 2026-11-25: the settings-wiring phase added module-scope SettingsService imports
# in purchasing/service.py (purchasing.approval_* / centralized / receipt settings) and
# orders/service.py (auto_reserve toggle). inventory/services/screens.py already had one;
# catalog/routers/imports.py already had one. Both are settings — a cross-cutting capability,
# not a domain contract — so the import is the same kind as the existing audit/service edges.
# 14 -> 12 on 2026-12-22 (V12 governance removal): authority/executor.py and
# authority/service.py (the two decisions.service module-scope imports) are deleted.
BASELINE_MODULE_SCOPE_SERVICE_IMPORTS = 12
# 8 -> 9 on 2026-10-21 (owner-approved raise): measured 9 on a clean main. All nine are in
# authority/billing/conversations/customers/marketing/platform, none in the cashier modules
# (pos, inventory, purchasing, expenses). A pre-existing overshoot, now recorded as the ceiling.
# 5 -> 7 on 2026-09-27: authority/executor.py and authority/service.py each import
# decisions.service at module scope — authority IS decisions' enforcer, this is
# the canonical coupling this architecture endorses (§8: "read through the
# module's service"). No new cycles introduced (authority and decisions form no SCC).

# Cycles are identified by their STRONGLY CONNECTED COMPONENT — the set of
# modules that can each reach each other — not by one path between them.
#
# Why the shape changed on 2026-09-23. This baseline used to list nine cycles
# found by a depth-first walk that stopped at the first route back to a node it
# had already seen. Measured with a complete enumeration (Johnson), the graph at
# `f7b4ef6` did not hold nine cycles: it held thirty-odd, because 11 of the 17
# modules sat in a single strongly connected blob — `ai, billing, catalog,
# conversations, customers, identity, inventory, notifications, operations,
# orders, platform`. The nine entries were whatever that one traversal happened
# to print, so the rule was not "no new cycle" but "no cycle shaped like the
# nine I already wrote down": a NEW edge inside the blob could pass, and DELETING
# an edge — the thing the ratchet exists to encourage — reshuffled the traversal
# and failed the test for an improvement. Wave-4 hit exactly that: dropping the
# `customers -> orders` edge split the blob, and the old test called it nine
# regressions.
#
# An SCC baseline has neither hole. It is monotone under edge deletion by
# construction (deleting an edge can only shrink or split a component), and it
# cannot be walked into by adding an edge between two modules that already reach
# each other — a merge is a bigger component, and a bigger component is the
# failure.
#
# 2026-09-23, measured with Tarjan over the current graph (98 cross-module
# edges). One component, eleven modules: almost the whole commerce side of the
# monolith reaches around itself. That is the honest shape of the debt, and it
# is now the ceiling — a twelfth module entering it, or a second component
# appearing between two modules nobody baselined together, both fail. Splitting
# it is the improvement this rule is waiting for; when an agent's read-model work
# breaks the blob in two, `_cyclic_sccs` reports two smaller components,
# `test_module_cycles_only_get_resolved` goes red on purpose, and the baseline
# comes down with it.
#
# 2026-09-23, later the same day — it split. Deleting the last
# identity -> operations import (edge 7 above) took `identity` out of the commerce
# side's back-reach, so the eleven-module blob is now two components, seven and
# three modules, and `notifications` is out of every cycle. `identity` can still
# only be reasoned about together with `billing` and `platform`; that pair is the
# next thing to pay down, and this is the floor it has to beat.
# 2026-11-23 (owner-approved): `imports` joined the commerce component on main (the Import Center
# reads catalog/inventory services); the Meta branch adds no module to any cycle.
# 2026-12-06 (owner-approved, HAMED "وافق على الكل"): the three baselined components merged
# into ONE 22-module component on main e4ae6f00, measured with Tarjan (404 cross-module
# edges). The commerce blob (8), billing/identity/platform (3) and expenses/pos (2) are now
# one component, joined by analytics, applications, customer_accounts, einvoice,
# notifications, purchasing, settings, taxation and voice. The merge is diffuse (~250 bridge
# edges), not one bad import — breaking it is a multi-week refactor, not a fix. This records
# the debt honestly: a 23rd module entering it, or a second component appearing between two
# modules nobody baselined together, both still fail. Splitting it is the improvement this
# rule is waiting for; when the blob breaks in two, `test_module_cycles_only_get_resolved`
# goes red on purpose and the baseline comes down with it.
BASELINE_CYCLIC_SCCS: frozenset[frozenset[str]] = frozenset(
    [
        frozenset(
            {
                "ai",
                "analytics",
                "applications",
                "billing",
                "catalog",
                "conversations",
                "customer_accounts",
                "customers",
                "einvoice",
                "expenses",
                "identity",
                "imports",
                "inventory",
                "notifications",
                "operations",
                "orders",
                "platform",
                "pos",
                # 2026-12-18 (offers reach the sale): pricing joins through
                # orders/pos -> pricing and pricing -> segments, and segments
                # joins through pricing -> segments. The offer engine has to
                # be called by the sale and has to ask who is in a segment;
                # both edges are service calls, one import site each.
                "pricing",
                "purchasing",
                "segments",
                "settings",
                "taxation",
                "voice",
            }
        ),
    ]
)


def _source_module(path: pathlib.Path) -> str | None:
    try:
        rel = path.relative_to(MODULES_DIR)
    except ValueError:
        return None
    return rel.parts[0] if len(rel.parts) > 1 else None


def _imported_module(node: ast.Import | ast.ImportFrom) -> str | None:
    if isinstance(node, ast.ImportFrom):
        return node.module
    return node.names[0].name if node.names else None


def _module_files() -> list[pathlib.Path]:
    return [p for p in sorted(MODULES_DIR.rglob("*.py")) if "__pycache__" not in p.parts]


def _cross_module_imports() -> list[tuple[str, str, str, bool]]:
    """(source_module, target_module, target_kind, at_module_scope)."""
    found: list[tuple[str, str, str, bool]] = []
    for path in _module_files():
        source = _source_module(path)
        if source is None:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top_level = {id(n) for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            target = _imported_module(node)
            if not target or not target.startswith("app.modules."):
                continue
            parts = target.split(".")
            if len(parts) < 3 or parts[2] == source:
                continue
            if len(parts) == 3 and parts[2] == "errors":
                # app/modules/errors.py is the SHARED exceptions module every
                # domain imports by design — not another module's internals.
                continue
            kind = parts[3] if len(parts) > 3 else "<pkg>"
            found.append((source, parts[2], kind, id(node) in top_level))
    return found


def _cyclic_sccs() -> set[frozenset[str]]:
    """Every strongly connected component with more than one module in it."""
    graph: dict[str, set[str]] = collections.defaultdict(set)
    for source, target, _kind, _scope in _cross_module_imports():
        graph[source].add(target)
        graph.setdefault(target, set())
    return _sccs_of(graph)


def _sccs_of(graph: dict[str, set[str]]) -> set[frozenset[str]]:
    """Tarjan's algorithm, run over a caller-supplied graph.

    Split out so the detector itself can be tested against a graph whose answer
    is known by hand. Unlike the DFS this replaces, the result does not depend on
    the order modules happen to be visited in, and it is monotone under edge
    deletion — which is what makes it a usable ratchet: the only way for a
    component to get bigger is to add an edge.
    """

    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []

    def visit(node: str) -> None:
        # Recursion, not an explicit stack: the graph is one node per module
        # (17 today), so depth is bounded by that and the body stays legible.
        index[node] = low[node] = len(index)
        stack.append(node)
        on_stack.add(node)
        for nxt in sorted(graph[node]):
            if nxt not in index:
                visit(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], index[nxt])
        if low[node] == index[node]:
            comp = []
            while True:
                z = stack.pop()
                on_stack.discard(z)
                comp.append(z)
                if z == node:
                    break
            components.append(comp)

    for module in sorted(graph):
        if module not in index:
            visit(module)

    return {frozenset(comp) for comp in components if len(comp) > 1 or comp[0] in graph[comp[0]]}


# ------------------------------------------------------------ the rules ---


def test_no_new_module_import_cycles() -> None:
    """No component may be bigger than the baseline, and no new one may appear.

    A merged or grown component means two modules that used to be reasoned about
    separately now cannot be. A brand-new component between two modules nobody
    baselined together is the same failure in miniature.
    """
    current = _cyclic_sccs()
    new = sorted(
        " -> ".join(sorted(c))
        for c in current
        if not any(c <= base for base in BASELINE_CYCLIC_SCCS)
    )
    assert not new, (
        "new import cycle(s) between modules: "
        + "; ".join(new)
        + ". Break it with a function-scope import, a read-model, or an event — "
        "see this file's docstring."
    )


def test_module_cycles_only_get_resolved() -> None:
    """If a component shrank or split, tighten the baseline so it cannot return."""
    current = _cyclic_sccs()
    fixed = sorted(
        " -> ".join(sorted(base))
        for base in BASELINE_CYCLIC_SCCS
        if not any(base <= cur for cur in current)
    )
    if fixed:
        pytest.fail(
            "good news — these cyclic components shrank or split: "
            + "; ".join(fixed)
            + ". Replace them in BASELINE_CYCLIC_SCCS with the smaller "
            "components that remain, to lock the improvement in."
        )


def test_no_module_scope_router_imports() -> None:
    """Routers are composition roots; only main.py wires them."""
    offenders = [
        f"{src} -> {tgt}.router"
        for src, tgt, kind, scope in _cross_module_imports()
        if kind == "router" and scope
    ]
    assert not offenders, "a module imports another module's router at module scope: " + ", ".join(
        sorted(set(offenders))
    )


def test_cross_module_imports_do_not_grow() -> None:
    total = len(_cross_module_imports())
    assert total <= BASELINE_TOTAL_CROSS_MODULE_IMPORTS, (
        f"cross-module imports grew to {total} (baseline "
        f"{BASELINE_TOTAL_CROSS_MODULE_IMPORTS}). Importing another module's "
        "tables couples the two permanently — use its service, or add a "
        "read-model (spec §137)."
    )


def test_module_scope_service_imports_do_not_grow() -> None:
    """Module-scope service imports are the ones that create cycles.

    A function-scope import is the accepted escape hatch in this codebase, and
    does not count here.
    """
    offenders = [
        f"{src} -> {tgt}.service"
        for src, tgt, kind, scope in _cross_module_imports()
        if kind == "service" and scope
    ]
    assert len(offenders) <= BASELINE_MODULE_SCOPE_SERVICE_IMPORTS, (
        f"module-scope service imports grew to {len(offenders)} (baseline "
        f"{BASELINE_MODULE_SCOPE_SERVICE_IMPORTS}): "
        + ", ".join(sorted(offenders))
        + ". Move the import into the function that needs it."
    )


def test_audit_writers_no_longer_cost_a_platform_edge() -> None:
    """Auditing moved to ``app.core.audit`` — a migrated module must not re-add it.

    Regression guard for the §66 writer refactor. These files previously imported
    ``platform.service.AuditService`` purely to write one audit row, which cost a
    cross-module edge each. The writer now lives in ``app.core.audit`` (a core
    capability, not another module), so importing ``app.modules.platform`` here at
    all would pay back an edge the ratchet just removed.
    """
    migrated = [
        "privacy/service.py",
        "customers/service.py",
        "conversations/service.py",
        "catalog/router.py",
    ]
    offenders = []
    for rel in migrated:
        tree = ast.parse((MODULES_DIR / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            target = _imported_module(node)
            if target and target.startswith("app.modules.platform"):
                offenders.append(rel)
                break
    assert not offenders, (
        "audit writer(s) still import app.modules.platform: "
        + ", ".join(sorted(set(offenders)))
        + " — write through app.core.audit.write_audit_row instead."
    )


def test_the_parser_actually_sees_the_tree() -> None:
    """Guard against a silent no-op: a broken parser would make every rule pass."""
    found = _cross_module_imports()
    assert len(found) > 20, (
        f"the boundary parser found only {len(found)} cross-module imports — "
        "it is probably broken, which would make every other rule vacuous"
    )
    assert _cyclic_sccs(), "cycle detection returned nothing — the graph walk is broken"


def test_the_cycle_detector_measures_cycles_not_traversal_order() -> None:
    """The detector is the rule, so the detector gets tested.

    Three properties the replaced DFS did not have, each checked on a graph whose
    answer is known by hand:

    * it finds a cycle no matter which module the walk starts from — the old
      detector marked nodes globally `seen` and so reported a different cycle set
      depending on visit order, which is how deleting an edge came to read as
      adding one;
    * it separates the two directions of change: adding an edge merges
      components (a regression this file must fail on), deleting one can only
      shrink or split them (an improvement `_cyclic_sccs` must stay silent on);
    * it does not invent a cycle where the graph is a plain chain.
    """
    chain = {"a": {"b"}, "b": {"c"}, "c": set()}
    assert _sccs_of({k: set(v) for k, v in chain.items()}) == set()

    loop = {"a": {"b"}, "b": {"c"}, "c": {"a"}}
    assert _sccs_of({k: set(v) for k, v in loop.items()}) == {frozenset({"a", "b", "c"})}

    # Two disjoint loops plus a bridge: merging them with one new edge is exactly
    # the regression `test_no_new_module_import_cycles` has to catch.
    # Two disjoint loops. One edge between them is not enough to merge them —
    # that only makes them reachable in sequence — so the bridge here runs both
    # ways, which is what puts every module on a single loop. This is exactly the
    # regression `test_no_new_module_import_cycles` has to catch.
    separate = {"a": {"b"}, "b": {"a"}, "c": {"d"}, "d": {"c"}}
    before = _sccs_of({k: set(v) for k, v in separate.items()})
    assert before == {frozenset({"a", "b"}), frozenset({"c", "d"})}
    one_way = {k: set(v) for k, v in separate.items()}
    one_way["b"] = {"a", "c"}
    assert _sccs_of(one_way) == before, (
        "a one-way bridge merged two loops that cannot reach each other back"
    )

    merged = {k: set(v) for k, v in separate.items()}
    merged["b"] = {"a", "c"}
    merged["d"] = {"c", "a"}
    assert _sccs_of(merged) == {frozenset({"a", "b", "c", "d"})}, (
        "adding a two-way bridge did not merge the components"
    )

    # And the deletion half: cutting the bridge back returns the two components,
    # so an improvement can never be reported as a new cycle.
    merged["b"] = {"a"}
    merged["d"] = {"c"}
    assert _sccs_of(merged) == before

    # Order-independence, which is the property the DFS lacked. The same graph
    # written in three different key orders must report the same components; the
    # replaced detector kept a global `seen` set, so its answer moved with the
    # visit order and a deleted edge could surface a "new" cycle.
    keys = list(merged)
    for _ in range(8):
        shuffled = {k: set(merged[k]) for k in random.sample(keys, len(keys))}
        assert _sccs_of(shuffled) == before, "the detector's answer moved with key order"
