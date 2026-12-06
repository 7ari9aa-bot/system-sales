/**
 * SettingsToggle — one switch with its label and hint, for hand-built pages.
 * The registry renderer (SettingField) keeps its own bool branch; this is the
 * same control for pages that build their own forms, so both render the same
 * switch at the same size with the same disabled state.
 */
import React from "react";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

export default function SettingsToggle({
  label,
  hint,
  checked,
  onCheckedChange,
  disabled,
  ariaLabel,
  className,
}) {
  return (
    <div className={cn("flex items-start justify-between gap-4 py-1", className)}>
      <div className="min-w-0">
        {label && (
          <div className="text-[13px] font-medium leading-5 text-[var(--st-text)]">{label}</div>
        )}
        {hint && (
          <div className="mt-0.5 text-[12px] leading-relaxed text-[var(--st-text-muted)]">{hint}</div>
        )}
      </div>
      <Switch
        aria-label={ariaLabel || (typeof label === "string" ? label : undefined)}
        checked={Boolean(checked)}
        disabled={disabled}
        onCheckedChange={onCheckedChange}
        className="mt-0.5 shrink-0"
      />
    </div>
  );
}
