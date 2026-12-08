// The words on a number card, in the owner's language. The server sends internal names
// ("delivered_revenue", unit "money", window "15d"); the owner reads plain shop words.
// A closed table does the translating; a name it does not know is never shown raw.

// internal metric name -> the key of its translation
const METRIC_KEYS = {
  orders_placed: "kpi.metric.orders_placed",
  delivered_revenue: "kpi.metric.delivered_revenue",
  shipped_orders: "kpi.metric.shipped_orders",
  collected_revenue: "kpi.metric.collected_revenue",
  refund_amount: "kpi.metric.refund_amount",
  discount_amount: "kpi.metric.discount_amount",
  net_revenue: "kpi.metric.net_revenue",
  aov: "kpi.metric.aov",
  pos_sales_total: "kpi.metric.pos_sales_total",
  pos_invoice_count: "kpi.metric.pos_invoice_count",
  pos_returns_total: "kpi.metric.pos_returns_total",
  pos_net_sales: "kpi.metric.pos_net_sales",
  pos_return_rate_pct: "kpi.metric.pos_return_rate_pct",
  refund_rate_pct: "kpi.metric.refund_rate_pct",
  avg_days_to_deliver: "kpi.metric.avg_days_to_deliver",
  branch_available: "kpi.metric.branch_available",
  comments_total: "kpi.metric.comments_total",
  conversations: "kpi.metric.conversations",
  customer_order_count: "kpi.metric.customer_order_count",
  expenses_by_category: "kpi.metric.expenses_by_category",
  inbound_messages: "kpi.metric.inbound_messages",
  outbound_messages: "kpi.metric.outbound_messages",
  order_total: "kpi.metric.order_total",
  records_recorded: "kpi.metric.records_recorded",
  revenue: "kpi.metric.revenue",
  shipments_delivered: "kpi.metric.shipments_delivered",
  shipments_in_flight: "kpi.metric.shipments_in_flight",
  shipments_rejected: "kpi.metric.shipments_rejected",
  shipments_total: "kpi.metric.shipments_total",
  social_commenters: "kpi.metric.social_commenters",
  weekday_revenue_lift: "kpi.metric.weekday_revenue_lift",
  stock_available: "kpi.metric.stock_available",
  units_sold: "kpi.metric.units_sold",
  stock_total_on_hand: "kpi.metric.stock_total_on_hand",
  stock_total_available: "kpi.metric.stock_total_available",
  stock_tracked_variants: "kpi.metric.stock_tracked_variants",
  stock_untracked_variants: "kpi.metric.stock_untracked_variants",
  stock_low_variants: "kpi.metric.stock_low_variants",
  stock_out_variants: "kpi.metric.stock_out_variants",
  stock_stagnant_variants: "kpi.metric.stock_stagnant_variants",
  branches_total: "kpi.metric.branches_total",
  branches_available: "kpi.metric.branches_available",
  branches_on_hand: "kpi.metric.branches_on_hand",
  branches_quarantined: "kpi.metric.branches_quarantined",
  drawer_closed_shifts: "kpi.metric.drawer_closed_shifts",
  drawer_counted_shifts: "kpi.metric.drawer_counted_shifts",
  drawer_matched: "kpi.metric.drawer_matched",
  drawer_overs: "kpi.metric.drawer_overs",
  drawer_overs_total: "kpi.metric.drawer_overs_total",
  drawer_shorts: "kpi.metric.drawer_shorts",
  drawer_shorts_total: "kpi.metric.drawer_shorts_total",
  refund_gross_sales: "kpi.metric.refund_gross_sales",
  refund_gross_before_discount: "kpi.metric.refund_gross_before_discount",
  refund_discounts: "kpi.metric.refund_discounts",
  refund_net_after_returns: "kpi.metric.refund_net_after_returns",
  refund_lines: "kpi.metric.refund_lines",
  refund_returns: "kpi.metric.refund_returns",
  refunded_total: "kpi.metric.refunded_total",
  suppliers_active: "kpi.metric.suppliers_active",
  suppliers_inactive: "kpi.metric.suppliers_inactive",
  suppliers_owed_total: "kpi.metric.suppliers_owed_total",
  suppliers_total: "kpi.metric.suppliers_total",
  suppliers_with_balance: "kpi.metric.suppliers_with_balance",
  expenses_total: "kpi.metric.expenses_total",
  expenses_count: "kpi.metric.expenses_count",
  gross_profit: "kpi.metric.gross_profit",
  net_profit: "kpi.metric.net_profit",
  cost_of_goods: "kpi.metric.cost_of_goods",
  purchased_total: "kpi.metric.purchased_total",
  purchase_orders_received: "kpi.metric.purchase_orders_received",
  products_sold_variants: "kpi.metric.products_sold_variants",
  customers_new: "kpi.metric.customers_new",
  customers_returning: "kpi.metric.customers_returning",
  customers_contacted: "kpi.metric.customers_contacted",
  customer_total_spent: "kpi.metric.customer_total_spent",
  customers_who_ordered: "kpi.metric.customers_who_ordered",
  days_since_last_order: "kpi.metric.days_since_last_order",
  total_owed: "kpi.metric.total_owed",
  receivables_debtors: "kpi.metric.receivables_debtors",
  receivables_total_owed: "kpi.metric.receivables_total_owed",
  receivables_over_limit: "kpi.metric.receivables_over_limit",
  conversations_total: "kpi.metric.conversations_total",
  inbound_messages_total: "kpi.metric.inbound_messages_total",
  new: "kpi.metric.new",
  returning: "kpi.metric.returning",
  inventory_total_units: "kpi.metric.inventory_total_units",
  inventory_valued_units: "kpi.metric.inventory_valued_units",
  inventory_total_value: "kpi.metric.inventory_total_value",
  inventory_dead_stock_count: "kpi.metric.inventory_dead_stock_count",
  inventory_dead_stock_value: "kpi.metric.inventory_dead_stock_value",
  inventory_low_stock_count: "kpi.metric.inventory_low_stock_count",
  inventory_expiring_lots: "kpi.metric.inventory_expiring_lots",
  inventory_pending_reorders: "kpi.metric.inventory_pending_reorders",
  reply_agent_runs: "kpi.metric.reply_agent_runs",
  reply_agent_failed_runs: "kpi.metric.reply_agent_failed_runs",
  reply_agent_open_escalations: "kpi.metric.reply_agent_open_escalations",
  reply_agent_pending_approvals: "kpi.metric.reply_agent_pending_approvals",
  reply_agent_failed_replies: "kpi.metric.reply_agent_failed_replies",
  waiting_human_conversations: "kpi.metric.waiting_human_conversations",
  team_members: "kpi.metric.team_members",
  pending_invitations: "kpi.metric.pending_invitations",
  branches: "kpi.metric.branches",
  channels_connected: "kpi.metric.channels_connected",
  variant_price: "kpi.metric.variant_price",
  variant_available: "kpi.metric.variant_available",
  variant_sold_total: "kpi.metric.variant_sold_total",
  purchase_orders: "kpi.metric.purchase_orders",
  pending_purchase_orders: "kpi.metric.pending_purchase_orders",
  purchase_order_total: "kpi.metric.purchase_order_total",
  conversation_messages: "kpi.metric.conversation_messages",
  conversations_matched: "kpi.metric.conversations_matched",
  discount_rules: "kpi.metric.discount_rules",
  discount_value: "kpi.metric.discount_value",
  expense_amount: "kpi.metric.expense_amount",
  failed: "kpi.metric.failed",
  order_discount: "kpi.metric.order_discount",
  waiting_human: "kpi.metric.waiting_human",
};

