import { Ban, BadgeCheck, Loader2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { cn } from "@/cashier/lib/utils";
import { fmtMoney } from "@/cashier/lib/format";

// الشريط السفلي: إتمام الاستبدال وإلغاء المسودة. (الخادم لا يخزن ملاحظة أو تعليقًا للاستبدال.)
export default function ExchangeActionsBar({ canComplete, hasDraft, busy = false, label = "إتمام الاستبدال", onComplete, onCancel, summary = null }) {
  return (
    <div className="sticky bottom-0 z-20 flex flex-wrap items-center justify-center gap-3 rounded-lg border border-border bg-card/95 px-2 py-2 backdrop-blur">
      {summary && (
        <span className="num flex flex-wrap items-center gap-x-3 text-[12px] font-semibold" role="status">
          <span>المستبدل {fmtMoney(summary.back)}</span>
          <span>البديل {fmtMoney(summary.next)}</span>
          {summary.diff !== 0 && (
            <span className={summary.diff > 0 ? "text-success" : "text-destructive"}>
              {summary.diff > 0 ? `يُحصَّل ${fmtMoney(summary.diff)}` : `يُرد ${fmtMoney(-summary.diff)}`}
            </span>
          )}
        </span>
      )}
      <Button
        className="h-9 gap-2 bg-success px-5 text-[13px] font-bold text-success-foreground transition-colors hover:bg-success/90 active:bg-success/80 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:opacity-50"
        disabled={!canComplete || busy}
        aria-busy={busy || undefined}
        onClick={onComplete}
      >
        {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <BadgeCheck className="h-4 w-4" />}
        {busy ? "جارٍ التنفيذ…" : label}
        <span className="text-[11px] opacity-80">(F2)</span>
      </Button>
      <Button
        variant="outline"
        className={cn("h-9 gap-2 px-4 text-[13px] transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:opacity-50", "border-destructive/40 text-destructive hover:bg-destructive/10 hover:text-destructive active:bg-destructive/20")}
        disabled={!hasDraft || busy}
        onClick={onCancel}
      >
        <Ban className="h-4 w-4" />
        إلغاء العملية
      </Button>
    </div>
  );
}
