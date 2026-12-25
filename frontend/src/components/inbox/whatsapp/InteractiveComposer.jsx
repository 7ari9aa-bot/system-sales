import React, { useEffect, useMemo, useState } from "react";
import { CloseIcon, SendIcon } from "./icons";
import { InteractiveBody } from "./MessageBodies";
import {
  KINDS, LIMITS, bodyLimit, buildInteractive, canAddButton, canAddProductItem, canAddProductSection, canAddRow, canAddSection, draftDisplay, emptyForm, switchKind,
} from "./interactiveForm";

const WORDS = {
  ar: {
    title: "رسالة تفاعلية", close: "إغلاق", send: "إرسال", sending: "جارٍ الإرسال",
    kind: "النوع", buttons: "أزرار رد", list: "قائمة", cta_url: "زر رابط",
    product: "منتج", product_list: "قائمة منتجات", catalog_message: "الكتالوج", location: "طلب الموقع", flow: "نموذج Flow",
    header: "العنوان (اختياري)", body: "نص الرسالة", footer: "التذييل (اختياري)",
    buttonTitle: "نص الزر", addButton: "إضافة زر", remove: "حذف",
    listButton: "نص زر القائمة", sectionTitle: "عنوان القسم", rowTitle: "عنوان الصف", rowDescription: "الوصف (اختياري)",
    addSection: "إضافة قسم", addRow: "إضافة صف", label: "نص الزر", url: "الرابط",
    preview: "المعاينة", required: "مطلوب", tooLong: "الحد الأقصى {max} حرفًا", duplicate: "نص مكرر",
    atLeastOne: "أضف واحدًا على الأقل", tooMany: "الحد الأقصى {max}", tooManyRows: "الحد الأقصى {max} صفوف في القائمة كلها",
    badUrl: "رابط كامل يبدأ بـ https://", outside: "خارج نافذة الـ24 ساعة: أرسل قالبًا معتمدًا بدلًا من ذلك.",
    hintButtons: "حتى 3 أزرار. العميل يضغط فيصلك ردّه.", hintList: "حتى 10 صفوف إجمالًا. العميل يختار صفًا واحدًا.", hintCta: "زر واحد يفتح رابطًا.",
    hintProduct: "بطاقة منتج من كتالوج ميتا. اكتب معرّف المنتج كما هو في الكتالوج — منتجات فهرست لا تُزامَن إلى كتالوج ميتا بعد.",
    hintProductList: "حتى 30 منتجًا من كتالوج ميتا في أقسام. المعرّفات من الكتالوج نفسه، لا من فهرست.",
    hintCatalog: "يرسل كتالوج ميتا كاملًا للعميل ليتصفح ويطلب منه.",
    hintLocation: "يطلب من العميل مشاركة موقعه؛ واتساب يفتح له منتقي الموقع.",
    hintFlow: "نموذج Flow منشور على حساب واتساب. المسودة تصل لرقمك أنت للتجربة فقط.",
    retailerId: "معرّف المنتج في الكتالوج", catalogId: "معرّف الكتالوج", thumbnail: "معرّف منتج الغلاف (اختياري)",
    productSectionTitle: "عنوان القسم (اختياري)", addProduct: "إضافة منتج", addProductSection: "إضافة قسم",
    flowId: "معرّف الـFlow", flowName: "أو اسم الـFlow", flowCta: "نص زر النموذج", flowMode: "الحالة",
    published: "منشور", draft: "مسودة (تجربة)",
    count: "{n} من {max}",
  },
  en: {
    title: "Interactive message", close: "Close", send: "Send", sending: "Sending",
    kind: "Type", buttons: "Reply buttons", list: "List", cta_url: "Link button",
    product: "Product", product_list: "Product list", catalog_message: "Catalog", location: "Location request", flow: "Flow",
    header: "Header (optional)", body: "Message text", footer: "Footer (optional)",
    buttonTitle: "Button text", addButton: "Add button", remove: "Remove",
    listButton: "List button text", sectionTitle: "Section title", rowTitle: "Row title", rowDescription: "Description (optional)",
    addSection: "Add section", addRow: "Add row", label: "Button text", url: "Link",
    preview: "Preview", required: "Required", tooLong: "At most {max} characters", duplicate: "Repeats another",
    atLeastOne: "Add at least one", tooMany: "At most {max}", tooManyRows: "At most {max} rows in the whole list",
    badUrl: "A full link starting with https://", outside: "Outside the 24-hour window: send an approved template instead.",
    hintButtons: "Up to 3 buttons. The customer taps one and you get their choice.", hintList: "Up to 10 rows in total. The customer picks one.", hintCta: "One button that opens a link.",
    hintProduct: "A product card from the Meta catalog. Use the product id as it is in the catalog — FIHRIST products are not synced to the Meta catalog yet.",
    hintProductList: "Up to 30 products from the Meta catalog, in sections. Ids come from the catalog itself, not FIHRIST.",
    hintCatalog: "Sends the whole Meta catalog for the customer to browse and order from.",
    hintLocation: "Asks the customer to share their location; WhatsApp opens its own picker.",
    hintFlow: "A Flow published on the WhatsApp account. A draft only reaches your own number, for testing.",
    retailerId: "Product id in the catalog", catalogId: "Catalog id", thumbnail: "Cover product id (optional)",
    productSectionTitle: "Section title (optional)", addProduct: "Add product", addProductSection: "Add section",
    flowId: "Flow id", flowName: "Or Flow name", flowCta: "Flow button text", flowMode: "Status",
    published: "Published", draft: "Draft (testing)",
    count: "{n} of {max}",
  },
};

