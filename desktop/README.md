# Fihrist Desktop Workstation

A Tauri 2 native desktop application with a React 19 + TypeScript interface for store PCs,
cashier terminals, and back-office workstations. Arabic-first, RTL, formal Arabic (فصحى)
product copy throughout. Every page reads and writes the real shop server; a page that
cannot reach the server says so instead of showing sample data.

## What it actually does

- **نقطة البيع (Cashier):** live catalog search and barcode scanning (keyboard-wedge
  bridge, layout-immune on Arabic keyboards), cash/card payment, durable offline outbox
  (a queued sale is labelled queued until the server confirms it — no invented receipt
  number), durable held carts, returns and one-transaction exchanges settled on the
  current shift, shift open/close with Z-report. Currency and tax come from the shop's
  own settings, never from this build. Apple Pay and split payment are not offered.
- **لوحة التحكم (Dashboard):** server KPIs for the last 30 days, latest till receipts,
  a «يحتاج إجراء» list (out of stock, low stock, unread conversations), and the time the
  numbers were read.
- **المخزون (Inventory):** server stock with search, stock movements on a chosen
  warehouse, light product definition with zero quantity (quantities enter only through
  receiving or a recorded movement), CSV import with a per-row preview before saving,
  barcode label printing.
- **المشتريات (Purchasing):** suppliers with server statement balances, multi-line
  purchase orders (drafts that move no stock before receiving), approve/receive/cancel,
  supplier payments.
- **التقارير (Reports):** sales by shop day (period counted in the shop's timezone),
  stock valuation, shift reports; CSV export of the rows on screen.
- **الموظفون (Team):** members, invitations, role changes with confirmation, the
  server's permission matrix in formal Arabic, and the activity feed.
- **صندوق الوارد (Inbox):** the shop's real conversations with search and channel/unread
  filters, replies and media sending on the customer's own channel (WhatsApp, Instagram,
  Messenger, Telegram — the server enforces each channel's rules and windows), inbound
  media preview.
- **الإعدادات (Settings):** receipt-printer choice persisted on the device and used by
  the cashier, drawer, and labels; server address validated and connection-tested before
  saving; app version and updater state.
- **Shell:** Ctrl+K command palette, Alt+1…8 navigation, unread and queued-sale badges,
  last-tab restore, per-page error boundaries.

## Session and local documents

- The auth session (access + refresh tokens) is stored in the operating system's
  credential store (Windows Credential Manager / macOS Keychain / Linux Secret Service)
  via the `keyring` crate. A plaintext `fihrist-session.json` from an older build is
  migrated into the credential store on first read and deleted. If the credential store
  is unavailable, session writes fail loudly — there is no silent plaintext fallback.
- Durable local documents (allowlisted names only, atomic writes in the app config dir):
  `outbox.json` (queued offline sales), `held-carts.json`, `workstation.json`
  (last tab, chosen printer).

## Known limits, stated plainly

- **No auto-updater is wired in this build.** There is no update endpoint and no signing
  key; Settings says the updater is not configured instead of claiming the app is current.
  Enabling it needs a human-generated signing key kept in CI secrets — never in chat or
  in this repository.
- **Printing is Windows-only** (RAW ESC/POS via winspool). Other platforms return an
  explicit error. A real Windows printer/drawer/scanner trial is still owed.
- The inbox polls; it does not yet consume the web inbox's live SSE stream.
- CSP `connect-src` stays scheme-wide because the server address is runtime
  configuration; it narrows only when an install's host is known, never by guessing.

## Platform Boundary Rule

The React tree never directly calls `invoke()`, `fetch()`, opens an `EventSource`, or touches web storage (`localStorage` / `sessionStorage`).
Instead, all components interact exclusively through the abstract `Platform` interface (`src/platform/port.ts`):
- Production uses the Tauri adapter (`src/platform/tauri/`).
- Browser dev mode (`npm run dev`) and Vitest unit tests use the in-memory platform (`src/platform/noop.ts`).

This architectural boundary is strictly verified by `config/check-platform-boundary.mjs` and enforced by CI.

## Verification & Commands

```bash
cd desktop
npm ci
npm run dev        # Vite dev server on http://127.0.0.1:5183
npm run verify     # Full verification suite: boundary, typecheck, lint, vitest, build, host check
npm run tauri dev  # Launch native Tauri desktop application
```

Rust gates (fmt, clippy, `cargo test`, `tauri build` on Windows/macOS) run in
`.github/workflows/desktop-ci.yml`; a machine without cargo cannot claim them locally.
