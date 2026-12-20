/**
 * Realistic analytics payload fixtures — the exact envelope shape the
 * backend returns (MetricEnvelopeOut + extras), for tests and screenshot
 * harnesses. Contract: every envelope carries metric_id, name_ar,
 * definition_ar, basis_ar, unit, status, value, n, coverage, period,
 * freshness, warnings, rows, registry_version. Imported by tests only;
 * never by the app bundle.
 */
const PERIOD = { since: "2026-12-03T00:00:00+00:00", until: "2026-12-09T10:36:00+00:00" };
const FRESH = { tier: "live", as_of: "2026-12-09T10:36:00+00:00" };

export function envelope(metric_id, unit, value, n, extra = {}) {
  return {
    metric_id, name_ar: metric_id, definition_ar: `تعريف ${metric_id}`,
    basis_ar: "بعد المرتجعات", basis_label: "بعد المرتجعات", unit,
    status: value == null && !extra.rows?.length ? "insufficient_data" : "ok",
    value, n, coverage: null, period: PERIOD, freshness: FRESH,
    warnings: [], rows: [], registry_version: "3", ...extra,
  };
}

function trend(days, base, ordersBase) {
  return days.map((date, i) => ({
    date, net: String(base + i * base * 0.12), gross: String((base + i * base * 0.12) * 1.08),
    refunded: String(base * 0.08), orders: Math.round(ordersBase + i * 2),
  }));
}
const DAYS = ["2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06",
  "2026-12-07", "2026-12-08", "2026-12-09"];

// Server-owned aggregates/deltas, mirrored so fixtures carry the exact
// shape the backend sends (by_product / by_size_colour aggregated over
// every variant; deltas gated at 20 orders in both periods).
function withServerAggregates(cards) {
  const rows = cards.sell_through?.rows || [];
  const pct = (sold, onHand) => (sold < 0 || sold + onHand <= 0
    ? null : ((sold / (sold + onHand)) * 100).toFixed(1));
  const byProduct = new Map();
  const cells = new Map();
  for (const r of rows) {
    const prod = byProduct.get(r.product_title)
      || { product_id: r.product_title, label: r.product_title, units_sold: 0, on_hand: 0 };
    prod.units_sold += r.units_sold; prod.on_hand += r.on_hand;
    byProduct.set(r.product_title, prod);
    const key = JSON.stringify([r.size ?? null, r.colour ?? null]);
    const cell = cells.get(key)
      || { size: r.size, colour: r.colour, units_sold: 0, on_hand: 0 };
    cell.units_sold += r.units_sold; cell.on_hand += r.on_hand;
    cells.set(key, cell);
  }
  if (cards.sell_through) {
    cards.sell_through.by_product = [...byProduct.values()]
      .map((b) => ({ ...b, sell_through_pct: pct(b.units_sold, b.on_hand) }))
      .sort((a, b) => (b.sell_through_pct ?? -1) - (a.sell_through_pct ?? -1));
    cards.sell_through.total_products = byProduct.size;
  }
  if (cards.size_curve) {
    cards.size_curve.by_size_colour = [...cells.values()]
      .map((c) => ({ ...c, sell_through_pct: pct(c.units_sold, c.on_hand) }));
    cards.size_curve.by_size_colour_total = cards.size_curve.by_size_colour.length;
    cards.size_curve.by_size_colour_truncated = false;
  }
  return cards;
}

