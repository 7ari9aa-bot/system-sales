# Phase 1 frontend findings (partial, recovered from the interrupted frontend reviewer)

Executed (real): npm run lint = PASS, npm run build = PASS, vitest = 4094 passed / 4 failed of 4098.
Status of every item below: CONFIRMED by reading frontend call sites against backend routers, not yet re-verified by a second pass.

| ID | Sev | Finding | Detail |
|---|---|---|---|
| F-F-001 | P1 | Automation settings screen calls `/automation`, backend serves `/workflows` | 404 on the screen |
| F-F-002 | P1 | Apparel options panel calls `/catalog/apparel/options`, correct is `/apparel/options` | 404 |
| F-F-003 | P1 | Categories panel calls `/catalog/categories`, correct is `/categories` | 404 |
| F-F-004 | P1 | Team permissions screen calls `/hierarchy/locations`, no such route exists | whole screen fails |
| F-F-005 | P3 | `voiceDroppedCall` test: 2 stale cases after Arabic wording change in commit 8c5057f | stale test |
| F-F-006 | P3 | `errorMessages.js` has no Arabic text for `missing_refresh_cookie` | auth layer code: OUT-OF-SCOPE, document only |
| F-F-007 | P3 | `callControl` test passes alone (22/22), fails under load | flaky, not a product bug |
| F-F-008 | Info | ar/en i18n key parity: 2185 keys each, identical | verified |
| F-F-009 | Info | no confirmed XSS sink; one URL still needs a check | POTENTIAL |

Not yet covered: payload-shape mismatches, settings screens that only change UI state, RTL, UI-only permission checks, loading/error/empty states.

## Phase 1 — frontend, second pass (payloads / settings / permissions / XSS / states / RTL)

Read-only pass over `/repo/frontend` against `/repo/backend` schemas. No repo files changed.
Method: frontend call sites read against the pydantic models and route dependencies that answer them;
registry membership checked by extracting the 127 `key="..."` values from
`backend/app/modules/settings/registry.py` and diffing them against every dotted literal in
`src/pages/settings`, `src/components/settings`, `src/cashier/components/settings`.

| ID | Sev | Finding | Detail |
|---|---|---|---|
| F-F-010 | P2 | Shop-policy settings screens spin forever on a failed load; the error branch is unreachable | `isLoading \|\| !draft` returns the spinner before `loadError` is ever tested |
| F-F-011 | P3 | Cashier is hardcoded `dir="rtl"` and Arabic-only: an English-locale user gets an RTL Arabic till | 219 of 238 cashier `.jsx` files contain Arabic literals, 7 use i18n |
| F-F-012 | P3 | Void-expense is gated in the UI by `orders:write`; the backend route requires `inventory:write` | UI flag and server dependency disagree on the same button |
| F-F-013 | P3 | Announcement `cta_url` rendered straight into `href` with no scheme check (the F-F-009 sink) | `javascript:` accepted; CONFIRMED sink, POTENTIAL exploit (platform-owner write) |
| F-F-014 | P3 | Inbox conversation rows force `text-left` for Arabic on non-channel conversations | physical direction class chosen by language, wrong half the time |

### F-F-010 | Settings policy screens hang on load failure (unreachable error state)

- **Category**: error handling / missing error state
- **Severity**: P2
- **File:line**: `src/cashier/components/settings/ShopPolicySettings.jsx:196` (spinner guard), `:204` (dead error branch)
- **Description**: `ShopPolicySettings` is the shared renderer for four Settings-Center screens
  (`PosSettings` → policy tab, `ShopProfileForm`, `PrintAndBarcodeSettings`, `ReportsAccessSettings`,
  plus `useShopPolicy` reused by `TaxSettings`). Its render order tests the loading guard **before** the
  error guard, and the loading guard includes `!draft`. `draft` is only ever set from `data` in a
  `useEffect`, so when the `/settings/definitions` or `/settings/effective` request fails, `data` stays
  `undefined`, `draft` stays `null`, and the component returns the spinner on every render. The
  `loadError` branch two lines below can never execute.
- **Evidence**:
  ```jsx
  if (isLoading || !draft) {                      // :196 — true forever after a failed query
    return (<div role="status">… جارٍ التحميل… </div>);
  }
  if (loadError) {                                // :204 — unreachable
    return <p role="alert">{policyErrorMessage(loadError)}</p>;
  }
  ```
  The sibling implementation gets it right: `TaxSettings.jsx:107` checks `loadError` first. The two
  files were copied from each other and only one kept the order.
