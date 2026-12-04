# Phase 1 Findings — commerce / pos / orders
Repo: /app/conversations/6b11d896e76a175cd117099e/repo
Scope: backend/app/modules/pos, backend/app/modules/orders
Mode: read-only deep review, severity P0–P3.
Format: F-C-nnn | title | category | severity | file:line | description | evidence | repro | impact | root cause | proposed fix | test needed | CONFIRMED/POTENTIAL


---
## Reviewer pass 2 — 2026-12-03 21:40 UTC (p1b_commerce_pos_orders)

Scope actually read (read-only, no repo changes):
`pos/router.py` (1462 L, all 60 routes), `pos/service.py` (5360 L — record_sale, return_sale,
_cap_to_unreturned_value, _return_line_totals, void_sale, close_session, _record_close,
confirm_refund, reject_refund, _settle_refund, list_* queries), `pos/tender.py` (full),
`pos/stock_view.py` (queries), `orders/service.py` (transitions, reconcile, get/reserve),
`orders/money.py`, `orders/deposit_service.py`, `orders/routers/_deps.py` + all sub-routers,
`core/idempotency.py` (policy allow-list + middleware semantics).

Method: `wc -l` sizing → route inventory via `@router.` grep → read the money-critical
functions → static scan of every `select(...)` in both modules for a missing `tenant_id`
(python window scan, 5 hits, all manually cleared) → `session.get(` grep (0 hits).

### F-C-001 | POS sale double-submit is protected only when the client volunteers `Idempotency-Key`
- **category:** double-submit / idempotency
- **severity:** P2
- **file:line:** `backend/app/modules/pos/router.py:642`; `backend/app/modules/pos/service.py:1481,1670,1681`; policy in `backend/app/core/idempotency.py:115-142`
- **description:** The till's money routes are on the idempotency allow-list (`"/api/v1/pos"`), but the
  header is optional (`= None`) and the middleware only guards when it is present. Nothing in the
  sale path derives a natural key, so two identical requests without the header are two sales.
- **evidence:**
  ```python
  idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=100)] = None,
  ```
  ```python
  # core/idempotency.py should_guard()
  """...the header is checked separately because its absence must leave the route's plain semantics."""
  ```
  The service-level key is used only to tag the customer-account ledger rows:
  ```python
  idempotency_key=f"sale:{idempotency_key}" if idempotency_key else None,
  ```
  i.e. with no header, `record_sale` has no dedupe at all — it creates order → `add_payment` →
  `confirm_sale` (stock decrement) → `PosCashMovement` → receipt, every time.
- **repro:** `POST /api/v1/pos/registers/{id}/sales` twice with an identical body and no
  `Idempotency-Key` (double tap, or a client retry after a lost response on a flaky shop network).
  Result: two orders, two captured payments, stock decremented twice, two `cash_sale` drawer rows.
- **impact:** duplicate charge and duplicate stock decrement on the single highest-value endpoint in
  the product; the shop only finds it in the drawer variance at close.
- **root cause:** opt-in idempotency (backwards-compatible default) applied to a route where the
  client is a browser POS screen that does not generate a key.
- **proposed fix:** require the header on the POS money routes (428/400 when absent) once the
  frontend sends it, or derive a server-side natural key (`register_id + sorted cart + actor + a
  short window`) and refuse a second sale inside it.
- **test needed:** two identical `record_sale` calls without a header must produce one order; with
  the same header, the second must replay (`Idempotency-Replayed`) and leave one order.
- **status:** CONFIRMED (code path), impact CONFIRMED by inspection.

### F-C-002 | `list_cash_movements` is an unbounded list query
- **category:** unbounded list query
- **severity:** P3
- **file:line:** `backend/app/modules/pos/service.py:507-524`, route `pos/router.py:770-786`
- **description:** `GET /pos/sessions/{id}/cash-movements` returns every movement row for the session
  with no `limit`/`offset`, unlike `list_sessions` (le=500) and the orders list (cursor + le=200).
- **evidence:**
  ```python
  select(PosCashMovement)
  .where(PosCashMovement.tenant_id == tenant_id, PosCashMovement.session_id == session_id)
  .order_by(PosCashMovement.created_at.desc())
  ```
  no `.limit(...)`.
- **repro:** open a session, add 5,000 `cash_drop` rows, `GET` the endpoint — full table slice in one
  response and one Python list.
- **impact:** bounded per session in practice, so slow/large responses rather than a cross-tenant
  leak; a long-lived drawer (a shop that never closes) makes it grow without limit.
- **root cause:** the per-session read was written before the paging convention landed.
- **proposed fix:** add `limit: Query(ge=1, le=500) = 100` + `offset`, mirroring `list_sessions`.
- **test needed:** endpoint refuses `limit=501` and honours `limit`/`offset`.
- **status:** CONFIRMED.

