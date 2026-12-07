/**
 * SettingsNotice — the one notice banner for settings pages.
 *
 * Every page used to hand-roll its error/success line (`rounded-lg
 * bg-destructive/10 px-3 py-2 text-[12px] ...`), and the success half was
 * inconsistent: some pages wrote `text-foreground`, others `text-success`,
 * so the same "saved" message read in two colours. One component, four
 * tones, one size: error (danger), success, info (the single accent, soft),
 * warning. `role` follows the tone — errors are alerts, the rest are status.
 */
import React from "react";
import { cn } from "@/lib/utils";

const TONES = {
  error: { role: "alert", cls: "bg-destructive/10 text-destructive" },
  success: { role: "status", cls: "bg-success/10 text-success" },
  info: { role: "status", cls: "bg-[var(--st-accent-soft)] text-[var(--st-accent)]" },
  warning: { role: "status", cls: "bg-[var(--st-warning-soft)] text-[var(--st-warning)]" },
};

export default function SettingsNotice({ tone = "info", children, testId, className }) {
  const t = TONES[tone] || TONES.info;
  if (!children) return null;
  return (
    <div
      role={t.role}
      data-testid={testId}
      className={cn("rounded-lg px-3 py-2 text-[12px] leading-relaxed", t.cls, className)}
    >
      {children}
    </div>
  );
}
