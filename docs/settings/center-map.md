# Settings Center — the map / خريطة مركز الإعدادات

> **Status:** live — the target information architecture for the Settings Center, and the
> build order that closes the gap between it and the code.
> **Last updated:** 2026-11-26 · **Owner's proposal:** Hamed, 2026-11-26
> **Deletion 2026-12-07 (HAMED):** eleven sections deleted outright (catalog, sales,
> inventory, purchasing, customers, analytics, automation, notifications, data, security
> governance, developers) plus the AI governance section; the preferences page, the four
> workspace pages besides data, the five team pages besides members, the store
> business-profile / legal-data / channels pages, and the branch-settings / operating-
> scopes pages are gone. What remains is nine sections. Merged, not deleted: members +
> invitations (one page), branch data/hours/staff/all-branches (one page), AI pages +
> agent management (one screen, /settings/agents), personal + workspace notifications
> (one page, /settings/notifications). The deleted pages' registry keys stay headless
> (still enforced, editable via /settings/all or the API); /settings/security is held
> pending HAMED's confirmation. See `frontend/src/components/settings/settingsManifest.js`.

This document is the **navigation contract**. `frontend-specification.md` says what each screen
consumes today; this one says what the Settings Center is supposed to look like when it is
finished, section by section, so that no page is invented twice and no setting is homeless.

Nine sections in five groups. They are **navigation groups**, not nine sibling pages.

A row's status is one of three words, and each means something exact:

- **done** — the page exists, and every control on it reads or writes a real endpoint.
- **moved** — the page is a record screen, not a configuration screen. It keeps its address and
  hands over to the module that owns those rows (`frontend/src/components/settings/settingsManifest.js`,
  `links:`). The Settings Center configures; the module operates.
- **pending** — not built, with the reason written on the row.

---

## 1. Groups and sections

### Group 1 — Account and administration

| # | Section | Pages |
|---|---|---|
| 01 | **My Account** — everything about the signed-in person, whatever workspace they are in | Profile · Sign-in · Personal security — plus the one notifications page (`/settings/notifications`, not a section page) |
| 02 | **Workspace** — the organisational container, which may hold more than one business | Workspace data |
| 03 | **Team & permissions** — who exists and what they may do | Members (roster + invitations on one page; roles are data, not pages) |

### Group 2 — Business and structure

| # | Section | Pages |
|---|---|---|
| 04 | **Store & business** — identity and the facts used inside the system and in front of customers | Brand identity · Contact details · Working hours · Business policies |
| 05 | **Locations** — the physical structure | All branches (the branches list + branch data + branch hours + branch staff on one organised page) |

A **branch**, a **warehouse** and a **register** are three different things. A branch may own one
warehouse and several registers; they are not the same entity and must not share a page.

### Group 3 — Commerce and operations

| # | Section | Pages |
|---|---|---|
| 21 | **E-invoicing (ETA)** — the Egyptian e-receipt connection, its own section next to sales (HAMED, 2026-12-06: not a subsection of Taxes and fees) | Connection · Business identity · Invoice defaults · Receipts |
| 08 | **POS & registers** — configuring the till, not building a payment processor | POS settings · Registers and devices · Collection methods · Shifts · Cash movement · Invoices and receipts |

### Group 4 — Channels and intelligence

| # | Section | Pages |
|---|---|---|
| 12 Connected channels | done | `/settings/channels` — the existing channels screen, unchanged: one row per channel, its connect state and the manual actions. A channel's identity is its `integrations` row, never its warehouse |
| 12 WhatsApp Business | done | `/settings/channels/whatsapp` — the same screen focused on one channel (`/settings/channels/:channel` already existed), with its diagnostics, reconnect plan and the WhatsApp roadmap endpoint behind it |
| 12 Facebook | done | `/settings/channels/facebook` — one channel, its page permissions (`missing_scopes`) and diagnostics; a non-empty list means "connect again", which the screen says |
| 12 Instagram | done | `/settings/channels/instagram` — one channel, same diagnostics, plus the Instagram login path the module already implements |
| 12 Data sync | done | `/settings/channels/data-sync` — what each channel is receiving: webhook state and the timestamp of the last event that really arrived (`GET /integrations`) |
| 12 External integrations | done | `/settings/channels/external-integrations` — the integrations whose kind is not `channel`, with state and credential verification. Credentials never leave the server: the list returns `credentials_verified`, never the secret |
| 12 Connection health | done | `/settings/channels/connection-health` — every channel's state, verification and missing scopes in one place, reusing `ChannelDiagnostics` rather than a second check |
| 12 | **Channels & integrations** | Connected channels · WhatsApp Business · Facebook · Instagram · Data sync · External integrations · Connection health |