function serverDeltas(cards, previous) {
  const curOrders = Number(cards.orders_count?.value || 0);
  const prevOrders = Number(previous.orders_count?.value || 0);
  const gated = Math.min(curOrders, prevOrders) < 20;
  const delta = (cur, prev, unit) => {
    if (cur == null || prev == null) {
      return { delta_pct: null, delta_abs: null, gated, min_orders: 20,
        current_orders: curOrders, previous_orders: prevOrders };
    }
    const diff = Number(cur) - Number(prev);
    return {
      delta_pct: !gated && unit !== "pct" && Number(prev) > 0
        ? ((diff / Number(prev)) * 100).toFixed(1) : null,
      delta_abs: unit === "money" ? diff.toFixed(2) : diff.toFixed(1),
      gated, min_orders: 20, current_orders: curOrders, previous_orders: prevOrders,
    };
  };
  return {
    net_sales: delta(cards.net_sales?.value, previous.net_sales?.value, "money"),
    gross_profit: delta(cards.gross_margin?.gross_profit,
      previous.gross_margin?.gross_profit, "money"),
    // Raw values, not the gate counts: an unavailable orders envelope
    // (value null) must not become a 0 the delta is computed against.
    orders_count: delta(cards.orders_count?.value, previous.orders_count?.value, "count"),
    return_rate: delta(cards.return_rate?.value, previous.return_rate?.value, "pct"),
  };
}

