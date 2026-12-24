# Customers page — 100% spec (2026-12-24)

HAMED's model: the customer account IS the customer profile in `/customers`,
opened by clicking the customer name. No separate account page, sidebar entry
or top button (old `/customers/account` redirects into the profile).

## Composite references (each part from the system complete in that part)

| Part | Reference | What we take |
|---|---|---|
| Directory, groups, import/export | Square Customer Directory; Shopify customers; Clover Customers | search/filter/sort book, smart groups, CSV import with field mapping + result summary, CSV export, profile with history/preferences/notes |
| Profile + consent | Shopify POS profile; WhatsApp Business policy | addresses, tags, notes, per-channel marketing/service consent recorded with source, opt-out honoured; business-initiated WhatsApp needs opt-in + approved template outside 24h |
| Segmentation | Lightspeed (repeat/at-risk), Square smart groups (loyal/lapsed) | computed loyal/lapsed/at-risk/debtor/overdue/deposit segments + tag segments (saved groups) |
| Installments (Egypt) | QistPro, SANAD, قسطنا, مبيعاتي, Prodexa | schedule auto-built from amount/count/cadence with due dates, daily due/overdue collection list, statement ready to print/share, credit limit + due days, reminders |
| Receivables discipline | Zoho Books | aging buckets, statement of account, reminder cadence before/on/after due, promised-date follow-up |
| Import/export discipline | Odoo contacts, Shopify CSV | template columns, duplicate skip/report, export is a permissioned action |

Loyalty points / gift cards: removed earlier by owner decision — not rebuilt
here. Deposit-as-store-credit stays. Reminder *sending* is never automatic:
staff explicitly trigger, consent is checked server-side, and the message
opens in WhatsApp for the human to send (auto-send via approved template is a
separate owner decision).

## Functions (all axes)

Book: search/sort/segments (all/vip/active/blocked/has-phone/loyal/lapsed/
at-risk/debtors/overdue/deposits/archived/tag), create, import CSV
(preview → commit, per-row report), export CSV (segment/search aware,
formula-injection escaped, `pii:read` required for contact columns).
Profile (drawer, opens on account): balance/statement (paged, print, CSV),
settle debt / deposit / adjustment with name+amount+balance before→after
confirmation and idempotency, entry reversal with reason, credit terms
(limit + due days), installment plans (create/cancel, FIFO allocation from
payments, de-allocation on payment reversal, overdue/due states), explicit
reminder (consent-gated, logged), overview (edit incl. birthday/sizes/
preferences, addresses CRUD, identities, tags, notes, block/unblock,
archive/restore), orders, timeline (audit), insights, consent toggles.
Page strip: receivables report (owed, overdue, due ≤7d, deposits held) +
due/overdue collection list linking into profiles; notification sound
(shared chime, user setting) when overdue count rises.
Permissions: read `customers:read`, frontline money `customers:write`,
terms/plans/adjust/reverse `pos:override`, export contacts `pii:read`.
States: loading skeletons, empty (book vs filter), error+retry, ar/en RTL.
Geometry: cards sized by task, warm non-white surfaces, no unjustified empty
space, scroll only on overflow with thin scrollbar.
