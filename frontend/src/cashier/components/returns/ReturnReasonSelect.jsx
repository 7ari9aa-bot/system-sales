// اختيار سبب المرتجع من القائمة التي ضبطها صاحب المتجر. اختياري، ويُسجَّل على كل قطعة مرتجعة.
// لا تظهر القائمة إذا لم يحدد المحل أسبابًا، فلا نعرض اختيارًا فارغًا.
import { returnReasonLabel } from "@/lib/returnReasons";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

export const reasonLabel = returnReasonLabel;

export default function ReturnReasonSelect({ reasons, value, onChange, disabled = false }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  if (!reasons?.length) return null;
  return (
    <label className="flex items-center gap-3 text-[12px] font-semibold text-foreground/80">
      {t("cashier.returns.reason", "سبب المرتجع")}
      <select
        disabled={disabled}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value || null)}
        className="h-8 rounded-md border border-border bg-background px-2 text-[12px]"
      >
        <option value="">{t("cashier.returns.noReason", "بدون سبب")}</option>
        {reasons.map((r) => (
          <option key={r} value={r}>
            {reasonLabel(r, lang)}
          </option>
        ))}
      </select>
    </label>
  );
}