const fill = (s, vars) => Object.entries(vars || {}).reduce((out, [k, v]) => out.replace(`{${k}}`, v), s);

/**
 * Compose a WhatsApp message with reply buttons, a list, or a link button, and send it.
 *
 * `onSend(spec)` resolves to true when the message was accepted (the dialog then closes). Nothing is
 * sent until every field passes the same limits the server enforces; each wrong field says why, and
 * every Add button stops at its limit. The preview is the real bubble, drawn from the real shape.
 */
export default function InteractiveComposer({ open, onClose, onSend, lang = "ar", fontFamily, windowOpen = true, sendError = "" }) {
  const w = WORDS[lang] || WORDS.en;
  const [form, setForm] = useState(() => emptyForm("buttons"));
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setForm(emptyForm("buttons")); setTouched(false); setBusy(false);
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape" && !busy) onClose?.(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, busy, onClose]);

  const result = useMemo(() => buildInteractive(form, (key, vars) => fill((WORDS[lang] || WORDS.en)[key] || key, vars)), [form, lang]);
  const errors = result.ok ? {} : result.errors;
  const showError = (path) => (touched ? errors[path] : undefined);
  const previewSpec = useMemo(() => draftDisplay(form), [form]);

  if (!open) return null;

  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const setButton = (i, patch) => set({ buttons: form.buttons.map((b, j) => (j === i ? { ...b, ...patch } : b)) });
  const setSection = (si, patch) => set({ sections: form.sections.map((s, j) => (j === si ? { ...s, ...patch } : s)) });
  const setRow = (si, ri, patch) => setSection(si, { rows: form.sections[si].rows.map((r, j) => (j === ri ? { ...r, ...patch } : r)) });
  const setProductSection = (si, patch) => set({ productSections: form.productSections.map((s, j) => (j === si ? { ...s, ...patch } : s)) });
  const setProductItem = (si, ii, value) => setProductSection(si, { items: form.productSections[si].items.map((item, j) => (j === ii ? value : item)) });

  const submit = async () => {
    setTouched(true);
    if (!result.ok || busy || !windowOpen) return;
    setBusy(true);
    let ok = false;
    try {
      ok = await onSend(result.spec);
    } finally {
      setBusy(false);
    }
    if (ok) onClose?.();
  };

  const field = "w-full rounded-lg bg-[var(--wa-bg-input)] px-3 py-2 text-[14px] text-[color:var(--wa-text-primary)] outline-none ring-1 ring-[var(--wa-divider)] focus:ring-[var(--wa-green-link)]";
  const small = "rounded-full bg-[var(--wa-bg-hover)] px-3 py-1 text-[13px] disabled:opacity-40";
  const err = (path) => showError(path) && <div role="alert" data-testid={`err-${path}`} className="mt-1 text-[12px] text-[color:var(--wa-danger)]">{showError(path)}</div>;
  const label = (text, extra) => <div className="mb-1 mt-3 flex items-center justify-between text-[12.5px] text-[color:var(--wa-text-secondary)]"><span>{text}</span>{extra}</div>;
  const hint = {
    buttons: w.hintButtons, list: w.hintList, cta_url: w.hintCta, product: w.hintProduct,
    product_list: w.hintProductList, catalog_message: w.hintCatalog, location: w.hintLocation, flow: w.hintFlow,
  }[form.kind];

  return (
    <div role="dialog" aria-modal="true" aria-label={w.title} data-testid="interactive-composer" dir={lang === "ar" ? "rtl" : "ltr"} style={{ fontFamily }}
      className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-3" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose?.(); }}>
      <div className="flex max-h-[90vh] w-full max-w-[560px] flex-col overflow-hidden rounded-2xl bg-[var(--wa-bg-panel)] text-[color:var(--wa-text-primary)] shadow-xl">
        <div className="flex items-center gap-3 px-4 py-3">
          <h2 className="flex-1 text-[16px] font-medium">{w.title}</h2>
          <button type="button" data-testid="interactive-close" aria-label={w.close} title={w.close} disabled={busy} onClick={() => onClose?.()} className="grid h-9 w-9 place-items-center rounded-full hover:bg-[var(--wa-bg-hover)]"><CloseIcon size={20} /></button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
          {!windowOpen && <div role="alert" data-testid="interactive-outside" className="mb-2 rounded-lg bg-[var(--wa-bg-hover)] px-3 py-2 text-[13px]">{w.outside}</div>}

          <div role="radiogroup" aria-label={w.kind} className="flex flex-wrap gap-2">
            {KINDS.map((k) => (
              <button key={k} type="button" role="radio" aria-checked={form.kind === k} data-testid={`kind-${k}`} onClick={() => setForm((f) => switchKind(f, k))}
                className={`rounded-full px-3 py-1.5 text-[13.5px] ${form.kind === k ? "bg-[var(--wa-green-link)] text-white" : "bg-[var(--wa-bg-hover)]"}`}>{w[k]}</button>
            ))}
          </div>
          <div className="mt-1.5 text-[12px] text-[color:var(--wa-text-secondary)]">{hint}</div>

          {form.kind !== "location" && (
            <>
              {label(w.header)}
              <input data-testid="f-header" value={form.header} maxLength={LIMITS.headerText * 2} onChange={(e) => set({ header: e.target.value })} className={field} dir="auto" />
              {err("header")}
            </>
          )}

          {label(w.body, <span dir="ltr">{[...form.body].length}/{bodyLimit(form.kind)}</span>)}
          <textarea data-testid="f-body" rows={3} value={form.body} onChange={(e) => set({ body: e.target.value })} className={field} dir="auto" />
          {err("body")}

          {form.kind === "buttons" && (
            <>
              {label(w.buttons, <span dir="ltr">{form.buttons.length}/{LIMITS.buttons}</span>)}
              <div className="space-y-4">
                {form.buttons.map((b, i) => (
                  <div key={i}>
                    <div className="flex gap-3">
                      <input data-testid={`f-button-${i}`} aria-label={`${w.buttonTitle} ${i + 1}`} value={b.title} onChange={(e) => setButton(i, { title: e.target.value })} className={field} dir="auto" />
                      <button type="button" data-testid={`rm-button-${i}`} aria-label={`${w.remove} ${i + 1}`} disabled={form.buttons.length <= 1} onClick={() => set({ buttons: form.buttons.filter((_, j) => j !== i) })} className={small}>{w.remove}</button>
                    </div>
                    {err(`buttons.${i}.title`)}
                  </div>
                ))}
              </div>
              {err("buttons")}
              <button type="button" data-testid="add-button" disabled={!canAddButton(form)} onClick={() => set({ buttons: [...form.buttons, { title: "" }] })} className={`${small} mt-2`}>{w.addButton}</button>
            </>
          )}

          {form.kind === "list" && (
            <>
              {label(w.listButton)}
              <input data-testid="f-list-button" value={form.listButton} onChange={(e) => set({ listButton: e.target.value })} className={field} dir="auto" />
              {err("listButton")}
              {err("rows")}
              {err("sections")}
              {form.sections.map((s, si) => (
                <div key={si} data-testid={`section-${si}`} className="mt-3 rounded-xl bg-[var(--wa-bg-hover)] p-3">
                  <div className="flex gap-3">
                    <input data-testid={`f-section-${si}`} aria-label={`${w.sectionTitle} ${si + 1}`} placeholder={w.sectionTitle} value={s.title} onChange={(e) => setSection(si, { title: e.target.value })} className={field} dir="auto" />
                    <button type="button" data-testid={`rm-section-${si}`} aria-label={`${w.remove} ${w.sectionTitle} ${si + 1}`} disabled={form.sections.length <= 1} onClick={() => set({ sections: form.sections.filter((_, j) => j !== si) })} className={small}>{w.remove}</button>
                  </div>
                  {err(`sections.${si}.title`)}
                  {err(`sections.${si}.rows`)}
                  <div className="mt-2 space-y-4">
                    {s.rows.map((r, ri) => (
                      <div key={ri} className="rounded-lg bg-[var(--wa-bg-panel)] p-2">
                        <div className="flex gap-3">
                          <input data-testid={`f-row-${si}-${ri}`} aria-label={`${w.rowTitle} ${ri + 1}`} placeholder={w.rowTitle} value={r.title} onChange={(e) => setRow(si, ri, { title: e.target.value })} className={field} dir="auto" />
                          <button type="button" data-testid={`rm-row-${si}-${ri}`} aria-label={`${w.remove} ${w.rowTitle} ${ri + 1}`} disabled={s.rows.length <= 1} onClick={() => setSection(si, { rows: s.rows.filter((_, j) => j !== ri) })} className={small}>{w.remove}</button>
                        </div>
                        {err(`sections.${si}.rows.${ri}.title`)}
                        <input data-testid={`f-desc-${si}-${ri}`} aria-label={`${w.rowDescription} ${ri + 1}`} placeholder={w.rowDescription} value={r.description} onChange={(e) => setRow(si, ri, { description: e.target.value })} className={`${field} mt-1.5`} dir="auto" />
                        {err(`sections.${si}.rows.${ri}.description`)}
                      </div>
                    ))}
                  </div>
                  <button type="button" data-testid={`add-row-${si}`} disabled={!canAddRow(form)} onClick={() => setSection(si, { rows: [...s.rows, { title: "", description: "" }] })} className={`${small} mt-2`}>{w.addRow}</button>
                </div>
              ))}
              <button type="button" data-testid="add-section" disabled={!canAddSection(form)} onClick={() => set({ sections: [...form.sections, { title: "", rows: [{ title: "", description: "" }] }] })} className={`${small} mt-3`}>{w.addSection}</button>
            </>
          )}

          {form.kind === "cta_url" && (
            <>
              {label(w.label)}
              <input data-testid="f-label" value={form.label} onChange={(e) => set({ label: e.target.value })} className={field} dir="auto" />
              {err("label")}
              {label(w.url)}
              <input data-testid="f-url" type="url" inputMode="url" placeholder="https://" value={form.url} onChange={(e) => set({ url: e.target.value })} className={field} dir="ltr" />
              {err("url")}
            </>
          )}

          {form.kind === "product" && (
            <>
              {label(w.retailerId)}
              <input data-testid="f-retailer-id" value={form.productRetailerId} onChange={(e) => set({ productRetailerId: e.target.value })} className={field} dir="ltr" />
              {err("productRetailerId")}
            </>
          )}

          {form.kind === "product_list" && (
            <>
              {label(w.catalogId)}
              <input data-testid="f-catalog-id" value={form.catalogId} onChange={(e) => set({ catalogId: e.target.value })} className={field} dir="ltr" />
              {err("catalogId")}
              {err("productSections")}
              {err("productItems")}
              {form.productSections.map((section, si) => (
                <div key={si} data-testid={`product-section-${si}`} className="mt-3 rounded-xl bg-[var(--wa-bg-hover)] p-3">
                  <div className="flex gap-3">
                    <input data-testid={`f-product-section-${si}`} aria-label={`${w.productSectionTitle} ${si + 1}`} placeholder={w.productSectionTitle} value={section.title} onChange={(e) => setProductSection(si, { title: e.target.value })} className={field} dir="auto" />
                    <button type="button" data-testid={`rm-product-section-${si}`} aria-label={`${w.remove} ${si + 1}`} disabled={form.productSections.length <= 1} onClick={() => set({ productSections: form.productSections.filter((_, j) => j !== si) })} className={small}>{w.remove}</button>
                  </div>
                  {err(`productSections.${si}.title`)}
                  {err(`productSections.${si}.items`)}
                  <div className="mt-2 space-y-2">
                    {section.items.map((item, ii) => (
                      <div key={ii}>
                        <div className="flex gap-3">
                          <input data-testid={`f-product-item-${si}-${ii}`} aria-label={`${w.retailerId} ${ii + 1}`} placeholder={w.retailerId} value={item} onChange={(e) => setProductItem(si, ii, e.target.value)} className={field} dir="ltr" />
                          <button type="button" data-testid={`rm-product-item-${si}-${ii}`} aria-label={`${w.remove} ${ii + 1}`} disabled={section.items.length <= 1} onClick={() => setProductSection(si, { items: section.items.filter((_, j) => j !== ii) })} className={small}>{w.remove}</button>
                        </div>
                        {err(`productSections.${si}.items.${ii}`)}
                      </div>
                    ))}
                  </div>
                  <button type="button" data-testid={`add-product-item-${si}`} disabled={!canAddProductItem(form)} onClick={() => setProductSection(si, { items: [...section.items, ""] })} className={`${small} mt-2`}>{w.addProduct}</button>
                </div>
              ))}
              <button type="button" data-testid="add-product-section" disabled={!canAddProductSection(form)} onClick={() => set({ productSections: [...form.productSections, { title: "", items: [""] }] })} className={`${small} mt-3`}>{w.addProductSection}</button>
            </>
          )}

          {form.kind === "catalog_message" && (
            <>
              {label(w.thumbnail)}
              <input data-testid="f-thumbnail-id" value={form.thumbnailRetailerId} onChange={(e) => set({ thumbnailRetailerId: e.target.value })} className={field} dir="ltr" />
              {err("thumbnailRetailerId")}
            </>
          )}

          {form.kind === "flow" && (
            <>
              {label(w.flowCta)}
              <input data-testid="f-flow-cta" value={form.flowCta} onChange={(e) => set({ flowCta: e.target.value })} className={field} dir="auto" />
              {err("flowCta")}
              {label(w.flowId)}
              <input data-testid="f-flow-id" value={form.flowId} onChange={(e) => set({ flowId: e.target.value })} className={field} dir="ltr" />
              {err("flowId")}
              {label(w.flowName)}
              <input data-testid="f-flow-name" value={form.flowName} onChange={(e) => set({ flowName: e.target.value })} className={field} dir="ltr" />
              {err("flowName")}
              {label(w.flowMode)}
              <div role="radiogroup" aria-label={w.flowMode} className="flex gap-2">
                {["published", "draft"].map((mode) => (
                  <button key={mode} type="button" role="radio" aria-checked={form.flowMode === mode} data-testid={`flow-mode-${mode}`} onClick={() => set({ flowMode: mode })}
                    className={`rounded-full px-3 py-1.5 text-[13.5px] ${form.flowMode === mode ? "bg-[var(--wa-green-link)] text-white" : "bg-[var(--wa-bg-hover)]"}`}>{w[mode]}</button>
                ))}
              </div>
            </>
          )}

          {form.kind !== "location" && (
            <>
              {label(w.footer)}
              <input data-testid="f-footer" value={form.footer} onChange={(e) => set({ footer: e.target.value })} className={field} dir="auto" />
              {err("footer")}
            </>
          )}

          {label(w.preview)}
          <div data-testid="interactive-preview" className="rounded-xl bg-[var(--wa-bubble-out)] p-3 text-[14px]">
            {form.body.trim() ? <InteractiveBody message={previewSpec} lang={lang} /> : <span className="text-[color:var(--wa-text-secondary)]">{w.body}</span>}
          </div>
          {sendError && <div role="alert" data-testid="interactive-send-error" className="mt-2 text-[13px] text-[color:var(--wa-danger)]">{sendError}</div>}
        </div>

        <div className="flex justify-end gap-3 border-t border-[color:var(--wa-divider)] px-4 py-3">
          <button type="button" data-testid="interactive-send" disabled={busy || !windowOpen} onClick={() => void submit()}
            className="flex items-center gap-3 rounded-full bg-[var(--wa-green-link)] px-5 py-2 text-[14px] font-medium text-white disabled:opacity-50">
            <SendIcon size={16} />{busy ? w.sending : w.send}
          </button>
        </div>
      </div>
    </div>
  );
}