- **Repro**: open `/settings/pos/shop` (or the policy tab) with `/api/v1/settings/definitions`
  answering 500/403 (block the route in devtools, or sign in as a role the settings router refuses).
  The card shows "جارٍ التحميل…" indefinitely; no message, no retry, no way to tell a hang from a slow
  network.
- **Impact**: a permission failure or an outage on the settings engine is indistinguishable from a slow
  load on the four screens that own shop profile, printed-receipt format, report visibility and return
  policy. The user retries by reloading, which reproduces it. `SettingsSection`/`SettingField` (the
  registry-driven path) handle errors correctly, so this is confined to the cashier's policy form.
- **Root cause**: guard ordering plus a `!draft` condition folded into the loading test — the "not
  loaded yet" and "failed to load" states were collapsed into one.
- **Proposed fix**: test `loadError` first, exactly as `TaxSettings.jsx:107` does; keep
  `isLoading || !draft` as the second branch. Add the retry button `InboxWorkspace` already uses
  (`setInboxRetryAttempt`) or `refetch` from the query.
- **Test needed**: a `ShopPolicySettings.test.jsx` case that mocks `useShopPolicy` to return
  `{ isLoading: false, data: undefined, error: new Error("403") }` and asserts the alert text renders
  and the spinner does not.
- **Status**: CONFIRMED (read + guard-order proof; no runtime repro needed — the branch is unreachable by construction)

### F-F-011 | Cashier forces RTL and Arabic regardless of the user's language

- **Category**: i18n / RTL
- **Severity**: P3
- **File:line**: `src/cashier/CashierApp.jsx:39` (`dir="rtl"`), `:44` (`<Toaster dir="rtl">`)
- **Description**: the whole `/cashier/*` subtree is wrapped in a hardcoded `dir="rtl"` and its copy is
  Arabic string literals, while the rest of the product is bilingual and `PreferencesSettings` lets the
  user pick `prefs.language = en`. A user who selects English gets an English dashboard and an Arabic,
  right-to-left till. Nine further files re-assert `dir="rtl"` on their own dialog roots
  (`ExpenseDialog:46`, `VoidExpenseDialog:33`, `MappingStep:50`, `ProductDetailsDialog:71`,
  `SeasonMarkdownDialog:102`, `VariantMovementsDialog:28`, `LabelPreviewDialog:39`,
  `CashMovementDialog:21`, …), so even removing the wrapper would not flip them.
- **Evidence**: `219` of `238` cashier `.jsx` files contain Arabic-script literals; only `7` import
  `useT`/`useI18n`. `grep -c 'dir="rtl"'` over `src/cashier` shows the wrapper plus 9 dialogs.
  The `dir="ltr"` occurrences (money/number inputs in `ConfirmSaleDialog`, `ShiftCloseDialog`,
  `ExchangeTender`, `ReorderLevelCell`) are correct and are not part of this finding.
- **Repro**: set preferences language to English, open `/cashier/pos`. Sidebar and page chrome are
  English; the till, its dialogs and every toast are Arabic and laid out RTL.
- **Impact**: the till is the surface a shop's staff uses all day, and it is the one surface the
  product's own language setting cannot reach. Mixed direction also puts Arabic labels inside
  `text-left` English containers in the shared shell.
- **Root cause**: the cashier was built as a standalone Arabic app and mounted under the bilingual shell
  without being wired to the locale context; `dir` was pinned at the mount point instead of derived.
- **Proposed fix**: derive `dir` from the active locale (`dir={lang === "ar" ? "rtl" : "ltr"}`), drop the
  per-dialog `dir="rtl"`, and route the copy through `useT` starting with the highest-traffic screens
  (pos, confirm-sale, shift close, returns).
- **Test needed**: render `CashierLayout` with `lang="en"` and assert the wrapper's `dir` is `ltr`.
- **Status**: CONFIRMED

### F-F-012 | Void-expense permission differs between UI and server

