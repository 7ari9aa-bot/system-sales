# pricing

PRICING domain — which price applies, and what comes off it (§07 Sales & pricing).

The resolver is the point of this module: a product can have its own price history, several named
price lists and a set of running offers, and the till still has to answer one number. Everything
funnels through `PricingService.resolve` (one price) and `PricingService.quote` (a basket), and
both read their policy from the settings engine instead of hard-coding a rule.

## Where things are

- `router.py` — the HTTP surface
- `service.py` — resolution, tiers, discounts, the quote, offer evaluation
  (`evaluate_offers`, shared by the till quote, the counter sale and order
  creation) and the redemption ledger writes
- `models.py` — `price_lists`, `price_list_items`, `discount_rules`,
  `discount_redemptions`

## HTTP

9 endpoints. Route prefixes: `/price-lists`, `/discount-rules`, `/quote`.
Registered in `app/main.py`.

## Tables

- `price_lists`
- `price_list_items`
- `discount_rules` — with usage limits (`usage_limit`,
  `usage_limit_per_customer`) and eligibility pins (`warehouse_id` branch,
  `segment_id` customer segment), all NULL = unlimited / everywhere
- `discount_redemptions` — one row per offer taken off one order, written in
  the order's transaction; limits are counted from here, cancelling the
  order flips rows to `reversed`

## Settings this module reads

Home page for all seven is section 07, page `pricing`
(`docs/settings/center-map.md`):

- `pricing.price_lists_enabled` — off means the product's own price stands; the lists stay in the
  database untouched, so switching back on restores them.
- `pricing.quantity_tiers_enabled`
- `pricing.stacked_discounts` — off means the single best rule wins.
- `pricing.max_order_discount_pct` — ceiling on the whole quote; a rule's own `max_discount`
  caps that rule.
- `pricing.auto_apply_offers`
- `pricing.allow_price_below_cost`
- `pricing.round_prices_to` — applied to the final unit price, never an intermediate step, so the
  rounding cannot compound across tiers.

## Depends on

Other modules imported from here: `catalog` (variant rows for a resolution), `identity` (route
deps), `settings` (the policy above).
Import boundaries between modules are ratcheted by `tests/test_module_boundaries.py`; do not add
new cross-module imports without a reason, and never raise that baseline yourself.

## Rules for working here

1. A discount is applied to a QUOTE, never stored on a rule: the same rule on a different basket
   gives a different number, and storing the number makes the rule lie the moment anything
   changes.
2. Money is `Decimal` end to end (ADR-001); nothing here goes through `float()`.
3. A tie between two lists is broken in the customer's favour, never by insertion order.
4. Clamp rather than refuse: a smaller discount than promised is a smaller problem than a sale
   that cannot be completed. The one refusal is a coupon code the customer presented that
   cannot run (expired, exhausted, ineligible): that is refused in Arabic with the reason,
   because silently charging full price after a code was typed loses the customer.
5. The caller never states a price or a date. The quote wire takes variants, quantities, an
   optional code/customer/branch; lines are priced from the catalogue ladder and dated by
   the shop's clock.
6. A redemption is recorded once per order (`(tenant, order, rule)` unique) in the order's
   own transaction; the sale path locks the limited rule rows — and the presented code's
   row, limited or not — before counting the ledger, so a limited coupon's last use goes
   to exactly one concurrent sale and archiving the presented coupon serialises against
   the sale. An automatic unlimited offer is not locked: archiving one mid-sale can still
   let that in-flight sale take it.
7. One code, one live holder: creating (or reactivating) a rule whose code another
   active rule already holds in an overlapping window is refused, so seasonal reuse
   means archiving last season's rule first. Evaluation still picks the eligible holder
   of a presented code, so a dead holder never shadows a live one.
8. Applied rows always sum to the discount actually given: the basket itself caps
   stacked offers even with no configured ceiling, and the rows are trimmed to match.
