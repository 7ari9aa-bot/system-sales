# packs

Vertical preset packs — one JSON file per vertical, read as data (`loader.py`).

A pack is the whole definition of a vertical (design §5): preset keys, dashboard config,
product-model config, stock rules, setup questions, seed data, notification/receipt templates,
and the launch checklist that decides whether the vertical appears on the signup choice cards.

## Files

- `apparel.json` — clothing, the live vertical (the proof the pack system works).
- `restaurant.json` — restaurant (coming soon: no test sale, no switcher test yet).
- `pharmacy.json` — pharmacy (coming soon: same two checklist items pending).
- `shoes.json` — coming soon ONLY: identity + checklist + a note that the shoe model is
  unverified inference. Deliberately no product model, seed, or preset.
- `loader.py` — pure JSON reading + shape validation + the choice-card shape.
- `router.py` — `GET /api/v1/apps/verticals` (public: the cards show before sign-in).

## Rules

- A new vertical is a new `*.json` file — no core changes, no new DB tables. If a vertical
  needs a new table, the core is designed wrong.
- `available` is derived, never stored: the live vertical, or a checklist that is all green.
- The pack's `preset_keys` must equal the applicable preset in `presets.py`
  (`apparel_ground_shop`, `restaurant_ground_shop`, `pharmacy_ground_shop`) — the pack tests
  pin them equal. Same for `capabilities_on` / `capabilities_allowed` vs `capabilities.py`.
- Applying a pack is `app/core/vertical_packs.py::apply_pack` (preset through the existing
  preset mechanism, seed planted idempotently). Packs define template *data* only — the
  notifications round owns delivery, the settings-build round owns the settings UI.
