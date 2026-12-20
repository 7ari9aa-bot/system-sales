import React, { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowDown, ArrowUp, Info, MessageCircle } from "lucide-react";
import ChartCard from "./ChartCard";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { formatCurrency, formatPercent } from "@/lib/dashboardData";
import { cn } from "@/lib/utils";

/**
 * كرت مقياس واحد: الإجابة بالكلام الأول، وبعدين الرقم والمقارنة والرسم.
 * كل كرت لازم يبيّن: القيمة، المقارنة، n، التعريف (عند اللمس)، وحداثة
 * البيانات — وحالة "بيانات غير كافية" بتعلّم صاحب المحل يسجّل إيه.
 */

export function formatMetricValue(value, unit, lang) {
  if (value == null) return "—";
  if (unit === "currency") return formatCurrency(value);
  if (unit === "percent") return formatPercent(Math.round(value * 10) / 10);
  return Number(value).toLocaleString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US");
}

export function freshnessLabel(freshness, t, lang, timeZone) {
  if (!freshness) return null;
  const when = new Date(freshness);
  if (Number.isNaN(when.getTime())) return String(freshness);
  // Render in the shop's zone when the payload states it, not the
  // browsing device's zone.
  let stamp;
  try {
    stamp = when.toLocaleString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US", {
      day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
      ...(timeZone ? { timeZone } : {}),
    });
  } catch {
    stamp = when.toLocaleString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US", {
      day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
    });
  }
  return t("analytics.freshness", { when: stamp, _fallback: `آخر تحديث: ${stamp}` });
}

