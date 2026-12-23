/**
 * Settings v2 local primitives for slice B (shop/staff/receipt/returns).
 *
 * Fidelity fix (HAMED live verdict on the earlier PR): there is ONE rail system.
 * The old V2Layout added a second 150px page-nav rail in front of every
 * DenseGroup's own section rail, and the local FoldedSection was a
 * full-width title-inside card — together they broke the approved
 * prototype on shop/branch/staff/receipt/returns. V2Layout is now a plain
 * stack and FoldedSection uses the shared rail+card geometry.
 *
 * Search landing: a folded section auto-opens when the queued search
 * highlight (sessionStorage, SettingsSearch) targets a control inside it —
 * a search result must never land on a closed fold.
 */
import React from "react";
import { ChevronDown } from "lucide-react";
import { api } from "@/lib/api";
import { useOptionalT } from "@/lib/i18n";
import { DenseRow, RowSelect, RowText, RowToggle } from "./RedesignRows";
import { SettingsButton } from "@/components/settings/ui";
import "./shopV2.css";

export function V2Layout({ children }) {
  return <div className="v2-main">{children}</div>;
}

export function FoldedSection({ id, title, sub, children, defaultOpen = false, lazy = false }) {
  const [open, setOpen] = React.useState(defaultOpen);
  const [everOpened, setEverOpened] = React.useState(defaultOpen);
  const ref = React.useRef(null);
  React.useEffect(() => {
    const onOpen = (e) => {
      if (e.detail === id) { setOpen(true); setEverOpened(true); }
    };
    window.addEventListener("v2-open-section", onOpen);
    // Old /settings/all + /settings/advanced/activity links land here by hash.
    if (window.location?.hash === `#${id}`) { setOpen(true); setEverOpened(true); }
    // Search landing inside this fold: open before the highlight scrolls.
    try {
      const queued = window.sessionStorage?.getItem("fihrist:settings-search-highlight");
      if (queued && (queued === id || ref.current?.querySelector(`[id="${CSS.escape(queued)}"]`))) { setOpen(true); setEverOpened(true); }
    } catch {
      /* storage unavailable — manual open still works */
    }
    return () => window.removeEventListener("v2-open-section", onOpen);
  }, [id]);
  return (
    <section id={id} ref={ref} className="rs-folded-section" data-open={open}>
      <div className="rs-section-card">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={`${id}-body`}
          onClick={() => { setOpen((v) => !v); setEverOpened(true); }}
          className="rs-fold-header"
        >
          <span className="rs-fold-title">{title}</span>
          {sub ? <span className="rs-fold-desc">{sub}</span> : null}
          <ChevronDown aria-hidden="true" className={`rs-fold-chevron${open ? " rs-fold-chevron-open" : ""}`} />
        </button>
        {/* Always mounted (hidden when folded) so search landing can find + open the target control. */}
        {open ? (
          <div id={`${id}-body`} className="rs-folded-body rs-card-inner">{!lazy || everOpened ? children : null}</div>
        ) : (
          <div id={`${id}-body`} hidden>{!lazy || everOpened ? children : null}</div>
        )}
      </div>
    </section>
  );
}

