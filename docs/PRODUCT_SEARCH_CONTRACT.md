# Product Search Contract — one path for every surface

Status: **integrated on `feat/product-search-integration`, all flags
off, not merged to main, nothing deployed.** Base: `main` `1e130d24`.
Merged into the integration branch: Exact Attribute Engine fix
`feat/exact-attribute-fix` `24a57d84`, BM25/RRF fix
`fix/bm25-rrf-gaps` `96d5d400` (over `4dc55442`), and this contract
`feat/product-search-contract` `e4ec5228`. The one merge conflict was
`backend/app/core/config.py` (PP-OCR block vs `product_search_bm25`);
both blocks kept, PP-OCR and both search flags default off.

## Why

Product search was four parallel paths with four behaviours. The
contract (`backend/app/core/product_search_contract.py`) is the single
path they converge on: surfaces build a server-side `SearchContext` +
tenant-free `ProductSearchRequest`, call the wiring in
`app/modules/catalog/services/product_search.py`
(`search_products_unified`), and phrase the `ProductSearchResult`
(hits or honest abstention).

## Surface migration state (flags off = legacy byte-for-byte)

| Surface | State |
|---|---|
| Global search (`app/core/search.py`) | **Moved.** Either flag on → contract; snippet = matched variant SKU/colour/size, exact/partial tiers preserved. |
| Owner assistant (`si_product_lookup`) | **Moved.** Contract finds (active, then draft/archived so non-active stays findable by name); the existing hydration (variants, branch stock, sales, cost gate, facts) answers unchanged. |
| Customer agent (`_search_catalog`) | **Moved** for contract-expressible requests (query + colour/size options). Arbitrary `attributes` / other option axes stay legacy rather than being dropped. Tiered price, selling-warehouse bands, restock labels and `show_*` settings remain surface post-steps. |
| Catalogue page (`CatalogService.search_products`) | **Not moved.** It needs total-count + sort + `status=all` semantics the contract does not carry (`candidates_considered` is not a catalogue total). Its token search now recalls material/season/brand/category words and only scan-code identifiers. |
| Cashier POS stock (`StockViewService.list_stock`, till grid) | **Not moved.** It is a full variant listing (limit 500–1000, reorder levels, branch-complete shelf), not a search; forcing it through a ranked contract would break the shelf. Its term search shares the Arabic vocabulary/article fixes, attribute-word recall, and scan-code-only identifiers. |

## Contract map

```
surface ── SearchContext(tenant_id from session/channel binding,
│                        surface, audience, permission_codes,
│                        resolved customer show_* settings)
│         ProductSearchRequest(query, hard filters, limit, offset)
│                        └─ no tenant/audience/permission field exists
▼
UnifiedProductSearch.search (wiring binds both engines to the session)
  ├─ punctuation-only query → abstain(empty_query), never a tsquery 500
  ├─ permission gate (owner: products:read|inventory:read; customer: binding)
  ├─ customer status forced to "active"
  ├─ mode from the two existing flags only (below)
  │    LEGACY        → surface's own legacy path (wiring not called)
  │    EXACT         → exact_attribute_search (filters + token-AND text,
  │                    code-in-phrase pin) → from_exact_hits
  │    RANKED        → search_products_ranked → from_ranked_result
  │    EXACT_RANKED  → exact allowed-set ∩ ranked order; an exact
  │                    SKU/barcode pin leads even if the ranker abstains
  ├─ fresh-facts gate: hit without fresh price is dropped
  ├─ project_for_context: owner/cashier/customer permission projection
  └─ paging (offset/limit) after projection
▼
ProductSearchResult(hits[matched_variant, fresh price, fresh available],
                    abstained, reason, candidates_considered, truncated,
                    hydrated_at, mode)
```

Abstain reasons: `empty_query`, `no_candidates_after_filters`,
`weak_match` (ranker `weak_scores`), `no_exact_match`,
`unsupported_filter`, `feature_disabled`, `permission_denied`.

Filter superset: colours/sizes (multi), material, season, price
range, in-stock/min-available, warehouses (multi), SKU, barcode,
category, brand, status. **Both engines honour the full superset**
(integration work: exact gained category/brand/text; the ranker gained
season/min-available/multi/status/SKU-barcode), so single-engine modes
drop nothing. Validation refuses blank-but-set filters, negative price
bounds, unknown status, and out-of-range limit/offset instead of
silently widening.

Freshness: price/stock are read by the engine in its own query from
`product_variants.price` / `inventory_balances`, never from an index;
in `EXACT_RANKED` the exact row's numbers win. Available can be
negative (oversold): it is reported fresh to the owner, fails
in-stock/minimum filters (which sum across warehouses — one positive
branch row never vouches for a negative total), and reads as
out-of-stock to customers. Tiered customer pricing stays a
post-contract surface step, as today.

Identifier identity: only scan types (`ean`/`gtin`/`upc`/`barcode`)
pin or recall by barcode anywhere (exact, ranked, catalogue, POS,
customer). A tax (`egs`/`gs1`), external or QR token carrying the same
value as a SKU/barcode never pins its variant — Exact@1 is the typed
code's own variant.

