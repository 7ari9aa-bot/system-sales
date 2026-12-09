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
    <div className="rs-empty-state flex flex-col items-center gap-2">
      <span className="rs-empty-icon">
        <Inbox className="h-5 w-5" />
      </span>
      {title && (
        <p className="rs-empty-state-title text-[var(--st-text)]">{title}</p>
      )}
      {desc && (
        <p className="rs-empty-state-desc max-w-md">{desc}</p>
      )}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}
