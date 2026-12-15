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
