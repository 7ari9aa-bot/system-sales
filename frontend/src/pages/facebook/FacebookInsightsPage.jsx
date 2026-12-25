import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FB } from "@/components/facebook/fbTheme";
import FbSparkline from "@/components/facebook/FbSparkline";
import { dailySeries, fetchFacebookInsights, fetchInsightsCatalog } from "@/lib/facebookApi";
import { cn } from "@/lib/utils";
import { useFacebookData } from "./useFacebookData";

// Every metric Meta still serves; the removed ones are shown as removed with
// the reason, never as empty cards (catalog comes from the backend).
const LABELS = {
  page_follows: { ar: "المتابعون", en: "Followers" },
  page_media_view: { ar: "مرات عرض المحتوى", en: "Content views" },
  page_post_engagements: { ar: "التفاعلات مع المنشورات", en: "Post engagements" },
  page_daily_follows_unique: { ar: "متابعون جدد يوميًا", en: "New follows per day" },
  page_video_views: { ar: "مشاهدات الفيديو", en: "Video views" },
  post_media_view: { ar: "مرات عرض المنشورات", en: "Post views" },
  post_clicks: { ar: "نقرات المنشورات", en: "Post clicks" },
};

/**
 * How a metric moved inside the period Meta sent: followers end against start, the daily
 * metrics second half against first half. Null when there is not enough to compare honestly.
 */
function deltaOf(name, values) {
  if (values.length < 2) return null;
  let before; let after;
  if (name === "page_follows") {
    [before] = values;
    after = values.at(-1);
  } else {
    const mid = Math.floor(values.length / 2);
    before = values.slice(0, mid).reduce((a, b) => a + b, 0);
    after = values.slice(mid).reduce((a, b) => a + b, 0);
  }
  if (!before) return null;
  return Math.round(((after - before) / before) * 100);
}

