import { cn } from "@/cashier/lib/utils";

// حالة "لا توجد بيانات" مع توضيح الإجراء التالي. Square, compact strip:
// tables already show their 10 numbered filler rows above this, so the empty
// message explains the state without adding a tall gap.
export default function EmptyState({ icon: Icon, title, description, action, className, compact = false }) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-none text-center",
        compact ? "px-3 py-2.5" : "px-4 py-6",
        className,
      )}
    >
      {Icon && (
        <span className="mb-1.5 flex h-8 w-8 items-center justify-center rounded-none bg-muted text-muted-foreground">
          <Icon className="h-4 w-4" aria-hidden="true" />
        </span>
      )}
      <p className="font-heading text-[13px] font-semibold">{title}</p>
      {description && <p className="mt-0.5 max-w-sm text-[11px] leading-relaxed text-muted-foreground">{description}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}
