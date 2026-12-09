/** Chart blocks of one assistant turn, drawn with the analytics ChartCard.
 *  Loaded lazily (React.lazy at both call sites): the voice screen lives in
 *  the initial bundle, and chart code must not spend its 65-byte margin.
 *  variant "chat": the standalone card. variant "voice": the same card as
 *  transparent glass floating over the call scene, like the visual decks. */

import React from "react";
import ChartCard from "@/components/analytics/ChartCard";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { chartBlocksOf, chartSpecOf } from "./chartBlock";

export default function ChartBlocks({ blocks, variant = "chat" }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const charts = chartBlocksOf(blocks)
    .map((b) => chartSpecOf(b, lang))
    .filter(Boolean);
  if (charts.length === 0) return null;
  const voice = variant === "voice";
  return (
    <div data-testid="assistant-chart-blocks" className="min-w-0 space-y-[3px]">
      {charts.map(({ spec, headline, n, coverage, warnings, basis }, i) => (
        <div key={i} dir={lang === "ar" ? "rtl" : "ltr"} className="min-w-0">
          <ChartCard
            spec={spec}
            className={
              voice
                ? "border-white/20 bg-white/10 text-white shadow-none backdrop-blur-md [&_.text-muted-foreground]:text-white/70"
                : undefined
            }
          />
          {headline ? (
            <p data-testid="assistant-chart-headline"
              className={`mt-1 px-1 text-[12.5px] font-semibold ${voice ? "text-white/85" : "text-foreground"}`}>
              {headline.label}: <span className="tabular-nums">{headline.text}</span>
            </p>
          ) : null}
          {basis ? (
            <p data-testid="assistant-chart-basis"
              className={`mt-1 px-1 text-[11.5px] font-medium ${voice ? "text-white/70" : "text-muted-foreground"}`}>
              {basis}
            </p>
          ) : null}
          {n != null || coverage != null ? (
            <p
              data-testid="assistant-chart-footnote"
              className={`mt-1 px-1 text-[11px] ${voice ? "text-white/60" : "text-muted-foreground/80"}`}
            >
              {[
                n != null
                  ? t("salesAssistant.chart.basedOn", {
                      n,
                      _fallback: `مبني على ${n} عملية`,
                    })
                  : null,
                coverage != null
                  ? t("salesAssistant.chart.coverage", {
                      pct: Math.round(coverage * (coverage <= 1 ? 100 : 1)),
                      _fallback: `تغطية البيانات ${Math.round(coverage * (coverage <= 1 ? 100 : 1))}%`,
                    })
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          ) : null}
          {warnings.map((w) => (
            <p
              key={w}
              className={`mt-1 px-1 text-[11.5px] leading-5 ${voice ? "text-amber-200" : "text-warning"}`}
            >
              {w}
            </p>
          ))}
        </div>
      ))}
    </div>
  );
}
