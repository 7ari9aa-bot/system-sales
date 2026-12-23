/**
 * Dense rows for the settings redesign v2 fidelity fix.
 *
 * HAMED's live verdict on the earlier PR: production did not match the approved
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
import { SettingsButton, SettingsNotice } from "@/components/settings/ui";

export function RedesignPage({ title, sub, children, columns = true }) {
  return (
    <div className="rs-page w-full">
      <div className="rs-page-head">
        <h1>{title}</h1>
        {sub ? <p className="rs-page-subtitle">{sub}</p> : null}
      </div>
      <div className={columns ? "rs-page-groups rs-section-stack" : "rs-section-stack"}>{children}</div>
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
    <div data-search-highlight-target="true" className="rs-dense-row">
      <div className="min-w-0">
        <label htmlFor={controlId} className="rs-dense-label">
          {label}
        </label>
        {helper ? (
          <p className="rs-dense-helper">{helper}</p>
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
      className="rs-dense-row rs-drill-row"
    >
      <span className="min-w-0">
        <span className="rs-dense-label">{label}</span>
        {helper ? (
          <span className="rs-dense-helper">{helper}</span>
        ) : null}
      </span>
      <span className="rs-row-value"><bdi>{value}</bdi></span>
      <span aria-hidden="true" className="shrink-0 -scale-x-100 text-[16px] text-muted-foreground rtl:scale-x-100">
        ‹
      </span>
    </Link>
  );
}

export function RowToggle({ label, helper, checked, onChange, controlId, disabled, onLabel, offLabel }) {
  const t = useOptionalT();
  return (
    <DenseRow label={label} helper={helper} controlId={controlId}>
      <span className={`rs-state-txt ${checked ? "on" : "off"}`}>
        {checked ? (onLabel ?? t("settings.toggle.on", "مفعّل")) : (offLabel ?? t("settings.toggle.off", "مقفول"))}
      </span>
      <label className="rs-switch">
        <input
          type="checkbox"
          role="switch"
          aria-checked={Boolean(checked)}
          data-state={checked ? "checked" : "unchecked"}
          aria-label={typeof label === "string" ? label : undefined}
          id={controlId}
          disabled={disabled}
          checked={Boolean(checked)}
          onChange={(event) => onChange(event.target.checked)}
        />
        <span className="rs-switch-track" aria-hidden="true" />
      </label>
    </DenseRow>
  );
}

export function RowStepper({ label, helper, value, unit, onChange, min = 0, max = 365, step = 1, controlId }) {
  const t = useOptionalT();
  const dec = () => onChange(Math.max(min, (Number(value) || 0) - step));
  const inc = () => onChange(Math.min(max, (Number(value) || 0) + step));
  return (
    <DenseRow label={label} helper={helper} controlId={controlId}>
      <span dir="ltr" className="inline-flex items-center overflow-hidden rounded-[8px] border border-[var(--st-border-strong)]">
        <SettingsButton type="button"
          variant="secondary"
          size="sm"
          aria-label={t("rd.common.stepperDec", { _fallback: "إنقاص {label}", label })}
          onClick={dec}
          disabled={(Number(value) || 0) <= min}
          className="h-9 w-9 rounded-none border-0 bg-[var(--st-bg)] px-0 text-[18px] shadow-none max-sm:h-11 max-sm:w-11"
        >
          −
        </SettingsButton>
        <span id={controlId} className="min-w-[52px] text-center text-[14px] font-semibold tabular-nums">
          {value} {unit ? <small className="font-normal text-muted-foreground">{unit}</small> : null}
        </span>
        <SettingsButton type="button"
          variant="secondary"
          size="sm"
          aria-label={t("rd.common.stepperInc", { _fallback: "زيادة {label}", label })}
          onClick={inc}
          disabled={(Number(value) || 0) >= max}
          className="h-9 w-9 rounded-none border-0 bg-[var(--st-bg)] px-0 text-[18px] shadow-none max-sm:h-11 max-sm:w-11"
        >
          +
        </SettingsButton>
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
        className="w-full min-w-0 disabled:opacity-50"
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
        className="w-full min-w-0 disabled:opacity-50"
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
      <SettingsNotice tone="error" className="rs-page-message text-[13px]">
        {error}
      </SettingsNotice>
    );
  }
  if (saved) {
    return (
      <p role="status" className="rs-page-message text-[13px] font-semibold text-success">
        {saved}
      </p>
    );
  }
  return null;
}
