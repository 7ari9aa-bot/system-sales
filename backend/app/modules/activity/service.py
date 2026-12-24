"""ACTIVITY feed: one timeline over the real business tables (operations log).

Nothing is copied into a second "log" table where a source table exists: a copy can drift
from the books (a sale posted but the log write lost). The feed is a read-only UNION over
the tables that ARE the record, so what it shows is, by construction, what happened.
The three audit-sourced kinds (price_change, permission_change, login) read the existing
append-only ``audit_logs``; settings_change reads ``tenant_settings_history``. No new
table was needed.

Every branch yields the same structured shape — occurred_at, kind, ref_id, doc, amount,
quantity, actor, approver, subject (+id/type for the profile link), before, after, reason,
detail (a machine token or the customer's own text, never pre-baked Arabic), value_pct and
severity. The frontend localizes; the backend emits no Arabic strings.

Severity / exception policy (documented threshold, HAMED default 2026-12-24):
* exception kinds: void, discount, price_change, cash_movement out, stock_adjustment,
  settings_change, permission_change — plus a shift close whose variance is non-zero.
* the daily owner digest (not instant spam) reports exceptions above the alert
  threshold: any void / price_change / permission_change, a discount above
  ``DISCOUNT_ALERT_PCT`` percent of the invoice, or a drawer variance whose absolute
  value reaches ``VARIANCE_ALERT_AMOUNT``. See ``digest_counts``.
* per-actor exception rates hide below ``MIN_SALES_FOR_RATE`` sales (small-sample
  guard: a rate on three invoices is an accusation, not a fact).

Two traps the shapes below avoid on purpose:

* a RETURN receipt's order carries the ORIGINAL order total; the money handed back is the sum
  of its return lines (a 120.00 refund on a 590.00 order must read 120.00),
* an exchange is stored as a return receipt plus a sale receipt in one transaction; the sale
  receipt names the return it was traded against (``pos_receipts.exchange_return_receipt_id``),
  so the pair is ONE «استبدال» row worth the difference. The sale and return branches skip both
  halves, which keeps the timeline from reading an exchange as a separate sale and return.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql import like_pattern

KINDS = (
    "sale",
    "void",
    "return",
    # An exchange is a pair: a new sale receipt that points at the return it was traded against.
    # It is its own kind so the owner can read «استبدال» instead of guessing at a sale plus a
    # return that share an instant.
    "exchange",
    "discount",
    "price_change",
    "cash_movement",
    "customer_account",
    "purchase",
    "supplier_return",
    "supplier_payment",
    "expense",
    "inventory",
    "stock_adjustment",
    "shift",
    "settings_change",
    "permission_change",
    "login",
    "catalog",
)

#: Kinds that are exceptions by definition (the "exceptions only" toggle). A shift close
#: joins them only when its variance is non-zero; that is decided per row in SQL.
EXCEPTION_KINDS = (
    "void",
    "discount",
    "price_change",
    "cash_movement",
    "stock_adjustment",
    "settings_change",
    "permission_change",
)

#: Daily-digest alert thresholds (see module docstring).
DISCOUNT_ALERT_PCT = Decimal("10")
VARIANCE_ALERT_AMOUNT = Decimal("50")
#: Per-actor rates are hidden below this many sales in the window.
MIN_SALES_FOR_RATE = 20
#: Hard cap for the server-side CSV export; above it the caller narrows the range.
EXPORT_CAP = 50_000

# Every branch yields the _COLS shape. The tenant filter is spelled out in each branch as
# well as enforced by RLS: the feed must be safe even on a connection that has not bound
# a tenant. ``detail`` is a machine token (``opened``, ``closed``, a movement reason, a
# lifecycle state) or the shop's own text (item titles, expense description); the screen
# localizes the tokens.
_N = "NULL::numeric"
_T = "NULL::text"
_U = "NULL::uuid"
_I = "NULL::int"
_SOURCES: dict[str, str] = {
    "sale": f"""
        SELECT r.issued_at AS occurred_at, 'sale' AS kind, r.id AS ref_id, r.number AS doc,
               o.grand_total AS amount, {_I} AS quantity,
               COALESCE(r.sold_by_user_id, s.cashier_user_id) AS actor_id,
               {_U} AS approver_id, c.name AS subject, o.customer_id AS subject_id,
               'customer' AS subject_type, {_T} AS before_value, {_T} AS after_value,
               {_T} AS reason, '' AS detail, {_N} AS value_pct, 'normal' AS severity
          FROM pos_receipts r
          JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
          LEFT JOIN customers c ON c.id = o.customer_id AND c.tenant_id = r.tenant_id
          LEFT JOIN pos_sessions s ON s.id = r.session_id AND s.tenant_id = r.tenant_id
         WHERE r.tenant_id = :tenant AND r.kind = 'sale'
           AND r.exchange_return_receipt_id IS NULL
    """,
    # A void is NOT a return: it says "this sale should never have existed". It is its own
    # document (POS-VOID-) against the original receipt, and it carries the reason the
    # manager typed. The money shown is the sale that was reversed.
    "void": f"""
        SELECT r.issued_at, 'void', r.id, r.number, o.grand_total, {_I}, r.sold_by_user_id,
               {_U}, c.name, o.customer_id, 'customer', orig.number, {_T},
               COALESCE((
                   SELECT min(replace(rf.reason, 'void: ', ''))
                     FROM refunds rf
                     JOIN order_payments op
                       ON op.id = rf.payment_id AND op.tenant_id = rf.tenant_id
                    WHERE op.tenant_id = r.tenant_id AND op.order_id = r.order_id
                      AND rf.reason LIKE 'void:%'
               ), ''),
               'void', {_N}, 'exception'
          FROM pos_receipts r
          JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
          JOIN pos_receipts orig
            ON orig.order_id = r.order_id AND orig.tenant_id = r.tenant_id AND orig.kind = 'sale'
          LEFT JOIN customers c ON c.id = o.customer_id AND c.tenant_id = r.tenant_id
         WHERE r.tenant_id = :tenant AND r.kind = 'void'
    """,
    "return": f"""
        SELECT r.issued_at, 'return', r.id, r.number,
               COALESCE(SUM(l.refund_total), 0), COALESCE(SUM(l.quantity), 0)::int,
               COALESCE(r.sold_by_user_id, s.cashier_user_id), {_U},
               string_agg(DISTINCT COALESCE(pr.title, v.sku, ''), ' ، '),
               o.customer_id, 'customer', {_T}, {_T},
               string_agg(DISTINCT l.reason, ' ، ') FILTER (WHERE l.reason IS NOT NULL),
               'return', {_N}, 'normal'
          FROM pos_receipts r
          JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
          LEFT JOIN pos_return_lines l ON l.receipt_id = r.id AND l.tenant_id = r.tenant_id
          LEFT JOIN product_variants v ON v.id = l.variant_id AND v.tenant_id = r.tenant_id
          LEFT JOIN products pr ON pr.id = v.product_id AND pr.tenant_id = r.tenant_id
          LEFT JOIN pos_sessions s ON s.id = r.session_id AND s.tenant_id = r.tenant_id
         WHERE r.tenant_id = :tenant AND r.kind = 'return'
           AND NOT EXISTS (
               SELECT 1 FROM pos_receipts x
                WHERE x.tenant_id = r.tenant_id AND x.exchange_return_receipt_id = r.id
           )
         GROUP BY r.id, r.issued_at, r.number, r.sold_by_user_id, s.cashier_user_id,
                  o.customer_id
    """,
    # The exchange pair as ONE row: the money that changed hands is the difference.
    "exchange": f"""
        SELECT r.issued_at, 'exchange', r.id, r.number,
               o.grand_total - COALESCE((
                   SELECT SUM(l.refund_total) FROM pos_return_lines l
                    WHERE l.receipt_id = ret.id AND l.tenant_id = r.tenant_id
               ), 0),
               {_I}, COALESCE(r.sold_by_user_id, s.cashier_user_id), {_U},
               c.name, o.customer_id, 'customer', ret.number, {_T}, {_T},
               'exchange', {_N}, 'normal'
          FROM pos_receipts r
          JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
          JOIN pos_receipts ret
            ON ret.id = r.exchange_return_receipt_id AND ret.tenant_id = r.tenant_id
          LEFT JOIN customers c ON c.id = o.customer_id AND c.tenant_id = r.tenant_id
          LEFT JOIN pos_sessions s ON s.id = r.session_id AND s.tenant_id = r.tenant_id
         WHERE r.tenant_id = :tenant AND r.kind = 'sale'
           AND r.exchange_return_receipt_id IS NOT NULL
    """,
    # A discount row beside its sale: the money taken off, as a percent of the invoice
    # before discount. ``orders.discount_total`` is typed + line + offer composed (the
    # offer share is not stored separately), so the row honestly reads "discount", and
    # the approver stays NULL: a manager-PIN discount approval is not persisted on the
    # receipt today, and inventing one would be worse than the gap.
    "discount": f"""
        SELECT r.issued_at, 'discount', r.id, r.number, o.discount_total, {_I},
               COALESCE(r.sold_by_user_id, s.cashier_user_id), {_U},
               c.name, o.customer_id, 'customer',
               o.subtotal::text, o.grand_total::text, {_T}, 'discount',
               CASE WHEN o.subtotal > 0
                    THEN round(o.discount_total * 100 / o.subtotal, 2) END,
               'exception'
          FROM pos_receipts r
          JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
          LEFT JOIN customers c ON c.id = o.customer_id AND c.tenant_id = r.tenant_id
          LEFT JOIN pos_sessions s ON s.id = r.session_id AND s.tenant_id = r.tenant_id
         WHERE r.tenant_id = :tenant AND r.kind = 'sale' AND o.discount_total > 0
    """,
    # Price edits are written to audit_logs at the change sites (catalog/pricing) with
    # old -> new; rows from before that wiring simply do not exist, never fabricated.
    "price_change": f"""
        SELECT a.created_at, 'price_change',
               CASE WHEN a.resource_id ~ '^[0-9a-f-]{{36}}$'
                    THEN a.resource_id::uuid ELSE a.id END,
               COALESCE(v.sku, 'PRICE-' || upper(left(a.id::text, 8))),
               (a.after ->> 'price')::numeric, {_I}, a.actor_user_id, {_U},
               COALESCE(pr.title, a.after ->> 'sku'), v.product_id, 'product',
               a.before ->> 'price', a.after ->> 'price',
               a.after ->> 'field', 'price_change', {_N}, 'exception'
          FROM audit_logs a
          LEFT JOIN product_variants v
            ON v.id::text = a.resource_id AND v.tenant_id = a.tenant_id
          LEFT JOIN products pr ON pr.id = v.product_id AND pr.tenant_id = a.tenant_id
         WHERE a.tenant_id = :tenant AND a.action = 'pricing.price_changed'
    """,
    # Drawer money moved by hand. cash_sale/cash_refund rows are the sell flow's own
    # ledger legs — the sale/return rows already tell that story, so they stay out.
    "cash_movement": f"""
        SELECT m.created_at, 'cash_movement', m.id,
               'CASH-' || upper(left(m.id::text, 8)),
               CASE WHEN m.direction = 'out' THEN -m.amount ELSE m.amount END,
               {_I}, m.created_by_user_id, {_U}, {_T}, m.session_id, 'shift',
               {_T}, {_T}, m.notes, m.reason || ' / ' || m.direction, {_N},
               CASE WHEN m.direction = 'out' THEN 'exception' ELSE 'normal' END
          FROM pos_cash_movements m
         WHERE m.tenant_id = :tenant
           AND m.reason IN ('pay_in', 'pay_out', 'cash_drop', 'float_adjust')
    """,
    "customer_account": f"""
        SELECT e.created_at, 'customer_account', e.id,
               'ACC-' || e.seq::text, e.amount, {_I}, e.actor_user_id, {_U},
               c.name, e.customer_id, 'customer',
               (e.balance_after - e.amount)::text, e.balance_after::text,
               e.reason, e.entry_type, {_N},
               CASE WHEN e.entry_type IN ('adjustment', 'reversal')
                    THEN 'exception' ELSE 'normal' END
          FROM customer_ledger e
          LEFT JOIN customers c ON c.id = e.customer_id AND c.tenant_id = e.tenant_id
         WHERE e.tenant_id = :tenant
    """,
    # Purchase lifecycle: created, received, cancelled — not only the receipt moment.
    "purchase": f"""
        SELECT x.at, 'purchase', x.ref_id, x.doc, x.amount, {_I}, x.actor_id,
               x.approver_id, x.subject, x.subject_id, 'supplier', {_T}, {_T},
               {_T}, x.detail, {_N}, 'normal'
          FROM (
            SELECT p.created_at AS at, p.id AS ref_id, p.number AS doc, p.total AS amount,
                   p.created_by_user_id AS actor_id, p.approved_by_user_id AS approver_id,
                   sup.name AS subject, p.supplier_id AS subject_id, 'created' AS detail
              FROM purchase_orders p
              LEFT JOIN suppliers sup ON sup.id = p.supplier_id AND sup.tenant_id = p.tenant_id
             WHERE p.tenant_id = :tenant
            UNION ALL
            SELECT p.received_at, p.id, p.number, p.total, p.created_by_user_id,
                   p.approved_by_user_id, sup.name, p.supplier_id, 'received'
              FROM purchase_orders p
              LEFT JOIN suppliers sup ON sup.id = p.supplier_id AND sup.tenant_id = p.tenant_id
             WHERE p.tenant_id = :tenant AND p.received_at IS NOT NULL
            UNION ALL
            SELECT p.cancelled_at, p.id, p.number, p.total, p.created_by_user_id,
                   p.approved_by_user_id, sup.name, p.supplier_id, 'cancelled'
              FROM purchase_orders p
              LEFT JOIN suppliers sup ON sup.id = p.supplier_id AND sup.tenant_id = p.tenant_id
             WHERE p.tenant_id = :tenant AND p.cancelled_at IS NOT NULL
          ) x
    """,
    "supplier_return": f"""
        SELECT COALESCE(sr.decided_at, sr.created_at), 'supplier_return', sr.id, sr.number,
               sr.total, {_I}, sr.created_by_user_id, {_U}, sup.name, sr.supplier_id,
               'supplier', {_T}, {_T}, {_T}, sr.status, {_N}, 'normal'
          FROM supplier_returns sr
          JOIN suppliers sup ON sup.id = sr.supplier_id AND sup.tenant_id = sr.tenant_id
         WHERE sr.tenant_id = :tenant
    """,
    "supplier_payment": f"""
        SELECT sp.created_at, 'supplier_payment', sp.id,
               'PAY-' || upper(left(sp.id::text, 8)),
               CASE WHEN sp.reverses_payment_id IS NULL THEN sp.amount
                    ELSE -abs(sp.amount) END,
               {_I}, sp.created_by_user_id, {_U}, sup.name, sp.supplier_id, 'supplier',
               {_T}, {_T}, {_T},
               CASE WHEN sp.reverses_payment_id IS NULL THEN 'payment'
                    ELSE 'payment_reversal' END,
               {_N},
               CASE WHEN sp.reverses_payment_id IS NULL THEN 'normal'
                    ELSE 'exception' END
          FROM supplier_payments sp
          JOIN suppliers sup ON sup.id = sp.supplier_id AND sup.tenant_id = sp.tenant_id
         WHERE sp.tenant_id = :tenant
    """,
    "expense": f"""
        SELECT e.created_at, 'expense', e.id, e.number, e.amount, {_I},
               e.created_by_user_id, {_U}, e.description, {_U}, {_T}, {_T}, {_T},
               {_T}, e.status, {_N},
               CASE WHEN e.status = 'voided' THEN 'exception' ELSE 'normal' END
          FROM expenses e
         WHERE e.tenant_id = :tenant
    """,
    # Stock movements that are not adjustments. The actor column exists and writers
    # populate it; NULL stays "unknown" honestly (rows from before the column).
    "inventory": f"""
        SELECT m.created_at, 'inventory', m.id, 'MOV-' || m.ledger_seq::text,
               {_N}, m.quantity, m.actor_user_id, {_U},
               COALESCE(pr.title, v.sku), v.product_id, 'product',
               (m.balance_after - CASE m.direction
                    WHEN 'in' THEN m.quantity WHEN 'out' THEN -m.quantity ELSE 0 END)::text,
               m.balance_after::text, {_T}, m.reason || ' / ' || m.direction, {_N},
               'normal'
          FROM inventory_movements m
          LEFT JOIN product_variants v ON v.id = m.variant_id AND v.tenant_id = m.tenant_id
          LEFT JOIN products pr ON pr.id = v.product_id AND pr.tenant_id = m.tenant_id
         WHERE m.tenant_id = :tenant
           AND m.reason NOT IN ('reservation', 'reservation_release', 'adjustment', 'damage')
    """,
    # Adjustments/damage split out: these are the rows an owner audits by reason/user.
    "stock_adjustment": f"""
        SELECT m.created_at, 'stock_adjustment', m.id, 'MOV-' || m.ledger_seq::text,
               {_N}, m.quantity, m.actor_user_id, {_U},
               COALESCE(pr.title, v.sku), v.product_id, 'product',
               (m.balance_after - CASE m.direction
                    WHEN 'in' THEN m.quantity WHEN 'out' THEN -m.quantity ELSE 0 END)::text,
               m.balance_after::text, {_T}, m.reason || ' / ' || m.direction, {_N},
               'exception'
          FROM inventory_movements m
          LEFT JOIN product_variants v ON v.id = m.variant_id AND v.tenant_id = m.tenant_id
          LEFT JOIN products pr ON pr.id = v.product_id AND pr.tenant_id = m.tenant_id
         WHERE m.tenant_id = :tenant AND m.reason IN ('adjustment', 'damage')
    """,
    "shift": f"""
        SELECT x.at, 'shift', x.ref_id, x.doc, x.amount, {_I}, x.actor_id,
               x.approver_id, {_T}, x.ref_id, 'shift', x.before_value, x.after_value,
               x.reason, x.detail, {_N}, x.severity
          FROM (
            SELECT s.opened_at AS at, s.id AS ref_id, 'SHIFT-' || upper(left(s.id::text, 8))
                       AS doc,
                   s.opening_float AS amount,
                   COALESCE(s.opened_by_user_id, s.cashier_user_id) AS actor_id,
                   NULL::uuid AS approver_id, NULL::text AS before_value,
                   s.opening_float::text AS after_value, NULL::text AS reason,
                   'opened' AS detail, 'normal' AS severity
              FROM pos_sessions s WHERE s.tenant_id = :tenant
            UNION ALL
            SELECT s.closed_at, s.id, 'SHIFT-' || upper(left(s.id::text, 8)),
                   s.counted_cash, s.closed_by_user_id, s.variance_approved_by_user_id,
                   s.expected_cash::text, s.counted_cash::text, s.variance_reason,
                   'closed',
                   CASE WHEN COALESCE(s.variance, 0) <> 0 THEN 'exception'
                        ELSE 'normal' END
              FROM pos_sessions s WHERE s.tenant_id = :tenant AND s.closed_at IS NOT NULL
          ) x
    """,
    "settings_change": f"""
        SELECT h.created_at, 'settings_change', h.id,
               'SET-' || upper(left(h.id::text, 8)), {_N}, {_I}, h.changed_by, {_U},
               h.key, {_U}, {_T},
               h.old_value::text, h.new_value::text, h.change_reason,
               h.action, {_N}, 'exception'
          FROM tenant_settings_history h
         WHERE h.tenant_id = :tenant
    """,
    "permission_change": f"""
        SELECT a.created_at, 'permission_change', a.id,
               'PERM-' || upper(left(a.id::text, 8)), {_N}, {_I}, a.actor_user_id, {_U},
               COALESCE(u.full_name, a.after ->> 'user_name'), {_U}, {_T},
               a.before ->> 'role', a.after ->> 'role', {_T}, a.action, {_N},
               'exception'
          FROM audit_logs a
          LEFT JOIN users u ON u.id::text = a.resource_id
         WHERE a.tenant_id = :tenant
           AND a.action IN ('team.role_changed', 'team.member_removed', 'team.member_invited')
    """,
    # Products-page writes (create/update/archive/duplicate/bulk/export/taxonomy)
    # audit as catalog.* — one row per operation, bulk included. Price edits keep
    # their own price_change kind above; this branch never double-counts them.
    "catalog": f"""
        SELECT a.created_at, 'catalog', a.id,
               'CAT-' || upper(left(a.id::text, 8)), {_N},
               COALESCE((a.after ->> 'count')::int, (a.after ->> 'rows')::int),
               a.actor_user_id, {_U},
               COALESCE(a.after ->> 'title', a.after ->> 'name', a.before ->> 'name',
                        a.after ->> 'action'),
               CASE WHEN a.resource_id ~ '^[0-9a-f-]{{36}}$'
                    THEN a.resource_id::uuid ELSE {_U} END,
               CASE WHEN a.resource_id ~ '^[0-9a-f-]{{36}}$' THEN 'product' ELSE {_T} END,
               COALESCE(a.before ->> 'status', a.before ->> 'name'),
               COALESCE(a.after ->> 'status', a.after ->> 'name', a.after ->> 'into'),
               {_T}, a.action, {_N}, 'normal'
          FROM audit_logs a
         WHERE a.tenant_id = :tenant AND a.action LIKE 'catalog.%'
    """,
    "login": f"""
        SELECT a.created_at, 'login', a.id,
               'AUTH-' || upper(left(a.id::text, 8)), {_N}, {_I}, a.actor_user_id, {_U},
               {_T}, {_U}, {_T}, {_T}, {_T}, {_T},
               CASE WHEN a.action = 'auth.logout' THEN 'logout' ELSE 'login' END,
               {_N}, 'normal'
          FROM audit_logs a
         WHERE a.tenant_id = :tenant
           AND a.action IN ('auth.login', 'auth.logout', 'auth.google_login')
    """,
}

_COLS = (
    "occurred_at, kind, ref_id, doc, amount, quantity, actor_id, approver_id, subject, "
    "subject_id, subject_type, before_value, after_value, reason, detail, value_pct, severity"
)


def _union(kinds) -> str:
    """Each branch is wrapped so its columns carry the same names whichever branches are
    chosen (an UNION takes its column names from the FIRST branch only)."""
    return "\nUNION ALL\n".join(
        f"SELECT {_COLS} FROM ({_SOURCES[k]}) AS t_{k}({_COLS})" for k in kinds
    )


@dataclass(frozen=True)
class Cursor:
    at: datetime
    ref: str

    def encode(self) -> str:
        raw = json.dumps({"at": self.at.isoformat(), "ref": self.ref}).encode()
        return base64.urlsafe_b64encode(raw).decode()

    @staticmethod
    def decode(value: str) -> Cursor:
        try:
            data = json.loads(base64.urlsafe_b64decode(value.encode()))
            at = datetime.fromisoformat(data["at"])
            if at.tzinfo is None:
                at = at.replace(tzinfo=UTC)
            return Cursor(at=at, ref=str(data["ref"]))
        except Exception as exc:  # noqa: BLE001 - any malformed cursor is the caller's error
            raise ValueError("bad cursor") from exc


def _where(
    *,
    actor_id: UUID | None,
    date_from: datetime | None,
    date_to: datetime | None,
    search: str | None,
    exceptions_only: bool,
    amount_min: Decimal | None,
    amount_max: Decimal | None,
) -> tuple[list[str], dict]:
    where = ["1=1"]
    params: dict = {}
    if actor_id:
        where.append("f.actor_id = :actor")
        params["actor"] = actor_id
    if date_from:
        where.append("f.occurred_at >= :dfrom")
        params["dfrom"] = date_from
    if date_to:
        where.append("f.occurred_at < :dto")
        params["dto"] = date_to
    if exceptions_only:
        where.append("f.severity = 'exception'")
    if amount_min is not None:
        where.append("abs(f.amount) >= :amin")
        params["amin"] = amount_min
    if amount_max is not None:
        where.append("abs(f.amount) <= :amax")
        params["amax"] = amount_max
    if search and search.strip():
        where.append(
            "(f.doc ILIKE :q ESCAPE '\\' OR f.detail ILIKE :q ESCAPE '\\' "
            "OR f.subject ILIKE :q ESCAPE '\\' OR f.reason ILIKE :q ESCAPE '\\' "
            "OR u.full_name ILIKE :q ESCAPE '\\' OR ap.full_name ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(search.strip())
    return where, params


def _base(kinds) -> str:
    union = _union(kinds)
    # ekey is unique per event: a shift's open/close and a purchase's lifecycle rows
    # share a ref_id, so the detail token and doc join the key.
    return (
        f"FROM (SELECT *, kind || ':' || ref_id::text || ':' || doc || ':' || "
        f"COALESCE(detail, '') AS ekey FROM ({union}) base) f "
        "LEFT JOIN users u ON u.id = f.actor_id "
        "LEFT JOIN users ap ON ap.id = f.approver_id"
    )


class ActivityService:
    @staticmethod
    async def feed(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        kinds: tuple[str, ...] | None = None,
        actor_id: UUID | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        search: str | None = None,
        exceptions_only: bool = False,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        cursor: Cursor | None = None,
        limit: int = 50,
    ) -> tuple[list[dict], Cursor | None]:
        wanted = [k for k in (kinds or KINDS) if k in _SOURCES]
        if not wanted:
            return [], None
        where, params = _where(
            actor_id=actor_id,
            date_from=date_from,
            date_to=date_to,
            search=search,
            exceptions_only=exceptions_only,
            amount_min=amount_min,
            amount_max=amount_max,
        )
        params.update({"tenant": tenant_id, "lim": limit + 1})
        if cursor:
            # Strictly after the last row seen, in (time desc, ekey desc) order: no row
            # is skipped or repeated when several share the same instant.
            where.append("(f.occurred_at, f.ekey) < (:cat, :cref)")
            params["cat"] = cursor.at
            params["cref"] = cursor.ref
        sql = f"""
            SELECT f.occurred_at, f.kind, f.ref_id::text AS ref_id, f.ekey, f.doc,
                   f.amount, f.quantity, f.actor_id::text AS actor_id,
                   u.full_name AS actor_name, f.approver_id::text AS approver_id,
                   ap.full_name AS approver_name, f.subject,
                   f.subject_id::text AS subject_id, f.subject_type, f.before_value,
                   f.after_value, f.reason, f.detail, f.value_pct, f.severity
              {_base(wanted)}
             WHERE {" AND ".join(where)}
             ORDER BY f.occurred_at DESC, f.ekey DESC
             LIMIT :lim
        """  # noqa: S608 - only whitelisted fragments are interpolated; every value is bound
        rows = [dict(r) for r in (await session.execute(text(sql), params)).mappings()]
        more = len(rows) > limit
        rows = rows[:limit]
        nxt = Cursor(at=rows[-1]["occurred_at"], ref=rows[-1]["ekey"]) if more and rows else None
        return rows, nxt

    @staticmethod
    async def summary(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        kinds: tuple[str, ...] | None = None,
        actor_id: UUID | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        search: str | None = None,
        exceptions_only: bool = False,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        today_from: datetime | None = None,
        today_to: datetime | None = None,
    ) -> dict:
        """Counts for the SAME filters the feed shows (E-27), plus exception totals."""
        wanted = [k for k in (kinds or KINDS) if k in _SOURCES]
        empty = {
            "counts": {k: 0 for k in KINDS},
            "today": 0,
            "actors": 0,
            "last_at": None,
            "exceptions": 0,
            "exceptions_today": 0,
        }
        if not wanted:
            return empty
        where, params = _where(
            actor_id=actor_id,
            date_from=date_from,
            date_to=date_to,
            search=search,
            exceptions_only=exceptions_only,
            amount_min=amount_min,
            amount_max=amount_max,
        )
        params.update({"tenant": tenant_id, "tfrom": today_from, "tto": today_to})
        base = f"{_base(wanted)} WHERE {' AND '.join(where)}"
        kind_sql = f"SELECT f.kind, count(*) AS n {base} GROUP BY f.kind"  # noqa: S608
        got = {
            r["kind"]: int(r["n"])
            for r in (await session.execute(text(kind_sql), params)).mappings()
        }
        today = (
            "CAST(:tfrom AS timestamptz) IS NOT NULL "
            "AND f.occurred_at >= CAST(:tfrom AS timestamptz) "
            "AND f.occurred_at < CAST(:tto AS timestamptz)"
        )
        agg_sql = (  # noqa: S608 - whitelisted fragments; values bound
            f"SELECT count(*) FILTER (WHERE {today}) AS today, "
            "count(DISTINCT f.actor_id) AS actors, max(f.occurred_at) AS last_at, "
            "count(*) FILTER (WHERE f.severity = 'exception') AS exceptions, "
            f"count(*) FILTER (WHERE f.severity = 'exception' AND {today}) "
            "AS exceptions_today " + base
        )
        agg = (await session.execute(text(agg_sql), params)).mappings().one()
        return {
            "counts": {k: got.get(k, 0) for k in KINDS},
            "today": int(agg["today"] or 0),
            "actors": int(agg["actors"] or 0),
            "last_at": agg["last_at"].isoformat() if agg["last_at"] else None,
            "exceptions": int(agg["exceptions"] or 0),
            "exceptions_today": int(agg["exceptions_today"] or 0),
        }

    @staticmethod
    async def actors(session: AsyncSession, tenant_id: UUID) -> list[dict]:
        """Everyone who ever acted in the log, former employees included.

        Server-side, not a union of loaded rows: a cashier who left last month still
        names their old operations and must stay filterable.
        """
        sql = f"""
            SELECT f.actor_id::text AS actor_id, u.full_name AS actor_name,
                   r.code AS role_code,
                   EXISTS (SELECT 1 FROM tenant_users tu
                            WHERE tu.tenant_id = :tenant AND tu.user_id = f.actor_id)
                       AS is_member,
                   count(*) AS events, max(f.occurred_at) AS last_at
              {_base(list(KINDS))}
              LEFT JOIN tenant_users tu2
                ON tu2.tenant_id = :tenant AND tu2.user_id = f.actor_id
              LEFT JOIN roles r ON r.id = tu2.role_id
             WHERE f.actor_id IS NOT NULL
             GROUP BY f.actor_id, u.full_name, r.code
             ORDER BY u.full_name NULLS LAST
        """  # noqa: S608 - whitelisted fragments; values bound
        rows = (await session.execute(text(sql), {"tenant": tenant_id})).mappings()
        return [
            {
                "actor_id": r["actor_id"],
                "actor_name": r["actor_name"],
                "role_code": r["role_code"],
                "is_member": bool(r["is_member"]),
                "events": int(r["events"]),
                "last_at": r["last_at"].isoformat() if r["last_at"] else None,
            }
            for r in rows
        ]

    @staticmethod
    async def exceptions_by_actor(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> dict:
        """Per-actor exception review for the window (fact + comparison, not accusation).

        Rates are hidden below MIN_SALES_FOR_RATE sales; counts always show. Manager
        rows are flagged so the screen can separate them — their rates legitimately
        run higher because approvals land on them.
        """
        where, params = _where(
            actor_id=None,
            date_from=date_from,
            date_to=date_to,
            search=None,
            exceptions_only=False,
            amount_min=None,
            amount_max=None,
        )
        params["tenant"] = tenant_id
        sql = f"""
            SELECT f.actor_id::text AS actor_id, u.full_name AS actor_name,
                   r.code AS role_code,
                   count(*) FILTER (WHERE f.kind = 'sale') AS sales_count,
                   COALESCE(sum(f.amount) FILTER (WHERE f.kind = 'sale'), 0) AS sales_value,
                   count(*) FILTER (WHERE f.kind = 'void') AS voids,
                   count(*) FILTER (WHERE f.kind = 'return') AS returns_count,
                   COALESCE(sum(f.amount) FILTER (WHERE f.kind = 'return'), 0)
                       AS returns_value,
                   count(*) FILTER (WHERE f.kind = 'discount') AS discounts_count,
                   COALESCE(sum(f.amount) FILTER (WHERE f.kind = 'discount'), 0)
                       AS discounts_value,
                   COALESCE(sum(abs(f.after_value::numeric - f.before_value::numeric))
                       FILTER (WHERE f.kind = 'shift' AND f.detail = 'closed'
                               AND f.after_value IS NOT NULL
                               AND f.before_value IS NOT NULL), 0) AS drawer_variance,
                   count(*) FILTER (WHERE f.kind = 'stock_adjustment')
                       AS stock_adjustments,
                   count(*) FILTER (WHERE f.severity = 'exception') AS exceptions
              {_base(list(KINDS))}
              LEFT JOIN tenant_users tu2
                ON tu2.tenant_id = :tenant AND tu2.user_id = f.actor_id
              LEFT JOIN roles r ON r.id = tu2.role_id
             WHERE {" AND ".join(where)} AND f.actor_id IS NOT NULL
             GROUP BY f.actor_id, u.full_name, r.code
             ORDER BY exceptions DESC, sales_count DESC
        """  # noqa: S608 - whitelisted fragments; values bound
        rows = [dict(r) for r in (await session.execute(text(sql), params)).mappings()]
        total_sales = sum(Decimal(str(r["sales_value"])) for r in rows)
        total_discounts = sum(Decimal(str(r["discounts_value"])) for r in rows)
        shop_rate = (
            (total_discounts * 100 / (total_sales + total_discounts)).quantize(Decimal("0.01"))
            if total_sales + total_discounts > 0
            else None
        )
        out = []
        for r in rows:
            sales_count = int(r["sales_count"])
            sales_value = Decimal(str(r["sales_value"]))
            discounts_value = Decimal(str(r["discounts_value"]))
            rate = None
            if sales_count >= MIN_SALES_FOR_RATE and sales_value + discounts_value > 0:
                rate = (discounts_value * 100 / (sales_value + discounts_value)).quantize(
                    Decimal("0.01")
                )
            out.append(
                {
                    "actor_id": r["actor_id"],
                    "actor_name": r["actor_name"],
                    "role_code": r["role_code"],
                    "is_manager": r["role_code"] in ("owner", "admin", "manager"),
                    "sales_count": sales_count,
                    "sales_value": f"{sales_value:.2f}",
                    "voids": int(r["voids"]),
                    "returns_count": int(r["returns_count"]),
                    "returns_value": f"{Decimal(str(r['returns_value'])):.2f}",
                    "discounts_count": int(r["discounts_count"]),
                    "discounts_value": f"{discounts_value:.2f}",
                    "discount_rate_pct": str(rate) if rate is not None else None,
                    "rate_hidden": rate is None,
                    "drawer_variance": f"{Decimal(str(r['drawer_variance'])):.2f}",
                    "stock_adjustments": int(r["stock_adjustments"]),
                    "exceptions": int(r["exceptions"]),
                }
            )
        return {
            "actors": out,
            "shop_discount_rate_pct": str(shop_rate) if shop_rate is not None else None,
            "min_sales_for_rate": MIN_SALES_FOR_RATE,
        }

    @staticmethod
    async def export_rows(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        kinds: tuple[str, ...] | None = None,
        actor_id: UUID | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        search: str | None = None,
        exceptions_only: bool = False,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        cap: int = EXPORT_CAP,
    ) -> list[dict]:
        """ALL filtered rows for the CSV export, hard-capped.

        Raises ValueError above the cap so the caller answers "narrow the range"
        instead of silently truncating an audit export.
        """
        rows, nxt = await ActivityService.feed(
            session,
            tenant_id,
            kinds=kinds,
            actor_id=actor_id,
            date_from=date_from,
            date_to=date_to,
            search=search,
            exceptions_only=exceptions_only,
            amount_min=amount_min,
            amount_max=amount_max,
            limit=cap,
        )
        if nxt is not None:
            raise ValueError(f"export exceeds {cap} rows; narrow the range")
        return rows

    @staticmethod
    async def digest_counts(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        date_from: datetime,
        date_to: datetime,
    ) -> dict:
        """Exception counts above the alert threshold, for the daily owner digest."""
        where, params = _where(
            actor_id=None,
            date_from=date_from,
            date_to=date_to,
            search=None,
            exceptions_only=False,
            amount_min=None,
            amount_max=None,
        )
        params.update(
            {
                "tenant": tenant_id,
                "dpct": DISCOUNT_ALERT_PCT,
                "varamt": VARIANCE_ALERT_AMOUNT,
            }
        )
        sql = f"""
            SELECT
              count(*) FILTER (WHERE f.kind = 'void') AS voids,
              count(*) FILTER (WHERE f.kind = 'discount'
                               AND COALESCE(f.value_pct, 0) > :dpct) AS big_discounts,
              count(*) FILTER (WHERE f.kind = 'price_change') AS price_changes,
              count(*) FILTER (WHERE f.kind = 'permission_change') AS permission_changes,
              count(*) FILTER (WHERE f.kind = 'shift' AND f.detail = 'closed'
                               AND f.after_value IS NOT NULL AND f.before_value IS NOT NULL
                               AND abs(f.after_value::numeric - f.before_value::numeric)
                                   >= :varamt) AS drawer_variances,
              count(*) FILTER (WHERE f.severity = 'exception') AS exceptions
              {_base(list(KINDS))}
             WHERE {" AND ".join(where)}
        """  # noqa: S608 - whitelisted fragments; values bound
        row = (await session.execute(text(sql), params)).mappings().one()
        return {k: int(v or 0) for k, v in row.items()}
