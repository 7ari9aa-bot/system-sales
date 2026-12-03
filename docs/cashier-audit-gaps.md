# تقرير فجوات منظومة الكاشير والمخزون

مصدره هدف `cashier-audit-gaps`. كل بند لازم يكون له دليل: ملف:سطر أو قياس حي على fihrist.world.
السيناريوهات المرجعية في `docs/cashier-scenarios.md` (48 سيناريو في 8 محاور).

## 1. جرد المسارات (route → hooks → API endpoints → مكوّنات)

| المسار | سطور | hooks | API endpoints | مكوّنات |
|---|---|---|---|---|
| `activity-log` | 157 | `activityAdapter`, `useActivity` | — | 4 |
| `exchanges.index` | 381 | `catalogAdapter`, `exchangeCart`, `exchangePlan`, `intentStore`, `money`, `pendingRefunds`, `posApi`, `returnPlan`, `tenderPlan`, `usePosSale` | `/activity/summaryX`, `/cashier/lib/searchText`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 9 |
| `exchanges.log` | 112 | `exchangesLog`, `usePosSale` | `/cashier/lib/period` | 4 |
| `expenses` | 188 | `expensesAdapter`, `useExpenses`, `useShifts` | `/cashier/lib/period` | 6 |
| `inventory.import` | 159 | `importCenter`, `importFlow`, `useImportCenter` | — | 6 |
| `inventory.index` | 316 | `stockAdapter`, `useCatalogWrite`, `useStock` | `/cashier/lib/material`, `/cashier/lib/stockDistribution`, `/pos/stock`, `/pos/stock/summary`, `/products/next-sku` | 9 |
| `inventory.movements` | 147 | `movementsAdapter`, `useMovements` | `/inventory/movements` | 4 |
| `inventory.stocktake` | 57 | `stocktakeAdapter`, `useStocktake` | — | 2 |
| `labels` | 182 | `labelsAdapter`, `usePurchasing`, `useStock` | — | 6 |
| `pos` | 710 | `catalogAdapter`, `customerRule`, `posApi`, `tenderPlan`, `usePosSale`, `useShifts` | `/activity/summaryX`, `/cashier/lib/searchText`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 18 |
| `products.$productId.edit` | 60 | `productEdit`, `useCatalogWrite` | `/cashier/lib/material`, `/cashier/lib/stockDistribution`, `/products/next-sku` | 2 |
| `products.index` | 7 | — | — | 1 |
| `products.new` | 6 | — | — | 1 |
| `purchases` | 265 | `purchasingAdapter`, `usePosSale`, `usePurchasing`, `useShifts` | `/cashier/lib/period` | 7 |
| `reports` | 259 | `inventoryValuation`, `salesReport`, `useCatalogWrite`, `useDeadStock`, `usePosSale`, `useProfitReport`, `useSellThrough`, `useShifts`, `useStock` | `/cashier/lib/period`, `/cashier/lib/stockDistribution`, `/products/next-sku` | 13 |
| `returns.index` | 250 | `intentStore`, `pendingRefunds`, `posApi`, `returnPlan`, `usePosSale` | `/activity/summaryX`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 9 |
| `returns.log` | 107 | `returnsLog`, `usePosSale` | `/cashier/lib/period`, `/pos/receipts` | 4 |
| `sales.$invoiceId` | 241 | `usePosSale`, `useShifts` | `/cashier/lib/period` | 3 |
| `sales.index` | 283 | `pendingRefunds`, `posApi`, `salesLog`, `usePosSale`, `useShifts` | `/activity/summaryX`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 9 |
| `shifts` | 175 | `closePlan`, `shiftAdapter`, `shiftState`, `useShifts`, `useTenantUsers` | `/pos/profiles`, `/pos/registers` | 8 |
| `supplier-returns` | 231 | `money`, `purchasingAdapter`, `usePosSale`, `usePurchasing`, `useShifts` | `/cashier/lib/period` | 2 |
| `suppliers` | 223 | `money`, `purchasingAdapter`, `usePosSale`, `usePurchasing` | `/cashier/lib/period` | 7 |

**المسارات:** 22 · **endpoints مستخدمة:** 60

## 1.1 كل endpoints الكاشير/المخزون

- `/activity/summaryX`
- `/cashier/lib/material`
- `/cashier/lib/period`
- `/cashier/lib/searchText`
- `/cashier/lib/stockDistribution`
- `/expenses/X/void`
- `/expenses/categories`
- `/inventory/balances`
- `/inventory/movements`
- `/inventory/movementsX`
- `/pos/held-carts/X`
- `/pos/profiles`
- `/pos/receipts`
- `/pos/receipts/X`
- `/pos/receipts/X/email`
- `/pos/receipts/search`
- `/pos/refunds/X/confirm`
- `/pos/refunds/X/reject`
- `/pos/refunds/pending`
- `/pos/registers`
- `/pos/registers/X/open-day`
- `/pos/registers/X/sales`
- `/pos/registers/X/working-session`
- `/pos/reports/dailyX`
- `/pos/reports/sales`
- `/pos/reports/top-products`
- `/pos/sessions/X`
- `/pos/sessions/X/cash-movements`
- `/pos/sessions/X/close`
- `/pos/sessions/X/close-preview`
- `/pos/sessions/X/drawer`
- `/pos/sessions/X/exchanges`
- `/pos/sessions/X/handover`
- `/pos/sessions/X/held-carts`
- `/pos/sessions/X/items`
- `/pos/sessions/X/quote`
- `/pos/sessions/X/receipts`
- `/pos/sessions/X/report`
- `/pos/sessions/X/return-policy`
- `/pos/sessions/X/returns`
- `/pos/sessions/X/scan`
- `/pos/sessions/X/voids`
- `/pos/sessionsX`
- `/pos/stock`
- `/pos/stock/X/reorder-level`
- `/pos/stock/products/X/reorder-level`
- `/pos/stock/summary`
- `/pos/stock/summaryX`
- `/pos/stockX`
- 
- `/pos/stocktakes`
- `/pos/stocktakes/X`
- `/pos/stocktakes/X/approve`
- `/pos/stocktakes/X/cancel`
- `/pos/stocktakes/X/counts`
- `/products/next-sku`
- `/reports/dead-stockX`
- `/reports/profit/by-variantX`
- `/reports/sell-throughX`
- `/suppliers/X`