export function richPayload() {
  const cards = {
    net_sales: envelope("net_sales", "money", "184250.00", 712,
      { gross: "199000.00", refunded: "14750.00", discounts: "6120.00", currency: "EGP" }),
    orders_count: envelope("orders_count", "count", 712, 712),
    aov: envelope("aov", "money", "258.78", 712, { gross_aov: "279.49" }),
    upt: envelope("upt", "ratio", "1.26", 712, { units: 900 }),
    net_sales_trend: envelope("net_sales_trend", "money", "184250.00", 7,
      { rows: trend(DAYS, 21000, 88) }),
    period_over_period: envelope("period_over_period", "pct", "18.0", 712,
      { current_net: "184250.00", previous_net: "156150.00", delta: "28100.00",
        current_orders: 712, previous_orders: 600 }),
    gross_margin: envelope("gross_margin", "pct", "34.2", 900, {
      coverage: "92.0", gross_profit: "61200.00", net_revenue: "179000.00",
      rows: [
        { label: "هوديز", units: 420, net_revenue: "98000.00", gross_profit: "36000.00", margin_pct: "36.7", units_without_cost: 10 },
        { label: "بنطلونات", units: 300, net_revenue: "54000.00", gross_profit: "17000.00", margin_pct: "31.5", units_without_cost: 5 },
        { label: "تيشيرتات", units: 180, net_revenue: "27000.00", gross_profit: "8200.00", margin_pct: "30.4", units_without_cost: 0 },
      ] }),
    best_sellers: envelope("best_sellers", "count", 210, 900, { rows: [
      { product_id: "p1", title: "هودي أوفر سايز", category: "هوديز", units: 210, net_revenue: "63000.00", gross_profit: "24000.00", units_without_cost: 0 },
      { product_id: "p2", title: "جينز سليم", category: "بنطلونات", units: 160, net_revenue: "48000.00", gross_profit: "15000.00", units_without_cost: 0 },
      { product_id: "p3", title: "تيشيرت قطن", category: "تيشيرتات", units: 140, net_revenue: "21000.00", gross_profit: "7000.00", units_without_cost: 0 },
      { product_id: "p4", title: "جاكيت شتوي", category: "جواكت", units: 90, net_revenue: "36000.00", gross_profit: "14000.00", units_without_cost: 0 },
      { product_id: "p5", title: "سويت شيرت", category: "هوديز", units: 75, net_revenue: "18000.00", gross_profit: "6000.00", units_without_cost: 0 },
    ] }),
    most_profitable: envelope("most_profitable", "money", "24000.00", 900, {
      coverage: "92.0", rows: [
        { product_id: "p1", title: "هودي أوفر سايز", category: "هوديز", units: 210, net_revenue: "63000.00", gross_profit: "24000.00", units_without_cost: 0 },
        { product_id: "p2", title: "جينز سليم", category: "بنطلونات", units: 160, net_revenue: "48000.00", gross_profit: "15000.00", units_without_cost: 0 },
        { product_id: "p4", title: "جاكيت شتوي", category: "جواكت", units: 90, net_revenue: "36000.00", gross_profit: "14000.00", units_without_cost: 0 },
        { product_id: "p3", title: "تيشيرت قطن", category: "تيشيرتات", units: 140, net_revenue: "21000.00", gross_profit: "7000.00", units_without_cost: 0 },
        { product_id: "p5", title: "سويت شيرت", category: "هوديز", units: 75, net_revenue: "18000.00", gross_profit: "6000.00", units_without_cost: 0 },
      ] }),
    sell_through: envelope("sell_through", "pct", "58.0", 675, { rows: [
      { variant_id: "v1", product_title: "هودي أوفر سايز", variant_title: "L أسود", size: "L", colour: "أسود", units_sold: 120, on_hand: 30, units_received: 150, net_revenue: "36000.00", sell_through_pct: "80.0" },
      { variant_id: "v2", product_title: "هودي أوفر سايز", variant_title: "M أسود", size: "M", colour: "أسود", units_sold: 90, on_hand: 10, units_received: 100, net_revenue: "27000.00", sell_through_pct: "90.0" },
      { variant_id: "v3", product_title: "هودي أوفر سايز", variant_title: "L أبيض", size: "L", colour: "أبيض", units_sold: 40, on_hand: 60, units_received: 100, net_revenue: "12000.00", sell_through_pct: "40.0" },
      { variant_id: "v4", product_title: "جينز سليم", variant_title: "M أزرق", size: "M", colour: "أزرق", units_sold: 100, on_hand: 50, units_received: 150, net_revenue: "30000.00", sell_through_pct: "66.7" },
      { variant_id: "v5", product_title: "جينز سليم", variant_title: "L أزرق", size: "L", colour: "أزرق", units_sold: 60, on_hand: 90, units_received: 150, net_revenue: "18000.00", sell_through_pct: "40.0" },
      { variant_id: "v6", product_title: "تيشيرت قطن", variant_title: "S أبيض", size: "S", colour: "أبيض", units_sold: 65, on_hand: 5, units_received: 70, net_revenue: "9750.00", sell_through_pct: "92.9" },
    ] }),
    size_curve: envelope("size_curve", "pct", null, 475, {
      by_size: [
        { label: "L", units_sold: 220, on_hand: 180, sell_through_pct: "55.0" },
        { label: "M", units_sold: 190, on_hand: 60, sell_through_pct: "76.0" },
        { label: "S", units_sold: 65, on_hand: 5, sell_through_pct: "92.9" },
      ],
      by_colour: [
        { label: "أسود", units_sold: 210, on_hand: 40, sell_through_pct: "84.0" },
        { label: "أزرق", units_sold: 160, on_hand: 140, sell_through_pct: "53.3" },
        { label: "أبيض", units_sold: 105, on_hand: 65, sell_through_pct: "61.8" },
      ] }),
    dead_stock: envelope("dead_stock", "money", "34140.00", 120, {
      coverage: "95.0", days: 60,
      ageing_bands: [
        { band: "30_59", units: 40, value_at_cost: "8200.00" },
        { band: "60_89", units: 55, value_at_cost: "15400.00" },
        { band: "90_plus", units: 45, value_at_cost: "12740.00" },
        { band: "never_sold", units: 20, value_at_cost: "6000.00" },
      ],
      rows: [
        { variant_id: "d1", product_title: "جاكيت صيفي قديم", variant_title: "XL", on_hand: 45, value_at_cost: "12740.00", last_sold_at: "2026-08-01T10:00:00+00:00", age_days: 130 },
        { variant_id: "d2", product_title: "قميص كاروهات", variant_title: "M", on_hand: 55, value_at_cost: "15400.00", last_sold_at: "2026-09-20T10:00:00+00:00", age_days: 80 },
      ] }),
    return_rate: envelope("return_rate", "pct", "7.4", 900, {
      returned_units: 66, units_rate_pct: "7.3", gross: "199000.00", refunded: "14750.00",
      by_reason: [
        { reason: "المقاس غير مناسب", units: 38, refund: "8200.00" },
        { reason: "غيّر رأيه", units: 18, refund: "3900.00" },
        { reason: "عيب في الخامة", units: 10, refund: "2650.00" },
      ],
      rows: [
        { variant_id: "v3", product_title: "هودي أوفر سايز", variant_title: "L أبيض", returned_units: 20, refund: "6000.00" },
        { variant_id: "v5", product_title: "جينز سليم", variant_title: "L أزرق", returned_units: 14, refund: "4200.00" },
      ] }),
    channel_sales: envelope("channel_sales", "money", "179000.00", 712, { rows: [
      { channel: "whatsapp", orders: 320, units: 410, net_item_revenue: "86000.00", share_pct: "48.0" },
      { channel: "pos", orders: 260, units: 320, net_item_revenue: "64000.00", share_pct: "35.8" },
      { channel: "instagram", orders: 92, units: 110, net_item_revenue: "21000.00", share_pct: "11.7" },
      { channel: "website", orders: 40, units: 60, net_item_revenue: "8000.00", share_pct: "4.5" },
    ] }),
    branch_performance: envelope("branch_performance", "money", "98000.00", 380, { rows: [
      { branch_id: "b1", branch_name: "الفرع الرئيسي", receipts: 260, sales: "68000.00" },
      { branch_id: "b2", branch_name: "فرع مدينة نصر", receipts: 120, sales: "30000.00" },
    ] }),
    cashier_performance: envelope("cashier_performance", "money", null, 380, { rows: [
      { cashier_id: "u1", cashier_name: "أحمد سامي", receipts: 210, shifts: 6, sales: "54000.00", avg_receipt: "257.14" },
      { cashier_id: "u2", cashier_name: "منى خالد", receipts: 170, shifts: 5, sales: "44000.00", avg_receipt: "258.82" },
    ] }),
    cod_refusal_rate: envelope("cod_refusal_rate", "pct", null, 0,
      { status: "unavailable" }),
    weeks_of_supply: envelope("weeks_of_supply", "count", null, 3, { rows: [
      { product_title: "قميص كتان صيفي", on_hand: 90, weeks_of_supply: "9.0", state: "selling" },
      { product_title: "هودي أوفر سايز", on_hand: 40, weeks_of_supply: "2.0", state: "selling" },
    ] }),
    busy_hours: envelope("busy_hours", "count", null, 380, {
      timezone: "Africa/Cairo",
      rows: [6, 7, 1, 2, 3, 4, 5].flatMap((weekday) =>
        [12, 14, 16, 18, 19, 20, 21, 22].map((hour) => ({
          weekday, hour,
          receipts: Math.round((weekday === 4 ? 26 : 12) * (hour >= 19 ? 1.6 : 0.7)),
          sales: "5000.00",
        }))),
    }),
  };
  const previous = {
    net_sales: envelope("net_sales", "money", "156150.00", 600),
    orders_count: envelope("orders_count", "count", 600, 600),
    aov: envelope("aov", "money", "260.25", 600),
    gross_margin: envelope("gross_margin", "pct", "32.0", 760,
      { coverage: "90.0", gross_profit: "49800.00" }),
    return_rate: envelope("return_rate", "pct", "8.9", 760,
      { returned_units: 68, refunded: "15200.00" }),
    net_sales_trend: envelope("net_sales_trend", "money", "156150.00", 7,
      { rows: trend(DAYS, 18000, 76) }),
  };
  return {
    period: { since: PERIOD.since, until: PERIOD.until, days: 7, code: "7d" },
    comparison: { since: "2026-11-26T00:00:00+00:00", until: PERIOD.since, code: "previous_period" },
    timezone: "Africa/Cairo", freshness: FRESH.as_of, currency: "EGP",
    orders: [
      { number: "1002", placed_at: "2026-12-08T18:20:00+00:00", channel: "pos", units: 2, total: "410.00" },
      { number: "1001", placed_at: "2026-12-08T17:05:00+00:00", channel: "pos", units: 1, total: "150.00" },
    ],
    cards: withServerAggregates(cards), previous,
    deltas: serverDeltas(cards, previous), annotations: [],
    insights: [
      { code: "net_change", metric_id: "net-sales", score: 28, n: 712,
        params: { pct: "18.0", direction: "up", delta: "28100.00" } },
      { code: "dead_stock_locked", metric_id: "dead-stock", score: 14, n: 120,
        params: { value: "34140.00", units: 120 } },
      { code: "busy_peak", metric_id: "busy-hours", score: 40, n: 380,
        params: { weekday: 4, hour: 20, receipts: 42 } },
    ],
    items: [],
  };
}