/** Every metric name the server can send a card for. The test checks the server's own list against it. */
export const KNOWN_METRICS = Object.keys(METRIC_KEYS);

/** The label under the number. A known name gets its shop word; an unknown one
 *  is never shown raw — on an Arabic surface it becomes empty (the card falls
 *  back to its neutral word), on an English one plain words. Live 2026-12-08
 *  an unknown metric read "pos return rate pct" under an Arabic answer. */
export function metricLabel(metric, t, lang) {
  const name = typeof metric === "string" ? metric.trim() : "";
  if (!name) return "";
  const key = METRIC_KEYS[name];
  if (key) return t(key);
  return lang === "ar" ? "" : name.replace(/_/g, " ");
}

/** The small unit next to the number. "money" and "count" are internal words and say nothing the
 *  label does not already say (the shop's currency is not on the card, so none is guessed), so they
 *  are dropped. "pct" is the owner's percent sign, "days" their word for days, "ratio" says
 *  nothing the label does not. A real currency sent by the server (e.g. "EGP") is shown as it is. */
export function unitLabel(unit, lang) {
  const u = typeof unit === "string" ? unit.trim() : "";
  if (!u) return "";
  if (/^(money|count|orders|number|amount|currency|ratio)$/i.test(u)) return "";
  if (/^pct$/i.test(u)) return lang === "ar" ? "٪" : "%";
  // A money card says the shop's currency in the owner's word; a stock
  // count says pieces. The server sends the code, never a guessed symbol.
  if (/^EGP$/i.test(u)) return lang === "ar" ? "ج.م" : "EGP";
  if (/^SAR$/i.test(u)) return lang === "ar" ? "ر.س" : "SAR";
  if (/^pieces$/i.test(u)) return lang === "ar" ? "قطعة" : "pcs";
  if (/^days$/i.test(u)) return lang === "ar" ? "يوم" : "days";
  return u;
}

