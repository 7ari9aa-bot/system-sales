import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { arabicDay } from "@/cashier/lib/period";
import { abbrevMoney, dailySeries, deltaPct, statementRows } from "@/cashier/api/reportOverview";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

/**
 * ملخص الفترة — the comprehensive period report (model: reports-page/).
 * Hero net sales + net profit + invoices/pieces + supplier payables, the
 * daily chart in its own card, the period statement with a basis per row,
 * payables by age and top items. Every number is real server data; when
 * profit is owner-gated the profit rows are absent and said so, never zero.
 */
const CARD = "rounded-xl border border-[#e3e8ea] bg-white p-4";
const LABEL = "text-sm font-semibold text-[#5b6d74]";
const BASIS = "text-xs leading-[18px] text-[#5b6d74]";
const VALUE = "text-2xl font-bold leading-8 tabular-nums text-[#17242b]";

function DeltaPill({ value, t, onHero = false }) {
  if (value === null || value === undefined) {
    return (
      <span className={`inline-block min-w-[76px] rounded-full px-2 py-px text-center text-xs font-semibold ${onHero ? "bg-white/20 text-white" : "bg-[#eef2f3] text-[#5b6d74]"}`}>
        {localize(t, "cashier.reports.overview.noCompare", "لا مقارنة")}
      </span>
    );
  }
  const up = value >= 0;
  return (
    <span className={`inline-block min-w-[76px] rounded-full px-2 py-px text-center text-xs font-semibold tabular-nums ${onHero ? "bg-white/20 text-white" : up ? "bg-[#e2f3e8] text-[#177245]" : "bg-[#fde7e7] text-[#b3261e]"}`}>
      {up ? "▲" : "▼"} {Math.abs(value).toFixed(1)}%
    </span>
  );
}

function abbrevText(t, abbrev) {
  if (!abbrev) return null;
  const unit = abbrev.unit === "million"
    ? localize(t, "cashier.reports.overview.million", "مليون")
    : localize(t, "cashier.reports.overview.thousand", "ألف");
  return `${abbrev.amount} ${unit}`;
}

function CardValue({ amount, lang, t }) {
  const abbrev = abbrevMoney(amount);
  return (
    <span title={fmtMoney(amount)}>
      {abbrevText(t, abbrev) ?? fmtMoney(amount)}
      {abbrev ? <small className="text-xs font-normal text-[#5b6d74]"> {lang === "en" ? "EGP" : localize(t, "cashier.reports.overview.currencyUnit", "جنيه")}</small> : null}
    </span>
  );
}

function DailyChart({ series, compare, t, lang }) {
  const L = (key, ar, vars) => localize(t, `cashier.reports.${key}`, ar, vars);
  const max = Math.max(1, ...series.map((d) => Math.max(d.net, compare ? (d.prevNet ?? 0) : 0))) * 1.15;
  const W = 1000;
  const gap = (W - 80) / Math.max(1, series.length);
  const bw = Math.min(34, gap / 3);
  const peak = series.reduce((a, b) => (b.net > (a?.net ?? -Infinity) ? b : a), null);
  const labelEvery = series.length > 14 ? Math.ceil(series.length / 10) : 1;
  return (
    <section className={CARD} aria-label={localize(t, "cashier.reports.overview.chartTitle", "صافي المبيعات اليومي")}>
      <div className="flex flex-wrap items-start gap-2">
        <div>
          <h2 className="text-sm font-semibold text-[#17242b]">
            {localize(t, "cashier.reports.overview.chartTitle", "صافي المبيعات اليومي")}
          </h2>
          <p className={BASIS}>
            {localize(t, "cashier.reports.overview.chartBasis", "كل عمود يوم محل بتوقيت القاهرة")}
            {compare ? ` • ${localize(t, "cashier.reports.overview.chartPrev", "الرمادي الفترة السابقة")}` : ""}
            {peak && peak.net > 0
              ? ` • ${L("overview.chartPeak", "الأعلى: {day} — {amount}", { day: arabicDay(peak.date, lang), amount: fmtMoney(peak.net) })}`
              : ""}
          </p>
        </div>
      </div>
      {series.every((d) => d.net === 0) ? (
        <p className="py-10 text-center text-sm text-[#5b6d74]">
          {localize(t, "cashier.reports.overview.chartEmpty", "لا مبيعات في هذه الفترة بعد.")}
        </p>
      ) : (
        <svg viewBox={`0 0 ${W} 178`} width="100%" height="150" dir="ltr" role="img"
          aria-label={localize(t, "cashier.reports.overview.chartTitle", "صافي المبيعات اليومي")}>
          {series.map((d, i) => {
            const cx = 40 + gap * i + gap / 2;
            const h = Math.max(0, (d.net / max) * 128);
            const ph = compare ? Math.max(0, ((d.prevNet ?? 0) / max) * 128) : 0;
            return (
              <g key={d.date}>
                {compare ? <rect x={cx - bw - 3} y={148 - ph} width={bw} height={ph} rx="3" fill="#cfdadd" /> : null}
                <rect x={compare ? cx + 3 : cx - bw / 2} y={148 - h} width={bw} height={h} rx="3" fill="#0d5c52" />
                {i % labelEvery === 0 ? (
                  <text x={cx} y="170" fontSize="12" textAnchor="middle" fill="#66787f">
                    {arabicDay(d.date, lang).replace(/ \d{4}$/, "")}
                  </text>
                ) : null}
              </g>
            );
          })}
        </svg>
      )}
    </section>
  );
}

