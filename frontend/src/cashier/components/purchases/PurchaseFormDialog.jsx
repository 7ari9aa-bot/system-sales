import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus, Save, Trash2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { searchCatalog } from "@/cashier/api/catalogAdapter";
import { posApi } from "@/cashier/api/posApi";
import {
  addDaysIso, addLine, buildPurchaseOrder, buildPurchaseOrderEdit, editLine, linesTotal, matrixLines,
  parseCost, piecesOf, receivingMatrix, vatPreview,
} from "@/cashier/api/purchasingAdapter";
import { modelsFromCatalog } from "@/cashier/lib/variantPicker";
import { shopToday } from "@/cashier/lib/period";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { SizeCurvePanel } from "./SizeCurveModal";
import { CARD_SOFT, ERROR_ALERT, STRIP, WARN_ALERT, useDir } from "./purchaseUi";

const blank = () => ({
  supplierId: "", supplierName: "", warehouseId: "", date: shopToday(), lines: [], note: "",
  supplierInvoiceRef: "", supplierInvoiceDate: "", vatRate: "", vatAmount: "", vatIncluded: false,
  discountAmount: "", freightAmount: "",
  paymentTermsDays: "", dueDate: "", expectedAt: "",
});
const TABS = ["search", "matrix", "serial", "new"];
// Line qty/cost editor: local text so the field can be cleared and
// retyped; only valid values commit to the line (and its total).
function LineInput({ value, onCommit, ariaLabel, ...props }) {
  const [text, setText] = useState(String(value));
  const [focused, setFocused] = useState(false);
  useEffect(() => { if (!focused) setText(String(value)); }, [value, focused]);
  return (
    <Input {...props} value={text} aria-label={ariaLabel}
      onFocus={() => setFocused(true)}
      onBlur={() => { setFocused(false); setText(String(value)); }}
      onChange={(e) => { setText(e.target.value); onCommit(e.target.value); }} />
  );
}

const splitList = (raw) => [...new Set(String(raw ?? "").split(/[,،]/).map((v) => v.trim()).filter(Boolean))];

/**
 * Entry flow, mode FIRST: «وصلت بضاعة» (stock+cost move now, the default)
 * vs «طلبت من مورد» (draft order, nothing moves). One entry tab at a time
 * (search / matrix / serial / inline new model) over ONE shared, editable
 * lines table; invoice facts live in a side column sized to them, totals
 * and save never scroll away. Closing with unsaved lines asks first, and a
 * catalog refresh can no longer wipe the open form (init runs only on the
 * closed->open transition).
 */
