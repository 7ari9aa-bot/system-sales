# FIHRIST Desktop — luxury phase 1 prototype

`luxury-phase1.html` is a standalone design prototype for owner acceptance.
It is **not** part of the shipped app: nothing imports it, it is not in the
Vite build, and its data is illustrative (the amber chip in its titlebar says
so on every screen). No luxury shell code is built into `src/` until this
direction is accepted.

Open it in a browser. Query parameters drive the screenshot states:

- `?view=cashier|dashboard|inventory|settings|login|splash`
- `?theme=dark`
- `?palette=1` — Ctrl/Cmd+K command palette open
- `?state=offline` — cashier with an honest unsaved-sale failure

Direction: quiet ivory workstation. Existing identity kept (ivory `#fbf9f5`,
ink, teal `#0f6b5c`, open-book mark), no gradients, no emoji icons (single
stroke icon set), integrated titlebar with window controls, collapsible
sidebar language, Ctrl+K palette, cart always visible beside the catalog,
truthful badges (`تجريبي` on pages not wired to the server, `غير مفعّل` on
Apple Pay / split payment / auto-update), and failure states that keep the
cart instead of faking success.

Decisions needed at acceptance:

1. Arabic font to bundle (prototype uses IBM Plex Sans Arabic).
2. Demo pages (dashboard, purchasing, reports, team, inbox): wire each to the
   server, or remove until wired — the prototype shows honest empty states.
3. Currency/tax always from tenant settings (prototype shows EGP clothing);
   the current cashier still hardwires SAR/15% VAT in its totals.
