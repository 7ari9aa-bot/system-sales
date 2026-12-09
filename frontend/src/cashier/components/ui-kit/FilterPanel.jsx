import { ChevronDown } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/cashier/components/ui/collapsible";
import { Button } from "@/cashier/components/ui/button";
import { cn } from "@/cashier/lib/utils";
import { useOptionalT } from "@/lib/i18n";

// لوحة فلاتر قابلة للفتح والإخفاء، تُستخدم أعلى كل الجداول.
export default function FilterPanel({ children, activeCount = 0, onReset, defaultOpen, className, headerClassName, contentClassName }) {
  const t = useOptionalT();
  // On a phone the open filter card ate ~40% of the first screen before any
  // data (deep-audit D-19): start collapsed there, open on wider screens.
  const open = defaultOpen ?? (typeof window === "undefined" || !window.matchMedia?.("(max-width: 639px)")?.matches);
  return (
    <Collapsible defaultOpen={open} className={cn("rounded-xl border border-border bg-card card-soft", className)}>
      <div className={cn("flex items-center justify-between gap-2 px-3 py-2", headerClassName)}>
        <CollapsibleTrigger asChild>
          <button type="button" className="group flex min-h-9 items-center gap-2 rounded-md px-1 text-[13px] font-semibold text-foreground">
            <ChevronDown className="h-3.5 w-3.5 text-muted-foreground transition-transform group-data-[state=closed]:-rotate-90" />
            {t("cashier.shared.searchFilters", "فلاتر البحث")}
            {activeCount > 0 && (
              <span className="num rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-bold text-primary">{activeCount}</span>
            )}
          </button>
        </CollapsibleTrigger>
        {onReset && (
          <Button type="button" variant="ghost" size="sm" className="h-9 text-xs text-muted-foreground hover:text-foreground" onClick={onReset}>
            {t("cashier.shared.clearFilters", "مسح الفلاتر")}
          </Button>
        )}
      </div>
      <CollapsibleContent>
        <div className={cn("border-t border-border px-3 py-3", contentClassName)}>{children}</div>
      </CollapsibleContent>
    </Collapsible>
  );
}