export function sparsePayload() {
  const rich = richPayload();
  const cards = {
    ...rich.cards,
    net_sales: envelope("net_sales", "money", "450.00", 2,
      { gross: "560.00", refunded: "110.00", discounts: "0.00", currency: "EGP" }),
    orders_count: envelope("orders_count", "count", 2, 2),
    aov: envelope("aov", "money", "225.00", 2, { gross_aov: "280.00" }),
    upt: envelope("upt", "ratio", "1.50", 2, { units: 3 }),
    net_sales_trend: envelope("net_sales_trend", "money", "450.00", 7, {
      rows: DAYS.map((date, i) => ({
        date, net: i === 5 ? "450.00" : "0.00", gross: i === 5 ? "560.00" : "0.00",
        refunded: i === 5 ? "110.00" : "0.00", orders: i === 5 ? 2 : 0 })) }),
    period_over_period: envelope("period_over_period", "pct", null, 2,
      { current_net: "450.00", previous_net: "0.00", delta: "450.00",
        current_orders: 2, previous_orders: 0 }),
    gross_margin: envelope("gross_margin", "pct", "28.9", 3, {
      coverage: "100.0", gross_profit: "130.00", net_revenue: "450.00",
      rows: [{ label: "قمصان", units: 3, net_revenue: "450.00",
        gross_profit: "130.00", margin_pct: "28.9", units_without_cost: 0 }] }),
    best_sellers: envelope("best_sellers", "count", 1, 3, { rows: [
      { product_id: "p1", title: "قميص كتان أبيض", category: "قمصان", units: 1,
        net_revenue: "450.00", gross_profit: "130.00", units_without_cost: 0 },
    ] }),
    most_profitable: envelope("most_profitable", "money", "130.00", 3, {
      coverage: "100.0", rows: [
        { product_id: "p1", title: "قميص كتان أبيض", category: "قمصان", units: 1,
          net_revenue: "450.00", gross_profit: "130.00", units_without_cost: 0 }] }),
    return_rate: envelope("return_rate", "pct", "19.6", 3, {
      returned_units: 1, units_rate_pct: "33.3", gross: "560.00", refunded: "110.00",
      by_reason: [{ reason: "غير مسجل", units: 1, refund: "110.00" }],
      rows: [{ variant_id: "v1", product_title: "قميص كتان أبيض", variant_title: "M أبيض",
        returned_units: 1, refund: "110.00" }] }),
    sell_through: envelope("sell_through", "pct", "0.9", 3, { rows: [
      { variant_id: "v1", product_title: "هودي بيج شتوي", variant_title: "L بيج", size: "L", colour: "بيج", units_sold: 2, on_hand: 8, units_received: 10, net_revenue: "300.00", sell_through_pct: "20.0" },
      { variant_id: "v2", product_title: "قميص كتان أبيض", variant_title: "M أبيض", size: "M", colour: "أبيض", units_sold: 1, on_hand: 32, units_received: 33, net_revenue: "450.00", sell_through_pct: "3.0" },
      { variant_id: "v3", product_title: "فستان أسود سهرة", variant_title: "S أسود", size: "S", colour: "أسود", units_sold: 0, on_hand: 20, units_received: 20, net_revenue: "0.00", sell_through_pct: "0.0" },
      { variant_id: "v4", product_title: "بنطلون جينز أزرق", variant_title: "XL أزرق", size: "XL", colour: "أزرق", units_sold: 0, on_hand: 25, units_received: 25, net_revenue: "0.00", sell_through_pct: "0.0" },
    ] }),
    dead_stock: envelope("dead_stock", "money", "34140.00", 100, {
      coverage: "100.0", days: 60,
      ageing_bands: [{ band: "never_sold", units: 100, value_at_cost: "34140.00" }],
      rows: [
        { variant_id: "d1", product_title: "سديري شبك رصاصي", variant_title: "M", on_hand: 40, value_at_cost: "15400.00", last_sold_at: null, age_days: 200 },
        ...Array.from({ length: 10 }, (_, i) => ({
          variant_id: `d${i + 2}`, product_title: `رصيد راكد ${i + 1}`, variant_title: "L",
          on_hand: 6, value_at_cost: "1874.00", last_sold_at: null, age_days: 180 })),
      ] }),
    weeks_of_supply: envelope("weeks_of_supply", "count", null, 2, { rows: [
      { product_title: "سديري شبك رصاصي", on_hand: 40, weeks_of_supply: null, state: "not_selling" },
    ] }),
    size_curve: envelope("size_curve", "pct", null, 3, {
      by_size: [
        { label: "XS", units_sold: 0, on_hand: 10, sell_through_pct: "0.0" },
        { label: "S", units_sold: 0, on_hand: 20, sell_through_pct: "0.0" },
        { label: "M", units_sold: 1, on_hand: 32, sell_through_pct: "3.0" },
        { label: "L", units_sold: 0, on_hand: 8, sell_through_pct: "0.0" },
        { label: "XL", units_sold: 0, on_hand: 25, sell_through_pct: "0.0" },
      ],
      by_colour: [
        { label: "أبيض", units_sold: 1, on_hand: 32, sell_through_pct: "3.0" },
        { label: "أسود", units_sold: 0, on_hand: 20, sell_through_pct: "0.0" },
        { label: "بيج", units_sold: 2, on_hand: 8, sell_through_pct: "20.0" },
        { label: "أزرق", units_sold: 0, on_hand: 25, sell_through_pct: "0.0" },
      ] }),
    channel_sales: envelope("channel_sales", "money", "450.00", 2, { rows: [
      { channel: "pos", orders: 2, units: 3, net_item_revenue: "450.00", share_pct: "100.0" }] }),
    branch_performance: envelope("branch_performance", "money", "560.00", 2, { rows: [
      { branch_id: "b1", branch_name: "الفرع الرئيسي", receipts: 2, sales: "560.00" }] }),
    cashier_performance: envelope("cashier_performance", "money", null, 2, { rows: [
      { cashier_id: "u1", cashier_name: null, receipts: 2, shifts: 1,
        sales: "560.00", avg_receipt: "280.00" }] }),
    busy_hours: envelope("busy_hours", "count", null, 2, {
      timezone: "Africa/Cairo",
      rows: [{ weekday: 3, hour: 15, receipts: 2, sales: "560.00" }] }),
  };
  const previous = {
    net_sales: envelope("net_sales", "money", "0.00", 0),
    orders_count: envelope("orders_count", "count", 0, 0),
    aov: envelope("aov", "money", null, 0),
    gross_margin: envelope("gross_margin", "pct", null, 0, { coverage: null, gross_profit: null }),
    return_rate: envelope("return_rate", "pct", null, 0, { returned_units: 0, refunded: "0.00" }),
    net_sales_trend: envelope("net_sales_trend", "money", "0.00", 7, {
      rows: DAYS.map((date) => ({ date, net: "0.00", gross: "0.00", refunded: "0.00", orders: 0 })) }),
  };
  return {
    ...rich, cards: withServerAggregates(cards), previous,
    deltas: serverDeltas(cards, previous),
    insights: [{ code: "dead_stock_locked", metric_id: "dead-stock", score: 45, n: 120,
      params: { value: "34140.00", units: 120 } }],
  };
}