Agent boundaries are part of the design, not a prompt detail:

- **Customer Agent** answers enquiries, understands text, images and voice, finds products and
  shows their pictures, and may hand over to a human. It does **not** add to cart, create orders,
  take payment or sell.
- **Analytics Agent** analyses and reports, and every figure it gives is backed by evidence — it
  never presents an LLM guess as an account.
- Agent permissions are **independent of staff permissions** and are declared per agent type.

### Group 5 — Advanced administration

| # | Section | Pages |
|---|---|---|
| 19 | **Plan & billing** | Current plan · Usage · Invoices · Payment methods · Billing details · Renewal and upgrade |

---

## 2. Scope model — every setting declares where it may live

The one failure mode a centre of this size must not have: a value changed in one place that
silently changes a branch, a register or a channel.

```
Platform · Workspace/Tenant · Store · Branch · Register · Channel · Agent · User
```

This is a **set of allowed paths per setting**, not one inheritance tree. Each setting declares:

- may it be set at workspace level?
- may it be overridden per store?
- per branch? per register?
- is it channel- or agent-specific?
- is it personal, and therefore unaffected by the workspace?

Example: receipt layout defaults at the business level, with an exception for one branch or one
register. The person's own language must never change because they moved to another branch.

---

## 3. Anatomy of a settings page

Every page, whatever it configures, answers the same questions in the same order:

1. what this setting does, in one line;
2. grouped, comprehensible controls;
3. the current effective value **and where it comes from**;
4. inherited or overridden — visibly;
5. who may read it and who may change it;
6. validation before saving;
7. the impact of the change when it is not obvious;
8. immediate save, or a change request when the change is risky;
9. history and restore where supported;
10. clear success and error messages.

## 4. Rules that bind every section

1. **No duplicated setting.** One canonical home; another page may link to it, never edit it.
2. **Settings vs operational data.** The low-stock *rule* is a setting; the stock *quantity* is
   operational data. The barcode *format* is a setting; a product's barcode is product data.
3. **Per-section permissions.** Reading, writing and approving are three different rights.
4. **High-risk settings need extra protection** — tax, return policy, cash limits, sensitive
   permissions, channel credentials, agent knowledge sources.
5. **No single inheritance path.** POS settings, inventory settings and personal preferences each
   have their own valid scope paths.
6. **Merchant surface and platform surface stay apart.** Plans, central model settings,
   infrastructure and tenant administration belong to a separate Platform Admin control plane,
   never to a store's settings.

## 5. One engine, many screens

```
Settings Center (frontend: sections, search, forms, visibility)
        ↓
Settings API & application services (read/write, validation, change requests, approvals)
        ↓
Registry · Scope resolver · Policy engine · Validation engine · History & audit · Change workflow
        ↓
Postgres configuration store  →  outbox/events  →  workers, caches, consumers
```

The **registry is the source of truth**: `key`, `section`, `page`, `type`, `default_value`,
`allowed_scopes`, `validation`, `permission`, `sensitive`, `approval_policy`, `dependencies`,
`impact_level`, `status`. A key with no owner, or a control on a screen that changes nothing, is a
defect. See [registry-specification.md](registry-specification.md) for the keys that exist today.

### The registry owns the keys; the manifest owns the navigation

Two responsibilities, deliberately separate:

| Question | Answered by |
|---|---|
| What is this setting, who may change it, how does a change reach the runtime? | the backend registry (`app/modules/settings/registry.py`) |
| What does the Center contain, in what order, under which heading, and who may see it? | `frontend/src/components/settings/settingsManifest.js` |

