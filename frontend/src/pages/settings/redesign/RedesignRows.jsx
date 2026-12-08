/**
 * Dense rows for the settings redesign — NO cards.
 *
 * The density rule (HAMED live verdict 2026-12-08, overriding the prototype's
 * ~720px form column): use the screen. Groups flow into two columns on wide
 * monitors, controls are fluid and adjacent to their labels, and single-line
 * rows stay compact. Arabic labels are
 * hardcoded here (the audience is Arabic-speaking shop owners; the prototype
 * is Arabic-only) so these pages add no shared i18n keys.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useSaveFeedback } from "@/components/settings/redesign/SettingsSaveFeedback";

export function RedesignPage({ title, sub, children, columns = true }) {
  return (
    <div className="rs-page w-full">
      <h1 className="text-[20px] font-semibold leading-[1.35] tracking-tight">{title}</h1>
      {sub ? <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{sub}</p> : null}
      <div className={columns ? "rs-page-groups mt-3" : "mt-3 space-y-4"}>{children}</div>
    </div>
  );
}

export function DenseGroup({ title, children, id, className }) {
  return (
    <section id={id} className={className ? `scroll-mt-24 ${className}` : "scroll-mt-24"}>
      {title ? (
        <h2 className="mb-2 scroll-mt-24 text-[13px] font-semibold leading-6 text-muted-foreground">{title}</h2>
      ) : null}
      <div className="overflow-hidden rounded-xl border border-border bg-background">{children}</div>
    </section>
  );
}

/** One dense row: label + helper on the right (RTL start), control on the left. */
export function DenseRow({ label, helper, controlId, children, wideControl = false }) {
  return (
    <div data-search-highlight-target="true" className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border px-4 py-2 last:border-b-0 min-h-[48px]">
      <div className="min-w-0 flex-1">
        <label htmlFor={controlId} className="block text-[14px] font-medium leading-5">
          {label}
        </label>
        {helper ? (
          <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">{helper}</p>
        ) : null}
      </div>
      <div className={wideControl ? "rs-dense-control-wide flex items-center gap-2" : "flex shrink-0 items-center gap-2"}>{children}</div>
    </div>
  );
}

/** A drill-in row: shows the current value greyed, navigates to the editor. */
export function DrillRow({ label, helper, value, to }) {
  return (
    <Link
      to={to}
      className="flex items-center gap-x-4 border-b border-border px-4 py-2 last:border-b-0 min-h-[48px] hover:bg-muted/40"
    >
      <span className="min-w-0 flex-1">
        <span className="block text-[14px] font-medium leading-5">{label}</span>
        {helper ? (
          <span className="mt-0.5 block text-[12.5px] leading-relaxed text-muted-foreground">{helper}</span>
        ) : null}
      </span>
      <span className="shrink-0 text-[13px] text-muted-foreground">{value}</span>
      <span aria-hidden="true" className="shrink-0 text-[16px] text-muted-foreground">
        ‹
      </span>
    </Link>
  );
}

export function RowToggle({ label, helper, checked, onChange, controlId, disabled }) {
  return (
    <DenseRow label={label} helper={helper} controlId={controlId}>
      {/* One switch geometry everywhere in settings: physical, off = knob
          left on a clearly visible grey track, on = knob right on the
          primary. The old off track was bg-muted (90-95% lightness) with
          a white knob and no border — an empty white dot the owner could
          not read as a state. */}
      <button
        type="button"
        role="switch"
        aria-checked={Boolean(checked)}
        data-state={checked ? "checked" : "unchecked"}
        aria-label={label}
        id={controlId}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`relative h-7 w-12 shrink-0 rounded-full border transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:opacity-40 ${
          checked
            ? "border-primary bg-primary"
            : "border-muted-foreground/60 bg-muted-foreground/50"
        }`}
      >
        <span
          aria-hidden="true"
          className={`absolute top-0.5 h-[22px] w-[22px] rounded-full border border-black/15 bg-white shadow transition-all ${
            checked ? "right-0.5" : "left-0.5"
          }`}
        />
      </button>
    </DenseRow>
  );
}

export function RowStepper({ label, helper, value, unit, onChange, min = 0, max = 365, step = 1, controlId }) {
  const dec = () => onChange(Math.max(min, (Number(value) || 0) - step));
  const inc = () => onChange(Math.min(max, (Number(value) || 0) + step));
  return (
    <DenseRow label={label} helper={helper} controlId={controlId}>
      <span className="inline-flex items-center overflow-hidden rounded-lg border border-border">
        <button
          type="button"
          aria-label={`إنقاص ${label}`}
          onClick={dec}
          disabled={(Number(value) || 0) <= min}
          className="h-10 w-10 bg-muted/60 text-[18px] disabled:opacity-40"
        >
          −
        </button>
        <span id={controlId} className="min-w-[52px] text-center text-[14px] font-semibold tabular-nums">
          {value} {unit ? <small className="font-normal text-muted-foreground">{unit}</small> : null}
        </span>
        <button
          type="button"
          aria-label={`زيادة ${label}`}
          onClick={inc}
          disabled={(Number(value) || 0) >= max}
          className="h-10 w-10 bg-muted/60 text-[18px] disabled:opacity-40"
        >
          +
        </button>
      </span>
    </DenseRow>
  );
}

export function RowText({ label, helper, value, onChange, onBlur, controlId, inputMode, type = "text", dir, placeholder }) {
  return (
    <DenseRow label={label} helper={helper} controlId={controlId} wideControl>
      <input
        id={controlId}
        type={type}
        inputMode={inputMode}
        dir={dir}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        onBlur={onBlur}
        placeholder={placeholder}
        className="h-10 w-full min-w-0 rounded-lg border border-border bg-background px-3 text-[14px]"
      />
    </DenseRow>
  );
}

export function RowSelect({ label, helper, value, onChange, options, controlId }) {
  return (
    <DenseRow label={label} helper={helper} controlId={controlId} wideControl>
      <select
        id={controlId}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        className="h-10 w-full min-w-0 rounded-lg border border-border bg-background px-2 text-[14px]"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </DenseRow>
  );
}

/**
 * Quiet success ("✓ تم الحفظ") or a loud error that stays until the next
 * save. The inline line stays for context, AND the outcome forwards to
 * the shared save-feedback pill (SettingsSaveFeedback) — this line sits
 * at the top of the page, so on its own it confirmed saves the owner,
 * scrolled three groups down, never saw.
 */
export function SavedLine({ saved, error }) {
  const { notifySaved, notifySaveError } = useSaveFeedback();
  const lastRef = React.useRef("");
  React.useEffect(() => {
    const key = error ? `error:${error}` : saved ? `saved:${saved}` : "";
    if (!key || key === lastRef.current) return;
    lastRef.current = key;
    if (error) notifySaveError(error);
    else notifySaved(saved.replace(/^✓\s*/, ""));
  }, [saved, error, notifySaved, notifySaveError]);
  if (error) {
    return (
      <p role="alert" className="rs-page-message rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
        {error}
      </p>
    );
  }
  if (saved) {
    return (
      <p role="status" className="rs-page-message text-[13px] font-semibold text-emerald-700">
        {saved}
      </p>
    );
  }
  return null;
}
