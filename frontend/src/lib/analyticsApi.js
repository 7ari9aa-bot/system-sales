/**
 * طبقة جلب كروت التحليلات — معزولة هنا عشان عقد الـbackend لو اتغيّر
 * يتعدّل في مكان واحد بس، والصفحة والمكوّنات بتتعامل مع شكل واحد ثابت.
 *
 * العقد الفعلي (خدمة المقاييس، routers/cards.py):
 *   GET /analytics/cards?period=7d|30d|90d|month
 *   → { period, freshness, currency,
 *       cards: { <metric_id>: envelope }   ← كل المقاييس (للمساعد)
 *       items: [metric, …] }               ← كروت الصفحة السبعة بترتيبها
 *   metric = { id, value, unit, secondary_value, secondary_unit, n,
 *              coverage, comparison, definition, freshness,
 *              series|rows, warnings[] (نصوص عربي جاهزة),
 *              status: "ok" | "insufficient" }
 *
 * الصفحة بتقرا `items` بس — عقد واحد صريح. (قبل كده الفرونت كان
 * بيقرا `cards` كـarray وهي object، فكل الكروت ظهرت فاضية رغم إن
 * الأرقام موجودة.) الـnormalizer مش بيخترع أرقام: أي قيمة ناقصة
 * بتفضل null والكرت يعرض حالة "مش كفاية بيانات".
 */
import { apiCached } from "./api";

export const ANALYTICS_PERIODS = ["today", "7d", "30d", "month", "custom"];

/** الكروت السبعة بترتيب العرض، ونوع الرسم الافتراضي لكل كرت. */
export const CARD_ORDER = [
  { id: "net_sales", chart: "line" },
  { id: "gross_profit", chart: "bar" },
  { id: "orders_aov", chart: "line" },
  { id: "sell_through", chart: "bar" },
  { id: "returns", chart: "bar" },
  { id: "channel_split", chart: "donut" },
  { id: "size_colour_mover", chart: "size-strip" },
];

