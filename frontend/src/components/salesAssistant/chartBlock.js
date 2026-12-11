/** Metric chart blocks on an assistant turn — the server's closed vocabulary,
 *  one more word: a chart the owner can see while the assistant speaks the
 *  headline. The SAME stored block renders in the chat transcript and on the
 *  voice screen (voice+chat are one system); this module is the single place
 *  that turns the wire shape into the ChartCard spec, so the two surfaces can
 *  never drift.
 *
 *  Assumed wire contract (coordinator reconciles with the backend worker):
 *    { type: "chart" | "metric_chart",
 *      chart_type: "line" | "bar" | "size-strip" | "donut",
 *      title, subtitle?, headline?, headline_unit?, headline_label_ar?,
 *      unit: "currency" | "percent" | "count" | "weeks",  // the POINTS' unit
 *      unit_label_ar?: "قطعة" | "أسبوع",
 *      points: [{ label, value, share? }],          // value may be a Decimal string
 *      n?, coverage?, freshness?, warnings?: [string] }
 *  Tolerated aliases, explicitly: `kind`/`chart.type` for chart_type,
 *  `series`/`rows` for points, `name` for a point's label, `name_ar` for
 *  title, and a nested `chart: { type, points }`. Anything else is not a
 *  chart block and renders nothing — never invent a chart from loose data. */

const CHART_TYPES = new Set(["line", "bar", "size-strip", "donut"]);
const BLOCK_TYPES = new Set(["chart", "metric_chart"]);

export function isChartBlock(block) {
  return Boolean(block) && typeof block === "object" && BLOCK_TYPES.has(block.type);
}

const asText = (v) => (typeof v === "string" && v.trim() ? v.trim() : null);

function pointsOf(block) {
  const raw =
    block.points ?? block.series ?? block.rows ?? block.chart?.points ?? block.chart?.series ?? block.chart?.rows;
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((p) => p && typeof p === "object" && p.value != null && Number.isFinite(Number(p.value)))
    .map((p) => ({
      label: asText(p.label) ?? asText(p.name) ?? "",
      value: Number(p.value),
      ...(p.share != null && Number.isFinite(Number(p.share)) ? { share: Number(p.share) } : {}),
    }));
}

const group = (value) =>
  Number(value).toLocaleString("en-US", { maximumFractionDigits: 2 });

/** Display formatting only — the server's numbers are never re-computed.
 *  ``unit`` is the POINTS' unit (the server stamps it from what the points
 *  measure, never from the headline: money bars under a % headline read
 *  ج.م, not %). A count/weeks point carries its Arabic unit word. */
export function chartFormatValue(unit, lang, unitLabelAr) {
  if (unit === "percent" || unit === "pct") return (v) => `\u2066${Math.round(Number(v) * 10) / 10}%\u2069`;
  if (unit === "currency" || unit === "money")
    return (v) => lang === "ar" ? `\u2066${group(v)}\u00A0\u202Dج.م\u202C\u2069` : `\u2066${group(v)}\u00A0EGP\u2069`;
  if (unit === "weeks")
    return (v) => `\u2066${group(v)}\u00A0\u2067${lang === "ar" ? unitLabelAr || "أسبوع" : "weeks"}\u2069\u2069`;
  if (unit === "count" && unitLabelAr && lang === "ar")
    return (v) => `\u2066${group(v)}\u00A0\u2067${unitLabelAr}\u2069\u2069`;
  return (v) => group(v);
}

/** Wire block -> ChartCard spec (+ honesty footnote fields), or null when the
 *  block carries no drawable points and no title worth an empty state. An
 *  empty points list WITH a title still renders: ChartCard's honest empty
 *  state is the truth, a vanished card is not. */
export function chartSpecOf(block, lang = "ar") {
  if (!isChartBlock(block)) return null;
  const rawType = block.chart_type ?? block.kind ?? block.chart?.type ?? "line";
  const type = CHART_TYPES.has(rawType) ? rawType : "line";
  const title = asText(block.title) ?? asText(block.name_ar);
  const points = pointsOf(block);
  if (!title && points.length === 0) return null;
  // The headline figure, only when it measures something the points do
  // not (a % change over money bars, a return rate over returned units):
  // shown labelled with its OWN unit, never in the points' unit. When it
  // shares the points' unit the bars already say it.
  const headlineUnit = asText(block.headline_unit);
  const headline =
    block.headline != null &&
    Number.isFinite(Number(block.headline)) &&
    headlineUnit &&
    headlineUnit !== block.unit
      ? {
          label: asText(block.headline_label_ar) ?? title,
          text: chartFormatValue(headlineUnit, lang)(block.headline),
        }
      : null;
  return {
    spec: {
      type,
      title,
      subtitle: asText(block.subtitle) ?? asText(block.period_label),
      points,
      formatValue: chartFormatValue(block.unit, lang, asText(block.unit_label_ar)),
    },
    headline,
    n: Number.isFinite(Number(block.n)) && block.n != null ? Number(block.n) : null,
    coverage:
      Number.isFinite(Number(block.coverage)) && block.coverage != null
        ? Number(block.coverage)
        : null,
    basis: asText(block.basis_label) ?? asText(block.basis_text) ?? asText(block.basis),
    warnings: Array.isArray(block.warnings)
      ? block.warnings.map((w) => asText(typeof w === "string" ? w : w?.message)).filter(Boolean)
      : [],
  };
}

export function chartBlocksOf(blocks) {
  return Array.isArray(blocks) ? blocks.filter(isChartBlock) : [];
}
