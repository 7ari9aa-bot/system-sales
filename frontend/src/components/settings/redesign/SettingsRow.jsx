/**
 * Dense-row primitives — the row grammar every redesign page is built from.
 *
 * Research §2: label left, current value in grey on the right + chevron for a drill-in,
 * toggle inline for a boolean, one helper line only where ambiguous; compact 48px
 * rows, hairlines between rows, full content width with two-column groups on
 * wide screens (HAMED density rule 2026-12-08). NO cards, NO
 * one-card-per-setting: one group holds 3–8 related rows.
 *
 * Save rules (research §3.5): autosave toggles show a quiet "✓ تم الحفظ" pill;
 * the explicit save bar exists only for the receipt/tax group and cashier PIN changes.
 */
import React from "react";
import { ChevronLeft } from "lucide-react";
import { useT } from "@/lib/i18n";

/** One group of related rows under a short section header. */
export function SettingsGroup({ title, children }) {
  return (
    <div className="rs-group-wrap">
      {title && <h2 className="rs-group-title">{title}</h2>}
      <div className="rs-group">{children}</div>
    </div>
  );
}

/**
 * One dense row. Drill-in form (onClick): label + grey value + chevron, whole row is
 * the button. Control form (children): label + helper on the left, the control on the
 * right. A plain value with no onClick and no children renders as text, not a button.
 */
export function SettingsRow({ id, label, helper, value, onClick, children }) {
  const body = (
    <>
      <span className="rs-row-label">
        <span className="rs-row-label-text">{label}</span>
        {helper && <span className="rs-row-helper">{helper}</span>}
      </span>
      <span className="rs-row-control">
        {children ??
          (value != null ? <span className="rs-row-value">{value}</span> : null)}
        {onClick && <ChevronLeft className="rs-row-chevron" aria-hidden="true" />}
      </span>
    </>
  );
  if (onClick) {
    return (
      <button type="button" id={id} data-search-highlight-target="true" className="rs-row rs-row-drill" onClick={onClick}>
        {body}
      </button>
    );
  }
  return (
    <div id={id} data-search-highlight-target="true" className="rs-row">
      {body}
    </div>
  );
}

/** The toggle state word (مفعّل/مقفول) that always sits before a switch. */
export function ToggleStateWord({ on, onLabel, offLabel }) {
  const t = useT();
  return (
    <span className={`rs-state-txt ${on ? "on" : "off"}`}>
      {on ? (onLabel ?? t("settings.toggle.on", "مفعّل")) : (offLabel ?? t("settings.toggle.off", "مقفول"))}
    </span>
  );
}

/** One row with an inline switch (autosave: the change saves itself, quietly). */
export function SettingsToggleRow({ id, label, helper, checked, onChange, disabled, onLabel, offLabel }) {
  const t = useT();
  return (
    <div id={id} data-search-highlight-target="true" className="rs-row">
      <span className="rs-row-label">
        <span className="rs-row-label-text">{label}</span>
        {helper && <span className="rs-row-helper">{helper}</span>}
      </span>
      <span className="rs-row-control">
        <span className={`rs-state-txt ${checked ? "on" : "off"}`}>{checked ? (onLabel ?? t("settings.toggle.on", "مفعّل")) : (offLabel ?? t("settings.toggle.off", "مقفول"))}</span>
        <label className="rs-switch">
          <input
            type="checkbox"
            role="switch"
            aria-checked={Boolean(checked)}
            data-state={checked ? "checked" : "unchecked"}
            aria-label={typeof label === "string" ? label : undefined}
            checked={Boolean(checked)}
            onChange={(event) => onChange?.(event.target.checked)}
            disabled={disabled}
          />
          <span className="rs-switch-track" aria-hidden="true" />
        </label>
      </span>
    </div>
  );
}

/** The quiet autosave confirmation (§3.5): "✓ تم الحفظ" next to the field. */
export function SettingsSavedPill({ visible }) {
  const t = useT();
  if (!visible) return null;
  return (
    <span className="rs-saved-pill" role="status">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="m4.5 12.5 5 5 10-11" />
      </svg>
      {t("settings.redesign.saved", "تم الحفظ")}
    </span>
  );
}

/**
 * The explicit save bar — ONLY for the receipt/tax group and cashier PIN changes
 * (§3.5). Every other change autosaves with the quiet pill above; never mix the two
 * on one screen without labelling which is which.
 */
export function SettingsSaveBar({ visible, message, onSave, onDiscard }) {
  const t = useT();
  if (!visible) return null;
  return (
    <div className="rs-savebar" role="group" aria-label={t("settings.redesign.save", "حفظ التغييرات")}>
      <span className="rs-savebar-message">{message}</span>
      <span className="rs-savebar-spacer" />
      <button type="button" className="rs-btn rs-btn-ghost" onClick={onDiscard}>
        {t("settings.redesign.discard", "تجاهل")}
      </button>
      <button type="button" className="rs-btn rs-btn-primary" onClick={onSave}>
        {t("settings.redesign.save", "حفظ التغييرات")}
      </button>
    </div>
  );
}
