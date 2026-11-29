# Constraint ownership: what is the store's and what is the account's

Every uniqueness rule in the apparel app, decided one by one. The rule behind the decisions is the
one the owner gave: **a commercial fact about one shop's products, stock, sales, customers or
money belongs to that shop (the workspace); identity, subscriptions, security, infrastructure and
numbering sequences belong to the account (the tenant).**

"Store" means a workspace (a business the owner runs). "Branch" means a Location inside it.

## Moved to the store

| Constraint | Table | Before | Now | Why |
| --- | --- | --- | --- | --- |
| Product slug | `products` | `(tenant_id, slug)` | `(tenant_id, workspace_id, slug)` | Two stores sell a "basic-tee"; neither is a duplicate. Closed in `d123659` / `fe2026112902`. |
| Variant SKU | `product_variants` | `(tenant_id, sku)` | `(tenant_id, workspace_id, sku)` | A SKU is the shop's own catalogue key, not the account's. Same commit. |
| Brand name | `brands` | `(tenant_id, name)` | `(tenant_id, workspace_id, name)` | Two stores may both carry "Nike". Same commit. |
| POS code | `pos_terminals` | `(tenant_id, code)` | `(tenant_id, workspace_id, code)` | A till name is a property of one store. Same commit. |
| Purchase order number | `purchase_orders` | `(tenant_id, number)` | `(tenant_id, workspace_id, number)` | Each store buys on its own paperwork. Same commit. |
| Size set name | `shop_size_sets` | `(tenant_id, name)` | `(tenant_id, workspace_id, name)` | "Men's" is the store's own rack vocabulary; a second store may name its own. `fe2026112907`. |
| Colour name | `shop_colours` | `(tenant_id, name)` | `(tenant_id, workspace_id, name)` | "بيج" is the same colour in both branches of one owner, and a second store may name its own. `fe2026112907`. |
| Price list code | `price_lists` | `(tenant_id, code)` | `(tenant_id, workspace_id, code)` | Pricing is a commercial decision of one store. `fe2026112907`. |
| Discount rule code | `discount_rules` | `(tenant_id, code)` | `(tenant_id, workspace_id, code)` | An offer is run by the store that pays for it. `fe2026112907`. |

All of these use `NULLS NOT DISTINCT`, so a row that carries no workspace (`workspace_id IS NULL`)
is still unique against itself. Without it Postgres treats every NULL as distinct and the index
would stop constraining anything.

## Kept on the account, on purpose

| Rule | Table | Decision | Why |
| --- | --- | --- | --- |
| Expense number | `expenses` `(tenant_id, number)` and `document_counters` `(tenant_id, kind, year)` | **Stays tenant-wide.** | A document number is a sequence, not a commercial choice. Two stores numbering independently would both produce `EXP-2026-0001`, and the account's ledger and audit trail would contain two different expenses under one reference. One sequence per account keeps a number meaning one thing. If the owner later wants per-store sequences, the counter, the number format and the ledger reference all move together, in one migration, not one at a time. |
| Supplier identity | `suppliers` | **No uniqueness added.** The table has no code column and no unique rule today. | Suppliers are already scoped to the store (`workspace_id`). Adding a unique name would refuse a legitimate case: two branches buying from two different traders who both call themselves "النور" would be blocked. A supplier is identified by its row, and a code can be added later as an optional field with its own store-scoped rule. |
| Goods receipt / supplier return numbers | `goods_receipts`, `supplier_returns` | **Stay tenant-wide.** | Same reasoning as the expense number: they are documents in one account's audit trail. |

## Branch limits

`organization.multi_branch` and `organization.max_branches` are enforced on **Locations**, counted
per tenant (`HierarchyService._assert_branch_allowed`). A workspace is a business, not a branch, so
creating a second business no longer counts against the branch limit. The signup answer
(`business.branches_count`) writes the Locations it describes
(`HierarchyService.ensure_signup_locations`), and `fe2026112906` gave every existing workspace the
one branch it was already operating.