/** The server's own English label for a metric, when the table above does not know it.
 *
 *  The card used to print `block.label` straight through, so a metric missing from the table
 *  showed "units sold" / "records recorded" under an Arabic answer. A name this table does not
 *  know is never shown raw: on an Arabic surface only a label that is already Arabic survives,
 *  and the card falls back to the table's neutral word instead.
 */
export function labelLabel(label, lang) {
  const text = typeof label === "string" ? label.trim() : "";
  if (!text) return "";
  const arabic = /[\u0600-\u06FF]/.test(text);
  if (arabic) return text;
  return lang === "ar" ? "" : text;
}

/** "15d" -> "15 days" in the owner's language; anything else is shown as it came. */
export function windowLabel(window, t) {
  const w = typeof window === "string" ? window.trim() : "";
  if (!w) return "";
  const m = /^(\d+)d$/.exec(w);
  if (!m) return w;
  const days = Number(m[1]);
  if (days === 0) return t("kpi.window.today");
  if (days === 1) return t("kpi.window.one_day");
  if (days >= 365) return t("kpi.window.year");
  return t("kpi.window.days", { n: days });
}

const SAFE_REASONS = ["si_response_invalid", "unsourced_claim", "unverified_commercial_claim", "injection_risk", "cross_tenant_request", "handover", "unknown_agent_kind"];
const QUALITY = ["partial", "immature", "stale", "insufficient", "conflicting"];

/** The line under an answer the server held back or flagged. The server sends an internal reason
 *  ("safe response: si_response_invalid", "data quality: partial"); the owner reads a plain sentence.
 *  A reason the table does not know is never shown raw: it becomes a general, honest sentence. */
export function noticeText(message, t) {
  const text = typeof message === "string" ? message.trim() : "";
  if (!text) return "";
  const safe = /^safe response:\s*([a-z_:]+)$/i.exec(text);
  if (safe) {
    const reason = safe[1].toLowerCase();
    return SAFE_REASONS.includes(reason) ? t(`notice.safe.${reason}`) : t("notice.safe.unknown");
  }
  const quality = /^data quality:\s*([a-z_]+)$/i.exec(text);
  if (quality) {
    const state = quality[1].toLowerCase();
    return QUALITY.includes(state) ? t(`notice.quality.${state}`) : t("notice.quality.unknown");
  }
  return text;
}