/** /facebook/insights — the Page's numbers, date range + CSV, honest catalog. */
export default function FacebookInsightsPage() {
  const { lang, canAct } = useFacebookData();
  const ar = lang === "ar";
  const [days, setDays] = useState(28);
  const since = Math.floor(Date.now() / 1000) - days * 86400;
  const q = useQuery({
    queryKey: ["facebook-insights", days],
    queryFn: () => fetchFacebookInsights({ since }),
    enabled: canAct,
    retry: 0,
    staleTime: 5 * 60 * 1000,
  });
  const catalog = useQuery({
    queryKey: ["facebook-insights-catalog"],
    queryFn: fetchInsightsCatalog,
    enabled: canAct,
    retry: 0,
  });
  const metrics = q.data?.metrics || [];
  const unavailable = q.data?.unavailable || [];
  const cards = metrics.filter((m) => LABELS[m.name]).map((m) => {
    const values = (m.values || []).map((v) => v.value).filter((v) => typeof v === "number");
    return { name: m.name, series: dailySeries(m), total: values.reduce((a, b) => a + b, 0), last: values.at(-1), days: values.length, has: values.length > 0, delta: deltaOf(m.name, values) };
  });
  const fmt = (n) => Number(n).toLocaleString(ar ? "ar-EG-u-nu-latn" : "en-GB");
  const exportCsv = () => {
    const rows = [["metric", "date", "value"]];
    for (const m of metrics) for (const v of m.values || []) rows.push([m.name, v.end_time || "", v.value ?? ""]);
    const blob = new Blob([rows.map((r) => r.join(",")).join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "facebook-insights.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const loading = canAct && q.isLoading;
  return (
    <div className="h-full overflow-y-auto" data-testid="facebook-insights">
      <div className="mx-auto w-full max-w-[880px] px-3 py-4">
        <h1 className="mb-1 text-[24px] font-bold">{ar ? "الإحصاءات" : "Insights"}</h1>
        <p className="mb-3 text-[13px]" style={{ color: FB.text2 }}>{ar ? "أرقام يومية من فيسبوك. قد تتأخر حتى 48 ساعة." : "Daily numbers from Facebook. They can lag up to 48 hours."}</p>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {[7, 28, 90].map((d) => (
            <button key={d} type="button" data-testid={`fb-insights-${d}d`} aria-pressed={days === d} onClick={() => setDays(d)}
              className={cn("fb-press rounded-full px-3 py-1 text-[13px] font-semibold shadow-[0_1px_2px_rgba(0,0,0,0.12)] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]",
                days === d ? "bg-[var(--fb-link)] text-white" : "bg-white hover:bg-[var(--fb-hover)]")}>
              {ar ? `آخر ${d} يوم` : `Last ${d} days`}
            </button>
          ))}
          <button type="button" onClick={exportCsv} disabled={!metrics.length}
            className="fb-press rounded-full bg-white px-3 py-1 text-[13px] font-semibold shadow-[0_1px_2px_rgba(0,0,0,0.12)] transition-colors hover:bg-[var(--fb-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)] disabled:opacity-50">
            {ar ? "تصدير CSV" : "Export CSV"}
          </button>
          {q.isFetching && !q.isLoading && (
            <span role="status" className="text-[13px]" style={{ color: FB.text2 }}>{ar ? "جارٍ التحديث..." : "Updating..."}</span>
          )}
        </div>
        {!canAct && <p className="rounded-lg bg-white p-8 text-center shadow-[0_1px_2px_rgba(0,0,0,0.2)]" style={{ color: FB.text2 }}>{ar ? "الحساب التجريبي لا يملك صفحة فيسبوك متصلة." : "The demo account has no connected Facebook Page."}</p>}
        {q.error && <p role="alert" className="rounded-lg bg-white p-4 text-[14px] shadow-[0_1px_2px_rgba(0,0,0,0.2)]" style={{ color: FB.red }}>{q.error.message || (ar ? "تعذّر تحميل الإحصاءات" : "Could not load insights")}</p>}
        {loading && (
          <div role="status" aria-label={ar ? "جارٍ التحميل" : "Loading"} className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {Object.keys(LABELS).map((name) => (
              <div key={name} data-testid="fb-insights-skeleton" className="rounded-lg bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
                <span className="fb-skeleton block h-3 w-1/2 rounded" />
                <span className="fb-skeleton mt-3 block h-7 w-2/3 rounded" />
                <span className="fb-skeleton mt-3 block h-3 w-1/3 rounded" />
                <span className="fb-skeleton mt-4 block h-10 w-full rounded" />
              </div>
            ))}
          </div>
        )}
        {!loading && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {cards.map((c, i) => (
              <div key={c.name} data-testid={`fb-insights-card-${c.name}`}
                className="fb-fade-in rounded-lg bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)] transition-all duration-200 hover:-translate-y-0.5 hover:shadow-[0_6px_16px_rgba(0,0,0,0.16)]"
                style={{ animationDelay: `${i * 45}ms` }}>
                <p className="flex items-start justify-between gap-2 text-[13px]" style={{ color: FB.text2 }}>
                  <span>{LABELS[c.name]?.[ar ? "ar" : "en"] || c.name}</span>
                  {c.delta !== null && c.delta !== 0 && (
                    <span data-testid={`fb-insights-delta-${c.name}`}
                      title={c.name === "page_follows"
                        ? (ar ? "آخر الفترة مقارنة بأولها" : "End of the period against its start")
                        : (ar ? "النصف الثاني من الفترة مقارنة بالنصف الأول" : "Second half of the period against the first half")}
                      className="shrink-0 rounded-full px-1.5 py-0.5 text-[11px] font-bold"
                      style={c.delta > 0
                        ? { background: "#e6f4ea", color: "#137333" }
                        : { background: "#fce8e6", color: "#a50e0e" }}>
                      <span dir="ltr">{c.delta > 0 ? "▲" : "▼"} {Math.abs(c.delta)}%</span>
                    </span>
                  )}
                </p>
                <p className="mt-1 text-[28px] font-bold leading-none">{c.has ? fmt(c.name === "page_follows" ? c.last : c.total) : "—"}</p>
                <p className="mt-1 text-[12px]" style={{ color: FB.text2 }}>{c.has ? (c.name === "page_follows" ? (ar ? "الآن" : "Now") : ar ? `آخر ${c.days} أيام` : `Last ${c.days} days`) : (ar ? "لا بيانات بعد" : "No data yet")}</p>
                <FbSparkline series={c.series} lang={lang} label={LABELS[c.name]?.[ar ? "ar" : "en"] || c.name} />
              </div>
            ))}
          </div>
        )}
        {unavailable.length > 0 && (
          <p className="mt-3 rounded-lg bg-white p-3 text-[13px]" style={{ color: FB.text2 }}>
            {ar ? "ميتا رفضت هذه المقاييس لهذه الصفحة: " : "Meta refused these metrics for this Page: "}{unavailable.join(", ")}
          </p>
        )}
        {(catalog.data || []).some((m) => m.state !== "live") && (
          <section className="mt-3 rounded-lg bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
            <h2 className="mb-2 text-[15px] font-bold">{ar ? "مقاييس أزالتها ميتا أو لا توفرها" : "Metrics Meta removed or does not expose"}</h2>
            <ul className="space-y-1 text-[13px]" style={{ color: FB.text2 }}>
              {(catalog.data || []).filter((m) => m.state !== "live").map((m) => (
                <li key={m.metric}><span dir="ltr">{m.metric}</span> — {m.evidence || m.state}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
