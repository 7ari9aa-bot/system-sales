import { BadgeCheck, Ban } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { cn } from "@/cashier/lib/utils";
import { useOptionalT } from "@/lib/i18n";

const SECONDARY = "h-9 gap-3 px-3.5 text-[13px]";

// الشريط السفلي: اعتماد المرتجع أو إلغاء العملية.
export default function ReturnActionsBar({ canComplete, hasDraft, busy = false, readOnly = false, onComplete, onCancel }) {
  const t = useOptionalT();
  return (
    <div className="sticky bottom-0 z-20 flex flex-wrap items-center justify-center gap-3 rounded-lg border border-border bg-card/95 px-2 py-2 backdrop-blur">
      <Button
        className="h-9 gap-3 bg-success px-5 text-[13px] font-bold text-success-foreground hover:bg-success/90"
        disabled={!canComplete || busy}
        onClick={onComplete}
      >
        <BadgeCheck className="h-4 w-4" />
        {busy ? t("cashier.returns.approving", "جارٍ الاعتماد…") : t("cashier.returns.approve", "اعتماد المرتجع")}
        <span className="text-[11px] opacity-80">(F2)</span>
      </Button>

      <Button
        variant="outline"
        className={cn(SECONDARY, "border-destructive/40 text-destructive hover:bg-destructive/10 hover:text-destructive")}
        disabled={!hasDraft || busy || readOnly}
        onClick={onCancel}
      >
        <Ban className="h-4 w-4" />
        {t("cashier.returns.cancelOp", "إلغاء العملية")}
      </Button>
    </div>
  );
}