- **Category**: permission check done only in the UI / wrong code
- **Severity**: P3
- **File:line**: `src/cashier/routes/_authed/expenses.jsx:89` and `:92`; server: `backend/app/modules/expenses/router.py:30-32`
- **Description**: the expenses page computes one flag, `canWrite = mayWrite(access, ORDERS_WRITE)`, and
  uses it for **two** different writes. Recording an expense is `orders:write` on the server
  (`PostCtx`), so that half is right. Voiding an expense is `inventory:write` on the server (`VoidCtx`),
  but the page checks the same `canWrite` before opening the void dialog (`:92`).
- **Evidence**: `expenses/router.py`: `ReadCtx = …require_permission("orders:read")`,
  `PostCtx = …require_permission("orders:write")`, `VoidCtx = …require_permission("inventory:write")`.
  Frontend: `const canWrite = mayWrite(access, ORDERS_WRITE);` … `onVoid: (expense) => { if (!canWrite) { … } }`.
  The comment block at the top of `usePermissions.js` documents the server's codes for expenses and
  suppliers but names only the post path.
- **Repro**: sign in as a member holding `orders:write` without `inventory:write`. The row's void action
  is enabled; confirming it returns 403 and the toast shows the raw server message. The inverse member
  (`inventory:write` without `orders:write`) is refused client-side for an action the server would allow.
- **Impact**: one of the two directions is a dead-end button that 403s after the user has typed a void
  reason; the other hides a capability the account genuinely has. Neither is a security hole — the
  server is authoritative — but it is exactly the "UI-only permission" class the audit is looking for.
- **Root cause**: a single coarse flag reused for two routes gated by different codes.
- **Proposed fix**: add `INVENTORY_WRITE` (already exported) and gate the void action on
  `mayWrite(access, INVENTORY_WRITE)` separately from the create action.
- **Test needed**: extend the expenses screen test with a `permissions: new Set(["orders:write"])`
  case asserting the void action is not offered, and the mirror case asserting it is.
- **Status**: CONFIRMED

### F-F-013 | The F-F-009 URL sink: announcement `cta_url` → `href` with no scheme validation

- **Category**: XSS (potential)
- **Severity**: P3
- **File:line**: `src/components/dashboard/AnnouncementBanner.jsx:80` (`href={announcement.cta_url}`);
  source `backend/app/modules/platform/routers/announcements.py:28,55`;
  column `backend/app/modules/platform/models.py:745` (`cta_url: Mapped[str | None] = mapped_column(Text)`)
- **Description**: this is the sink F-F-009 left open, and it is real. `GET /platform/announcements/active`
  returns `cta_url` as a plain `str | None` with no validator, straight from a `Text` column, and the
  banner puts it directly in an `<a href>`. React does not sanitize `href` values, so `javascript:` or
  `data:text/html` is preserved verbatim. A click then runs script in the tenant app origin, where the
  session cookie is HttpOnly but same-origin `fetch` with the CSRF header is fully available.
- **Evidence**:
  ```jsx
  {announcement.cta_label && announcement.cta_url ? (
    <a href={announcement.cta_url} …>{announcement.cta_label}</a>   // :80
  ```
  `AnnouncementOut.cta_url: str | None = None` — no `pattern`, no scheme check. No `safeUrl`/
  `startsWith("http")` helper exists anywhere in `src` (`grep -rn "safeUrl\|startsWith(\"http"` returns
  only two unrelated image/permaLink sites), so the URL is never normalized. The banner is rendered on
  every dashboard route (`DashboardLayout.jsx:57`).
- **Repro**: with an announcement whose `cta_url` is `javascript:fetch('/api/v1/…',{method:'POST',…})`,
  the tenant user sees an ordinary "Learn more" link; one click executes in their session.
- **Impact**: bounded by who can author announcements — the write path is the owner console, which is
  not in this repo (`announcements.py` is documented as read + dismiss only, and no write route or
  model validator exists here). So the exploit needs a platform-operator account or a compromised one:
  **POTENTIAL**, not remotely triggerable by a tenant. It is still an unvalidated URL crossing a trust
  boundary into every tenant's origin, and it is the only such sink in the product.
- **Root cause**: a free-text column surfaced to the client without a scheme allowlist, and no
  client-side URL guard anywhere in the codebase.
- **Proposed fix**: validate at the boundary (`cta_url: str | None = Field(default=None, pattern=r"^https://")`
  on the write model, plus a `CheckConstraint`/validator on the column) **and** defensively in the
  client: only render the anchor when `cta_url` matches `^https?://`, otherwise render the label as
  plain text. Add the same `safeHref()` helper to `lib/utils.js` for reuse.
