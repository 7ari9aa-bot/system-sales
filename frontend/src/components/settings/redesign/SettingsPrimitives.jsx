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
import { useOptionalT } from "@/lib/i18n";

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

export function FoldedSection({ title, desc, id, defaultOpen = false, children, bare = false, testId, keepMounted = false }) {
  const t = useOptionalT();
  const [open, setOpen] = React.useState(defaultOpen);
  const ref = React.useRef(null);
  // Search landing: a queued highlight targeting this section (or, when
  // keepMounted, a control inside it) opens the fold before the
  // highlight scrolls — a search result must never land on a closed
  // fold. Same contract as the V2Sections fold.
  React.useEffect(() => {
    try {
      const queued = window.sessionStorage?.getItem("fihrist:settings-search-highlight");
      if (
        queued &&
        (queued === id ||
          queued === testId ||
          ref.current?.querySelector(`[id="${CSS.escape(queued)}"], [data-testid="${CSS.escape(queued)}"]`))
      ) {
        setOpen(true);
      }
    } catch {
      /* storage unavailable — manual open still works */
    }
  }, [id, testId]);
  // Round 3 (Luna live review): ONE card, title ONCE, chevron + hint
  // adjacent to the title. The rail+closed-row form duplicated the title
  // (rail head + card row), stranded the hint at the far edge and left the
  // middle empty — folded sections read as broken rectangles.
  // keepMounted: children stay mounted (hidden while folded) for panels
  // whose controls must exist for search landing and that fetch nothing
  // on mount (the manual-connect form); the default stays lazy so a
  // folded creation panel never fetches.
  return (
    <section id={id} ref={ref} data-testid={testId} data-open={open} className="rs-folded-section scroll-mt-24">
      <div className="rs-section-card">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="rs-fold-header"
        >
          <span className="rs-fold-title">{title}</span>
          <ChevronDown
            aria-hidden="true"
            className={cn("rs-fold-chevron", open && "rs-fold-chevron-open")}
          />
          {!open ? <span className="rs-fold-closed-hint">{t("settings.folded.hint", "مطوي — اضغط للإظهار")}</span> : null}
          {desc ? <span className="rs-fold-desc">{desc}</span> : null}
        </button>
        {open || keepMounted ? (
          <div hidden={!open} className={bare ? "min-w-0" : "rs-card-inner"}>
            {children}
          </div>
        ) : null}
      </div>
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
