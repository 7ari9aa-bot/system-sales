/**
 * EmptyState — the one empty screen for settings pages: a short title, one
 * line saying why there is nothing here (and where the thing lives, if it
 * lives elsewhere), and an optional action. No bare "No settings on this page
 * yet" without an explanation.
 */
import React from "react";
import { Inbox } from "lucide-react";

export default function EmptyState({ title, desc, action }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
      <span className="grid h-10 w-10 place-items-center rounded-full bg-[var(--st-surface-muted)] text-[var(--st-text-muted)]">
        <Inbox className="h-5 w-5" />
      </span>
      {title && (
        <p className="text-[13px] font-medium text-[var(--st-text)]">{title}</p>
      )}
      {desc && (
        <p className="max-w-md text-[12.5px] leading-relaxed text-[var(--st-text-muted)]">{desc}</p>
      )}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}