const num = (v) => {
  if (v == null || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

function pickLangText(v, lang) {
  if (typeof v === "string") return v || null;
  if (v && typeof v === "object") return v[lang] || v.ar || v.en || null;
  return null;
}

function normalizePoints(raw) {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((p) => ({
      // Size/colour rows may arrive as separate fields ({size:"M", colour:"أسود"})
      // or a bare size label with a colour beside it — either way the colour
      // the backend sent must reach the cell, never silently drop.
      label: (() => {
        const base = String(p?.label ?? p?.name ?? p?.size ?? p?.date ?? "");
        const colour = p?.colour ?? p?.color;
        return colour && base && !base.includes(String(colour))
          ? `${base} · ${colour}`
          : base || String(colour ?? "");
      })(),
      value: num(p?.value ?? p?.amount ?? p?.units),
      share: num(p?.share ?? p?.share_pct),
      n: num(p?.n),
    }))
    .filter((p) => p.label !== "" && p.value != null);
}

function normalizeWarnings(raw, lang) {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((w) => {
      if (typeof w === "string") return { code: "message", message: w };
      return {
        code: String(w?.code ?? "warning"),
        message: pickLangText(w?.message ?? w, lang),
      };
    })
    .filter((w) => w.code);
}

/** أسماء القنوات زي ما بتتسجل على الطلب → اسم يفهمه صاحب المحل. */
const CHANNEL_LABELS = {
  pos: { ar: "المحل (الكاشير)", en: "In store (POS)" },
  website: { ar: "الموقع", en: "Website" },
  whatsapp: { ar: "واتساب", en: "WhatsApp" },
  messenger: { ar: "ماسنجر", en: "Messenger" },
  instagram: { ar: "إنستجرام", en: "Instagram" },
  facebook: { ar: "فيسبوك", en: "Facebook" },
  telegram: { ar: "تيليجرام", en: "Telegram" },
  webchat: { ar: "شات الموقع", en: "Web chat" },
  email: { ar: "البريد", en: "Email" },
  unrecorded: { ar: "قناة غير مسجلة", en: "Channel not recorded" },
};

export function normalizeMetric(raw, lang = "ar") {
  if (!raw || typeof raw !== "object") return null;
  const id = String(raw.id ?? raw.metric_id ?? "");
  if (!id) return null;
  const cmp = raw.comparison ?? raw.compare ?? null;
  const insufficient =
    raw.status === "insufficient" || raw.insufficient
      ? {
          reason: pickLangText(raw.insufficient?.reason ?? raw.reason, lang),
          teach: pickLangText(raw.insufficient?.teach ?? raw.teach, lang),
        }
      : null;
  return {
    id,
    value: num(raw.value),
    secondaryValue: num(raw.secondary_value ?? raw.secondaryValue),
    unit: raw.unit || "count",
    pointsUnit: raw.points_unit || raw.series_unit || (id === "channel_split" ? "currency" : raw.unit || "count"),
    secondaryUnit: raw.secondary_unit || null,
    n: num(raw.n),
    coverage: num(raw.coverage),
    comparison: cmp
      ? {
          value: num(cmp.value),
          deltaPct: num(cmp.delta_pct ?? cmp.deltaPct),
          deltaAbs: num(cmp.delta_abs ?? cmp.deltaAbs),
          label: pickLangText(cmp.label, lang),
        }
      : null,
    definition: pickLangText(raw.definition, lang),
    // The basis the number is computed on ("قبل خصم المرتجعات" vs "بعدها",
    // count vs value…): shown ON the card, not buried in the definition tap,
    // because cards whose bases differ silently read as contradictions.
    // A plain label wins; a bare code is translated by the card via i18n.
    basisLabel: pickLangText(raw.basis_label ?? raw.basis_text, lang),
    basis: typeof raw.basis === "string" ? raw.basis : null,
    headline: pickLangText(raw.headline, lang),
    freshness: raw.freshness ?? raw.updated_at ?? null,
    // Backend always sends both series and rows (one empty): take the
    // non-empty one, or row-based charts (channel/size/returns) render blank.
    points: normalizePoints(
      raw.series?.length ? raw.series : raw.rows?.length ? raw.rows : raw.points,
    )
      // Size/colour card: backend sends size rows in `rows` and colour rows
      // separately in `colour_rows` — both must render, colour never dropped.
      .concat(
        id === "size_colour_mover" ? normalizePoints(raw.colour_rows ?? raw.color_rows) : [],
      ).map((pt) =>
      id === "channel_split" && CHANNEL_LABELS[pt.label]
        ? { ...pt, label: CHANNEL_LABELS[pt.label][lang] || CHANNEL_LABELS[pt.label].ar }
        : pt,
    ),
    warnings: normalizeWarnings(raw.warnings, lang),
    insufficient,
  };
}

export function normalizeCardsResponse(raw, lang = "ar") {
  const list = Array.isArray(raw?.items) ? raw.items : [];
  const byId = new Map();
  for (const item of list) {
    const metric = normalizeMetric(item, lang);
    if (metric) byId.set(metric.id, metric);
  }
  // كل كرت معروف بيظهر دايماً — اللي الـbackend لسه ما رجّعوش بيبقى
  // حالة "مش كفاية بيانات" صريحة بدل ما يختفي أو يعرض صفر.
  const cards = CARD_ORDER.map(({ id, chart }) => ({
    chart,
    metric: byId.get(id) ?? {
      id, value: null, secondaryValue: null, unit: "count", pointsUnit: "count", secondaryUnit: null,
      n: null, coverage: null, comparison: null, definition: null,
      headline: null, basisLabel: null, basis: null, freshness: raw?.freshness ?? null, points: [],
      warnings: [], insufficient: { reason: null, teach: null },
    },
  }));
  return {
    cards,
    period: raw?.period ?? null,
    freshness: raw?.freshness ?? null,
    currency: raw?.currency ?? null,
  };
}

export async function fetchAnalyticsCards(period, lang = "ar", custom = null) {
  return fetchAnalytics(period, lang, custom);
}

/**
 * Redesign payload: the full envelope dict (`cards`) + comparison-window
 * envelopes (`previous`), ranked insights and chart annotations — all from
 * the same governed metric service, no client-side re-derivation of any
 * headline number. Envelope shape is MetricEnvelopeOut (backend schemas):
 * {metric_id,name_ar,definition_ar,basis_ar,unit,status,value,n,coverage,
 *  period,freshness,warnings,rows,registry_version,+extras}.
 */
export function normalizeAnalyticsResponse(raw, lang = "ar") {
  const base = normalizeCardsResponse(raw, lang);
  return {
    ...base,
    env: raw?.cards && typeof raw.cards === "object" ? raw.cards : {},
    previous: raw?.previous && typeof raw.previous === "object" ? raw.previous : {},
    insights: Array.isArray(raw?.insights) ? raw.insights : [],
    annotations: Array.isArray(raw?.annotations) ? raw.annotations : [],
    orders: Array.isArray(raw?.orders) ? raw.orders : [],
    comparison: raw?.comparison ?? null,
    deltas: raw?.deltas && typeof raw.deltas === "object" ? raw.deltas : {},
    timezone: raw?.timezone ?? null,
  };
}

export async function fetchAnalytics(period, lang = "ar", custom = null) {
  const safe = ANALYTICS_PERIODS.includes(period) ? period : "7d";
  let path = `/analytics/cards?period=${safe}`;
  if (safe === "custom" && custom?.since && custom?.until) {
    path += `&since=${encodeURIComponent(custom.since)}&until=${encodeURIComponent(custom.until)}`;
  }
  const raw = await apiCached(path);
  return normalizeAnalyticsResponse(raw, lang);
}
