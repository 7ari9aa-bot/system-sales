import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { fmtInt, fmtMoneyOrDash } from "@/cashier/lib/format";
import { Button } from "@/cashier/components/ui/button";

// مراجعة الاستثناءات لكل موظف في الفترة: مبيعات، إلغاءات، مرتجعات، خصومات (عدد وقيمة
// ونسبة من مبيعاته)، عجز درج، تسويات مخزون. النسبة تُخفى تحت حد أدنى من المبيعات
// (عينة صغيرة = اتهام مش حقيقة)، وصفوف المديرين منفصلة لأن نسبهم أعلى بطبيعتها.
export default function ActivityExceptionsPanel({ data, isLoading, isError, onRetry, onActor }) {
  const t = useOptionalT();
  const L = (k, ar, vars) => localize(t, `cashier.activity.${k}`, ar, vars);
  const actors = data?.actors ?? [];
  const staff = actors.filter((a) => !a.is_manager);
  const managers = actors.filter((a) => a.is_manager);

  const table = (rows, title) =>
    rows.length === 0 ? null : (
      <div key={title}>
        <h3 className="px-3 pt-2 text-[11.5px] font-bold text-muted-foreground">{title}</h3>
        <div className="scroll-slim overflow-x-auto">
          <table className="w-full min-w-[640px] border-collapse text-[12px]">
            <thead>
              <tr className="bg-pill text-pill-foreground">
                {[
                  L("col.employee", "الموظف"), L("exc.sales", "المبيعات"), L("exc.voids", "إلغاءات"),
                  L("exc.returns", "مرتجعات"), L("exc.discounts", "خصومات"),
                  L("exc.discountRate", "نسبة الخصم"), L("exc.variance", "عجز درج"),
                  L("exc.adjustments", "تسويات مخزون"), L("exc.total", "استثناءات"),
                ].map((h) => (
                  <th key={h} className="px-2 py-1.5 text-start font-semibold">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.actor_id} className="border-b border-border hover:bg-surface-subtle">
                  <td className="px-2 py-1.5">
                    <button type="button" onClick={() => onActor(a.actor_id)}
                      className="cursor-pointer font-semibold text-primary hover:underline">
                      {a.actor_name || L("unknown", "غير معروف")}
                    </button>
                  </td>
                  <td className="num px-2 py-1.5">{fmtInt(a.sales_count)} • {fmtMoneyOrDash(a.sales_value)}</td>
                  <td className="num px-2 py-1.5">{fmtInt(a.voids)}</td>
                  <td className="num px-2 py-1.5">{fmtInt(a.returns_count)} • {fmtMoneyOrDash(a.returns_value)}</td>
                  <td className="num px-2 py-1.5">{fmtInt(a.discounts_count)} • {fmtMoneyOrDash(a.discounts_value)}</td>
                  <td className="num px-2 py-1.5">
                    {a.rate_hidden
                      ? <span className="text-muted-foreground">{L("exc.rateHidden", "مبيعات قليلة للحكم")}</span>
                      : `${a.discount_rate_pct}%`}
                  </td>
                  <td className="num px-2 py-1.5">{fmtMoneyOrDash(a.drawer_variance)}</td>
                  <td className="num px-2 py-1.5">{fmtInt(a.stock_adjustments)}</td>
                  <td className="num px-2 py-1.5 font-bold">{fmtInt(a.exceptions)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );

  return (
    <section aria-label={L("exc.title", "مراجعة الاستثناءات لكل موظف")}
      className="overflow-hidden rounded-lg border border-border bg-surface-subtle">
      <header className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 bg-accent-soft px-3 py-2">
        <h2 className="text-[13px] font-bold text-foreground">{L("exc.title", "مراجعة الاستثناءات لكل موظف")}</h2>
        {data?.shop_discount_rate_pct != null ? (
          <span className="num text-[11.5px] text-muted-foreground">
            {L("exc.shopRate", "متوسط نسبة خصم المحل: {n}%", { n: data.shop_discount_rate_pct })}
          </span>
        ) : null}
        {data?.min_sales_for_rate ? (
          <span className="text-[11px] text-muted-foreground">
            {L("exc.minSample", "النسبة تظهر من {n} فاتورة بيع فأكثر", { n: fmtInt(data.min_sales_for_rate) })}
          </span>
        ) : null}
      </header>
      {isLoading ? (
        <p role="status" className="px-3 py-3 text-[12px] text-muted-foreground">{L("loading", "جارٍ تحميل العمليات…")}</p>
      ) : isError ? (
        <div role="alert" className="flex items-center justify-between gap-3 px-3 py-2 text-[12px] text-destructive">
          <span>{L("exc.failed", "تعذّر تحميل مراجعة الاستثناءات.")}</span>
          <Button variant="outline" size="sm" onClick={onRetry}>{L("retry", "إعادة المحاولة")}</Button>
        </div>
      ) : actors.length === 0 ? (
        <p className="px-3 py-3 text-[12px] text-muted-foreground">{L("exc.empty", "لا توجد عمليات لموظفين في هذه الفترة.")}</p>
      ) : (
        <>
          {table(staff, L("exc.staff", "الكاشير والموظفون"))}
          {table(managers, L("exc.managers", "المديرون والإدارة (نسبهم أعلى بطبيعة الاعتمادات)"))}
        </>
      )}
    </section>
  );
}
