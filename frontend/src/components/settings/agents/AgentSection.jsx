/** One section of the Agent Settings page (settings v2): a white bordered
 *  card, dense rows, and INSTANT save — an edit saves itself (debounced so
 *  typing is one save, not twenty) and confirms with the settings pill;
 *  publishing stays the explicit step that makes saved settings live.
 *
 *  Save feedback has three states, and the difference matters: "saved" means the
 *  server sent the values back on re-read; "not stored" names the fields the
 *  server row does not carry yet (the verification below reports them instead
 *  of pretending they persisted) — the choice is kept in the section, not
 *  silently dropped; "error" is a failed request, translated into the owner's
 *  words for the common cases instead of the raw server message.
 */

import React from "react";
import { Check, TriangleAlert } from "lucide-react";
import { useT } from "@/lib/i18n";
import { useSaveFeedback } from "@/components/settings/redesign/SettingsSaveFeedback";
import { DsButton } from "@/components/ds";

/** The field names the save-verification reports, in the owner's words.
 *  A field the server never returns (a future one, or a rename) falls back to
 *  its raw key rather than disappearing from the message. */
export function fieldLabel(field, t) {
  return t(`agentSettings.field.${field}`, field);
}

/** "Not stored" lists the fields, so the owner knows what saved and what
 *  didn't instead of guessing from one generic line. */
export function notStoredText(unstored, t) {
  const names = (Array.isArray(unstored) ? unstored : []).map((field) => fieldLabel(field, t));
  return names.length > 0
    ? `${t("agentSettings.notStored")} — ${names.join(t("rd.common.listSep", "، "))}`
    : t("agentSettings.notStored");
}

/** The save error in the owner's words. Version conflicts (another save won
 *  the race), permission denials, validation failures (422 — e.g. a value over
 *  the server's limit) and network failures each get their own line; anything
 *  else keeps the server's message, so nothing real is hidden. */
export function saveErrorText(err, t) {
  const status = err?.status;
  const message = typeof err?.message === "string" ? err.message : "";
  if (status === 412 || /(^|\D)412(\D|$)|version/i.test(message)) {
    return t("agentSettings.saveErrorConflict");
  }
  if (status === 403) return t("agentSettings.saveErrorForbidden");
  if (status === 422) return t("agentSettings.saveErrorValidation");
  if (status === 0 || /network|Failed to fetch/i.test(message)) {
    return t("agentSettings.saveErrorNetwork");
  }
  return message ? `${t("agentSettings.saveError")} — ${message}` : t("agentSettings.saveError");
}

export const AGENT_AUTOSAVE_DEBOUNCE_MS = 900;