export default function PurchaseFormDialog({
  open, onOpenChange, suppliers, catalog, warehouses = [], prefillProductId = "",
  initial = null, onSubmit, pending, error,
}) {
  const t = useOptionalT();
  const dir = useDir();
  const [form, setForm] = useState(blank);
  const [mode, setMode] = useState("receive"); // receive | order
  const [tab, setTab] = useState("search");
  const [supplierMode, setSupplierMode] = useState("none"); // none | existing | quick
  const [term, setTerm] = useState("");
  const [picked, setPicked] = useState(null);
  const [qty, setQty] = useState("1");
  const [unitCost, setUnitCost] = useState("");
  const [modelTerm, setModelTerm] = useState("");
  const [model, setModel] = useState(null);
  const [matrixQty, setMatrixQty] = useState({});
  const [matrixCost, setMatrixCost] = useState("");
  const [newModel, setNewModel] = useState({ name: "", colours: "", sizes: "", sellingPrice: "", unitCost: "" });
  const [newQty, setNewQty] = useState({});
  const [localError, setLocalError] = useState("");
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const wasOpen = useRef(false);

  const activeWarehouses = useMemo(() => (warehouses ?? []).filter((w) => w.is_active !== false), [warehouses]);
  const set = (field, value) => setForm((prev) => ({ ...prev, [field]: value }));

  useEffect(() => {
    if (!open) { wasOpen.current = false; return; }
    if (wasOpen.current) return; // catalog identity changes must not reset the form
    wasOpen.current = true;
    setLocalError("");
    setTerm(""); setPicked(null); setQty("1"); setUnitCost("");
    setModelTerm(""); setMatrixQty({}); setMatrixCost("");
    setNewModel({ name: "", colours: "", sizes: "", sellingPrice: "", unitCost: "" });
    setNewQty({});
    if (initial) {
      // Editing a draft order: same form, its facts prefilled.
      setMode("order");
      setTab("search");
      setSupplierMode(initial.supplierId ? "existing" : "none");
      setModel(null);
      setForm({
        ...blank(),
        supplierId: initial.supplierId ?? "",
        warehouseId: initial.warehouseId ?? "",
        date: initial.date ?? shopToday(),
        note: initial.note ?? "",
        supplierInvoiceRef: initial.supplierInvoiceRef ?? "",
        supplierInvoiceDate: initial.supplierInvoiceDate ?? "",
        vatRate: initial.vatRate ?? "",
        vatAmount: initial.vatAmount ?? "",
        vatIncluded: Boolean(initial.vatIncluded),
        discountAmount: initial.discountAmount ?? "",
        freightAmount: initial.freightAmount ?? "",
        paymentTermsDays: initial.paymentTermsDays ?? "",
        dueDate: initial.dueDate ?? "",
        expectedAt: initial.expectedAt ?? "",
        lines: (initial.items ?? []).map((it) => ({
          variantId: it.variantId,
          label: [it.name, it.color, it.size].filter(Boolean).join(" · "),
          qty: it.qty, unitCost: it.unitCost,
          total: it.total,
        })),
      });
      return;
    }
    setForm(blank());
    setMode("receive");
    setSupplierMode("none");
    const prefill = prefillProductId
      ? modelsFromCatalog(catalog ?? []).find((m) => String(m.id) === String(prefillProductId))
      : null;
    setModel(prefill ?? null);
    setTab(prefill ? "matrix" : "search");
  }, [open]);

  // The warehouse is explicit: preselect the first active one VISIBLE in the picker.
  useEffect(() => {
    if (!open || form.warehouseId || activeWarehouses.length === 0) return;
    setForm((prev) => (prev.warehouseId ? prev : { ...prev, warehouseId: activeWarehouses[0].id }));
  }, [open, form.warehouseId, activeWarehouses]);

  const allMatches = useMemo(() => searchCatalog(catalog ?? [], term, 1000), [catalog, term]);
  const matches = allMatches.slice(0, 8);
  const modelMatches = useMemo(() => (model ? [] : modelsFromCatalog(catalog ?? [], modelTerm).slice(0, 8)), [catalog, modelTerm, model]);
  const matrix = useMemo(() => (model ? receivingMatrix(model.variants) : null), [model]);
  const total = linesTotal(form.lines);
  const vat = form.vatAmount
    ? (parseCost(form.vatAmount) ?? "0.00")
    : vatPreview(total, form.vatRate, { discountAmount: form.discountAmount || "0.00", vatIncluded: form.vatIncluded });
  const dirty = form.lines.length > 0;

  const avgCost = useQuery({
    queryKey: ["cashier", "variant-cost", picked?.id ?? null],
    queryFn: () => posApi.variantCost(picked.id),
    enabled: open && Boolean(picked?.id),
    staleTime: 30_000,
  });

  function mergeLines(newLines) {
    let current = form.lines;
    for (const line of newLines) {
      const r = addLine(current, { ...line, qty: String(line.qty), unitCost: String(line.unitCost) });
      if (!r.ok) { setLocalError(r.error); return false; }
      current = r.lines;
    }
    setLocalError("");
    set("lines", current);
    return true;
  }

  function addPicked() {
    if (!picked) return setLocalError(t("pur.searchItem", "ابحث بالاسم أو الباركود أو الكود"));
    const label = [picked.productName, picked.color, picked.size].filter(Boolean).join(" · ");
    if (mergeLines([{ variantId: picked.id, label, qty, unitCost }])) {
      setPicked(null); setQty("1"); setUnitCost("");
    }
  }

  function addMatrix() {
    if (!model) return setLocalError(t("pur.searchModel", "ابحث باسم الموديل لتظهر ألوانه ومقاساته"));
    const r = matrixLines(model.variants, matrixQty, matrixCost);
    if (!r.ok) return setLocalError(r.error);
    if (mergeLines(r.lines)) setMatrixQty({});
  }

  const newColours = splitList(newModel.colours);
  const newSizes = splitList(newModel.sizes);
  const duplicateModel = newModel.name.trim()
    ? modelsFromCatalog(catalog ?? []).find((m) => m.name.trim().toLowerCase() === newModel.name.trim().toLowerCase())
    : null;

  function addNewModel() {
    const name = newModel.name.trim();
    if (!name) return setLocalError(t("pur.newModelName", "اسم الموديل الجديد"));
    if (!newColours.length || !newSizes.length) return setLocalError(t("pur.newModelHint", "الخلية صفر = التركيبة لا تُنشأ."));
    if (!parseCost(newModel.sellingPrice)) return setLocalError(t("pur.sellingPrice", "سعر بيع القطعة"));
    if (!parseCost(newModel.unitCost)) return setLocalError(t("pur.unitCost", "سعر شراء القطعة"));
    const lines = [];
    for (const colour of newColours) {
      for (const size of newSizes) {
        const q = String(newQty[`${colour}__${size}`] ?? "").trim();
        if (!q || q === "0") continue; // zero-qty variants are not created
        lines.push({
          variantId: `new:${name}:${colour}:${size}`,
          label: [name, colour, size].filter(Boolean).join(" · "),
          qty: q, unitCost: newModel.unitCost,
          newModel: { name, sellingPrice: newModel.sellingPrice },
          color: colour, size, sellingPrice: newModel.sellingPrice,
        });
      }
    }
    if (!lines.length) return setLocalError(t("pur.needLine", "أضف بندًا واحدًا على الأقل أولًا"));
    if (mergeLines(lines)) setNewQty({});
  }

  function requestClose(next) {
    if (pending) return;
    if (!next && dirty) { setConfirmDiscard(true); return; }
    onOpenChange(next);
  }

  function submit() {
    // Editing sends explicit nulls for cleared fields (and VAT freeze
    // diffing); creating keeps the omit-empty payload.
    const built = initial
      ? buildPurchaseOrderEdit(form, initial)
      : buildPurchaseOrder({ ...form, receiveNow: mode === "receive" });
    if (!built.ok) return setLocalError(built.error);
    setLocalError("");
    onSubmit(built.payload);
  }

  const shown = localError || error;
  const tabLabel = {
    search: t("pur.tabSearch", "بند بند"),
    matrix: t("pur.tabMatrix", "موديل: مصفوفة لون × مقاس"),
    serial: t("pur.tabSerial", "سيريا / دستة"),
    new: t("pur.tabNewModel", "موديل جديد"),
  };
  const field = (label, node) => (
    <div>
      <Label className="mb-1 block text-[11px] text-muted-foreground">{label}</Label>
      {node}
    </div>
  );

  return (
    <Dialog open={open} onOpenChange={requestClose}>
      <DialogContent dir={dir} className="flex max-h-[94vh] w-[calc(100vw-1rem)] max-w-6xl flex-col overflow-y-auto scroll-slim bg-surface-subtle [&>*]:min-w-0">
        <DialogHeader className="shrink-0">
          <DialogTitle className="font-heading text-base">
            {initial ? t("pur.editDraft", "تعديل المسودة") : t("pur.new", "تسجيل توريد جديد")}
          </DialogTitle>
          <DialogDescription className="sr-only">{t("pur.subtitle", "مدخل البضاعة الوحيد")}</DialogDescription>
          {/* Mode FIRST: the one decision that changes what saving does. */}
          <p className="pt-1 text-[12px] font-bold">{t("pur.modeQuestion", "البضاعة وصلت المحل، أم ما زالت طلبًا عند المورد؟")}</p>
          <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label={t("pur.modeQuestion", "البضاعة وصلت المحل، أم ما زالت طلبًا عند المورد؟")}>
            {[
              ["receive", t("pur.modeReceive", "وصلت بضاعة"), t("pur.modeReceiveHint", "استلمتها فعلًا: الكمية تدخل المخزن الآن وتُسجَّل مديونية المورد")],
              ["order", t("pur.modeOrder", "طلبت من مورد"), t("pur.modeOrderHint", "لم تصل بعد: طلب فقط، لا كمية في المخزن ولا مديونية حتى الاستلام")],
            ].map(([key, label, hint]) => (
              <button key={key} type="button" role="radio" aria-checked={mode === key} disabled={Boolean(initial)}
                onClick={() => setMode(key)}
                className={`rounded-lg border-2 px-3 py-2 text-start transition-colors ${mode === key ? "border-primary bg-primary-soft ring-2 ring-primary/40" : "border-border bg-surface opacity-70 hover:bg-muted hover:opacity-100"}`}>
                <span className="flex items-center gap-2 text-sm font-bold">{label}
                  {mode === key && <span className="rounded-full bg-primary px-2 py-0.5 text-[10px] font-bold text-white">{t("pur.modeSelected", "المختار")}</span>}
                </span>
                <span className="block text-[11px] text-muted-foreground">{hint}</span>
              </button>
            ))}
          </div>
          {prefillProductId && !initial && <p className={WARN_ALERT}>{t("pur.prefillNote", "منتج جديد: اكتب كمياته هنا لتدخل المخزن")}</p>}
        </DialogHeader>

        <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-[minmax(0,1fr)_320px]">
          {/* Main column: one entry tab + the shared lines table */}
          <div className="flex min-h-0 flex-col gap-2">
            <div className="flex flex-wrap gap-1" role="tablist">
              {TABS.map((key) => (
                <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                  className={`min-h-9 rounded-md border px-3 text-[12px] font-semibold ${tab === key ? "border-primary bg-primary-soft" : "border-border bg-surface hover:bg-muted"}`}>
                  {tabLabel[key]}
                </button>
              ))}
            </div>

            <div className={`${CARD_SOFT} shrink-0 p-3`}>
              {tab === "search" && (
                <div className="space-y-2">
                  <div className="grid gap-2 sm:grid-cols-[1fr_90px_130px_auto]">
                    <div className="relative">
                      <Input value={picked ? [picked.productName, picked.color, picked.size].filter(Boolean).join(" · ") : term}
                        onChange={(e) => { setPicked(null); setTerm(e.target.value); }}
                        placeholder={t("pur.searchItem", "ابحث بالاسم أو الباركود أو الكود")}
                        aria-label={t("pur.searchItem", "ابحث بالاسم أو الباركود أو الكود")} />
                      {!picked && term && matches.length > 0 && (
                        <ul className="scroll-slim absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-md border border-border bg-surface-subtle p-1 shadow-md">
                          {matches.map((v) => (
                            <li key={v.id}>
                              <button type="button" className="flex min-h-10 w-full items-center justify-between rounded px-2 py-1.5 text-start text-sm hover:bg-muted"
                                onClick={() => { setPicked(v); setTerm(""); setLocalError(""); }}>
                                <span>
                                  {[v.productName, v.color, v.size].filter(Boolean).join(" · ")}
                                  {v.productStatus === "draft" && <span className="ms-1.5 rounded-full border border-warning/50 bg-warning-soft px-1.5 py-0.5 text-[10px] font-semibold">{t("pur.draftBadge", "مسودة")}</span>}
                                </span>
                                <span className="num text-[11px] text-muted-foreground">{v.sku}</span>
                              </button>
                            </li>
                          ))}
                          {allMatches.length > matches.length && (
                            <li className="num px-2 py-1.5 text-[11px] text-muted-foreground">
                              {t("pur.moreResults", { count: fmtInt(allMatches.length - matches.length), _fallback: "و{count} نتيجة أخرى — ضيّق البحث" })}
                            </li>
                          )}
                        </ul>
                      )}
                    </div>
                    <Input inputMode="numeric" className="num" value={qty} onChange={(e) => setQty(e.target.value)}
                      placeholder={t("pur.qty", "الكمية")} aria-label={t("pur.qty", "الكمية")} />
                    <Input inputMode="decimal" className="num" value={unitCost} onChange={(e) => setUnitCost(e.target.value)}
                      placeholder={t("pur.unitCost", "سعر شراء القطعة")} aria-label={t("pur.unitCost", "سعر شراء القطعة")} />
                    <Button type="button" variant="outline" onClick={addPicked}><Plus />{t("pur.add", "إضافة")}</Button>
                  </div>
                  {picked && (
                    <p className="num text-[11px] text-muted-foreground">
                      {t("pur.avgCost", "متوسط التكلفة الحالي")}:{" "}
                      {avgCost.isLoading ? t("pur.loadingWord", "جارٍ التحميل…")
                        : avgCost.isError ? t("pur.loadFailedWord", "تعذّر تحميله الآن")
                        : avgCost.data?.avg_cost ? fmtMoney(avgCost.data.avg_cost)
                        : t("pur.avgCostNone", "لا توجد تكلفة مسجلة بعد")}
                      {picked.sellPrice != null ? ` • ${t("pur.sellingPrice", "سعر بيع القطعة")}: ${fmtMoney(picked.sellPrice)}` : ""}
                    </p>
                  )}
                </div>
              )}

              {tab === "matrix" && (
                <div className="space-y-2">
                  <div className="relative">
                    <Input value={model ? model.name : modelTerm}
                      onChange={(e) => { setModel(null); setMatrixQty({}); setModelTerm(e.target.value); }}
                      placeholder={t("pur.searchModel", "ابحث باسم الموديل لتظهر ألوانه ومقاساته")}
                      aria-label={t("pur.searchModel", "ابحث باسم الموديل")} />
                    {!model && modelTerm && modelMatches.length > 0 && (
                      <ul className="scroll-slim absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-md border border-border bg-surface-subtle p-1 shadow-md">
                        {modelMatches.map((m) => (
                          <li key={m.id}>
                            <button type="button" className="flex min-h-10 w-full items-center justify-between rounded px-2 py-1.5 text-start text-sm hover:bg-muted"
                              onClick={() => { setModel(m); setModelTerm(""); setLocalError(""); }}>
                              <span className="font-medium">{m.name}</span>
                              <span className="num text-[11px] text-muted-foreground">{t("pur.combos", { count: fmtInt(m.variants.length), _fallback: "{count} تركيبة" })}</span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  {model && matrix && (
                    <>
                      <div className="scroll-slim overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="text-xs text-muted-foreground">
                              <th className="px-2.5 py-1.5 text-start font-semibold">{t("pur.colourSize", "اللون \\ المقاس")}</th>
                              {matrix.sizes.map((size) => <th key={size || "one"} className="px-2.5 py-1.5 text-center font-semibold">{size || t("pur.oneSize", "مقاس واحد")}</th>)}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border">
                            {matrix.colours.map((colour) => (
                              <tr key={colour || "none"}>
                                <td className="px-2.5 py-1 font-medium">{colour || t("pur.noColour", "بلا لون")}</td>
                                {matrix.sizes.map((size) => {
                                  const variant = matrix.cell(colour, size);
                                  return (
                                    <td key={size || "one"} className="px-1.5 py-1 text-center">
                                      {variant ? (
                                        <Input inputMode="numeric" className="num mx-auto h-9 w-16 text-center"
                                          value={matrixQty[variant.id] ?? ""} placeholder="0"
                                          aria-label={`${colour} ${size}`}
                                          onChange={(e) => setMatrixQty((prev) => ({ ...prev, [variant.id]: e.target.value }))} />
                                      ) : <span className="text-muted-foreground">—</span>}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <div className="flex flex-wrap items-end gap-3">
                        {field(t("pur.unitCost", "سعر شراء القطعة"),
                          <Input inputMode="decimal" className="num w-36" value={matrixCost} onChange={(e) => setMatrixCost(e.target.value)}
                            placeholder="0.00" aria-label={t("pur.unitCost", "سعر شراء القطعة")} />)}
                        <Button type="button" variant="outline" onClick={addMatrix}><Plus />{t("pur.addToLines", "إضافة للبنود")}</Button>
                        <p className="num text-[11px] text-muted-foreground">
                          {(() => {
                            const pieces = Object.values(matrixQty).reduce((s, v) => s + (parseInt(v, 10) || 0), 0);
                            return pieces > 0
                              ? t("pur.matrixPieces", { count: fmtInt(pieces), _fallback: "{count} قطعة في المصفوفة" })
                              : t("pur.matrixEmpty", "لم تكتب كميات في المصفوفة بعد");
                          })()}
                        </p>
                      </div>
                    </>
                  )}
                </div>
              )}

              {tab === "serial" && <SizeCurvePanel catalog={catalog} onAddLines={(lines) => mergeLines(lines)} />}

              {tab === "new" && (
                <div className="space-y-2">
                  <div className="grid gap-2 sm:grid-cols-2">
                    {field(t("pur.newModelName", "اسم الموديل الجديد"),
                      <Input value={newModel.name} onChange={(e) => setNewModel((p) => ({ ...p, name: e.target.value }))}
                        aria-label={t("pur.newModelName", "اسم الموديل الجديد")} />)}
                    {field(t("pur.sellingPrice", "سعر بيع القطعة"),
                      <Input inputMode="decimal" className="num" value={newModel.sellingPrice}
                        onChange={(e) => setNewModel((p) => ({ ...p, sellingPrice: e.target.value }))}
                        aria-label={t("pur.sellingPrice", "سعر بيع القطعة")} placeholder="0.00" />)}
                    {field(t("pur.newModelColours", "الألوان (افصل بفاصلة)"),
                      <Input value={newModel.colours} onChange={(e) => setNewModel((p) => ({ ...p, colours: e.target.value }))}
                        aria-label={t("pur.newModelColours", "الألوان")} placeholder="أسود، أبيض" />)}
                    {field(t("pur.newModelSizes", "المقاسات (افصل بفاصلة)"),
                      <Input value={newModel.sizes} onChange={(e) => setNewModel((p) => ({ ...p, sizes: e.target.value }))}
                        aria-label={t("pur.newModelSizes", "المقاسات")} placeholder="M، L، XL" />)}
                  </div>
                  {duplicateModel && <p className={WARN_ALERT}>{duplicateModel.name} — {t("pur.tabMatrix", "موديل: مصفوفة لون × مقاس")}</p>}
                  {newColours.length > 0 && newSizes.length > 0 && (
                    <div className="scroll-slim overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="text-xs text-muted-foreground">
                            <th className="px-2.5 py-1.5 text-start font-semibold">{t("pur.colourSize", "اللون \\ المقاس")}</th>
                            {newSizes.map((size) => <th key={size} className="px-2.5 py-1.5 text-center font-semibold">{size}</th>)}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {newColours.map((colour) => (
                            <tr key={colour}>
                              <td className="px-2.5 py-1 font-medium">{colour}</td>
                              {newSizes.map((size) => (
                                <td key={size} className="px-1.5 py-1 text-center">
                                  <Input inputMode="numeric" className="num mx-auto h-9 w-16 text-center" placeholder="0"
                                    aria-label={`${colour} ${size}`} value={newQty[`${colour}__${size}`] ?? ""}
                                    onChange={(e) => setNewQty((prev) => ({ ...prev, [`${colour}__${size}`]: e.target.value }))} />
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  <div className="flex flex-wrap items-end gap-3">
                    {field(t("pur.unitCost", "سعر شراء القطعة"),
                      <Input inputMode="decimal" className="num w-36" value={newModel.unitCost}
                        onChange={(e) => setNewModel((p) => ({ ...p, unitCost: e.target.value }))}
                        aria-label={t("pur.unitCost", "سعر شراء القطعة")} placeholder="0.00" />)}
                    <Button type="button" variant="outline" onClick={addNewModel}><Plus />{t("pur.addToLines", "إضافة للبنود")}</Button>
                    {parseCost(newModel.sellingPrice) && parseCost(newModel.unitCost) && Number(newModel.sellingPrice) > 0 && (
                      <p className="num text-[11px] text-muted-foreground">
                        {t("pur.margin", { pct: Math.round(((Number(newModel.sellingPrice) - Number(newModel.unitCost)) / Number(newModel.sellingPrice)) * 100), _fallback: "الهامش {pct}%" })}
                      </p>
                    )}
                  </div>
                  <p className="text-[11px] text-muted-foreground">{t("pur.newModelHint", "الخلية صفر = التركيبة لا تُنشأ.")}</p>
                </div>
              )}
            </div>

            {/* Shared editable lines — the big surface, overflow-only scroll */}
            <div className="scroll-slim min-h-[140px] flex-1 overflow-auto rounded-lg border border-border bg-surface">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted">
                  <tr className="text-xs text-muted-foreground">
                    <th scope="col" className="num h-8 w-10 px-2.5 text-center font-semibold">م</th>
                    <th className="h-8 px-2.5 text-start font-semibold">{t("pur.colItem", "الصنف")}</th>
                    <th className="h-8 w-24 px-2.5 text-center font-semibold">{t("pur.colQty", "الكمية")}</th>
                    <th className="h-8 w-32 px-2.5 text-start font-semibold">{t("pur.colUnitCost", "سعر القطعة")}</th>
                    <th className="h-8 px-2.5 text-start font-semibold">{t("pur.colLineTotal", "الإجمالي")}</th>
                    <th className="w-10" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {form.lines.map((l, index) => (
                    <tr key={l.variantId}>
                      <td className="num h-10 px-2.5 text-center text-xs text-muted-foreground">{index + 1}</td>
                      <td className="h-10 px-2.5 font-medium">
                        {l.label}
                        {l.newModel && <span className="ms-1.5 rounded-full border border-primary/40 bg-primary-soft px-1.5 py-0.5 text-[10px] font-semibold">{t("pur.tabNewModel", "موديل جديد")}</span>}
                      </td>
                      <td className="px-1.5 py-1">
<LineInput inputMode="numeric" className="num h-8 text-center" value={l.qty}
                          ariaLabel={t("pur.editQty", { label: l.label, _fallback: "تعديل كمية {label}" })}
                          onCommit={(v) => {
                            const r = editLine(form.lines, l.variantId, { qty: v });
                            if (r.ok) set("lines", r.lines);
                          }} />
                      </td>
                      <td className="px-1.5 py-1">
<LineInput inputMode="decimal" className="num h-8" value={l.unitCost}
                          ariaLabel={t("pur.editCost", { label: l.label, _fallback: "تعديل سعر {label}" })}
                          onCommit={(v) => {
                            const r = editLine(form.lines, l.variantId, { unitCost: v });
                            if (r.ok) set("lines", r.lines);
                          }} />
                      </td>
                      <td className="num h-10 px-2.5 font-semibold">{fmtMoney(l.total)}</td>
                      <td className="px-1">
                        <Button type="button" variant="ghost" className="h-8 px-2" aria-label={t("pur.deleteLine", "حذف البند")}
                          onClick={() => set("lines", form.lines.filter((x) => x.variantId !== l.variantId))}><Trash2 className="h-4 w-4" /></Button>
                      </td>
                    </tr>
                  ))}
                  {form.lines.length === 0 && (
                    <tr><td colSpan={6} className="px-3 py-8 text-center text-sm text-muted-foreground">{t("pur.noLines", "لا توجد بنود بعد.")}</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* Side column: invoice facts + totals + save, always visible */}
          <aside className="scroll-slim flex min-h-0 flex-col gap-2 overflow-y-auto pe-0.5">
            <div className={`${CARD_SOFT} space-y-2 p-3`}>
              {field(t("pur.supplier", "المورد"), (
                <div className="space-y-2">
                  <div className="grid grid-cols-3 gap-1" role="radiogroup" aria-label={t("pur.supplier", "المورد")}>
                    {[["existing", t("pur.supplierExisting", "موجود")], ["quick", t("pur.supplierQuick", "اسم جديد")], ["none", t("pur.supplierNone", "بدون")]].map(([key, label]) => (
                      <button key={key} type="button" role="radio" aria-checked={supplierMode === key}
                        onClick={() => {
                          setSupplierMode(key);
                          if (key === "none") setForm((p) => ({ ...p, supplierId: "", supplierName: "" }));
                          if (key === "quick") setForm((p) => ({ ...p, supplierId: "" }));
                          if (key === "existing") setForm((p) => ({ ...p, supplierName: "" }));
                        }}
                        className={`min-h-8 rounded-md border px-2 text-[12px] font-semibold ${supplierMode === key ? "border-primary bg-primary-soft" : "border-border bg-surface hover:bg-muted"}`}>
                        {label}
                      </button>
                    ))}
                  </div>
                  {supplierMode === "existing" && (
                    <Select value={form.supplierId || "none"} onValueChange={(v) => {
                      const pickedSupplier = (suppliers ?? []).find((s) => s.id === v);
                      setForm((p) => ({
                        ...p, supplierId: v === "none" ? "" : v,
                        ...(pickedSupplier?.paymentTermsDays != null && !p.paymentTermsDays
                          ? { paymentTermsDays: String(pickedSupplier.paymentTermsDays),
                              dueDate: addDaysIso(p.date, pickedSupplier.paymentTermsDays) }
                          : {}),
                      }));
                    }}>
                      <SelectTrigger aria-label={t("pur.supplier", "المورد")}><SelectValue placeholder={t("pur.supplier", "المورد")} /></SelectTrigger>
                      <SelectContent>
                        {(suppliers ?? []).filter((s) => s.status === "active").map((s) => <SelectItem key={s.id} value={s.id}>{s.name}</SelectItem>)}
                      </SelectContent>
                    </Select>
                  )}
                  {supplierMode === "quick" && (
                    <Input value={form.supplierName} maxLength={255} onChange={(e) => set("supplierName", e.target.value)}
                      placeholder={t("pur.supplierNamePh", "اسم المورد")} aria-label={t("pur.supplierNamePh", "اسم المورد")} />
                  )}
                </div>
              ))}
              <div className="grid grid-cols-2 gap-2">
                {field(t("pur.warehouse", "المخزن"), (
                  <Select value={form.warehouseId || "none"} onValueChange={(v) => set("warehouseId", v === "none" ? "" : v)}>
                    <SelectTrigger aria-label={t("pur.warehouse", "المخزن")}><SelectValue placeholder={t("pur.pickWarehouse", "اختر المخزن")} /></SelectTrigger>
                    <SelectContent>
                      {activeWarehouses.map((w) => <SelectItem key={w.id} value={w.id}>{w.name}</SelectItem>)}
                    </SelectContent>
                  </Select>
                ))}
                {field(mode === "order" ? t("pur.orderDate", "تاريخ الطلب") : t("pur.receiveDate", "تاريخ الاستلام"),
                  <Input type="date" className="num" aria-label={mode === "order" ? t("pur.orderDate", "تاريخ الطلب") : t("pur.receiveDate", "تاريخ الاستلام")} value={form.date} onChange={(e) => set("date", e.target.value)} />)}
              </div>
              {activeWarehouses.length === 0 && <p className="text-[11px] text-muted-foreground">{t("pur.noWarehouse", "لا يوجد مخزن ظاهر بعد")}</p>}
              <div className="grid grid-cols-2 gap-2">
                {mode === "receive" && field(t("pur.invoiceRef", "رقم فاتورة المورد"),
                  <Input value={form.supplierInvoiceRef} maxLength={64} onChange={(e) => set("supplierInvoiceRef", e.target.value)}
                    aria-label={t("pur.invoiceRef", "رقم فاتورة المورد")} />)}
                {mode === "receive" && field(t("pur.invoiceDate", "تاريخ فاتورة المورد"),
                  <Input type="date" className="num" value={form.supplierInvoiceDate} onChange={(e) => set("supplierInvoiceDate", e.target.value)}
                    aria-label={t("pur.invoiceDate", "تاريخ فاتورة المورد")} />)}
                {field(t("pur.vatRate", "ضريبة %"),
                  <Input inputMode="decimal" className="num" value={form.vatRate} placeholder="14"
                    onChange={(e) => setForm((p) => ({ ...p, vatRate: e.target.value, vatAmount: "" }))}
                    aria-label={t("pur.vatRate", "ضريبة %")} />)}
                {field(t("pur.vatAmount", "مبلغ الضريبة"),
                  <Input inputMode="decimal" className="num" value={form.vatAmount} placeholder={vat}
                    onChange={(e) => set("vatAmount", e.target.value)} aria-label={t("pur.vatAmount", "مبلغ الضريبة")} />)}
                {field(t("pur.discountAmount", "خصم الفاتورة"),
                  <Input inputMode="decimal" className="num" value={form.discountAmount} placeholder="0.00"
                    onChange={(e) => set("discountAmount", e.target.value)} aria-label={t("pur.discountAmount", "خصم الفاتورة")} />)}
                {field(t("pur.freightAmount", "شحن / نقل"),
                  <Input inputMode="decimal" className="num" value={form.freightAmount} placeholder="0.00"
                    onChange={(e) => set("freightAmount", e.target.value)} aria-label={t("pur.freightAmount", "شحن / نقل")} />)}
                <label className="flex min-h-9 items-center gap-2 text-[12px] font-semibold">
                  <input type="checkbox" className="h-4 w-4 accent-primary" checked={Boolean(form.vatIncluded)}
                    onChange={(e) => set("vatIncluded", e.target.checked)} />
                  {t("pur.vatIncluded", "الضريبة داخل الأسعار")}
                </label>
                {field(t("pur.termsDays", "أجل الدفع (أيام)"),
                  <Input inputMode="numeric" className="num" value={form.paymentTermsDays} placeholder="30"
                    onChange={(e) => {
                      const v = e.target.value;
                      setForm((p) => ({ ...p, paymentTermsDays: v, dueDate: /^\d+$/.test(v.trim()) ? addDaysIso(p.date, Number(v)) : p.dueDate }));
                    }}
                    aria-label={t("pur.termsDays", "أجل الدفع (أيام)")} />)}
                {field(t("pur.dueDate", "تاريخ الاستحقاق"),
                  <Input type="date" className="num" value={form.dueDate} onChange={(e) => set("dueDate", e.target.value)}
                    aria-label={t("pur.dueDate", "تاريخ الاستحقاق")} />)}
              </div>
              {mode === "order" && field(t("pur.expectedAt", "التسليم المتوقع"),
                <Input type="date" className="num" value={form.expectedAt} onChange={(e) => set("expectedAt", e.target.value)}
                  aria-label={t("pur.expectedAt", "التسليم المتوقع")} />)}
              {field(t("pur.note", "ملاحظة (اختياري)"),
                <Input value={form.note} maxLength={255} aria-label={t("pur.note", "ملاحظة (اختياري)")} onChange={(e) => set("note", e.target.value)} />)}
            </div>

            <div className={`${STRIP} space-y-1 px-3 py-2`}>
              <p className="num flex justify-between text-[12px]"><span>{t("pur.goodsTotal", "قيمة البضاعة")} • {fmtInt(piecesOf(form.lines))} {t("pur.pieces", "قطعة")}</span><span className="font-semibold">{fmtMoney(total)}</span></p>
              <p className="num flex justify-between text-[12px] text-muted-foreground"><span>{t("pur.vatPreview", "الضريبة")}</span><span>{fmtMoney(vat)}</span></p>
              <p className="num flex justify-between text-sm font-bold"><span>{t("pur.grandTotal", "الإجمالي مع الضريبة")}</span><span className="font-heading text-lg">{fmtMoney(String(Number(total) + (form.vatIncluded ? 0 : Number(vat)) + Number(parseCost(form.freightAmount) ?? 0) - Number(parseCost(form.discountAmount) ?? 0)))}</span></p>
            </div>

            {shown && <p role="alert" className={ERROR_ALERT}>{shown}</p>}

            <div className="mt-auto flex gap-2">
              <Button variant="outline" disabled={pending} onClick={() => requestClose(false)}>{t("pur.back", "رجوع")}</Button>
              <Button className="flex-1 font-bold" disabled={pending || form.lines.length === 0}
                title={form.lines.length === 0 ? t("pur.needLine", "أضف بندًا واحدًا على الأقل أولًا") : undefined}
                onClick={submit}>
                <Save className="h-4 w-4" />
                {pending ? t("pur.saving", "جارٍ الحفظ…")
                  : initial ? t("pur.saveEdit", "حفظ التعديل")
                  : mode === "receive" ? t("pur.saveReceive", "حفظ واستلام البضاعة")
                  : t("pur.saveDraft", "حفظ كمسودة طلب")}
              </Button>
            </div>
          </aside>
        </div>

        <ConfirmDialog
          open={confirmDiscard}
          onOpenChange={setConfirmDiscard}
          title={t("pur.discardTitle", "ترك التوريد دون حفظ؟")}
          description={t("pur.discardBody", "البنود المكتوبة ستضيع.")}
          confirmLabel={t("pur.discardConfirm", "ترك دون حفظ")}
          cancelLabel={t("pur.keepEditing", "أكمل الإدخال")}
          tone="danger"
          onConfirm={() => { setConfirmDiscard(false); onOpenChange(false); }}
        />
      </DialogContent>
    </Dialog>
  );
}
