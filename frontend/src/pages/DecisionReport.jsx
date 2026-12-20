import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, Info } from "lucide-react";
import { apiCached, isWorkspaceUnavailableError } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { fmtCount, fmtMoney, fmtPct } from "@/components/analytics/dense";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import { PeriodBar, customRangeError, usePeriodState } from "./analyticsShared";

/**
 * تقرير القرار — صفحة مستقلة تجمع أرقام المتجر من مصادرها المعتمدة في
 * الخادم (GET /analytics/decision-report) بصيغة قرار: ما يحتاج إلى إجراء
 * أولًا، ثم الأرقام بأساس كل منها ووقت حسابها. لا رقم يُحسب هنا، ولا
 * رقم بلا مصدر يظهر؛ غير المتاح يُقال صراحة.
 */
const cardCls =
  "flex min-w-0 flex-col gap-4 rounded-2xl border border-border bg-card px-5 py-5 shadow-card";
const mutCls = "text-muted-foreground";

function stamp(iso, lang, timeZone) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  // The shop's zone, not the browsing device's: data.timezone is the
  // zone the figures were bucketed in.
  try {
    return d.toLocaleString(lang === "en" ? "en-GB" : "ar-EG", {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      ...(timeZone ? { timeZone } : {}),
    });
  } catch {
    return d.toLocaleString(lang === "en" ? "en-GB" : "ar-EG", {
      day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
    });
  }
}

function ShowingOf({ shown, total, t }) {
  if (total == null || shown >= total) return null;
  return (
    <p className="mt-2 text-[12px] text-muted-foreground">
      {t("analytics.decision.showingOf", { shown: fmtCount(shown), total: fmtCount(total) })}
    </p>
  );
}

function SectionTitle({ children }) {
  return <h2 className="text-[15px] font-bold">{children}</h2>;
}

function Kpi({ label, value, sub }) {
  return (
    <div className={cardCls}>
      <p className={cn("text-[12.5px] font-semibold", mutCls)}>{label}</p>
      <p className="text-[26px] font-bold leading-none tabular-nums">{value}</p>
      {sub ? <p className={cn("text-[12.5px] leading-relaxed", mutCls)}>{sub}</p> : null}
    </div>
  );
}

