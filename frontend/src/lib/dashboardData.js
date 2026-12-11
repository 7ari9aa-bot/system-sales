// Dashboard formatting helpers. Business metrics and records must come from
// the authenticated API.
export { formatCount, formatCurrency, formatPercent } from "@/lib/regional";

const SOURCE_LABELS = {
  direct: ["مباشر", "Direct"],
  whatsapp: ["واتساب", "WhatsApp"],
  messenger: ["ماسنجر", "Messenger"],
  instagram: ["إنستجرام", "Instagram"],
  facebook: ["فيسبوك", "Facebook"],
  telegram: ["تيليجرام", "Telegram"],
  webchat: ["ويب شات", "Web chat"],
  web_chat: ["ويب شات", "Web chat"],
  ai: ["قناة الذكاء", "AI channel"],
  pos: ["نقطة البيع", "Point of sale"],
  cashier: ["الكاشير", "Cashier"],
  other: ["مصادر أخرى", "Other sources"],
};

/** Short axis/tooltip day label: 2026-12-09 -> 9/12. One formatter for
 *  axis and tooltip (live 2026-12-11: axis 8/12, tooltip 2026-12-08). */
export function formatDayLabel(v) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v ?? ""));
  return m ? `${Number(m[3])}/${Number(m[2])}` : String(v ?? "");
}

/** Plain-language label for an attribution source code (deep-audit A37):
 *  owners saw raw codes like "direct"/"whatsapp". Unknown codes (UTM
 *  values the owner chose) pass through unchanged. */
export function sourceLabel(code, ar) {
  const key = String(code ?? "").trim().toLowerCase();
  const known = SOURCE_LABELS[key];
  if (known) return ar ? known[0] : known[1];
  return String(code ?? "—");
}

/** Top sources with the tail folded into one honest "other" bucket
 *  instead of silently dropping everything past the fourth row. */
export function bucketSources(sources, limit = 4) {
  const rows = Array.isArray(sources) ? sources : [];
  if (rows.length <= limit) return rows;
  const head = rows.slice(0, limit - 1);
  const tail = rows.slice(limit - 1);
  return [
    ...head,
    {
      source: "other",
      revenue: tail.reduce((sum, s) => sum + (Number(s.revenue) || 0), 0),
      conversions: tail.reduce((sum, s) => sum + (Number(s.conversions) || 0), 0),
    },
  ];
}
