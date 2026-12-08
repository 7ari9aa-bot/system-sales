/**
 * Settings v2 local primitives for slice B (shop/staff/receipt/returns).
 * Slice A owns the shell/nav; until its primitives land in this clone these
 * carry the approved spec locally (see shopV2.css integration note):
 * section rail ~150px + white cards, folded secondary sections, dense
 * ~46px rows via the existing Row* controls, one-line help, designed
 * empty states, mobile no h-scroll.
 *
 * Search landing: a folded section auto-opens when the queued search
 * highlight (sessionStorage, SettingsSearch) targets a control inside it,
 * and when the rail asks for it — a search result must never land on a
 * closed fold.
 */
import React from "react";
import { api } from "@/lib/api";
import { DenseRow, RowSelect, RowText, RowToggle } from "./RedesignRows";
import "./shopV2.css";

export function V2Layout({ sections, children }) {
  const go = (id) => {
    window.dispatchEvent(new CustomEvent("v2-open-section", { detail: id }));
    document.getElementById(id)?.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  return (
    <div className="v2-layout">
      <nav className="v2-rail" aria-label="أقسام الصفحة">
        {sections.map((s) => (
          <button key={s.id} type="button" onClick={() => go(s.id)}>
            {s.label}
          </button>
        ))}
      </nav>
      <div className="v2-main">{children}</div>
    </div>
  );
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
    // Search landing inside this fold: open before the highlight scrolls.
    try {
      const queued = window.sessionStorage?.getItem("fihrist:settings-search-highlight");
      if (queued && (queued === id || ref.current?.querySelector(`[id="${CSS.escape(queued)}"]`))) { setOpen(true); setEverOpened(true); }
    } catch {
      /* storage unavailable — rail/manual open still works */
    }
    return () => window.removeEventListener("v2-open-section", onOpen);
  }, [id]);
  return (
    <section id={id} ref={ref} className="v2-folded" data-open={open}>
      <button
        type="button"
        className="v2-folded-head"
        aria-expanded={open}
        onClick={() => { setOpen((v) => !v); setEverOpened(true); }}
      >
        <span>
          <span className="v2-folded-title">{title}</span>
          {sub ? <span className="v2-folded-sub"> — {sub}</span> : null}
        </span>
        <span aria-hidden="true" className="v2-folded-chev">▾</span>
      </button>
      {/* Always mounted (hidden when folded) so search landing can find + open the target control. */}
      <div className="v2-folded-body" hidden={!open}>{!lazy || everOpened ? children : null}</div>
    </section>
  );
}

/** Number row with Arabic range validation — invalid never saves silently. */
export function RowNumber({ label, helper, value, unit, min, max, controlId, onSave }) {
  const [draft, setDraft] = React.useState(null);
  const [error, setError] = React.useState("");
  const shown = draft ?? (value ?? "");
  const commit = () => {
    if (draft === null) return;
    const num = Number(draft);
    if (draft === "" || Number.isNaN(num) || num < min || num > max) {
      setError(`اكتب رقماً من ${min} إلى ${max}.`);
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
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            className="h-10 w-[110px] rounded-lg border border-border bg-background px-2 text-center text-[14px]"
          />
          {unit ? <small className="text-[12px] text-muted-foreground">{unit}</small> : null}
        </span>
      </DenseRow>
      {error ? (
        <p role="alert" className="px-4 py-1.5 text-[12.5px] text-destructive">{error}</p>
      ) : null}
    </>
  );
}

/** Render a registry cluster (registryClusters.js) on a page's bulk store. */
export function RegistryRows({ fields, store }) {
  return fields.map((f) => {
    const value = store.values[f.key] ?? f.default;
    if (f.type === "toggle") {
      return (
        <RowToggle
          key={f.key}
          label={f.label}
          helper={f.helper}
          controlId={f.controlId}
          checked={Boolean(value)}
          onChange={(v) => void store.saveKey(f.key, v)}
        />
      );
    }
    if (f.type === "select") {
      return (
        <RowSelect
          key={f.key}
          label={f.label}
          helper={f.helper}
          controlId={f.controlId}
          value={String(value)}
          options={f.options}
          onChange={(v) => void store.saveKey(f.key, v)}
        />
      );
    }
    if (f.type === "number") {
      return (
        <RowNumber
          key={f.key}
          label={f.label}
          helper={f.helper}
          controlId={f.controlId}
          value={value}
          unit={f.unit}
          min={f.min}
          max={f.max}
          onSave={(v) => void store.saveKey(f.key, v)}
        />
      );
    }
    return (
      <RowText
        key={f.key}
        label={f.label}
        helper={f.helper}
        controlId={f.controlId}
        type={f.type === "time" ? "time" : "text"}
        dir={f.type === "time" ? "ltr" : undefined}
        value={String(value ?? "")}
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
  const [draft, setDraft] = React.useState("");
  const [loaded, setLoaded] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const [error, setError] = React.useState("");
  React.useEffect(() => {
    let alive = true;
    api("/ai/store-policies")
      .then((res) => {
        if (!alive) return;
        const row = (Array.isArray(res?.items) ? res.items : []).find((p) => p.key === policyKey);
        setDraft(row?.content || "");
        setLoaded(true);
      })
      .catch(() => alive && setLoaded(true));
    return () => {
      alive = false;
    };
  }, [policyKey]);
  async function save() {
    setSaving(true);
    setNotice("");
    setError("");
    try {
      await api(`/ai/store-policies/${policyKey}`, { method: "PUT", body: { content: draft } });
      setNotice("✓ تم الحفظ");
    } catch (e) {
      setError(e?.message || "تعذّر الحفظ — جرّب تاني.");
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
        className="mt-2 w-full rounded-lg border border-border bg-background px-3 py-2 text-[14px]"
      />
      <div className="mt-2 flex items-center gap-3">
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || !loaded}
          className="h-9 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:opacity-40"
        >
          {saveLabel}
        </button>
        {notice ? <span role="status" className="text-[13px] font-semibold text-emerald-700">{notice}</span> : null}
        {error ? <span role="alert" className="text-[13px] text-destructive">{error}</span> : null}
      </div>
    </div>
  );
}
