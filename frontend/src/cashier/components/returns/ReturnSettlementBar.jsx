import { fmtMoneyOrDash } from "@/cashier/lib/format";
import { conditionSplit, METHOD_LABEL, METHOD_LABEL_EN } from "@/cashier/api/returnPlan";
import { fmtMoney } from "@/cashier/lib/format";
import ReturnReasonSelect from "@/cashier/components/returns/ReturnReasonSelect";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

// ملخص أسفل جدول المرتجع. الخادم هو اللي بيرد المبلغ على وسائل الدفع الأصلية للفاتورة،
// والقيمة المعروضة تقدير بنفس معادلة الخادم؛ النتيجة النهائية (المردود فعليًا واللي ما اتحصّلش)
// بتيجي منه بعد الاعتماد وتظهر في رسالة التأكيد والإيصال.
export default function ReturnSettlementBar({ value, restock, onRestockChange, reasons, reason, onReasonChange, lines = [], takePayments = null, readOnly = false, preview = [] }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const split = conditionSplit(lines, lang);
  return (
    <div className="flex min-h-[68px] shrink-0 flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-3 py-1.5">
      <div className="text-center">
        <p className="text-[12px] font-semibold text-foreground/70">{t("cashier.returns.valueEstimate", "قيمة المرتجع (تقدير)")}</p>
        <p className="num font-heading text-[15px] font-bold text-rose-600">{fmtMoneyOrDash(value)}</p>
      </div>

      <label
        className="flex cursor-pointer items-center gap-3 text-[12px] font-semibold text-foreground/80"
        title={t("cashier.returns.restockDefaultHint", "الاختيار العام لكل القطع؛ حالة كل قطعة واختيارها الخاص في جدول المرتجع يقدّمان عليه")}
      >
        <input type="checkbox" disabled={readOnly} checked={restock} onChange={(e) => onRestockChange(e.target.checked)} className="h-5 w-5 accent-[#F97316]" />
        <span>
          {t("cashier.returns.restockShelf", "إرجاع القطع للرف (المخزون)")}
          <span className="block text-[10px] font-normal text-muted-foreground">
            {t("cashier.returns.restockDefaultHint", "الاختيار العام لكل القطع؛ حالة كل قطعة واختيارها الخاص في جدول المرتجع يقدّمان عليه")}
          </span>
        </span>
      </label>

      <ReturnReasonSelect reasons={reasons} value={reason} onChange={onReasonChange} disabled={readOnly} />

      {split.length ? (
        <div className="text-center" data-testid="condition-split">
          <p className="text-[11px] font-semibold text-foreground/70">{t("cashier.returns.conditionSplit", "حالة القطع الراجعة")}</p>
          <p className="text-[11px] text-muted-foreground">
            {split.map((c) => `${c.units} ${c.label}`).join(" · ")}
          </p>
        </div>
      ) : null}

      {preview.length ? (
        <div className="flex flex-wrap items-center justify-center gap-1" data-testid="refund-preview">
          <span className="text-[11px] font-semibold text-foreground/70">{t("cashier.returns.refundTo", "الرد إلى")}</span>
          {preview.map((p, i) => (
            <span key={i} className={`num rounded-full px-2 py-0.5 text-[11px] font-semibold ${p.pending ? "bg-amber-100 text-amber-800" : "bg-emerald-100 text-emerald-800"}`}>
              {(lang === "en" ? METHOD_LABEL_EN : METHOD_LABEL)[p.method] ?? (p.method === "uncollected" ? t("cashier.returns.uncollected", "يلغي مديونية/عربون") : p.method)} {fmtMoney(p.amount)}
              {p.pending ? ` · ${t("cashier.returns.pendingTerminal", "ينتظر الماكينة")}` : ""}
            </span>
          ))}
        </div>
      ) : null}

      {takePayments === false ? (
        <p className="text-[11px] text-muted-foreground">{t("cashier.returns.noPaymentsNote", "أمين الصندوق لا يسجّل مدفوعات: يُسجَّل المبلغ على الفاتورة فقط")}</p>
      ) : (
        // The refund explanation lives behind one short toggle instead of a paragraph plus a
        // second, bigger copy of the value: the bar stays one row tall, like the totals bar
        // under the original table, so both tables keep the same size.
        <details className="text-[11px] text-muted-foreground">
          <summary className="cursor-pointer font-semibold text-foreground/70">{t("cashier.returns.refundMethod", "طريقة الرد")}</summary>
          <p>{t("cashier.returns.refundMethodBody", "الرد على وسائل الدفع الأصلية للفاتورة: النقدي يخرج من درج الوردية، والبطاقة أو المحفظة تنعكس على الماكينة ويُسجَّل رقم المرجع")}</p>
        </details>
      )}
    </div>
  );
}
