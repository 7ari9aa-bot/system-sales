import { cn } from "@/cashier/lib/utils";

// pr gutter: floating voice circle sits bottom-right (right-6, 44px) and
// must never cover the summary cards.
// كروت ملخص منفصلة بمسافات واضحة (طلب HAMED: الكروت ترجع منفصلة).
//
// variant="strip" (P1 declutter, 2026-12-16): one summary bar above the
// table instead of four cards under it — the numbers are read before the
// rows, at a fraction of the height. The default card grid stays for the
// returns/exchanges logs and reports, which this round does not touch.
export default function LedgerStats({ stats, className, loading = false, variant }) {
  if (variant === "strip") {
    return (
      <div
        data-testid="ledger-summary-strip"
        className={cn(
          "grid grid-cols-2 divide-border rounded-2xl border border-border bg-surface-subtle shadow-card lg:grid-cols-4 lg:divide-x lg:divide-x-reverse",
          className
        )}
      >
        {stats.map((stat) => (
          <div key={stat.label} className="min-w-0 px-4 py-2.5" title={stat.hint || undefined}>
            <span className="block truncate text-[11px] text-muted-foreground">{stat.label}</span>
            <b
              className={cn(
                "num block truncate text-[15px] font-semibold leading-6",
                stat.accent && "text-primary"
              )}
            >
              {loading ? "…" : stat.value}
            </b>
            {stat.hint ? (
              <i className="block truncate text-[10px] not-italic leading-4 text-muted-foreground">
                {stat.hint}
              </i>
            ) : null}
          </div>
        ))}
      </div>
    );
  }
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