function statementLabel(t, key) {
  switch (key) {
    case "gross": return localize(t, "cashier.reports.col.grossBeforeDiscount", "الإجمالي قبل الخصم");
    case "discounts": return localize(t, "cashier.reports.col.discounts", "الخصومات");
    case "returns": return localize(t, "cashier.reports.col.returns", "المرتجعات");
    case "netSales": return localize(t, "cashier.reports.col.netSales", "صافي المبيعات");
    case "cogs": return localize(t, "cashier.reports.overview.cogs", "تكلفة البضاعة المباعة");
    case "grossProfit": return localize(t, "cashier.reports.overview.grossProfit", "الربح الإجمالي");
    case "expenses": return localize(t, "cashier.reports.overview.expenses", "المصروفات المسجلة");
    default: return localize(t, "cashier.reports.overview.netProfit", "صافي الربح");
  }
}
function statementBasis(t, key) {
  switch (key) {
    case "gross": return localize(t, "cashier.reports.overview.basis.gross", "مجموع بنود الفواتير");
    case "discounts": return localize(t, "cashier.reports.overview.basis.discounts", "خصومات الفواتير");
    case "returns": return localize(t, "cashier.reports.overview.basis.returns", "سُجلت في يوم رجوعها");
    case "netSales": return localize(t, "cashier.reports.overview.basis.netSales", "بعد الخصم والمرتجع");
    case "cogs": return localize(t, "cashier.reports.overview.basis.cogs", "من شرائح الشراء الفعلية");
    case "grossProfit": return localize(t, "cashier.reports.overview.basis.grossProfit", "صافي المبيعات − التكلفة");
    case "expenses": return localize(t, "cashier.reports.overview.basis.expenses", "مصروفات الفترة غير الملغاة");
    default: return localize(t, "cashier.reports.overview.basis.netProfit", "الربح الإجمالي − المصروفات");
  }
}
function bucketLabel(t, key) {
  switch (key) {
    case "current": return localize(t, "cashier.reports.overview.bucket.current", "لم تستحق بعد");
    case "days_1_30": return localize(t, "cashier.reports.overview.bucket.d1_30", "متأخرة 1–30 يوم");
    case "days_31_60": return localize(t, "cashier.reports.overview.bucket.d31_60", "متأخرة 31–60 يوم");
    case "days_61_90": return localize(t, "cashier.reports.overview.bucket.d61_90", "متأخرة 61–90 يوم");
    case "days_90_plus": return localize(t, "cashier.reports.overview.bucket.d90", "متأخرة أكثر من 90 يوم");
    default: return localize(t, "cashier.reports.overview.bucket.noDue", "بلا تاريخ استحقاق");
  }
}

