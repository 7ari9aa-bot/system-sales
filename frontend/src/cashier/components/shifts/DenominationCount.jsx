import { Input } from "@/cashier/components/ui/input";
import { EGP_DENOMINATIONS, denominationTotalMinor } from "@/cashier/api/denominations";
import { fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

/**
 * Count by denomination (عدّ الفئات): pieces per face value, total derived.
 * Compact two-column grid sized to the count task; the parent owns the
 * counts object {face: piecesText} and reads the total from
 * denominationTotalMinor — the typed total and the count can never drift.
 */
export default function DenominationCount({ counts, onChange }) {
  const t = useOptionalT();
  const totalMinor = denominationTotalMinor(counts);
  return (
    <div className="rounded-xl border border-border bg-[hsl(var(--surface))] p-2.5">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="text-xs font-semibold">{t("cashier.shifts.denominations", "عدّ الفئات")}</span>
        <span className="num text-xs font-bold" data-testid="denomination-total">
          {totalMinor === null ? "—" : fmtMoney(totalMinor / 100)}
        </span>
      </div>
      <div className="grid grid-cols-3 gap-1.5">
        {EGP_DENOMINATIONS.map(({ face, minor }) => {
          const pieces = Number(String(counts?.[face] ?? "").trim() || 0);
          return (
            <label key={face} className="grid gap-0.5">
              <span className="num flex items-baseline justify-between text-[11px] text-muted-foreground">
                <bdi>{face}</bdi>
                {pieces > 0 ? <span>{fmtMoney((pieces * minor) / 100)}</span> : null}
              </span>
              <Input
                inputMode="numeric"
                dir="ltr"
                className="num h-8 px-2 text-center text-sm"
                value={counts?.[face] ?? ""}
                placeholder="0"
                aria-label={`${face} × ${t("cashier.shifts.pieces", "قطعة")}`}
                onChange={(e) =>
                  onChange({ ...counts, [face]: e.target.value.replace(/[^\d]/g, "") })
                }
              />
            </label>
          );
        })}
      </div>
      <p className="mt-1.5 text-[11px] text-muted-foreground">
        {t("cashier.shifts.denominationsHint", "عدّ القطع لكل فئة والمجموع يُحسب تلقائيًا.")}
      </p>
    </div>
  );
}
