/**
 * SettingsToggle — one switch with its label and hint, for hand-built pages.
 * The registry renderer (SettingField) keeps its own bool branch; this is the
 * same control for pages that build their own forms, so both render the same
 * switch at the same size with the same disabled state.
 */
import React from "react";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { useOptionalT } from "@/lib/i18n";

export default function SettingsToggle({
  label,
  hint,
  checked,
  onCheckedChange,
  disabled,
  ariaLabel,
  className,
}) {
  const t = useOptionalT();
  return (
    <div className={cn("flex min-h-[46px] items-center gap-3", className)}>
      <div className="min-w-0 flex-1">
        {label && (
          <div className="text-[14px] font-medium leading-[1.45] text-[var(--st-text)]">{label}</div>
        )}
        {hint && (
          <div className="mt-px text-[12.5px] leading-[1.5] text-[var(--st-text-muted)]">{hint}</div>
        )}
      </div>
      <span className={`rs-state-txt ${checked ? "on" : "off"}`}>
        {checked ? t("settings.toggle.on", "مفعّل") : t("settings.toggle.off", "مقفول")}
      </span>
      <Switch
        aria-label={ariaLabel || (typeof label === "string" ? label : undefined)}
        checked={Boolean(checked)}
        disabled={disabled}
        onCheckedChange={onCheckedChange}
        className="shrink-0"
      />
    </div>
  );
}
