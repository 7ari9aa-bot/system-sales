# FIHRIST design system (elevation phase 1)

One identity: deep-teal action on warm neutrals, light and designed dark.
Pages consume semantic/component tokens only — never primitives, never
raw colours.

- `tokens.css` — three layers (primitive → semantic → component), type /
  space / radius / motion scales, `work` + `record` densities
  (`data-density`), reduced-motion, mobile 44px touch floor.
- `src/components/ds/` — shared critical components (smart card, data
  table, status badge, page states, product dialog, notice, save state,
  money bar, buttons/fields). Gallery: `/design-system` (protected,
  no nav entry) — the screenshot surface for light/dark/mobile.
- Guard: `npm run design:guard` in CI. Strict zones (`src/design/**`,
  `src/components/ds/**`) allow zero literal colours; elsewhere a
  ratchet freezes legacy counts (`scripts/design-guard-baseline.json`)
  so debt only shrinks. After fixing literals, run
  `node scripts/design-guard.mjs --write-baseline` in the same PR.
- Governed exceptions: channel replicas keep isolated variables
  (`whatsapp-theme.css`, `channel-theme.css` — replica inside the
  channel, FIHRIST identity around it) and plan colours in plan-lock.
- Cards keep comfortable spacing; accent stays ≤10% of a screen; status
  is never colour alone (icon + text); every number carries period,
  scope and source or says the data is insufficient.

## Frontend mission phase 0+1 (2026-12-23)

Approved reference decision: teal identity + cashier density/patterns
through these ds tokens; exchange tables side by side from 1024px
(phase 3). Rollback point: branch
`backup/2026-12-23-pre-frontend-mission` at
`5aeea5fa72c161c54712810f9e5ee7dc4b679fcc`.

- Reference freeze: inbox/channels + cashier files are hash-frozen
  (`scripts/reference-freeze.mjs`, manifest
  `scripts/reference-freeze.json`, guard test
  `src/design/referenceFreeze.test.js`); visual baseline in
  `e2e/reference-freeze.spec.js`. Deliberate reference change updates
  the manifest in the same PR with the reason stated.
- Densities: `work` (customer waiting), `record` (settings/forms),
  `ledger` (36px cashier-density rows for reworked dashboard pages).
  Mobile 44px touch floor wins for controls.
- Components completed: button six states (incl. loading) + sizes,
  IconButton (mandatory label), PageHeader, Card, FilterBar, Tabs,
  Pagination, SearchInput, field hint/error wiring
  (aria-describedby/aria-invalid). Gallery `/design-system` shows
  every family, both densities, ar + en sample.
