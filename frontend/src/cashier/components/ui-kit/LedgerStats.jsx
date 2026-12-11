import { cn } from "@/cashier/lib/utils";

// pr gutter: floating voice circle sits bottom-right (right-6, 44px) and
// must never cover the summary cards.
// كروت ملخص منفصلة بمسافات واضحة (طلب HAMED: الكروت ترجع منفصلة).
export default function LedgerStats({ stats, className, loading = false }) {
  return (
    <div className={cn("grid grid-cols-2 gap-4 pr-[76px] lg:grid-cols-4", className)}>
      {stats.map((stat) => (
        <div key={stat.label} className="min-w-0 rounded-2xl border border-border bg-card px-4 py-3 shadow-card">
          <span className="block text-[11px] text-muted-foreground">{stat.label}</span>
          <b className={cn("num mt-0.5 mb-0.5 block break-words text-[15px] font-semibold", stat.accent && "text-primary")}>
            {loading ? "…" : stat.value}
          </b>
          <i className="block text-[10px] not-italic text-muted-foreground">{stat.hint}</i>
        </div>
      ))}
    </div>
  );
}