export default function AgentSection({
  id,
  title,
  desc,
  children,
  onSave,
  saveDisabled = false,
  testId,
  dirty = false,
  // Changes on every edit (sections pass their draft): resets the debounce
  // so a burst of typing/toggling is one save with the final value.
  draftKey = "",
}) {
  const t = useT();
  const { notifySaved, notifySaveError } = useSaveFeedback();
  const [status, setStatus] = React.useState({ kind: "idle" }); // idle | saving | saved | partial | error
  const [savedDraftKey, setSavedDraftKey] = React.useState(null);
  const savingRef = React.useRef(false);
  const queuedRef = React.useRef(false);
  const saveRef = React.useRef(null);

  const save = async () => {
    if (savingRef.current) {
      queuedRef.current = true;
      return;
    }
    savingRef.current = true;
    setStatus({ kind: "saving" });
    try {
      const result = await onSave();
      if (result?.unstored?.length) {
        setStatus({ kind: "partial", unstored: result.unstored });
        notifySaveError(notStoredText(result.unstored, t));
      } else {
        setStatus({ kind: "saved" });
        setSavedDraftKey(draftKey);
        notifySaved();
      }
    } catch (err) {
      setStatus({ kind: "error", error: err });
      notifySaveError(saveErrorText(err, t));
    } finally {
      savingRef.current = false;
      if (queuedRef.current) {
        queuedRef.current = false;
        saveRef.current?.();
      }
    }
  };
  // onSave closes over the section's current draft; saveRef always points at
  // the latest render's save, so the debounce never sends a stale draft.
  saveRef.current = save;

  React.useEffect(() => {
    if (!dirty || saveDisabled) return undefined;
    const timer = window.setTimeout(() => saveRef.current?.(), AGENT_AUTOSAVE_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [dirty, saveDisabled, draftKey]);

  return (
    <section id={id} data-testid={testId} className="rs-section-rail">
      <div className="rs-section-rail-head">
        <h2 className="rs-section-rail-title">{title}</h2>
        {desc ? <p className="rs-section-rail-desc">{desc}</p> : null}
        <div className="mt-1 flex flex-wrap items-center gap-2">
        {status.kind === "saving" ? (
          <span data-testid={`${testId}-saving`} role="status" className="text-[12px] text-muted-foreground">
            {t("agentSettings.saving")}
          </span>
        ) : status.kind === "saved" && savedDraftKey === draftKey ? (
          <span data-testid={`${testId}-saved`} role="status" className="flex items-center gap-1 text-[12px] font-medium text-[var(--ds-success)]">
            <Check className="h-3.5 w-3.5" />
            {t("agentSettings.saved")}
          </span>
        ) : dirty ? (
          <span data-testid={`${testId}-dirty`} className="inline-flex items-center gap-1 text-[12px] text-[var(--ds-warning)]">
            <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full bg-[var(--ds-warning)]" />
            {t("agentSettings.unsaved")}
          </span>
        ) : null}
        </div>
      </div>
      <div className="rs-section-card">
      <div className="rs-agent-fields">{children}</div>
      {status.kind === "partial" ? (
        <p data-testid={`${testId}-not-stored`} role="alert" className="mt-3 flex items-center gap-1.5 text-[12.5px] text-[var(--ds-warning)]">
          <TriangleAlert className="h-4 w-4 shrink-0" />
          {notStoredText(status.unstored, t)}
        </p>
      ) : null}
      {status.kind === "error" ? (
        <p data-testid={`${testId}-error`} role="alert" className="mt-3 flex flex-wrap items-center gap-2 text-[12.5px] text-[var(--ds-danger)]">
          {saveErrorText(status.error, t)}
          <DsButton variant="ghost" size="sm" onClick={() => saveRef.current?.()}>
            {t("agentSettings.retry")}
          </DsButton>
        </p>
      ) : null}
      </div>
    </section>
  );
}

/** Standalone agent block in the same rail+card system (no autosave). */
export function AgentRailSection({ id, title, desc, testId, children }) {
  return (
    <section id={id} data-testid={testId} className="rs-section-rail">
      <div className="rs-section-rail-head">
        <h2 className="rs-section-rail-title">{title}</h2>
        {desc ? <p className="rs-section-rail-desc">{desc}</p> : null}
      </div>
      <div className="rs-section-card"><div className="rs-agent-fields">{children}</div></div>
    </section>
  );
}

/** A labeled field row, the same shape in every section. `htmlFor` links the
 *  label to its field (the field carries the same `id`), so a screen reader
 *  announces them together. */
export function Field({ label, hint, htmlFor, children }) {
  return (
    <div className="rs-agent-field">
      <div className="min-w-0">
        <label htmlFor={htmlFor} className="rs-dense-label">{label}</label>
        {hint ? <p className="rs-dense-helper">{hint}</p> : null}
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/** A segmented choice (radio group rendered as buttons). */
export function Segmented({ value, options, onChange, ariaLabel }) {
  return (
    <div role="radiogroup" aria-label={ariaLabel} className="flex flex-wrap gap-1.5">
      {options.map((opt) => (
        <button
          key={opt.value}
          type="button"
          role="radio"
          aria-checked={value === opt.value}
          onClick={() => onChange(opt.value)}
          className={`rs-pick-chip min-h-11 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)] ${value === opt.value ? "sel" : ""}`}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

/** A single on/off row: state word + 44x25 switch at the row end. */
export function ToggleRow({ label, hint, checked, onChange, onLabel, offLabel }) {
  const t = useT();
  return (
    <label className="rs-toggle-row cursor-pointer select-none">
      <span>
        <span className="rs-dense-label">{label}</span>
        {hint ? <span className="rs-dense-helper">{hint}</span> : null}
      </span>
      <span className="flex items-center gap-2">
        <span className={`rs-state-txt ${checked ? "on" : "off"}`}>
          {checked ? (onLabel ?? t("settings.toggle.on", "مفعّل")) : (offLabel ?? t("settings.toggle.off", "مقفول"))}
        </span>
        <input
          type="checkbox"
          role="switch"
          aria-checked={Boolean(checked)}
          checked={Boolean(checked)}
          onChange={(e) => onChange(e.target.checked)}
          className="rs-toggle-input"
        />
      </span>
    </label>
  );
}