### F-C-003 | Pending-refund queue is tenant-wide, and `confirm_refund` is not tied to a shift
- **category:** tenant/drawer scoping + authorization asymmetry
- **severity:** P3
- **file:line:** `pos/service.py:4777-4818` (list), `:4822-4890` (confirm), `:4583-4700` (reject)
- **description:** `list_pending_refunds` filters on `tenant_id` + `status == "pending"` only — no
  session, register or cashier scope — so the queue a cashier sees on mount contains reversals
  promised at other drawers. `confirm_refund` then applies a state change to any of them with no
  session/ownership check, while its sibling `reject_refund` **does** enforce
  `_ensure_holds_shift` + `_ensure_session_current` for the cash-replacement path.
- **evidence:**
  ```python
  .where(Refund.tenant_id == tenant_id, Refund.status == "pending")
  ```
  ```python
  # confirm_refund: lock + status check, then straight to the money state
  if row.status != "pending": raise ConflictError(...)
  row.status = "processed"; ...
  await OrderService.apply_refunded_payment_states(session, tenant_id, order, [payment.id])
  ```
  vs `reject_refund`:
  ```python
  PosService._ensure_holds_shift(open_session, actor_user_id, override=override)
  PosService._ensure_session_current(open_session, tz=...)
  ```
  Route permission is only `orders:write` (`PosWriteCtx`) on both, not `pos:override`.
- **repro:** cashier A (register 1) opens `/pos/refunds/pending`, sees a card reversal rung at
  register 2 by cashier B, and confirms it with a made-up terminal reference.
- **impact:** a reversal can be marked `processed` (payment → `refunded`, customer lifetime value
  moved) by a cashier who never touched that drawer and without the terminal reference being real;
  the confirming record does not say which shift proved it.
- **root cause:** the queue was built as a tenant-level "promises" list for the reload case and the
  confirm action inherited that scope.
- **proposed fix:** filter the queue by the open session/register (or show `register_code` and
  require the actor to hold the shift that created the refund); gate `confirm` on `pos:override`
  or shift ownership, as `reject` already does.
- **test needed:** a cashier who does not hold the refund's shift gets 403 on confirm; the queue
  excludes another register's pending rows.
- **status:** CONFIRMED (code), impact POTENTIAL (depends on multi-register shops).

### F-C-004 | The day can be closed with card/wallet reversals still pending
- **category:** session/shift arithmetic
- **severity:** P3
- **file:line:** `pos/service.py:1846-2040` (`close_session`), `:2234-2350` (`_record_close`)
- **description:** `close_session` refuses on an uncounted drawer, a missing variance reason, an
  unapproved variance and an uncounted card total — but never looks at `Refund.status == "pending"`
  for the session. The Z report is recorded while money is still owed to customers; those reversals
  are confirmed (or rejected) afterwards against a day that is already closed, with no
  reconciliation row and no change to the stored closing balance.
- **evidence:** the guard set in `close_session` is `drawer_on`/`counted`/`settle_methods`/`missing`;
  `_record_close` then computes `closing_balance` from `_day_totals` and writes
  `pos.session.closed`. No query on `Refund` anywhere in either function.
- **repro:** return a card sale (refund row written `pending`), then close the shift with a correct
  cash count → close succeeds; `GET /pos/sessions/{id}` shows a closed day with an outstanding
  reversal that no close document mentions.
- **impact:** the shift's takings are declared final while part of the day's refund liability is
  still open; the cashier who closes is never told what is outstanding, so the promise can be
  forgotten (the exact failure `list_pending_refunds` was added to prevent, one step later).
- **root cause:** the close guard list grew per-incident and the pending-reversal case was never
  added.
- **proposed fix:** include `pending_refunds` (count + amount) in `close_preview`, and block the
  close (or require an explicit acknowledgement) when the session has any.
- **test needed:** a session with one pending refund refuses `close_session` until it is confirmed or
  rejected.
- **status:** POTENTIAL (no data loss proven; the gap is completeness of the close).

### F-C-005 | Return cap uses truthiness on a money field to decide "is the clamp known"
- **category:** Decimal / refund cap
- **severity:** P3
- **file:line:** `pos/service.py:3518-3523` (`_cap_to_unreturned_value`)
- **description:** The per-variant ceiling is `min(computed, stored line total)` — but only when the
  stored total is truthy. A line stored as exactly `0.00` takes the un-clamped `computed` branch.
- **evidence:**
  ```python
  value = {
      v: min(w, Decimal(str(sold[v]["line_net"]))) if sold[v]["line_net"] else w
      for v, w in zip(variants, whole, strict=True)
  }
  ```
- **repro:** construct an order line whose stored `total` is `0.00` but whose recomputed refund `w`
  is non-zero (e.g. a line discount stored on the item but not reflected in `total`). The variant's
  ceiling then becomes `w` instead of `0.00`.
- **impact:** latent over-refund on one variant; not reachable with today's consistent write path
  (a 100% discount makes `w` zero too), which is why it is P3 rather than P1.
- **root cause:** `if <money>` used as a None-check on a `Decimal` column that is `NOT NULL`.
- **proposed fix:** `if sold[v]["line_net"] is not None` (and treat a stored `0.00` as a real cap).
- **test needed:** `_cap_to_unreturned_value` with a zero-valued line returns `0.00` for that variant.
- **status:** POTENTIAL.

