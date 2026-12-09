import { cn } from "@/cashier/lib/utils";

// سطر إحصاءات الشاشة: أربع خلايا أرقام متصلة أسفل الجدول.
export default function LedgerStats({ stats, className, loading = false }) {
  return (
    <div className={cn("grid grid-cols-2 border border-border border-t-2 border-t-[#33322E] bg-card lg:grid-cols-4", className)}>
      {stats.map((stat, index) => (
        <div
          key={stat.label}
          className={cn(
            "px-4 py-3",
            index % 2 === 1 && "border-s border-border",
            index === 2 && "lg:border-s lg:border-border",
          )}
        >
          <span className="block text-[11px] text-muted-foreground">{stat.label}</span>
          <b className={cn("num mt-0.5 mb-0.5 block text-[15px] font-semibold", stat.accent && "text-primary")}>
            {/* أثناء التحميل الرقم مش صفر: صفر وهمي بيقرأ كرصيد حقيقي (D-32). */}
            {loading ? "…" : stat.value}
          </b>
          <i className="block text-[10px] not-italic text-muted-foreground">{stat.hint}</i>
        </div>
      ))}
    </div>
  );
}