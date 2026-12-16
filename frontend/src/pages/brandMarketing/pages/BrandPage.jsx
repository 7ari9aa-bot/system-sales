import React from "react";
import { api } from "@/lib/api";
import {
  DataState, EmptyLine, LAYER_AR, Page, Section, ar, btnGhost, btnPrimary,
  cardCls, errorAr, fmtDate, inputCls, useMarketingData,
} from "../shared";

/** هوية البراند — constitution versions, unconfirmed inferences the
 * merchant must confirm, golden set, and the feedback ledger. */
export default function BrandPage({ enabled }) {
  const brain = useMarketingData("/marketing/workspace/brand-brain", { enabled });
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [entry, setEntry] = React.useState({ layer: "constitution", text: "" });
  const [golden, setGolden] = React.useState({ title: "", expected: "" });
  const constitution = brain.data?.constitution;
  const layers = constitution?.layers || [];

  const act = async (fn) => {
    if (!enabled || busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
      await brain.reload();
    } catch (e) {
      setError(errorAr(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page title="هوية البراند" subtitle="قواعد البراند التي يُبنى عليها العمل — كل حفظ نسخة جديدة.">
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}
      <DataState state={brain.state} error={brain.error} onRetry={brain.reload}
        emptyText="لا يوجد دستور براند بعد. اكتب أول قاعدة في الأسفل وستصبح النسخة الأولى.">
        {constitution ? (
          <>
            <Section title={`دستور البراند — نسخة ${constitution.version} (${ar(constitution.status)})`}>
              <div className={cardCls}>
                {layers.length === 0 ? (
                  <EmptyLine>لا توجد قواعد مسجلة في الدستور بعد.</EmptyLine>
                ) : null}
                {Object.keys(LAYER_AR).map((layer) => {
                  const items = layers.filter((e) => e.layer === layer);
                  if (!items.length) return null;
                  return (
                    <div key={layer}>
                      <h3 className="font-medium text-foreground">{LAYER_AR[layer]}</h3>
                      <ul className="list-inside list-disc space-y-1 text-sm text-foreground">
                        {items.map((e) => (
                          <li key={e.id} dir="auto">
                            {e.text}
                            {e.source === "inferred" && !e.confirmed
                              ? " (مستنتج، لم تؤكده بعد)" : ""}
                          </li>
                        ))}
                      </ul>
                    </div>
                  );
                })}
                {(brain.data?.versions || []).length > 1 ? (
                  <p className="text-xs text-muted-foreground">
                    إصدارات سابقة: {brain.data.versions.slice(1).map(
                      (v) => `نسخة ${v.version} (${ar(v.status)})`).join("، ")}
                  </p>
                ) : null}
              </div>
            </Section>

            {(brain.data?.unconfirmed_inferred || []).map((e) => (
              <div key={e.id} className="flex flex-wrap items-center gap-2 rounded-2xl border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
                <p dir="auto" className="min-w-0 flex-1">مستنتج ويحتاج تأكيدك: {e.text}</p>
                <button type="button" className={btnPrimary} disabled={busy}
                  onClick={() => act(() => api("/marketing/workspace/brand-brain/confirm-inferred",
                    { method: "POST", body: { entry_id: e.id, accept: true } }))}>
                  أكّد
                </button>
                <button type="button" className={btnGhost} disabled={busy}
                  onClick={() => act(() => api("/marketing/workspace/brand-brain/confirm-inferred",
                    { method: "POST", body: { entry_id: e.id, accept: false } }))}>
                  ارفض الاستنتاج
                </button>
              </div>
            ))}

            <Section title="المجموعة الذهبية">
              <div className={cardCls}>
                {(constitution.golden_set || []).length === 0 ? (
                  <EmptyLine>لا توجد أمثلة ذهبية بعد. أضف مثالًا يمثل العمل الصحيح ليقاس عليه التقييم.</EmptyLine>
                ) : (
                  <ul className="space-y-1 text-sm">
                    {constitution.golden_set.map((g) => (
                      <li key={g.id}><span dir="auto">{g.title}</span> — المتوقع: <span dir="auto">{g.expected}</span></li>
                    ))}
                  </ul>
                )}
                <label className="block text-sm">عنوان المثال
                  <input className={inputCls} dir="auto" value={golden.title}
                    onChange={(e) => setGolden({ ...golden, title: e.target.value })} />
                </label>
                <label className="block text-sm">النتيجة المتوقعة
                  <input className={inputCls} dir="auto" value={golden.expected}
                    onChange={(e) => setGolden({ ...golden, expected: e.target.value })} />
                </label>
                <button type="button" className={btnGhost}
                  disabled={busy || !golden.title || !golden.expected}
                  onClick={() => act(() => api("/marketing/workspace/brand-brain/golden",
                    { method: "POST", body: golden }))}>
                  إضافة إلى المجموعة الذهبية
                </button>
              </div>
            </Section>

            <Section title="سجل الملاحظات">
              {(brain.data?.feedback_ledger || []).length === 0 ? (
                <EmptyLine>لا توجد قرارات أو ملاحظات مسجلة بعد.</EmptyLine>
              ) : (
                <ul className="space-y-1 text-sm text-foreground">
                  {brain.data.feedback_ledger.map((f) => (
                    <li key={f.id}>
                      {ar(f.kind) === "—" ? "ملاحظة" : ar(f.kind)} — {f.actor_kind === "merchant" ? "أنت" : "المساعد"}
                      {f.spec_id ? " على منشور" : null}
                      {f.reason ? <>: <span dir="auto">{f.reason}</span></> : null}
                      {" "}<span className="text-muted-foreground">({fmtDate(f.created_at)})</span>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
          </>
        ) : null}
      </DataState>

      {/* The save posts [...currentLayers, newEntry]: offering it
          before the constitution loaded (or after a load error)
          would save a version missing every existing rule. It
          appears once data is ready, and in the empty state where
          the first rule is exactly what's needed. */}
      {brain.state === "ready" || brain.state === "empty" ? (
      <div className={cardCls}>
        <h2 className="font-semibold text-foreground">إضافة قاعدة إلى الدستور</h2>
        <label className="block text-sm">الطبقة
          <select className={inputCls} value={entry.layer}
            onChange={(e) => setEntry({ ...entry, layer: e.target.value })}>
            {Object.entries(LAYER_AR).map(([id, label]) => (
              <option key={id} value={id}>{label}</option>
            ))}
          </select>
        </label>
        <label className="block text-sm">القاعدة
          <input className={inputCls} dir="auto" value={entry.text}
            onChange={(e) => setEntry({ ...entry, text: e.target.value })}
            placeholder="مثالًا: لا نعلن خصمًا إلا إن وُجد فعليًا" />
        </label>
        <button type="button" className={btnPrimary} disabled={busy || !entry.text.trim()}
          onClick={() => act(() => api("/marketing/workspace/brand-brain/constitution",
            { method: "POST", body: { entries: [...layers, { ...entry, source: "merchant" }] } }))}>
          حفظ كنسخة جديدة
        </button>
        <p className="text-xs text-muted-foreground">كل حفظ ينشئ نسخة جديدة، وتبقى القديمة محفوظة.</p>
      </div>
      ) : null}
    </Page>
  );
}