The manifest declares the five groups and the nine sections with their landing route, their
pages, and the roles that may see them; the sidebar is generated from it. Before the manifest the
same structure lived in four unrelated places — the sidebar, the section tabs, `App.jsx`, and this
file — and the drift was real: sections that existed in the router (team, customers, analytics,
automation, workspace notifications, data) never appeared in the navigation at all, and
`/settings/members` stayed a second front door to the team rows that `/settings/team/*` already
owns. `settingsManifest.test.js` pins what a person forgets: five groups, nine sections, unique
routes, every route registered in `App.jsx`, every label in both languages, and one role-gated
section.

---

## 6. Build status

| Section | State | Where |
|---|---|---|
| 01 Profile | done | `/settings` — photo, name, email, phone, job title, verification, account closure |
| 01 Sign-in | done | `/settings/login` — password change, sign-in method, recovery |
| 01 Personal security | done | `/settings/security` — two-step verification, signed-in devices |
| 02 Workspace data | done | `/settings/workspace/data` — name (editable), identifier (read-only: other systems address it), country/currency/timezone; brand logo stays in Store & business, where the identity belongs |
| 03 Members | done | `/settings/team/members` (and `/settings/members`) — the real roster with a working role change (`PUT /tenants/{id}/members/{user_id}`, rank-guarded) and removal (`DELETE`, refused for the owner and for yourself), plus the invitations (create through `POST /tenants/{id}/invitations`, copy the one-time link, list and revoke) on the SAME page — the separate invitations page is gone (2026-12-07) |
| 04 Brand identity | done | `/settings/store/brand-identity` — the brand colour (`organization.brand_color`) |
| 04 Contact details | done | `/settings/store/contact-details` — phone, email, website and address lines, tenant and branch scoped |
| 04 Working hours | done | `/settings/store/working-hours` — publishes the `hours` store policy, the text the customer agent answers "when are you open" from. Not a registry key: the promise is prose the agent quotes, and it lives in one row of `knowledge_items` |
| 04 Business policies | done | `/settings/store/business-policies` — the enforced windows (`pos.return_max_days`, `pos.exchange_max_days`, both high impact) plus the published exchange, return, warranty, cancellation, shipping and ordering policies and the deposit rules |
| 05 All branches | done | `/settings/locations/all-branches` — the ONE locations page (2026-12-07): the branches that exist, read from the hierarchy (`workspaces` → `locations`) beside the keys that limit how many there may be, then the branch-data, branch-hours and branch-staff panels as sections of the same page |
| 21 Connection | done | `/settings/einvoice/connection` — the readiness check mirrored from `pos/eta_adapter.py` (ETA-L rules) plus `GET /einvoice/devices`, the new read-only till list (name, serial, status, environment, whether credentials and the callback key are configured — secrets are never echoed). Running needs `eta_enabled` + `settings_confirmed` + an active credentialed till. No endpoint exists to create a till, set ETA credentials, choose the environment, set the callback key, or test the connection — and no flow anywhere in the app writes a till's credentials or callback key (verified by grep: the cashier hook never creates a till, it only uses one that already exists). The page says so plainly, instead of offering a form that writes nothing. The missing credential-storage endpoint + till registration is the section's open gap (needs an owner decision; no migration needed — the columns already exist on `einvoice_devices`) |
| 21 Business identity | done | `/settings/einvoice/identity` — the single editor of `business_profiles` (`GET/PUT /taxation/profile`): legal name, trade name, tax number, commercial register, activity code, branch code, address, phone, VAT status. The server's `missing_for_e_receipt` plus a branch code of `0` or empty is shown as missing. A divergence strip compares the profile against the six `einvoice.branch_*` registry keys (the receipts still read the registry until the mirror lands) and links to `/settings/all` while they disagree (the taxes-and-fees page is gone) |
| 21 Invoice defaults | done | `/settings/einvoice/invoice-defaults` — the six invoice-shape keys at their registry home: `prices_include_vat`, `vat_category`, `default_payment_method`, `split_payment_rule`, `unit_code`, `delivery_mode` |
| 21 Receipts | done | `/settings/einvoice/receipts` — `GET /einvoice/receipts/summary` + `GET /einvoice/receipts` (group, date, limit ≤200): what needs the owner's hand, what is urgent, the correction window counting down. Read-only by design: no endpoint exists to correct or retry one from here, and no code path in the app issues a corrected receipt at all — the delivery worker only re-sends pending/failed receipts, and nothing ever writes `reference_old_uuid` (verified by grep). A refused receipt stays refused in the app: the owner fixes the underlying data so later receipts pass, and resolves the refused one on the taxpayer portal; after the window only a Late Submission Request there can save it. The missing correction flow is the section's second open gap. CAdES-BES signing is not implemented (the signature is stored empty) and the page does not pretend a receipt is signed |
| 08 POS settings | done | `/settings/pos/pos-settings` — customer required, hold cart, restock default, cash-only refunds, return reasons, record-only sales; `pos.max_discount_pct` is here and now high impact |
| 08 Registers and devices | done | `/settings/pos/registers-and-devices` — reuses the till's existing `DevicesSection` (profiles, registers, warehouses, members) rather than growing a second register editor |
| 08 Collection methods | done | `/settings/pos/collection-methods` — `take_payments`, `settle_payment_methods` (high impact), `allow_sale_on_account`, `reference_required_methods` |
| 08 Shifts | done | `/settings/pos/shifts` — `variance_reason_required`, `variance_approval_threshold` (high impact) |
| 08 Cash movement | done | `/settings/pos/cash-movement` — `cash_movement_limit` (high impact) |
| 08 Invoices and receipts | done | `/settings/pos/invoices-and-receipts` — the eight `print.*` keys |
| 19 Current plan | done | `/settings/billing/current-plan` — the subscription row with its plan (name, price, currency, interval), status and period bounds from `GET /billing/subscription`, plus the three `billing.*` keys at their registry home. `auto_renew`, `currency` and `notify_before_renewal_days` are read by `billing/services/trial_expiry.py`, so they are switches with a reader |
| 19 Usage | done | `/settings/billing/usage` — `GET /billing/usage/summary`: every entitlement the plan granted, what this period used, and the limit. The number comes from `used_this_period`, the same call the entitlement gate refuses on, so a seat limit is counted from live rows rather than summed from usage |
| 19 Invoices | done | `/settings/billing/invoices` — `GET /billing/invoices`, bounded and validated (a negative limit is a 400, not "every row"). A closed period's frozen snapshot and an ordinary invoice are both listed: to the shop they are the same document |
| 19 Billing details | done | `/settings/billing/billing-details` — a note page, not an editor: the legal name, tax number, commercial register and address that print on an invoice are the business's legal identity, edited on the einvoice identity page, and a second copy here would be two tax numbers that can disagree |
| 19 Payment methods | pending | No payment instrument is stored anywhere: `invoices.provider` records who billed, never a card, and no provider is configured. A page of payment methods would be a form writing rows nothing charges |
| 19 Renewal and upgrade | pending | An upgrade is a checkout session, and the billing module has no checkout path until a payment provider is configured. What does exist — the auto-renew switch and the reminder window — is on `current-plan`, so this page would only repeat it |

The remaining sections are built one at a time, each with the page anatomy in §3, its bilingual
copy, its tests, and the gates in [runtime-testing-specification.md](runtime-testing-specification.md).

**Where the return promise lives.** A return is two objects, not one: the *window* the system
enforces (`pos.return_max_days`, read by `pos/service.py::return_policy` and printed on the receipt)
and the *wording* the customer agent quotes (the `return` policy row). Both are owned by
`04 Business policies` so the promise is read and written in one place. (Section 07's
`exchange-and-returns` page, which used to link here, is deleted.)

**How a page is produced.** Every key declares its home in the registry (`section` + `page`, with
a domain default in `_DOMAIN_HOME` and per-key overrides where a domain spans pages). A Settings
Center page asks the server for `GET /settings/definitions?section=…&page=…` and renders exactly
those keys, so a control can only ever edit a setting whose canonical home is that page — the §4
"no duplicated setting" rule is enforced by construction rather than by review. `tests/test_settings_registry_homes.py`
fails if a registered key has no home, names a section outside the nine, or could appear on two pages.
