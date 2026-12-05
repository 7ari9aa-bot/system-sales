/** One section of the Agent Settings page: title, description, fields, and a
 *  single Save button with honest feedback.
 *
 *  Save feedback has three states, and the difference matters: "saved" means the
 *  server sent the values back on re-read; "not stored" means the PATCH answered
 *  but the server row does not carry the field yet (the backend for the new
 *  agent-config fields lands in parallel) — the choice is kept in the section,
 *  not silently dropped; "error" is a failed request with the server's reason.
 */

import React from "react";
import { Check, TriangleAlert } from "lucide-react";
import { useT } from "@/lib/i18n";

export default function AgentSection({
  title,
  desc,
  children,
  onSave,
  saveDisabled = false,
  saveLabel,
  testId,
}) {
  const t = useT();
  const [status, setStatus] = React.useState({ kind: "idle" }); // idle | saving | saved | partial | error

  const save = async () => {
    setStatus({ kind: "saving" });
    try {
      const result = await onSave();
      if (result?.unstored?.length) {
        setStatus({ kind: "partial", unstored: result.unstored });
      } else {
        setStatus({ kind: "saved" });
      }
    } catch (err) {
      setStatus({ kind: "error", message: err?.message || "" });
    }
  };

  return (
    <section
      data-testid={testId}
      className="rounded-2xl border border-border bg-card p-4 sm:p-5"
    >
      <h2 className="text-[15px] font-semibold">{title}</h2>
      {desc ? <p className="mt-1 text-[12.5px] leading-6 text-muted-foreground">{desc}</p> : null}
      <div className="mt-4 space-y-4">{children}</div>
      <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-border pt-4">
        <button
          type="button"
          onClick={save}
          disabled={saveDisabled || status.kind === "saving"}
          className="rounded-lg bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground disabled:opacity-50"
        >
          {status.kind === "saving" ? t("agentSettings.saving") : (saveLabel ?? t("agentSettings.save"))}
        </button>
        {status.kind === "saved" ? (
          <span data-testid={`${testId}-saved`} className="flex items-center gap-1.5 text-[12.5px] text-success">
            <Check className="h-4 w-4" />
            {t("agentSettings.saved")}
          </span>
        ) : null}
        {status.kind === "partial" ? (
          <span data-testid={`${testId}-not-stored`} className="flex items-center gap-1.5 text-[12.5px] text-warning">
            <TriangleAlert className="h-4 w-4" />
            {t("agentSettings.notStored")}
          </span>
        ) : null}
        {status.kind === "error" ? (
          <span data-testid={`${testId}-error`} role="alert" className="text-[12.5px] text-destructive">
            {t("agentSettings.saveError")}{status.message ? ` — ${status.message}` : ""}
          </span>
        ) : null}
      </div>
    </section>
  );
}

/** A labeled field row, the same shape in every section. */
export function Field({ label, hint, children }) {
  return (
    <div>
      <label className="block text-[13px] font-medium">{label}</label>
      {hint ? <p className="mt-0.5 text-[12px] text-muted-foreground">{hint}</p> : null}
      <div className="mt-2">{children}</div>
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
          className={`rounded-lg border px-3 py-1.5 text-[12.5px] font-medium transition-colors ${
            value === opt.value
              ? "border-primary bg-primary/10 text-primary"
              : "border-border bg-surface text-muted-foreground hover:text-foreground"
          }`}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

/** A single on/off row. */
export function ToggleRow({ label, hint, checked, onChange }) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-3 select-none">
      <span>
        <span className="block text-[13px] font-medium">{label}</span>
        {hint ? <span className="mt-0.5 block text-[12px] text-muted-foreground">{hint}</span> : null}
      </span>
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 shrink-0 accent-[hsl(var(--primary))]"
      />
    </label>
  );
}