/** Number row with Arabic range validation — invalid never saves silently. */
export function RowNumber({ label, helper, value, unit, min, max, controlId, onSave, disabled }) {
  const t = useOptionalT();
  const [draft, setDraft] = React.useState(null);
  const [error, setError] = React.useState("");
  const shown = draft ?? (value ?? "");
  const commit = () => {
    if (draft === null) return;
    const num = Number(draft);
    if (draft === "" || Number.isNaN(num) || num < min || num > max) {
      setError(t("rd.common.rangeError", { _fallback: "اكتب رقماً من {min} إلى {max}.", min, max }));
      return;
    }
    setError("");
    setDraft(null);
    if (num !== Number(value)) onSave(num);
  };
  return (
    <>
      <DenseRow label={label} helper={helper} controlId={controlId}>
        <span className="inline-flex items-center gap-1.5">
          <input
            id={controlId}
            type="number"
            inputMode="numeric"
            dir="ltr"
            min={min}
            max={max}
            value={shown}
            disabled={disabled}
            onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${controlId}-error` : undefined}
            className="rs-inline-input text-center tabular-nums"
          />
          {unit ? <small className="text-[12px] text-muted-foreground">{unit}</small> : null}
        </span>
      </DenseRow>
      {error ? (
        <p id={`${controlId}-error`} role="alert" className="px-4 py-1.5 text-[12.5px] text-destructive">{error}</p>
      ) : null}
    </>
  );
}

/** Render a registry cluster (registryClusters.js) on a page's bulk store. */
export function RegistryRows({ fields, store }) {
  const t = useOptionalT();
  return fields.map((f) => {
    const value = store.values[f.key] ?? f.default;
    // rd.reg.* dictionary text; the cluster's Arabic stays the fallback.
    const label = f.labelKey ? t(f.labelKey, f.label) : f.label;
    const helper = f.helperKey ? t(f.helperKey, { _fallback: f.helper }) : f.helper;
    const unit = f.unitKey ? t(f.unitKey, f.unit) : f.unit;
    const options = f.options?.map((o) => ({ ...o, label: o.labelKey ? t(o.labelKey, o.label) : o.label }));
    if (f.type === "toggle") {
      return (
        <RowToggle
          key={f.key}
          label={label}
          helper={helper}
          controlId={f.controlId}
          checked={Boolean(value)}
          disabled={store.loaded === false}
          onChange={(v) => void store.saveKey(f.key, v)}
        />
      );
    }
    if (f.type === "select") {
      return (
        <RowSelect
          key={f.key}
          label={label}
          helper={helper}
          controlId={f.controlId}
          value={String(value)}
          disabled={store.loaded === false}
          options={options}
          onChange={(v) => void store.saveKey(f.key, v)}
        />
      );
    }
    if (f.type === "number") {
      return (
        <RowNumber
          key={f.key}
          label={label}
          helper={helper}
          controlId={f.controlId}
          value={value}
          unit={unit}
          min={f.min}
          max={f.max}
          disabled={store.loaded === false}
          onSave={(v) => void store.saveKey(f.key, v)}
        />
      );
    }
    return (
      <RowText
        key={f.key}
        label={label}
        helper={helper}
        controlId={f.controlId}
        type={f.type === "time" ? "time" : "text"}
        dir={f.type === "time" ? "ltr" : undefined}
        value={String(value ?? "")}
        disabled={store.loaded === false}
        onChange={(v) => store.setValue(f.key, v)}
        onBlur={() => {
          if (store.values[f.key] !== store.original[f.key]) {
            void store.saveKey(f.key, store.values[f.key]);
          }
        }}
      />
    );
  });
}

/**
 * One store-policy text (warranty/cancellation/shipping/ordering/…):
 * PUT /ai/store-policies/{key} — the same row the customer agent answers
 * from. Explicit save, quiet ✓, loud error.
 */
export function PolicyTextRow({ policyKey, label, helper, saveLabel }) {
  const t = useOptionalT();
  const [draft, setDraft] = React.useState("");
  const [loaded, setLoaded] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const [error, setError] = React.useState("");
  const [attempt, setAttempt] = React.useState(0);
  const [original, setOriginal] = React.useState("");
  React.useEffect(() => {
    let alive = true;
    api("/ai/store-policies")
      .then((res) => {
        if (!alive) return;
        const row = (Array.isArray(res?.items) ? res.items : []).find((p) => p.key === policyKey);
        setDraft(row?.content || "");
        setOriginal(row?.content || "");
        setLoaded(true);
        setError("");
      })
      .catch(() => {
        // NOT loaded: an empty box + Save would overwrite the real text.
        if (alive) setError(t("rd.common.policyLoadError", "تعذّر تحميل النص الحالي — الحفظ مغلق حتى لا نمسح الموجود."));
      });
    return () => {
      alive = false;
    };
  }, [policyKey, attempt]);
  async function save() {
    setSaving(true);
    setNotice("");
    setError("");
    try {
      await api(`/ai/store-policies/${policyKey}`, { method: "PUT", body: { content: draft } });
      setOriginal(draft);
      setNotice(t("rd.shop.savedCheck", "✓ تم الحفظ"));
    } catch {
      // Never the raw provider/API message: one plain Arabic sentence.
      setError(t("rd.common.saveError", "تعذّر الحفظ — حاول مرة أخرى."));
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="border-b border-border px-4 py-3 last:border-b-0">
      <label htmlFor={`policy-${policyKey}`} className="block text-[14px] font-medium leading-5">
        {label}
      </label>
      {helper ? <p className="mt-0.5 text-[12.5px] text-muted-foreground">{helper}</p> : null}
      <textarea
        id={`policy-${policyKey}`}
        value={draft}
        disabled={!loaded}
        onChange={(e) => setDraft(e.target.value)}
        rows={2}
        className="mt-2 w-full max-w-[700px] rounded-lg border border-border bg-background px-3 py-2 text-[14px]"
      />
      <div className="mt-2 flex items-center gap-3">
        <SettingsButton type="button"
          variant="primary"
          size="sm"
          onClick={() => void save()}
          disabled={saving || !loaded || draft === original}
          aria-busy={saving || undefined}
          className="h-9"
        >
          {saveLabel}
        </SettingsButton>
        {notice ? <span role="status" className="text-[13px] font-semibold text-success">{notice}</span> : null}
        {error ? <span role="alert" className="text-[13px] text-destructive">{error}</span> : null}
        {!loaded && error ? (
          <SettingsButton type="button" variant="quiet" size="sm" onClick={() => setAttempt((a) => a + 1)}>
            {t("common.retry", "حاول مرة أخرى")}
          </SettingsButton>
        ) : null}
      </div>
    </div>
  );
}
