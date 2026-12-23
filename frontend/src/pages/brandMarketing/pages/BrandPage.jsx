import React from "react";
import { bm, useBmLang } from "../i18n";
import { api } from "@/lib/api";
import {
  DataState, EmptyLine, LAYER_AR, layerAr, Page, Section, ar, btnGhost, btnPrimary,
  cardCls, errorAr, fmtDate, inputCls, useMarketingData,
} from "../shared";

/** هوية البراند — constitution versions, unconfirmed inferences the
 * merchant must confirm, golden set, and the feedback ledger. */
export default function BrandPage({ enabled }) {
  const lang = useBmLang();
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
      setError(errorAr(e, undefined, lang));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page title={bm(lang, "هوية البراند", "Brand identity")} subtitle={bm(lang, "قواعد البراند التي يُبنى عليها العمل — كل حفظ نسخة جديدة.", "The brand rules the work is built on — every save is a new version.")}>
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}
      <DataState state={brain.state} error={brain.error} onRetry={brain.reload}
        emptyText={bm(lang, "لا يوجد دستور براند بعد. اكتب أول قاعدة في الأسفل وستصبح النسخة الأولى.", "No brand constitution yet. Write the first rule below and it becomes the first version.")}>
        {constitution ? (
          <>
            <Section title={bm(lang, `دستور البراند — نسخة ${constitution.version} (${ar(constitution.status, lang)})`, `Brand constitution — version ${constitution.version} (${ar(constitution.status, lang)})`)}>
              <div className={cardCls}>
                {layers.length === 0 ? (
                  <EmptyLine>{bm(lang, "لا توجد قواعد مسجلة في الدستور بعد.", "No rules recorded in the constitution yet.")}</EmptyLine>
                ) : null}
                {Object.keys(LAYER_AR).map((layer) => {
                  const items = layers.filter((e) => e.layer === layer);
                  if (!items.length) return null;
                  return (
                    <div key={layer}>
                      <h3 className="font-medium text-foreground">{layerAr(layer, lang)}</h3>
                      <ul className="list-inside list-disc space-y-1 text-sm text-foreground">
                        {items.map((e) => (
                          <li key={e.id} dir="auto">
                            {e.text}
                            {e.source === "inferred" && !e.confirmed
                              ? bm(lang, " (مستنتج، لم تؤكده بعد)", " (inferred, not confirmed yet)") : ""}
                          </li>
                        ))}
                      </ul>
                    </div>
                  );
                })}
                {(brain.data?.versions || []).length > 1 ? (
                  <p className="text-xs text-muted-foreground">
{bm(lang, "إصدارات سابقة:", "Previous versions:")} {brain.data.versions.slice(1).map(
                      (v) => bm(lang, `نسخة ${v.version} (${ar(v.status, lang)})`, `Version ${v.version} (${ar(v.status, lang)})`)).join(bm(lang, "، ", ", "))}
                  </p>
                ) : null}
              </div>
            </Section>

            {(brain.data?.unconfirmed_inferred || []).map((e) => (
              <div key={e.id} className="flex flex-wrap items-center gap-2 rounded-2xl border border-warning/40 bg-warning/10 p-3 text-sm">
                <p dir="auto" className="min-w-0 flex-1">{bm(lang, "مستنتج ويحتاج تأكيدك:", "Inferred and needs your confirmation:")} {e.text}</p>
                <button type="button" className={btnPrimary} disabled={busy}
                  onClick={() => act(() => api("/marketing/workspace/brand-brain/confirm-inferred",
                    { method: "POST", body: { entry_id: e.id, accept: true } }))}>
{bm(lang, "أكّد", "Confirm")}
</button>
                <button type="button" className={btnGhost} disabled={busy}
                  onClick={() => act(() => api("/marketing/workspace/brand-brain/confirm-inferred",
                    { method: "POST", body: { entry_id: e.id, accept: false } }))}>
{bm(lang, "ارفض الاستنتاج", "Reject the inference")}
</button>
              </div>
            ))}

            <Section title={bm(lang, "المجموعة الذهبية", "Golden set")}>
              <div className={cardCls}>
                {(constitution.golden_set || []).length === 0 ? (
                  <EmptyLine>{bm(lang, "لا توجد أمثلة ذهبية بعد. أضف مثالًا يمثل العمل الصحيح ليقاس عليه التقييم.", "No golden examples yet. Add an example of correct work to measure evaluation against.")}</EmptyLine>
                ) : (
                  <ul className="space-y-1 text-sm">
                    {constitution.golden_set.map((g) => (
                      <li key={g.id}><span dir="auto">{g.title}</span> {bm(lang, "— المتوقع:", "— Expected:")} <span dir="auto">{g.expected}</span></li>
                    ))}
                  </ul>
                )}
                <label className="block text-sm">{bm(lang, "عنوان المثال", "Example title")}
<input className={inputCls} dir="auto" value={golden.title}
                    onChange={(e) => setGolden({ ...golden, title: e.target.value })} />
                </label>
                <label className="block text-sm">{bm(lang, "النتيجة المتوقعة", "Expected result")}
<input className={inputCls} dir="auto" value={golden.expected}
                    onChange={(e) => setGolden({ ...golden, expected: e.target.value })} />
                </label>
                <button type="button" className={btnGhost}
                  disabled={busy || !golden.title || !golden.expected}
                  onClick={() => act(() => api("/marketing/workspace/brand-brain/golden",
                    { method: "POST", body: golden }))}>
{bm(lang, "إضافة إلى المجموعة الذهبية", "Add to the golden set")}
</button>
              </div>
            </Section>

            <Section title={bm(lang, "سجل الملاحظات", "Notes log")}>
              {(brain.data?.feedback_ledger || []).length === 0 ? (
                <EmptyLine>{bm(lang, "لا توجد قرارات أو ملاحظات مسجلة بعد.", "No decisions or notes recorded yet.")}</EmptyLine>
              ) : (
                <ul className="space-y-1 text-sm text-foreground">
                  {brain.data.feedback_ledger.map((f) => (
                    <li key={f.id}>
                      {ar(f.kind, lang) === "—" ? bm(lang, "ملاحظة", "Note") : ar(f.kind, lang)} — {f.actor_kind === "merchant" ? bm(lang, "أنت", "You") : bm(lang, "المساعد", "Assistant")}
                      {f.spec_id ? bm(lang, " على منشور", " on a post") : null}
                      {f.reason ? <>: <span dir="auto">{f.reason}</span></> : null}
                      {" "}<span className="text-muted-foreground">({fmtDate(f.created_at, lang)})</span>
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
        <h2 className="font-semibold text-foreground">{bm(lang, "إضافة قاعدة إلى الدستور", "Add a rule to the constitution")}</h2>
        <label className="block text-sm">{bm(lang, "الطبقة", "Layer")}
<select className={inputCls} value={entry.layer}
            onChange={(e) => setEntry({ ...entry, layer: e.target.value })}>
            {Object.keys(LAYER_AR).map((id) => (
              <option key={id} value={id}>{layerAr(id, lang)}</option>
            ))}
          </select>
        </label>
        <label className="block text-sm">{bm(lang, "القاعدة", "Rule")}
<input className={inputCls} dir="auto" value={entry.text}
            onChange={(e) => setEntry({ ...entry, text: e.target.value })}
            placeholder={bm(lang, "مثالًا: لا نعلن خصمًا إلا إن وُجد فعليًا", "e.g. we never announce a discount unless it really exists")} />
        </label>
        <button type="button" className={btnPrimary} disabled={busy || !entry.text.trim()}
          onClick={() => act(() => api("/marketing/workspace/brand-brain/constitution",
            { method: "POST", body: { entries: [...layers, { ...entry, source: "merchant" }] } }))}>
{bm(lang, "حفظ كنسخة جديدة", "Save as a new version")}
</button>
        <p className="text-xs text-muted-foreground">{bm(lang, "كل حفظ ينشئ نسخة جديدة، وتبقى القديمة محفوظة.", "Every save creates a new version; the old one stays saved.")}</p>
      </div>
      ) : null}
    </Page>
  );
}