export default function OverviewSection({
  sales, prevSales, profit, prevProfit, profitForbidden,
  payables, topProducts, range, prevRange, compare,
}) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const L = (key, ar, vars) => localize(t, `cashier.reports.${key}`, ar, vars);
  const rows = statementRows({
    sales, profit,
    prevSales: compare ? prevSales : null,
    prevProfit: compare ? prevProfit : null,
  });
  const series = dailySeries(sales.rows ?? [], compare ? (prevSales?.rows ?? []) : [], range, compare ? prevRange : null);
  const avg = sales.invoices ? sales.net / sales.invoices : 0;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-[1.25fr_1fr_1fr_1fr]">
        <div className="rounded-xl border border-[#0d5c52] bg-[#0d5c52] p-4 text-white">
          <div className="text-sm font-semibold text-[#bfe0da]">{L("col.netSales", "صافي المبيعات")}</div>
          <div className="text-[28px] font-bold leading-9 tabular-nums" title={fmtMoney(sales.net)}>
            {abbrevText(t, abbrevMoney(sales.net)) ?? fmtMoney(sales.net)}
            {abbrevMoney(sales.net) ? <small className="text-xs font-normal text-[#bfe0da]"> {lang === "en" ? "EGP" : L("overview.currencyUnit", "جنيه")}</small> : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {compare ? <DeltaPill value={deltaPct(sales.net, prevSales?.net)} t={t} onHero /> : null}
            <span className="text-xs leading-[18px] text-[#bfe0da]">
              {compare
                ? L("overview.vsPrevBasis", "مقابل الفترة السابقة • بعد الخصومات والمرتجعات")
                : L("overview.netBasis", "بعد الخصومات والمرتجعات")}
            </span>
          </div>
        </div>

        <div className={CARD}>
          <div className={LABEL}>{L("overview.netProfit", "صافي الربح")}</div>
          {profit ? (
            <>
              <div className={VALUE}><CardValue amount={profit.netProfit} lang={lang} t={t} /></div>
              <p className={BASIS}>
                {L("overview.netProfitBasis", "الربح الإجمالي {gross} − مصروفات {expenses}", {
                  gross: fmtMoney(profit.grossProfit), expenses: fmtMoney(profit.expenses),
                })}
              </p>
            </>
          ) : (
            <>
              <div className={VALUE}>—</div>
              <p className={BASIS}>
                {profitForbidden
                  ? L("overview.profitForbiddenShort", "الربح لصاحب المحل، ولا يراه المدير إلا بإذنه.")
                  : L("overview.profitUnavailable", "تعذّر تحميل الربح الآن.")}
              </p>
            </>
          )}
        </div>

        <div className={CARD}>
          <div className={LABEL}>{L("overview.invoicesPieces", "الفواتير والقطع")}</div>
          <div className={VALUE}>
            {fmtInt(sales.invoices)}{" "}
            <small className="text-xs font-normal text-[#5b6d74]">{L("overview.invoiceUnit", "فاتورة")}</small>
          </div>
          <p className={BASIS}>
            {L("overview.piecesAvg", "{pieces} قطعة • متوسط الفاتورة {avg}", {
              pieces: fmtInt(sales.pieces), avg: fmtMoney(avg),
            })}
          </p>
        </div>

        <div className={CARD}>
          <div className={LABEL}>{L("overview.payables", "مستحقات الموردين")}</div>
          <div className={VALUE}>{payables ? <CardValue amount={payables.total} lang={lang} t={t} /> : "—"}</div>
          <div className="flex flex-wrap items-center gap-2">
            {payables && payables.overdue > 0 ? (
              <span className="inline-block rounded-full bg-[#fdf0d8] px-2 py-px text-xs font-semibold text-[#92600a]">
                {L("overview.overdueAmount", "متأخر {amount}", { amount: fmtMoney(payables.overdue) })}
              </span>
            ) : null}
            <span className={BASIS}>{L("overview.payablesBasis", "حتى اليوم، بكل الأعمار")}</span>
          </div>
        </div>
      </section>

      {profit && profit.unitsWithoutCost > 0 ? (
        <div className="rounded-xl border border-[#92600a] bg-[#fdf0d8] px-4 py-2.5 text-sm text-[#17242b]" role="alert">
          <span className="me-2 inline-block rounded-full bg-white/60 px-2 py-px text-xs font-semibold text-[#92600a]">
            {L("overview.costAlert", "تنبيه تكلفة")}
          </span>
          {L("costWarning", "ربح أعلى من الحقيقة: {n} قطعة بيعت دون تكلفة شراء مسجّلة، فتكلفتها محسوبة صفرًا. سجّل فواتير الشراء وسيُصحَّح الرقم.", {
            n: fmtInt(profit.unitsWithoutCost),
          })}
        </div>
      ) : null}

      <DailyChart series={series} compare={compare} t={t} lang={lang} />

      <section className="grid min-h-0 flex-1 gap-3 xl:grid-cols-[1.35fr_1fr]">
        <div className={`${CARD} min-h-0 overflow-y-auto scroll-slim pt-2`}>
          <h2 className="px-2 pb-1 pt-2 text-sm font-semibold text-[#17242b]">
            {L("overview.statement", "قائمة الفترة")}
          </h2>
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-[#e3e8ea] text-start text-xs text-[#66787f]">
                <th className="px-2 py-1.5 text-start font-semibold">{L("overview.colItem", "البند")}</th>
                <th className="px-2 py-1.5 text-start font-semibold">{L("overview.colBasis", "أساسه")}</th>
                <th className="px-2 py-1.5 text-end font-semibold">{L("overview.colPeriod", "الفترة")}</th>
                {compare ? <th className="px-2 py-1.5 text-end font-semibold">{L("overview.colPrev", "السابقة")}</th> : null}
                {compare ? <th className="px-2 py-1.5 text-end font-semibold">{L("overview.colChange", "التغير")}</th> : null}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className={`border-b border-[#e3e8ea] ${r.net ? "bg-[#e7f2f0] font-bold text-[#0d5c52]" : r.total ? "bg-[#f7fafa] font-bold" : ""}`}>
                  <td className="h-[33px] px-2">{statementLabel(t, r.key)}</td>
                  <td className={`px-2 ${BASIS}`}>{statementBasis(t, r.key)}</td>
                  <td className="num h-[33px] px-2 text-end font-semibold tabular-nums">{fmtMoney(r.value)}</td>
                  {compare ? (
                    <td className="num h-[33px] px-2 text-end tabular-nums text-[#5b6d74]">
                      {r.prev === null ? "—" : fmtMoney(r.prev)}
                    </td>
                  ) : null}
                  {compare ? <td className="h-[33px] px-2 text-end"><DeltaPill value={r.delta} t={t} /></td> : null}
                </tr>
              ))}
            </tbody>
          </table>
          <p className={`${BASIS} pt-2`}>
            {profitForbidden
              ? L("overview.statementNoProfit", "بنود التكلفة والربح لصاحب المحل، ولا يراها المدير إلا بإذنه من إعدادات المستخدمين.")
              : L("overview.statementFoot", "كل الأرقام من سجلات المحل الفعلية، ويوم المحل بتوقيت القاهرة.")}
          </p>
        </div>

        <div className="flex min-h-0 flex-col gap-3">
          <div className={`${CARD} min-h-0 overflow-y-auto scroll-slim pt-2`}>
            <h2 className="px-2 pb-1 pt-2 text-sm font-semibold text-[#17242b]">
              {L("overview.payablesByAge", "مستحقات الموردين حسب العمر")}
            </h2>
            {!payables || payables.total === 0 ? (
              <p className={`${BASIS} px-2 py-2`}>{L("overview.noPayables", "لا مستحقات مفتوحة على الموردين.")}</p>
            ) : (
              <table className="w-full border-collapse text-sm">
                <tbody>
                  {payables.buckets.filter((b) => b.amount !== 0).map((b) => (
                    <tr key={b.key} className="border-b border-[#e3e8ea]">
                      <td className="h-[33px] px-2">{bucketLabel(t, b.key)}</td>
                      <td className="num h-[33px] px-2 text-end font-semibold tabular-nums">{fmtMoney(b.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {payables?.suppliers?.[0] ? (
              <p className={`${BASIS} truncate px-2 pt-2`} title={payables.suppliers[0].name}>
                {L("overview.topSupplier", "أكبر مستحق: {name} — {amount}", {
                  name: payables.suppliers[0].name, amount: fmtMoney(payables.suppliers[0].total),
                })}
              </p>
            ) : null}
          </div>

          <div className={`${CARD} min-h-0 flex-1 overflow-y-auto scroll-slim pt-2`}>
            <h2 className="px-2 pb-1 pt-2 text-sm font-semibold text-[#17242b]">
              {L("overview.topItems", "أعلى الأصناف بصافي الإيراد")}
            </h2>
            {!topProducts?.length ? (
              <p className={`${BASIS} px-2 py-2`}>{L("overview.noTopItems", "لا مبيعات في الفترة.")}</p>
            ) : (
              <table className="w-full border-collapse text-sm">
                <tbody>
                  {topProducts.slice(0, 5).map((p) => (
                    <tr key={p.id} className="border-b border-[#e3e8ea]">
                      <td className="h-[33px] max-w-[340px] truncate px-2" title={`${p.name} ${p.detail} ${p.sku}`}>
                        {p.name}{p.detail ? ` — ${p.detail}` : ""}
                      </td>
                      <td className={`whitespace-nowrap px-2 ${BASIS}`}>
                        {L("overview.piecesCount", "{n} قطعة", { n: fmtInt(p.qty) })}
                      </td>
                      <td className="num h-[33px] px-2 text-end font-semibold tabular-nums">{fmtMoney(p.revenue)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