function RowsTable({ head, rows }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[520px] text-[13px]">
        <thead>
          <tr className={cn("border-b border-border text-start", mutCls)}>
            {head.map((h) => (
              <th key={h} className="px-2 py-2 text-start font-semibold">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, i) => (
            <tr key={i} className="border-b border-dashed border-border last:border-0">
              {cells.map((cell, j) => (
                <td key={j} className="px-2 py-2.5 tabular-nums"><bdi>{cell}</bdi></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function DecisionReport() {
  const t = useT();
  const { lang } = useI18n();
  const isRtl = lang !== "en";
  const { period, custom, setPeriod } = usePeriodState();
  const [state, setState] = useState({ status: "loading", data: null, error: "" });
  const [attempt, setAttempt] = useState(0);
  const customKey = period === "custom" ? `${custom.since}|${custom.until}` : "";

  useEffect(() => {
    if (period === "custom" && customRangeError(custom.since, custom.until)) {
      return undefined;
    }
    let alive = true;
    const params = new URLSearchParams({ period });
    if (period === "custom") {
      params.set("since", custom.since);
      params.set("until", custom.until);
    }
    setState((s) => ({ ...s, status: s.data ? "ready" : "loading", error: "" }));
    apiCached(`/analytics/decision-report?${params.toString()}`, { ttlMs: 0 })
      .then((data) => alive && setState({ status: "ready", data, error: "" }))
      .catch((error) => {
        if (!alive) return;
        setState((s) =>
          isWorkspaceUnavailableError(error)
            ? { status: "workspace-unavailable", data: null, error: "" }
            : { ...s, status: "error", error: error?.message || "" },
        );
      });
    return () => { alive = false; };
  }, [period, customKey, attempt]);

  const data = state.data;
  const Arrow = isRtl ? ArrowLeft : ArrowRight;

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-4 py-6" data-testid="decision-report">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1.5">
          <h1 className="text-[22px] font-bold leading-tight">
            {t("analytics.decision.title", "تقرير القرار")}
          </h1>
          <p className={cn("max-w-2xl text-[13.5px] leading-relaxed", mutCls)}>
            {t("analytics.decision.subtitle")}
          </p>
          {data?.as_of ? (
            <p className={cn("text-[12.5px] tabular-nums", mutCls)}>
              {t("analytics.decision.asOf", { when: stamp(data.as_of, lang, data.timezone) })}
            </p>
          ) : null}
        </div>
        <PeriodBar
          period={period}
          custom={custom}
          setPeriod={setPeriod}
          data={data ? { comparison: data.comparison, timezone: data.timezone } : null}
          bare
        />
      </header>

      {state.status === "workspace-unavailable" ? <WorkspaceUnavailableNotice /> : null}

      {state.status === "loading" && !data ? (
        <div className="grid gap-5 md:grid-cols-2" aria-busy="true">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-44 animate-pulse rounded-2xl border border-border bg-card" />
          ))}
        </div>
      ) : null}

      {state.status === "error" ? (
        <div role="alert" className={cn(cardCls, "items-start")}>
          <p className="text-[14px] font-semibold">{t("analytics.decision.error")}</p>
          {state.error ? <p className={cn("text-[12.5px]", mutCls)}>{state.error}</p> : null}
          <button
            type="button"
            onClick={() => setAttempt((a) => a + 1)}
            className="rounded-lg bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground"
          >
            {t("analytics.decision.retry")}
          </button>
        </div>
      ) : null}

      {data ? (
        <>
          <section className={cardCls} aria-label={t("analytics.decision.actions")}>
            <SectionTitle>{t("analytics.decision.actions")}</SectionTitle>
            {data.actions.length === 0 ? (
              <p role="status" className="flex items-center gap-2 text-[13.5px]">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-success" aria-hidden="true" />
                {t("analytics.decision.allClear")}
              </p>
            ) : (
              <ul className="flex flex-col gap-3">
                {data.actions.map((action) => (
                  <li
                    key={action.code}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border px-4 py-3"
                  >
                    <span className="flex min-w-0 items-center gap-2.5 text-[13.5px] font-semibold">
                      {action.severity === "info" ? (
                        <Info className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                      ) : (
                        <AlertTriangle
                          className={cn(
                            "h-4 w-4 shrink-0",
                            action.severity === "high" ? "text-destructive" : "text-warning",
                          )}
                          aria-hidden="true"
                        />
                      )}
                      <bdi>
                        {t(`analytics.decision.action.${action.code}`, {
                          count: fmtCount(action.count),
                          value: action.value != null ? fmtMoney(action.value) : "",
                          // The copy already says "down by"; the
                          // signed delta would read "down by -2.0".
                          delta: action.delta_pp != null
                            ? Math.abs(Number(action.delta_pp)).toFixed(1) : "",
                        })}
                      </bdi>
                    </span>
                    <Link
                      to={action.href}
                      className="inline-flex shrink-0 items-center gap-1 text-[13px] font-semibold text-primary hover:underline"
                    >
                      {t("analytics.decision.open")}
                      <Arrow className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
            <Kpi
              label={t("analytics.decision.netSales")}
              value={fmtMoney(data.headline.net_sales.value)}
              sub={data.headline.net_sales.basis_ar}
            />
            <Kpi
              label={t("analytics.decision.orders")}
              value={fmtCount(data.headline.orders_count.value)}
              sub={data.headline.orders_count.basis_ar}
            />
            <Kpi
              label={t("analytics.decision.aov")}
              value={
                data.headline.aov.value == null
                  ? t("analytics.decision.unavailable")
                  : fmtMoney(data.headline.aov.value)
              }
              sub={data.headline.aov.basis_ar}
            />
            <Kpi
              label={t("analytics.decision.comparison")}
              value={
                data.headline.period_over_period.value == null
                  ? fmtMoney(data.headline.period_over_period.delta)
                  : fmtPct(data.headline.period_over_period.value)
              }
              sub={
                data.headline.period_over_period.value == null
                  ? t("analytics.decision.comparisonUnavailable")
                  : data.headline.period_over_period.basis_ar
              }
            />
          </section>

          <section className={cardCls}>
            <SectionTitle>{t("analytics.decision.margin")}</SectionTitle>
            <div className="grid gap-5 sm:grid-cols-3">
              <div>
                <p className={cn("text-[12.5px] font-semibold", mutCls)}>
                  {t("analytics.decision.marginCurrent")}
                </p>
                <p className="mt-1.5 text-[24px] font-bold leading-none tabular-nums">
                  {data.margin.current.value == null
                    ? t("analytics.decision.unavailable")
                    : fmtPct(data.margin.current.value)}
                </p>
              </div>
              <div>
                <p className={cn("text-[12.5px] font-semibold", mutCls)}>
                  {t("analytics.decision.marginPrevious")}
                </p>
                <p className="mt-1.5 text-[24px] font-bold leading-none tabular-nums">
                  {data.margin.previous.value == null
                    ? t("analytics.decision.unavailable")
                    : fmtPct(data.margin.previous.value)}
                </p>
              </div>
              <div>
                <p className={cn("text-[12.5px] font-semibold", mutCls)}>
                  {t("analytics.decision.comparison")}
                </p>
                <p
                  className={cn(
                    "mt-1.5 text-[24px] font-bold leading-none tabular-nums",
                    data.margin.direction === "down" && "text-destructive",
                    data.margin.direction === "up" && "text-success",
                  )}
                >
                  {data.margin.delta_pp == null
                    ? t("analytics.decision.unavailable")
                    : t("analytics.decision.marginDelta", { delta: data.margin.delta_pp })}
                </p>
              </div>
            </div>
            <p className={cn("text-[12.5px] leading-relaxed", mutCls)}>
              {data.margin.current.basis_ar}
              {data.margin.current.warnings?.length
                ? ` — ${data.margin.current.warnings.join(" ")}`
                : ""}
            </p>
          </section>

          <section className={cardCls}>
            <SectionTitle>{t("analytics.decision.stockout")}</SectionTitle>
            <div className="flex flex-wrap gap-x-8 gap-y-2 text-[13.5px]">
              <span>
                {t("analytics.decision.stockoutOpen")}:{" "}
                <b className="tabular-nums">{fmtCount(data.stock.stockout.open_count)}</b>
              </span>
              <span>
                {t("analytics.decision.stockoutClosed")}:{" "}
                <b className="tabular-nums">{fmtCount(data.stock.stockout.closed_in_period)}</b>
              </span>
              {data.stock.stockout.closed_avg_duration_hours != null ? (
                <span className="tabular-nums">
                  {t("analytics.decision.stockoutClosedAvg", {
                    hours: data.stock.stockout.closed_avg_duration_hours,
                  })}
                </span>
              ) : null}
            </div>
            {data.stock.stockout.rows.length === 0 ? (
              <p role="status" className={cn("text-[13.5px]", mutCls)}>
                {t("analytics.decision.stockoutEmpty")}
              </p>
            ) : (
              <RowsTable
                head={[
                  t("analytics.decision.col.product"),
                  t("analytics.decision.col.variant"),
                  t("analytics.decision.col.branch"),
                  t("analytics.decision.col.since"),
                  t("analytics.decision.col.duration"),
                  t("analytics.decision.col.cause"),
                ]}
                rows={data.stock.stockout.rows.map((row) => [
                  row.product_title,
                  row.variant_title || row.sku || "—",
                  row.warehouse_name,
                  stamp(row.opened_at, lang, data.timezone),
                  t("analytics.decision.hours", { hours: row.duration_hours }),
                  t(`analytics.decision.cause.${row.cause}`, t("analytics.decision.cause.unknown")),
                ])}
              />
            )}
            <ShowingOf shown={data.stock.stockout.rows.length}
              total={data.stock.stockout.open_count} t={t} />
            <p className={cn("text-[12.5px] leading-relaxed", mutCls)}>
              {data.stock.stockout.basis_ar} — {t("analytics.decision.demandUnavailable")}
            </p>
          </section>

          <div className="grid gap-5 xl:grid-cols-2">
            <section className={cardCls}>
              <SectionTitle>{t("analytics.decision.lowStock")}</SectionTitle>
              {data.stock.low_stock_rows.length === 0 ? (
                <p role="status" className={cn("text-[13.5px]", mutCls)}>
                  {t("analytics.decision.lowStockEmpty")}
                </p>
              ) : (
                <RowsTable
                  head={[
                    t("analytics.decision.col.variant"),
                    t("analytics.decision.col.branch"),
                    t("analytics.decision.col.available"),
                    t("analytics.decision.col.level"),
                    t("analytics.decision.col.deficit"),
                  ]}
                  rows={data.stock.low_stock_rows.map((row) => [
                    row.variant_label,
                    row.warehouse_name,
                    fmtCount(row.available),
                    fmtCount(row.reorder_level),
                    fmtCount(row.deficit),
                  ])}
                />
              )}
              <ShowingOf shown={data.stock.low_stock_rows.length}
                total={data.stock.low_stock_rows_total} t={t} />
            </section>

            <section className={cardCls}>
              <SectionTitle>{t("analytics.decision.inventoryValue")}</SectionTitle>
              <p className="text-[26px] font-bold leading-none tabular-nums">
                {data.stock.inventory_value.value == null
                  ? t("analytics.decision.unavailable")
                  : fmtMoney(data.stock.inventory_value.value)}
              </p>
              <p className={cn("text-[12.5px] leading-relaxed", mutCls)}>
                {data.stock.inventory_value.basis_ar}
                {" — "}
                {t("analytics.decision.inventoryUnits", {
                  units: fmtCount(data.stock.inventory_value.units),
                })}
                {data.stock.inventory_value.unpriced_units > 0
                  ? ` — ${t("analytics.decision.inventoryUnpriced", {
                      units: fmtCount(data.stock.inventory_value.unpriced_units),
                    })}`
                  : ""}
                {data.stock.inventory_value.reason_ar
                  ? ` — ${data.stock.inventory_value.reason_ar}`
                  : ""}
              </p>
              <dl className="flex flex-col gap-2.5 text-[13.5px]">
                {[
                  [t("analytics.decision.outOfStock"), data.stock.health.out_of_stock_count],
                  [t("analytics.decision.lowCount"), data.stock.health.low_stock_count],
                  [t("analytics.decision.healthyCount"), data.stock.health.healthy_count],
                ].map(([label, value]) => (
                  <div key={label} className="flex items-center justify-between gap-3">
                    <dt className={mutCls}>{label}</dt>
                    <dd className="font-bold tabular-nums">{fmtCount(value)}</dd>
                  </div>
                ))}
              </dl>
            </section>
          </div>

          <section className={cardCls}>
            <SectionTitle>{t("analytics.decision.deadStock")}</SectionTitle>
            <div className="flex flex-wrap items-baseline gap-x-8 gap-y-2">
              <p className="text-[26px] font-bold leading-none tabular-nums">
                {data.dead_stock.value == null
                  ? t("analytics.decision.unavailable")
                  : fmtMoney(data.dead_stock.value)}
              </p>
              <p className={cn("text-[13.5px]", mutCls)}>
                {t("analytics.decision.deadStockUnits", { units: fmtCount(data.dead_stock.n) })}
                {" — "}
                {data.dead_stock.basis_ar}
              </p>
            </div>
            {data.dead_stock.rows?.length ? (
              <RowsTable
                head={[
                  t("analytics.decision.col.product"),
                  t("analytics.decision.col.variant"),
                  t("analytics.decision.col.available"),
                  t("analytics.decision.inventoryValue"),
                ]}
                rows={data.dead_stock.rows.slice(0, 10).map((row) => [
                  row.product_title,
                  row.variant_title || "—",
                  fmtCount(row.on_hand),
                  row.value_at_cost == null
                    ? t("analytics.decision.unavailable")
                    : fmtMoney(row.value_at_cost),
                ])}
              />
            ) : null}
            <ShowingOf shown={Math.min(10, data.dead_stock.rows?.length || 0)}
              total={data.dead_stock.total_balances} t={t} />
          </section>
        </>
      ) : null}
    </div>
  );
}