function Delta({ comparison, unit, lang, t }) {
  if (!comparison || (comparison.deltaPct == null && comparison.deltaAbs == null)) return null;
  const pct = comparison.deltaPct;
  const up = (pct ?? comparison.deltaAbs) >= 0;
  const Icon = up ? ArrowUp : ArrowDown;
  // النسبة على أساس صغير بتضلّل: لو المقارنة من غير نسبة نعرض الفرق بس.
  const text = pct != null
    ? formatPercent(Math.abs(Math.round(pct * 10) / 10))
    : formatMetricValue(Math.abs(comparison.deltaAbs), unit, lang);
  return (
    <span className={cn("inline-flex items-center gap-1 font-semibold tabular-nums",
      up ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400")}>
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
      {text}
      <span className="font-normal text-muted-foreground">
        {comparison.label || t("analytics.vsPrevious", "مقارنة بالفترة السابقة")}
      </span>
    </span>
  );
}

export default function MetricCard({ metric, chart, periodLabel, className }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const [showDefinition, setShowDefinition] = useState(false);
  const title = t(`analytics.card.${metric.id}.title`, metric.id);
  const insufficient = metric.insufficient || metric.value == null;
  const fresh = freshnessLabel(metric.freshness, t, lang);
  const basisText =
    metric.basisLabel ||
    (metric.basis ? t(`analytics.basis.${metric.basis}`, "") : "");
  const askHref = `/sales-assistant?q=${encodeURIComponent(
    t(`analytics.card.${metric.id}.ask`, title),
  )}`;

  return (
    <section aria-label={title} dir={lang === "ar" ? "rtl" : "ltr"}
      className={cn("flex min-w-0 flex-col gap-3 rounded-2xl border border-border bg-card shadow-card p-3.5 text-start shadow-card", className)}>
      <header className="flex items-start justify-between gap-3">
        <h3 className="min-w-0 text-[13px] font-semibold text-muted-foreground">{title}</h3>
        {metric.definition ? (
          <button type="button" aria-expanded={showDefinition}
            aria-label={t("analytics.definition.toggle", "ماذا يعني هذا الرقم؟")}
            onClick={() => setShowDefinition((v) => !v)}
            className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-muted-foreground hover:bg-surface hover:text-foreground">
            <Info className="h-4 w-4" />
          </button>
        ) : null}
      </header>

      {showDefinition && metric.definition ? (
        <p className="rounded-xl bg-surface px-3 py-2 text-[12.5px] leading-relaxed text-muted-foreground">
          {metric.definition}
        </p>
      ) : null}

      {insufficient ? (
        <div role="status" className="flex flex-1 flex-col justify-center space-y-4">
          <p className="text-[15px] font-bold leading-snug">
            {metric.insufficient?.reason || t("analytics.insufficient.title", "لا توجد بيانات كافية لهذا الرقم بعد.")}
          </p>
          {metric.secondaryValue != null ? (
            <p className="text-[13px] font-semibold tabular-nums">
              {t(`analytics.card.${metric.id}.secondary`, {
                value: formatMetricValue(metric.secondaryValue, metric.secondaryUnit || metric.unit, lang),
                _fallback: formatMetricValue(metric.secondaryValue, metric.secondaryUnit || metric.unit, lang),
              })}
            </p>
          ) : null}
          <p className="text-[12.5px] leading-relaxed text-muted-foreground">
            {metric.insufficient?.teach || t(`analytics.card.${metric.id}.teach`, "")}
          </p>
          {basisText ? (
            <p data-testid="metric-basis" className="text-[12px] font-medium text-muted-foreground">
              {basisText}
            </p>
          ) : null}
        </div>
      ) : (
        <>
          <p className="text-[15px] font-bold leading-snug">
            {metric.headline || t(`analytics.card.${metric.id}.headline`, {
              value: formatMetricValue(metric.value, metric.unit, lang),
              _fallback: `${title}: ${formatMetricValue(metric.value, metric.unit, lang)}`,
            })}
          </p>
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="font-display text-[26px] font-bold leading-none tabular-nums">
              {formatMetricValue(metric.value, metric.unit, lang)}
            </span>
            {metric.secondaryValue != null ? (
              <span className="text-[13px] tabular-nums text-muted-foreground">
                {t(`analytics.card.${metric.id}.secondary`, {
                  value: formatMetricValue(metric.secondaryValue, metric.secondaryUnit || metric.unit, lang),
                  _fallback: formatMetricValue(metric.secondaryValue, metric.secondaryUnit || metric.unit, lang),
                })}
              </span>
            ) : null}
            <span className="text-[12px]">
              <Delta comparison={metric.comparison} unit={metric.unit} lang={lang} t={t} />
            </span>
          </div>
          {basisText ? (
            <p data-testid="metric-basis" className="-mt-1 text-[12px] font-medium text-muted-foreground">
              {basisText}
            </p>
          ) : null}
          <ChartCard embedded className="flex flex-1 flex-col justify-center" spec={{
            type: chart,
            points: metric.points,
            formatValue: (v) => formatMetricValue(v, metric.pointsUnit || metric.unit, lang),
          }} />
        </>
      )}

      {metric.warnings?.length ? (
        <ul className="space-y-1">
          {metric.warnings.map((w, i) => (
            <li key={i} className="flex items-start gap-3 text-[12px] leading-relaxed text-amber-700 dark:text-amber-400">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{w.message || t(`analytics.warning.${w.code}`, w.code)}</span>
            </li>
          ))}
        </ul>
      ) : null}

      <footer className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border pt-2 text-[11.5px] text-muted-foreground">
        {periodLabel ? <span>{periodLabel}</span> : null}
        {metric.n != null ? (
          <span>{t("analytics.basedOn", { n: metric.n.toLocaleString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US"), _fallback: `من ${metric.n} عملية` })}</span>
        ) : null}
        {metric.coverage != null ? (
          <span>{t("analytics.coverage", { pct: Math.round(metric.coverage), _fallback: `التكلفة مسجّلة لـ ${Math.round(metric.coverage)}٪` })}</span>
        ) : null}
        {fresh ? <span>{fresh}</span> : null}
        <Link to={askHref}
          className="ms-auto inline-flex items-center gap-1 font-semibold text-primary hover:underline">
          <MessageCircle className="h-3.5 w-3.5" aria-hidden="true" />
          {t("analytics.askAbout", "اسأل عن هذا الرقم")}
        </Link>
      </footer>
    </section>
  );
}
