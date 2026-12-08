/**
 * Settings v2 shared primitives — the ONE layout system every settings
 * page composes (HAMED approved prototype 2026-12-08).
 *
 * SectionRail: ~150px rail (title + one-line desc) beside a white
 * bordered card of dense ~46px rows. Collapses to title-above-card on
 * mobile, never horizontal-scrolls. FoldedSection: creation/rare
 * controls stay folded until asked; children mount only when open, so
 * a folded panel never fetches. PairedFields: label-above paired
 * fields. SettingsEmptyState: designed empty, never a bare sentence.
 *
 * Other slices: import from here — do not invent a second card/rail.
 */
import React from "react";
import { ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

export function SectionRail({ title, desc, id, children, bare = false, className, testId }) {
  return (
    <section id={id} data-testid={testId} className={cn("rs-section-rail scroll-mt-24", className)}>
      <div className="rs-section-rail-head">
        {title ? <h2 className="rs-section-rail-title leading-6 scroll-mt-24">{title}</h2> : null}
        {desc ? <p className="rs-section-rail-desc">{desc}</p> : null}
      </div>
      {bare ? (
        <div className="min-w-0">{children}</div>
      ) : (
        <div className="rs-section-card"><div className="rs-card-inner">{children}</div></div>
      )}
    </section>
  );
}

export function FoldedSection({ title, desc, id, defaultOpen = false, children, bare = false, testId }) {
  const [open, setOpen] = React.useState(defaultOpen);
  return (
    <section id={id} data-testid={testId} className="rs-section-rail scroll-mt-24">
      <div className="rs-section-rail-head">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="rs-fold-toggle"
        >
          <span className="rs-section-rail-title">{title}</span>
          <ChevronDown
            aria-hidden="true"
            className={cn("rs-fold-chevron", open && "rs-fold-chevron-open")}
          />
        </button>
        {desc ? <p className="rs-section-rail-desc">{desc}</p> : null}
      </div>
      {open ? (
        bare ? (
          <div className="min-w-0">{children}</div>
        ) : (
          <div className="rs-section-card"><div className="rs-card-inner">{children}</div></div>
        )
      ) : (
        <div className="rs-section-card">
          <button type="button" aria-expanded={false} onClick={() => setOpen(true)} className="rs-fold-closed-row">
            <span>{title}</span>
            <span className="rs-fold-closed-hint">مطوي — اضغط للإظهار</span>
            <ChevronDown aria-hidden="true" className="rs-fold-chevron" />
          </button>
        </div>
      )}
    </section>
  );
}

/** Label-above paired fields: two columns on desktop, one on mobile. */
export function PairedFields({ children, className }) {
  return <div className={cn("rs-paired-fields", className)}>{children}</div>;
}

export function LabeledField({ label, hint, htmlFor, children, className }) {
  return (
    <div className={cn("rs-labeled-field", className)}>
      <label htmlFor={htmlFor} className="rs-labeled-field-label">{label}</label>
      {children}
      {hint ? <span className="rs-labeled-field-hint">{hint}</span> : null}
    </div>
  );
}

export function SettingsEmptyState({ title, desc, action }) {
  return (
    <div className="rs-empty-state">
      <p className="rs-empty-state-title">{title}</p>
      {desc ? <p className="rs-empty-state-desc">{desc}</p> : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}