### F-C-006 | Closing a day silently deletes every parked cart
- **category:** session/shift data handling
- **severity:** P3
- **file:line:** `pos/service.py:2268-2280` (`_record_close`)
- **description:** `_record_close` runs `delete(PosHeldCart).where(tenant, session)` in the same
  transaction as the close. The baskets are not archived and no per-cart record survives.
- **evidence:**
  ```python
  await session.execute(
      delete(PosHeldCart).where(
          PosHeldCart.tenant_id == tenant_id, PosHeldCart.session_id == pos_session.id
      )
  )
  ```
- **impact:** mitigated — the comment states the close preview reports the count before confirming,
  and a held cart books no money/reserves no stock, so no financial figure is wrong. Residual risk is
  losing a cashier's basket with no audit trail of what it held.
- **proposed fix:** soft-delete (`released_at`/`status='expired'`) or copy the payload into the
  `pos.session.closed` event before deleting.
- **status:** CONFIRMED (behaviour), severity deliberately low.

### Verified sound (checked, no finding) — useful for Phase 2 scoping
- **Money/Decimal:** `orders/money.py` is a disciplined pure rule set (`to_money` quantizes HALF_UP
  before any comparison, `positive_money` rounds before the `> 0` test, `order_balance` nets refunds,
  `reconciliation_refusal` blocks captured→failed). `pos/tender.py` mirrors it (finite check +
  quantize, `paid > total` refused, change only from cash `tendered`). No `float(`/`round(` anywhere
  in either module except a `float("inf")` guard in `receipt_settings.py:55`.
- **Return/refund caps:** quantity cap (`sold − already returned`), money cap
  (`_cap_to_unreturned_value`, invoice-level + per-variant, last units take the remainder), restock
  cap (separate), return window (`pos.return_max_days`), and the "no POS sale receipt → 404" guard
  that stops a website/marketplace order being refunded through a till drawer.
- **Concurrency:** `return_sale` and `void_sale` lock the `Order` row `FOR UPDATE` before reading
  returned quantities; `close_session`/`record_sale`/`add_cash_movement` lock the `PosSession` row;
  `confirm_refund`/`reject_refund` lock the `Refund` row; order→payment lock order is documented and
  followed in `reconcile_payment`.
- **State machines:** `TRANSITIONS`, `_PROCESS_TRANSITIONS` and `SHIPMENT_TRANSITIONS` are explicit
  dicts with terminal states as empty sets and a single `require_transition` guard; `_record_close`
  is idempotent (`if status == "CLOSED": return`) so a concurrent close cannot announce the day twice.
- **Tenant filter:** every `select(...)` in both modules carries `tenant_id` (window scan over 109
  selects found 5 candidates, each manually cleared — join conditions, subqueries over an already
  filtered base, or a `collected/refunded` pair built from tenant-scoped subqueries). No
  `session.get(` anywhere in `pos/` or `orders/`, so there is no PK lookup that bypasses the filter.
- **Permissions:** both routers gate the whole object (`_pos_gate` → `workspace_gate("retail.core")`,
  `_sales_gate` → same) and every route carries an explicit alias (`orders:read`, `orders:write`,
  `pos:override`, `settings:write`, `inventory:read/write`); deposits are correctly on
  `settings:write`, not `orders:write`.
- **List queries:** orders list is cursor-paginated (`limit le=200`), `list_sessions` is
  `le=500`, stock view/`browse` are paged; `list_pending_refunds` caps at 50.

### Severity-sorted table

| ID | Title | Category | Sev | File:line | Status |
|----|-------|----------|-----|-----------|--------|
| F-C-001 | POS sale double-submit protected only by an optional `Idempotency-Key` | double-submit / idempotency | P2 | pos/router.py:642; pos/service.py:1481,1670,1681 | CONFIRMED |
| F-C-002 | `list_cash_movements` unbounded (no limit/offset) | unbounded list query | P3 | pos/service.py:507-524 | CONFIRMED |
| F-C-003 | Pending-refund queue tenant-wide; `confirm_refund` has no shift/register scope | scoping + authz asymmetry | P3 | pos/service.py:4777-4818, 4822-4890 | CONFIRMED (impact POTENTIAL) |
| F-C-004 | Day can be closed with pending card/wallet reversals | session/shift arithmetic | P3 | pos/service.py:1846-2040, 2234-2350 | POTENTIAL |
| F-C-005 | Return cap uses truthiness on a money field | Decimal / refund cap | P3 | pos/service.py:3518-3523 | POTENTIAL |
| F-C-006 | Close silently deletes all held carts (no audit trail) | session data handling | P3 | pos/service.py:2268-2280 | CONFIRMED (mitigated) |

No P0 or P1 findings in `pos/` or `orders/`: the money path (quantization, refund caps, tender
arithmetic, close arithmetic, row locking, tenant filters) holds up under reading, and the
money-critical tables are reached only through `FOR UPDATE`-serialised service methods.
