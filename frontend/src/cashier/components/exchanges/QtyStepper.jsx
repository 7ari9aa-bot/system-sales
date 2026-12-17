import { Minus, Plus } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { cn } from "@/cashier/lib/utils";
import { useOptionalT } from "@/lib/i18n";

const NO_SPINNER =
  "[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none";
const QTY_BTN = "h-9 w-9 shrink-0 text-muted-foreground hover:bg-accent hover:text-primary";

// خانة كمية موحّدة: الكتابة المباشرة هي الأساس، وزرّا التقليل/الزيادة مساعدة سريعة.
export default function QtyStepper({ value, onChange, onStep, max, disabled, label, compact = false }) {
  const t = useOptionalT();
  return (
    <div className="flex items-center justify-center gap-0.5">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className={compact ? "h-7 w-7 shrink-0 @max-[860px]:h-6 @max-[860px]:w-6 text-muted-foreground hover:bg-accent hover:text-primary" : QTY_BTN}
        disabled={disabled}
        onClick={() => onStep(-1)}
        aria-label={t("cashier.shared.qtyDecrease", { label, _fallback: "تقليل كمية {label}" })}
      >
        <Minus className="h-3 w-3" />
      </Button>
      <input
        type="number"
        min={1}
        max={max}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className={cn(
          compact ? "num h-7 w-9 @max-[860px]:h-6 @max-[860px]:w-8 rounded-md border border-input bg-background text-center text-[13px] font-bold outline-none focus:border-ring focus:ring-1 focus:ring-ring disabled:opacity-40" : "num h-9 w-10 rounded-md border border-input bg-background text-center text-[13px] font-bold outline-none focus:border-ring focus:ring-1 focus:ring-ring disabled:opacity-40",
          NO_SPINNER,
        )}
        aria-label={t("cashier.shared.qtyOf", { label, _fallback: "كمية {label}" })}
      />
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className={compact ? "h-7 w-7 shrink-0 @max-[860px]:h-6 @max-[860px]:w-6 text-muted-foreground hover:bg-accent hover:text-primary" : QTY_BTN}
        disabled={disabled}
        onClick={() => onStep(1)}
        aria-label={t("cashier.shared.qtyIncrease", { label, _fallback: "زيادة كمية {label}" })}
      >
        <Plus className="h-3 w-3" />
      </Button>
    </div>
  );
}