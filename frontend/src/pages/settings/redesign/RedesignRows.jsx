/**
 * Dense rows for the settings redesign v2 fidelity fix.
 *
 * HAMED's live verdict on PR #184: production did not match the approved
 * prototype. Rows therefore use the prototype geometry exactly: a bounded
 * label column with the control in the ADJACENT bounded column — never a
 * flex-1 label stranding the control at the card's far edge. Labels arrive
 * from the pages already translated via t() (live-review round 2: the
 * Arabic-only hardcoding left shop/returns Arabic in English mode).
 */
import React from "react";
import { Link } from "react-router-dom";
import { useSaveFeedback } from "@/components/settings/redesign/SettingsSaveFeedback";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import { useOptionalT } from "@/lib/i18n";

export function RedesignPage({ title, sub, children, columns = true }) {
  return (
    <div className="rs-page w-full">
      <h1 className="text-[20px] font-semibold leading-[1.35] tracking-tight">{title}</h1>
      {sub ? <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{sub}</p> : null}
      <div className={columns ? "rs-page-groups rs-section-stack mt-4" : "rs-section-stack mt-4"}>{children}</div>
    </div>
  );
}

/** v2: a group IS a section rail + white card (SettingsPrimitives). */
export function DenseGroup({ title, desc, children, id, className }) {
  return (
    <SectionRail title={title} desc={desc} id={id} className={className}>
      {children}
    </SectionRail>
  );
}

/** One dense row: label column, then the control right beside it. */
export function DenseRow({ label, helper, controlId, children, wideControl = false }) {
  return (
    <div data-search-highlight-target="true" className="rs-dense-row grid items-center gap-x-5 gap-y-0.5 border-b border-border px-4 py-1.5 last:border-b-0 min-h-[46px] sm:grid-cols-[minmax(170px,280px)_minmax(0,400px)] sm:justify-start">
      <div className="min-w-0">
        <label htmlFor={controlId} className="block text-[14px] font-medium leading-5">
          {label}
        </label>
        {helper ? (
          <p className="mt-0.5 text-[12px] leading-snug text-muted-foreground">{helper}</p>
        ) : null}
      </div>
      <div className={wideControl ? "rs-dense-control-wide flex min-w-0 items-center gap-2" : "flex min-w-0 items-center gap-2"}>{children}</div>
    </div>
  );
}

/** A drill-in row: shows the current value greyed, navigates to the editor. */
export function DrillRow({ label, helper, value, to }) {
  return (
    <Link
      to={to}
      className="rs-dense-row rs-drill-row grid items-center gap-x-5 border-b border-border px-4 py-1.5 last:border-b-0 min-h-[46px] hover:bg-muted/40 sm:grid-cols-[minmax(170px,280px)_auto_auto] sm:justify-start"
    >
      <span className="min-w-0">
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
  const t = useOptionalT();
  const dec = () => onChange(Math.max(min, (Number(value) || 0) - step));
  const inc = () => onChange(Math.min(max, (Number(value) || 0) + step));
  return (
    <DenseRow label={label} helper={helper} controlId={controlId}>
      <span className="inline-flex items-center overflow-hidden rounded-lg border border-border">
        <button
          type="button"
          aria-label={t("rd.common.stepperDec", { _fallback: "إنقاص {label}", label })}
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
          aria-label={t("rd.common.stepperInc", { _fallback: "زيادة {label}", label })}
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

export function RowText({ label, helper, value, onChange, onBlur, controlId, inputMode, type = "text", dir, placeholder, disabled }) {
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
        disabled={disabled}
        onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
        className="h-[38px] w-full min-w-0 rounded-lg border border-border bg-background px-3 text-[14px] disabled:opacity-50"
      />
    </DenseRow>
  );
}

export function RowSelect({ label, helper, value, onChange, options, controlId, disabled }) {
  return (
    <DenseRow label={label} helper={helper} controlId={controlId} wideControl>
      <select
        id={controlId}
        disabled={disabled}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        className="h-[38px] w-full min-w-0 rounded-lg border border-border bg-background px-2 text-[14px]"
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
