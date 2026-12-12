# Product Search Contract — one path for every surface

Status: contract + tests only. **All flags off, no surface rewired yet,
no migration, no config change.** Base: `main` `1e130d24`.
Engines studied: `feat/product-search-bm25-rrf` `4dc55442`,
`feat/product-search-foundation` `ab4220ad` (both branched from
`52137bc8`, 4 commits behind main).

## Why

Product search today is four parallel paths with four behaviours:

| Surface | Current path | Facts it computes itself |
|---|---|---|
| Global search | `app/core/search.py` `PostgresSearch` | title/snippet only |
| Catalogue page | `CatalogService.search_products` | page + total, cost gate in router |
| Cashier (POS) | `StockViewService.list_stock` (`/pos/stock`) | barcode/price/cost/on-hand per variant |
| Owner assistant | `si_product_lookup` (`products:read`) | variants, prices, stock/branch, cost w/ purchasing |
| Customer agent | `agents/customer/tools/catalog.py` `_search_catalog` | own SQL, tiered price, availability bands, `show_prices`/`show_stock`/`show_out_of_stock` settings |

`backend/app/core/product_search_contract.py` is the single contract
they converge on. Surfaces build a server-side `SearchContext` +
tenant-free `ProductSearchRequest`, call `UnifiedProductSearch.search`,
and phrase the `ProductSearchResult` (hits or honest abstention).

## Contract map

```
surface ── SearchContext(tenant_id from session/channel binding,
│                        surface, audience, permission_codes,
│                        resolved customer show_* settings)
│         ProductSearchRequest(query, hard filters, limit, offset)
│                        └─ no tenant/audience/permission field exists
▼
UnifiedProductSearch.search
  ├─ permission gate (owner: products:read|inventory:read; customer: binding)
  ├─ customer status forced to "active"
  ├─ mode from existing flags only (see below)
  │    LEGACY        → injected legacy callable (today's behaviour)
  │    EXACT         → exact_attribute_search        → from_exact_hits
  │    RANKED        → search_products_ranked        → from_ranked_result
  │    EXACT_RANKED  → exact allowed-set ∩ ranked order (merge_exact_ranked)
  ├─ unsupported hard filter → abstain(unsupported_filter), never dropped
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

Filter superset: colours/sizes (multi), material, season, price range,
in-stock/min-available, warehouses (multi), SKU, barcode, category,
brand, status. Exact engine lacks category/brand predicates; ranker
takes single colour/size/warehouse and lacks season/min-available/
non-active status/SKU-barcode-as-filter. Single-engine modes abstain on
what they cannot honour; `EXACT_RANKED` covers the full superset
(exact enforces, ranker orders, merge drops outside the allowed set).

Freshness: price/stock are read by the engine in its own query from
`product_variants.price` / `inventory_balances`, never from an index;
in `EXACT_RANKED` the exact row's numbers win. Tiered customer pricing
stays a post-contract surface step, as today.

Projection (applied last, always):

- Customer: no cost, no SKU/barcode, no raw quantity, no scores;
  price only if `customer_agent.show_prices`, coarse availability band
  only if `show_stock`, out-of-stock dropped unless
  `catalog.show_out_of_stock`. Matched variant options survive.
- Owner-side staff/cashier: raw availability only with
  `inventory:read` (POS stock gate); cost only with
  `purchasing:read|finance:read|inventory:write` (existing `_may_see_cost`
  gate). Cashier default: neither cost nor raw stock.
- Owner with both gates: everything, including score/coverage.

## Flags (existing only, all closed)

| `PRODUCT_SEARCH_BM25` | `PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED` | Mode |
|---|---|---|
| off | false | LEGACY (today's behaviour) |
| off | true | EXACT |
| on | false | RANKED |
| on | true | EXACT_RANKED |

No new flag and no `config.py` edit in this branch — deliberately, see
conflicts. Unknown BM25 value raises, matching the BM25 branch.

## Conflict map (verified with `git merge-tree`, 2026-12-12)

| Pair | Result |
|---|---|
| BM25 `4dc55442` × main `1e130d24` | **Conflict: `backend/app/core/config.py` only.** Both insert after `marketing_media_readiness` (BM25 adds `product_search_bm25`, main added the PP-OCR block). Resolution: keep both blocks; trivial. |
| Foundation `ab4220ad` × main | Clean. Its config insert anchors at `meta_instagram_insights_enabled`, untouched by main. |
| BM25 × Foundation | Clean (different config anchors, disjoint files). |
| This contract branch × any of the three | Clean by construction: only new files (`product_search_contract.py`, its test, this doc), no config/migration/search edits. |

Migration: foundation adds `fe2026121208` (`down_revision =
fe2026121207`); main's head is still `fe2026121207` (main edited
`fe2026121204` in place, added no revision). Chain stays single-headed
after merge — re-verify no other in-flight branch has claimed
`fe2026121208` before merging (other product-search branches exist:
`feat/product-search-fts-trgm`, `feat/product-search-golden-baseline`).
Indexes only, `IF NOT EXISTS`, downgrade = drop; safe to land while the
flag is off, but it is still a production migration when main deploys —
that timing is HAMED/Luna's call, not this branch's.

`.env.example`: neither engine branch documents its flag there (main
added PP-OCR entries). Add both flags (off) in the merge that lands
each engine.

## Safe merge order

1. **This contract branch** → main. New files only, nothing calls it,
   flags untouched. Zero behaviour change.
2. **Foundation** (`ab4220ad`) → main. Clean merge; migration
   `fe2026121208` + exact engine, flag off, no surface exposes it.
   Document flag in `.env.example` in the same merge.
3. **BM25** (`4dc55442`) → main. Resolve the single `config.py`
   conflict (keep PP-OCR block + `product_search_bm25 = "off"`).
   `search.py` arm stays unreachable while off.
4. **Wiring branch** (separate, after 1–3): bind the three engine
   callables in one place (`exact_attribute_search`,
   `search_products_ranked`, legacy per-surface), then move surfaces
   one at a time behind the still-closed flags: global search →
   catalogue → cashier → owner assistant → customer agent (last: it
   carries tiered pricing + show_* settings semantics to preserve).
   Each surface move is behaviour-identical while flags are off.
5. Flag flips are separate, measured decisions (golden tests + live
   check), exact first, then BM25, then both.

Never merge 2/3 in the opposite order with a flag flip in between:
`EXACT_RANKED` assumes both engines present.

## Remaining (not in this branch)

- Wiring + per-surface migration (step 4) and deleting the four
  private paths once each surface is proven on the contract.
- Catalogue page needs total-count + sort semantics the contract does
  not carry yet (`candidates_considered` is not a catalogue total);
  decide before moving that surface.
- POS stock view is a full variant listing (limit 500, reorder levels),
  not a search; contract covers its term/barcode lookup, not the
  listing. Do not force it.
- Cost: neither engine returns cost today; contract field + gate exist,
  hydration is wiring-branch work.
- Customer tiered price + restock labels stay surface-side post-steps;
  contract band (`in_stock|low_stock|out_of_stock`, low ≤ 3) must be
  reconciled with the customer agent's existing Arabic bands at wiring.
- Golden/live verification of each engine and of flag flips.
