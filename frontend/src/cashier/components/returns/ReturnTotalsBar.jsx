import { ArrowDown, ArrowLeft, ArrowRight } from "lucide-react";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

// ملخص أسفل جدول الفاتورة الأصلية — بنفس شكل شريط التسوية أسفل جدول المرتجع.
export default function ReturnTotalsBar({ totals }) {
  const t = useOptionalT();
  const FlowArrow = useOptionalLang() === "ar" ? ArrowLeft : ArrowRight;
  return (
    <div className="flex min-h-[68px] shrink-0 flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-3 py-1.5">
      <div className="text-center">
        <p className="text-[12px] font-semibold text-foreground/70">{t("cashier.returns.valueEstimate", "قيمة المرتجع (تقدير)")}</p>
        <p className="num font-heading text-[15px] font-bold text-rose-600">{fmtMoney(totals.value)}</p>
      </div>

      <FlowArrow className="hidden h-4 w-4 text-muted-foreground 2xl:block" aria-hidden="true" />
      <ArrowDown className="h-4 w-4 text-muted-foreground 2xl:hidden" aria-hidden="true" />

      <div className="text-center">
        <p className="text-[12px] font-semibold text-foreground/70">{t("cashier.returns.piecesReturned", "عدد القطع المرتجعة")}</p>
        {/* The figure and its unit are separate elements with a flex gap: a bare space
            between Latin digits and Arabic text collapses visually in this RTL layout. */}
        <p className="num font-heading flex items-baseline justify-center gap-1 text-[15px] font-bold text-primary">
          <span>{fmtInt(totals.pieces)}</span>
          <span>{t("cashier.shared.piece", "قطعة")}</span>
        </p>
      </div>
    </div>
  );
}