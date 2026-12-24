import { cn } from "@/cashier/lib/utils";

// Status pill: text always, colour by meaning (DESIGN.md badge role).
const TONES = {
  success: "bg-[var(--ds-success-soft)] text-[var(--ds-success)]",
  warning: "bg-[var(--ds-warning-soft)] text-[var(--ds-warning)]",
  neutral: "bg-[var(--ds-neutral-soft)] text-[var(--ds-ink-muted)]",
  danger: "bg-[var(--ds-danger-soft)] text-[var(--ds-danger)]",
  accent: "bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]",
  info: "bg-[var(--ds-info-soft)] text-[var(--ds-info)]",
};

export default function LogBadge({ label, tone = "neutral", className }) {
  return (
    <span
      className={cn(
        "inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[12px] font-semibold leading-4",
        TONES[tone] ?? TONES.neutral,
        className,
      )}
    >
      {label}
    </span>
  );
}
