import React from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp } from "lucide-react";
import { formatCount, formatCurrency, formatPercent } from "@/lib/regional";
import { cn } from "@/lib/utils";

/**
 * Dense analytics primitives shared by the overview, the metric detail
 * pages and (via ChartCard) the assistant — one chart language everywhere.
 * Rules (research 2026-12-09): hairline panels sized to content, ranked
 * horizontal rows with inline share bars, columns from zero with a dashed
 * comparison, time axis LTR chronological, every day labelled ≤14 points (never a
 * CSS flip), Western tabular digits, green/red only for delta semantics
 * with arrow + sign, nothing tooltip-only.
 */

export const num = (v) => {
  if (v == null || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};
// Money and percent are bidi-isolated tokens (regional.formatCurrency
// and formatPercent wrap LRI…PDI): written
// bare inside Arabic text, "450 ج.م" and "19.6%" reorder and read
// reversed (live finding 2026-12-09). The isolate keeps the token's
// internal order wherever it is interpolated — KPI, row, sentence.
export const fmtMoney = (v) => (num(v) == null ? "—" : formatCurrency(num(v)));
export const fmtCount = (v) => (num(v) == null ? "—" : formatCount(num(v)));
export const fmtPct = (v) =>
  num(v) == null ? "—" : formatPercent(Math.round(num(v) * 10) / 10);

/** Sparse-data tiers by orders in period (research §4). */
export function tierOf(orders) {
  const n = num(orders) ?? 0;
  if (n <= 0) return "empty";
  if (n < 10) return "sparse";
  if (n < 30) return "growing";
  return "full";
}

const CHANNEL_LABELS = {
  pos: { ar: "المحل (الكاشير)", en: "In store (POS)" },
  website: { ar: "الموقع", en: "Website" },
  whatsapp: { ar: "واتساب", en: "WhatsApp" },
  messenger: { ar: "ماسنجر", en: "Messenger" },
  instagram: { ar: "إنستجرام", en: "Instagram" },
  facebook: { ar: "فيسبوك", en: "Facebook" },
  telegram: { ar: "تيليجرام", en: "Telegram" },
  webchat: { ar: "محادثة الموقع", en: "Web chat" },
  email: { ar: "البريد", en: "Email" },
  unrecorded: { ar: "قناة غير مسجلة", en: "Channel not recorded" },
};
export const channelLabel = (code, lang) =>
  CHANNEL_LABELS[code]?.[lang] || CHANNEL_LABELS[code]?.ar || code;

const WEEKDAYS = {
  ar: ["", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"],
  en: ["", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
};
export const weekdayLabel = (isodow, lang) =>
  (WEEKDAYS[lang] || WEEKDAYS.ar)[isodow] || "";

export function Delta({ delta, unit = "money", comparisonCode, invert = false, t }) {
  // Presentational only: the server owner (metric_service
  // comparison_deltas, the period_over_period gate) computed the
  // percentage and the absolute difference. This component used to
  // divide current by previous in the browser behind a 10-order gate,
  // so detail pages showed a % at 10-19 orders that the overview
  // withheld under the owner's 20-order gate. A gated delta arrives
  // with delta_pct null and renders the difference alone; no delta at
  // all renders nothing (the caveat is stated once per page).
  const pct = num(delta?.delta_pct);
  const diff = num(delta?.delta_abs);
  if (diff == null) return null;
  const up = diff >= 0;
  const good = invert ? !up : up;
  const Icon = up ? ArrowUp : ArrowDown;
  const absText = unit === "pct"
    ? `${Math.abs(Math.round(diff * 10) / 10)} ${t("analytics.delta.points", "نقطة")}`
    : unit === "count"
      ? fmtCount(Math.abs(diff))
      : fmtMoney(Math.abs(diff));
  const baseline = comparisonCode === "same_weekday"
    ? t("analytics.delta.vsSameWeekday", "عن اليوم نفسه من الأسبوع الماضي")
    : t("analytics.delta.vsPrevious", "عن الفترة السابقة");
  return (
    <span className={cn("inline-flex flex-wrap items-center gap-x-1 text-[11.5px] font-semibold tabular-nums",
      good ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400")}>
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span dir="ltr">{up ? "+" : "−"}{pct != null && unit !== "pct"
        ? formatPercent(Math.abs(Math.round(pct * 10) / 10)) : absText}</span>
      {pct != null && unit !== "pct" ? (
        <span className="font-normal" dir="ltr">({up ? "+" : "−"}{absText})</span>
      ) : null}
      <span className="font-normal text-muted-foreground">{baseline}</span>
    </span>
  );
}

export function Sparkline({ values }) {
  const vals = (values || []).map(num).filter((v) => v != null);
  if (vals.length < 2) return null;
  const max = Math.max(...vals, 1);
  const min = Math.min(...vals, 0);
  const span = max - min || 1;
  const pts = vals.map((v, i) =>
    `${(i / (vals.length - 1)) * 100},${26 - ((v - min) / span) * 22}`).join(" ");
  return (
    <svg viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true"
      className="h-4 w-full text-primary">
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="2"
        vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
  );
}

export function ColumnChart({ points, prevValues, annotations = [], height = 200, lang,
  format = fmtMoney, t, selected, onSelect, partialLast = false }) {
  const clean = (points || []).filter((p) => p && num(p.value) != null);
  if (!clean.length) {
    return <p role="status" className="py-6 text-center text-[12.5px] text-muted-foreground">
      {t("analytics.chart.empty", "لا توجد بيانات لهذا الرسم بعد.")}</p>;
  }
  const max = Math.max(...clean.map((p) => num(p.value)), ...(prevValues || []).map((v) => num(v) ?? 0), 1);
  const min = Math.min(...clean.map((p) => num(p.value)), 0);
  const span = max - min || 1;
  const zeroPct = ((max / span) * 88); // % from top where value=0 sits
  const peak = clean.reduce((a, p, i) => (num(p.value) > num(clean[a].value) ? i : a), 0);
  const showAllValues = clean.length <= 14;
  const prevPts = (prevValues || []).length
    ? clean.map((_, i) => {
        const v = num(prevValues[i]) ?? 0;
        return `${((i + 0.5) / clean.length) * 100},${12 + ((max - v) / span) * 88}`;
      }).join(" ")
    : null;
  const marks = annotations
    .map((a) => ({ ...a, idx: clean.findIndex((p) => p.date === a.date) }))
    .filter((a) => a.idx >= 0);
  return (
    <div>
      {marks.length ? (
        <div className="relative mb-1 h-5" dir="ltr">
          {marks.map((m) => (
            <span key={m.code + m.date}
              className="absolute -translate-x-1/2 whitespace-nowrap rounded bg-amber-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"
              style={{ left: `${((m.idx + 0.5) / clean.length) * 100}%` }}>
              {t(`analytics.chart.annotation.${m.code}`, m.code)}
            </span>
          ))}
        </div>
      ) : null}
      <div className="relative" dir="ltr" style={{ height }}>
        {prevPts ? (
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"
            className="pointer-events-none absolute inset-0 h-full w-full text-muted-foreground">
            <polyline points={prevPts} fill="none" stroke="currentColor" strokeWidth="1.5"
              strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
          </svg>
        ) : null}
        <div className="flex h-full items-end gap-3">
          {clean.map((p, i) => {
            const v = num(p.value);
            const h = Math.max(1.5, (Math.abs(v) / span) * 88);
            const isSel = selected === i;
            const Tag = onSelect ? "button" : "div";
            return (
              <Tag key={i} {...(onSelect ? { type: "button", onClick: () => onSelect(i) } : {})}
                aria-label={`${p.label}: ${format(v)}`}
                className="group relative flex h-full min-w-0 flex-1 flex-col items-center">
                {((showAllValues && v !== 0) || i === peak || isSel) ? (
                  <span className={cn("max-w-full truncate text-[10.5px] font-semibold tabular-nums",
                    i === peak ? "text-foreground" : "text-muted-foreground")}
                    style={{ position: "absolute", top: v >= 0
                      ? `calc(${12 + zeroPct - h}% - 18px)` : `calc(${12 + zeroPct + h}% + 2px)` }}>
                    {format(v)}
                  </span>
                ) : null}
                <span aria-hidden="true"
                  className={cn("absolute w-full max-w-[72px]",
                    v < 0 ? "rounded-b bg-red-500/70" : "rounded-t",
                    v >= 0 && (isSel ? "bg-primary" : "bg-primary/70 group-hover:bg-primary"))}
                  style={{ height: `${h}%`,
                    top: v >= 0 ? `${12 + zeroPct - h}%` : `${12 + zeroPct}%`,
                    ...(partialLast && i === clean.length - 1 && v >= 0 ? {
                      backgroundImage: "repeating-linear-gradient(45deg,hsl(var(--primary)/0.55) 0 4px,hsl(var(--primary)/0.25) 4px 8px)",
                    } : {}) }} />
              </Tag>
            );
          })}
        </div>
      </div>
      {showAllValues ? (
        // ≤14 points: every day labelled under its own bar (live finding:
        // endpoint-only labels hid which bar was which day).
        <div dir="ltr" className="mt-1 flex gap-3 text-[10.5px] text-muted-foreground">
          {clean.map((p, i) => {
            const d = p.date ? new Date(`${p.date}T12:00:00`) : null;
            const axis = d && !Number.isNaN(d.getTime())
              ? `${weekdayLabel(((d.getDay() + 6) % 7) + 1, lang)} ${d.getDate()}` : p.label;
            return <span key={i} title={p.label}
              className="min-w-0 flex-1 truncate text-center">{axis}</span>;
          })}
        </div>
      ) : (
        <div dir="ltr" className="mt-1 flex justify-between text-[11px] text-muted-foreground">
          <span>{t("analytics.chart.oldest", "الأقدم")} · {clean[0].label}</span>
          <span>{clean[clean.length - 1].label} · {t("analytics.chart.newest", "الأحدث")}</span>
        </div>
      )}
      {prevPts ? (
        <p className="mt-0.5 text-[11px] text-muted-foreground">
          <span aria-hidden="true" className="me-1 inline-block h-0 w-4 border-t-2 border-dashed border-muted-foreground align-middle" />
          {t("analytics.chart.previous", "الفترة السابقة")}
        </p>
      ) : null}
    </div>
  );
}

export function RankedRows({ rows, emptyText }) {
  const clean = (rows || []).filter(Boolean);
  if (!clean.length) {
    return <p role="status" className="py-3 text-[12.5px] text-muted-foreground">{emptyText}</p>;
  }
  const max = Math.max(...clean.map((r) => Math.abs(num(r.barValue) ?? 0)), 1);
  return (
    <ul className="divide-y divide-border/60">
      {clean.map((r, i) => (
        <li key={i} className="relative flex min-h-[34px] items-center gap-3 overflow-hidden py-0.5">
          <span aria-hidden="true" className="absolute inset-y-0.5 start-0 rounded bg-primary/10"
            style={{ width: `${Math.min(100, (Math.abs(num(r.barValue) ?? 0) / (r.barMax || max)) * 100)}%` }} />
          <span className="relative w-6 shrink-0 text-center text-[11.5px] tabular-nums text-muted-foreground">
            {i + 1}
          </span>
          <span className="relative min-w-0 flex-1 truncate ps-1.5 text-[13px]" title={r.label}>
            <span className="font-medium"><bdi>{r.label}</bdi></span>
            {r.sub ? <span className="ms-1.5 text-[11.5px] text-muted-foreground">· {r.sub}</span> : null}
          </span>
          <span className="relative shrink-0 text-end text-[13px] font-semibold tabular-nums">
            {r.valueText}
            {r.shareText ? (
              <span className="ms-1.5 text-[11.5px] font-normal tabular-nums text-muted-foreground">{r.shareText}</span>
            ) : null}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Module({ title, detailHref, detailLabel, children, className }) {
  return (
    <section className={cn("min-w-0 self-start rounded-2xl border border-border bg-card shadow-card p-3", className)}>
      <header className="mb-1.5 flex items-center justify-between gap-3">
        <h3 className="text-[13.5px] font-bold">{title}</h3>
        {detailHref ? (
          <Link to={detailHref} className="shrink-0 text-[12px] font-semibold text-primary hover:underline">
            {detailLabel}
          </Link>
        ) : null}
      </header>
      {children}
    </section>
  );
}

export function Heatmap({ rows, lang, t }) {
  const clean = (rows || []).filter((r) => num(r.receipts) != null);
  if (!clean.length) return null;
  const hours = clean.map((r) => r.hour);
  const hMin = Math.min(9, ...hours);
  const hMax = Math.max(22, ...hours);
  const max = Math.max(...clean.map((r) => r.receipts), 1);
  const cell = new Map(clean.map((r) => [`${r.weekday}-${r.hour}`, r.receipts]));
  const order = [6, 7, 1, 2, 3, 4, 5]; // Saturday-first merchant week
  return (
    <div className="overflow-x-auto" dir="ltr">
      <table className="w-full border-separate" style={{ borderSpacing: 2 }}>
        <caption className="sr-only">
          {t("analytics.module.busyHours", "ساعات الزحمة")} · {hMin}:00–{hMax + 1}:00
        </caption>
        <tbody>
          {order.map((dow) => (
            <tr key={dow}>
              <th scope="row" className="pe-1 text-start text-[11px] font-medium text-muted-foreground">
                {weekdayLabel(dow, lang)}
              </th>
              {Array.from({ length: hMax - hMin + 1 }, (_, k) => hMin + k).map((h) => {
                const v = cell.get(`${dow}-${h}`) || 0;
                return (
                  <td key={h} title={`${weekdayLabel(dow, lang)} ${h}:00 — ${v}`}
                    className="h-5 min-w-[18px] rounded text-center text-[10px] tabular-nums"
                    style={{ backgroundColor: v
                      ? `color-mix(in srgb, hsl(var(--primary)) ${Math.round(15 + (v / max) * 70)}%, transparent)`
                      : "hsl(var(--muted) / 0.5)" }}>
                    {v || ""}
                  </td>
                );
              })}
            </tr>
          ))}
          <tr>
            <td />
            {Array.from({ length: hMax - hMin + 1 }, (_, k) => hMin + k).map((h) => (
              <td key={h} className="text-center text-[10px] tabular-nums text-muted-foreground">
                {h % 3 === 0 ? h : ""}
              </td>
            ))}
          </tr>
        </tbody>
      </table>
      <p className="mt-1 text-[11px] text-muted-foreground">
        {t("analytics.module.busyHours", "ساعات الزحمة")} · {hMin}:00–{hMax + 1}:00
      </p>
    </div>
  );
}

/** Size x colour matrix heat-shaded by sell-through; every cell «باع X من Y».
 * Cells arrive aggregated by the server owner over EVERY variant
 * (size_curve.by_size_colour); re-aggregating the LIMIT-200 display
 * rows here made the matrix silently partial past 200 variants. */
export function SizeColourMatrix({ cells: serverCells, total, truncated, t }) {
  const cells = new Map();
  const sizes = [];
  const colours = [];
  // The unrecorded bucket arrives as null and stays null in the keys:
  // a merchant-typed size/colour literally named «غير مسجل» is a
  // different bucket and must not overwrite (or be overwritten by) it.
  const cellKey = (size, colour) => JSON.stringify([size ?? null, colour ?? null]);
  const label = (v) => (v == null ? t("analytics.unrecorded", "غير مسجل") : v);
  for (const r of serverCells || []) {
    const size = r.size ?? null;
    const colour = r.colour ?? null;
    if (!sizes.includes(size)) sizes.push(size);
    if (!colours.includes(colour)) colours.push(colour);
    cells.set(cellKey(size, colour), {
      sold: num(r.units_sold) ?? 0,
      onHand: num(r.on_hand) ?? 0,
      pct: num(r.sell_through_pct),
    });
  }
  if (!sizes.length || !colours.length) return null;
  const SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "XXXL"];
  sizes.sort((a, b) => {
    if (a == null || b == null) return a == null ? 1 : -1;
    const ia = SIZE_ORDER.indexOf(String(a).toUpperCase());
    const ib = SIZE_ORDER.indexOf(String(b).toUpperCase());
    if (ia >= 0 || ib >= 0) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    const na = Number(a); const nb = Number(b);
    return Number.isFinite(na) && Number.isFinite(nb) ? na - nb : String(a).localeCompare(String(b));
  });
  const shownColours = colours.slice(0, 12);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-separate" style={{ borderSpacing: 3 }}>
        <thead>
          <tr>
            <th />
            {shownColours.map((c) => (
              <th key={cellKey(null, c)} scope="col" className="text-[11.5px] font-semibold text-muted-foreground">
                <bdi>{label(c)}</bdi>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sizes.map((size) => (
            <tr key={cellKey(size, null)}>
              <th scope="row" className="pe-1 text-start text-[11.5px] font-semibold">
                <bdi>{label(size)}</bdi>
              </th>
              {shownColours.map((colour) => {
                const c = cells.get(cellKey(size, colour));
                if (!c || c.sold + c.onHand === 0) {
                  return <td key={cellKey(size, colour)} className="rounded bg-muted/40 py-2 text-center text-[11px] text-muted-foreground">—</td>;
                }
                const pct = c.pct;
                return (
                  <td key={cellKey(size, colour)} className="rounded px-1 py-2 text-center"
                    style={{ backgroundColor: `color-mix(in srgb, hsl(var(--primary)) ${Math.round((pct ?? 0) * 0.45)}%, transparent)` }}>
                    <span className="block text-[12px] font-bold tabular-nums">{fmtPct(pct)}</span>
                    <span className="block text-[10.5px] tabular-nums text-muted-foreground">
                      {t("analytics.module.soldOf", { sold: c.sold, total: c.sold + c.onHand,
                        _fallback: `باع ${c.sold} من ${c.sold + c.onHand}` })}
                    </span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {colours.length > shownColours.length ? (
        <p className="mt-1 text-[11px] text-muted-foreground">
          {t("analytics.chart.other", "ألوان أخرى")}: {colours.length - shownColours.length}
        </p>
      ) : null}
      {truncated ? (
        <p className="mt-1 text-[11px] text-muted-foreground">
          {t("analytics.module.matrixTruncated", {
            shown: (serverCells || []).length, total: total ?? (serverCells || []).length,
          })}
        </p>
      ) : null}
    </div>
  );
}

export function buildCsv({ title, periodLabel, basis, headers, rows }) {
  const esc = (v) => {
    let text = String(v ?? "").replace(/[\u2066-\u2069]/g, "");
    // Spreadsheet formula injection: a product named "=1+1" must stay text.
    const stripped = text.trimStart();
    if (/^[=+@|]/.test(stripped) || /^-[^\d]/.test(stripped)) text = `'${text}`;
    return `"${text.replaceAll('"', '""')}"`;
  };
  const lines = [
    [title].map(esc).join(","),
    [periodLabel].map(esc).join(","),
    [basis].map(esc).join(","),
    headers.map(esc).join(","),
    ...rows.map((r) => r.map(esc).join(",")),
  ];
  return "\uFEFF" + lines.join("\r\n");
}

export function downloadText(filename, text, type = "text/csv;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