Arabic: ال/وال is stripped before synonym lookup and matching
(«البيضاء» = أبيض group, «القميص» finds «قميص»), and the shared
synonym groups in `app.core.sql` carry Egyptian shop vocabulary
(تيشرت/تيشيرت, شنطة/حقيبة, جزمة/حذاء/كوتشي, بنطال/بنطلون,
رصاصي/رمادي, موف/بنفسجي, بينك/وردي, لبني/سماوي, season/material
forms). Material/season/brand/category words recall by attribute in
both engines even when the title never spells them.

Projection (applied last, always):

- Customer: no cost, no SKU/barcode, no raw quantity, no scores;
  price only if `customer_agent.show_prices`, coarse availability band
  only if `show_stock`, out-of-stock dropped unless
  `catalog.show_out_of_stock`. Matched variant options survive.
- Owner-side staff/cashier: raw availability only with
  `inventory:read` (POS stock gate); cost only with
  `purchasing:read|finance:read|inventory:write` (existing
  `_may_see_cost` gate). Cashier default: neither cost nor raw stock.
- Owner with both gates: everything, including score/coverage.

## Flags (existing only, all closed)

| `PRODUCT_SEARCH_BM25` | `PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED` | Mode |
|---|---|---|
| off | false | LEGACY (today's behaviour) |
| off | true | EXACT |
| on | false | RANKED |
| on | true | EXACT_RANKED |

Documented (off) in `.env.example` beside the PP-OCR block. A
misspelled value of either flag fails safe to off/legacy with a loud
log — never a boot failure, never a 500, never silently on.

## Migration

`fe2026121211_product_search_exact_indexes` (indexes only,
`IF NOT EXISTS`, downgrade = drop), `down_revision = fe2026121207`.
Merged to main 2026-12-12 (509692e5) and possibly already applied in
production — it must not be renumbered or reparented. The marketing
chain that originally claimed fe2026121208–fe2026121210 was renumbered
above it instead: `fe2026121212_marketing_ig_formats` (down
fe2026121211) -> `fe2026121213_marketing_screens` ->
`fe2026121214_effect_ledger_transitions`, single head fe2026121214,
so a database already at fe2026121211 still runs all three. Indexes: normalised
colour/size/material/season/brand/category equality, `(tenant_id,
lower(sku))`, `(tenant_id, value)` identifiers, pg_trgm GIN on
`lower(sku)` and identifier value (partial-code contains), inventory
`(tenant_id, variant_id, warehouse_id)`, variant price.

## Performance shape

- Ranked candidate arms are each `LIMIT`-bounded and hard filters sit
  inside every arm before its limit. The lexical token-AND arm is
  confined to the seed candidates the indexed arms recalled
  (exact/FTS/trigram/attribute) — it no longer regex-scans every
  variant of the tenant per query. Attribute-word recall
  (material/season/brand/category/colour/size/SKU-barcode prefix and
  partial-code contains) is the index-served attribute arm.
- Stock aggregates are computed only when a stock/branch/minimum
  filter needs them pre-rank; otherwise price/stock hydrate fresh for
  final hits only.
- Corpus statistics (N/df/avgdl) are one aggregate over the tenant's
  documents per ranked query — the remaining O(catalogue) term, to
  cache or sample before very large catalogues flip BM25 on. The exact
  engine's free-text token-AND is likewise a regex scan; structured
  exact filters and code pins are index probes.
- Measured locally (Postgres 17, synthetic cycled catalogue, 2
  variants/product, `backend/scripts/dev/product_search_perf.py`;
  shape evidence only, not production numbers): ranked
  «قميص كتان أحمر» p50 ≈ 110 ms @1k products, ≈ 420 ms @10k,
  ≈ 1.1 s @50k; exact colour/size/material/stock ≈ 11/58/482 ms;
  exact SKU pin ≈ 4/15/11 ms; unified exact+ranked ≈ 134/731 ms and
  ≈ 3.6 s @50k (exact free-text scan dominates). Candidate SQL alone
  @10k ≈ 190 ms by EXPLAIN ANALYZE, exact arm ≈ 0.03 ms. Before
  flipping either flag on a catalogue in the tens of thousands: cache
  or sample corpus stats, and give exact free-text an index-served
  candidate prefilter.

## Activation checklist (not done here)

1. Luna live review + HAMED acceptance of this branch; merge to main
   only on his order (flags stay off through the merge).
2. Verify the fe2026121211 indexes exist in production (merged
   2026-12-12; marketing-next renumbered above it as
   fe2026121212–fe2026121214, flags off).
3. Flip exact first on one surface, golden + live check; then BM25;
   then both. Each flip is a measured decision, not a default.
   `PRODUCT_SEARCH_SURFACES` (default `global_search`) is the staging
   allowlist that makes "one surface" real: the two flags are
   deployment-wide, and a surface not named there stays legacy even
   with a flag on. Widen it explicitly per measured surface.
4. Decide catalogue total/sort contract extension and POS listing
   treatment before moving those surfaces; delete legacy paths only
   per surface after proof.
5. Cost hydration in contract hits (field + gate exist; engines do
   not return cost today) if a surface needs it from the contract.