- **Test needed**: a unit test on `AnnouncementBanner` asserting a `javascript:` `cta_url` renders no
  anchor (or an anchor with no href); a backend test asserting the write model rejects a non-https URL.
- **Status**: CONFIRMED sink / POTENTIAL exploit (write path is out of this repo)

### F-F-014 | Inbox rows pick a physical text direction by language

- **Category**: RTL
- **Severity**: P3
- **File:line**: `src/pages/inbox/InboxWorkspace.jsx:243`
- **Description**: the conversation-row class list chooses `text-right` for Arabic and `text-left`
  otherwise for the four social channels, but falls through to a hardcoded `text-left` for every other
  conversation. In an Arabic session those rows align left while the rest of the list aligns right.
- **Evidence**:
  ```jsx
  isWhatsApp || isTelegram || isInstagram || isMessenger
    ? (lang === "ar" ? "text-right" : "text-left")
    : "text-left",                       // :243 — Arabic falls into text-left
  ```
- **Repro**: Arabic locale, `/inbox`, open a non-social (web/telegram-legacy/voice) conversation list
  section: names and previews hug the left edge while avatars stay on the right.
- **Impact**: cosmetic misalignment in the main inbox list; no data or security effect. Included because
  it is the one RTL defect the second pass found in a bilingual surface (the cashier's `dir="rtl"` is
  F-F-011).
- **Root cause**: a ternary that enumerates the channel cases and forgets the default case.
- **Proposed fix**: use logical utilities — `text-start` — and delete the language ternary.
- **Test needed**: a render test with `lang="ar"` asserting the row class contains `text-start` and not
  `text-left`.
- **Status**: CONFIRMED

### Covered and found clean (no finding raised)

- **Request payload shapes** — `pos` (`recordSale`, `quote`, `holdCart`, `voidSale`, `handover`,
  `close`, `cash-movements`, `scan`, refunds), `settings` (`SetSettingRequest`, `BulkSetSettingsRequest`),
  POS profile create/update. Every body matches its model: money as wire text, `variant_id` stringified
  in `posApi.lines()`, `compact()` dropping `undefined` so `extra="forbid"` models are not tripped, and
  `PaymentLine` built by `buildTender()` (never `defaultTender()`'s form state, which carries
  `tendered: ""`/`reference: ""` and would fail `_MONEY` if it were ever sent — it is not).
  `/settings/bulk` body `{ scope, settings: {…} }` matches `BulkSetSettingsRequest` exactly.
  `createProfileBody`/`updateProfileBody` match `CreateProfileRequest`/`UpdateProfileRequest`
  including the intentional `null` vs omitted `max_discount_pct` and `default_customer_id` semantics.
- **Settings keys that do not exist in the registry** — none. All 130 dotted literals in the settings
  trees were diffed against the 127 registered keys; every registry-shaped key (`print.*`,
  `business.*`, `reports.managers_see_profit`, `einvoice.*`, …) is registered. The remaining 76
  unmatched literals are i18n message keys (`team.*`, `security.devices.*`, `pos.handover.*`,
  `pricing.*`), not settings keys. The screens are registry-driven (`/settings/definitions` +
  `/settings/effective`) and render nothing for a key the engine does not return.
- **Settings screens that only change local state** — none found. `NotificationPreferences`,
  `PreferencesSettings`, `ShopPolicySettings`, `TaxSettings`, `SignedInDevicesCard`,
  `WhatsAppTemplateBuilder` and `UnifiedSettings` all write through `api()`/`useSettings`
  (`/users/me/notification-preferences`, `/users/me/preferences`, `/settings/bulk`, `/settings/{key}`,
  `/auth/devices`).
- **Loading / error / empty states** — `inventory.index.jsx` (skeleton + `stock.isError` + retry at
  `:272`, empty hint via `inventoryEmptyHint`), `sales.index.jsx`, `sales.$invoiceId.jsx`, and the inbox
  list (`InboxWorkspace.jsx:220-232`: loading, `role="alert"` + retry, `inbox.noConversations`) all have
  the three states. The single gap is F-F-010.
- **UI-only permission checks** — the settings and cashier gates read `/roles/me`, the same dependency
  the routes are gated by, and both modules state explicitly that they are courtesy, not the boundary
  (`lib/settingsAccess.js`, `cashier/lib/usePermissions.js`). The only mismatch is F-F-012.
