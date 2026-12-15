import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Layers, Plus, Save, Trash2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { searchCatalog } from "@/cashier/api/catalogAdapter";
import { posApi } from "@/cashier/api/posApi";
import { addLine, buildPurchaseOrder, linesTotal, matrixLines, parseCost, piecesOf, receivingMatrix } from "@/cashier/api/purchasingAdapter";
import { modelsFromCatalog } from "@/cashier/lib/variantPicker";
import { shopToday } from "@/cashier/lib/period";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import SizeCurveModal from "./SizeCurveModal";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

const blank = () => ({ supplierId: "", supplierName: "", warehouseId: "", date: shopToday(), lines: [], note: "", receiveNow: true });

// تسجيل فاتورة توريد / «وصلت بضاعة»: المورد اختياري (موجود، أو اسم سريع، أو من غير مورد)،
// المخزن صريح، والبنود إما بند بند أو مصفوفة لون × مقاس بتكلفة قطعة واحدة.
// الحفظ إما مسودة («طلبت من مورد»، مفيش كمية بتتحرك) أو استلام فوري. الدفع منفصل دايمًا.
// `prefillProductId`: جسر ما بعد تعريف منتج جديد — النافذة تفتح على مصفوفة المنتج نفسه.
export default function PurchaseFormDialog({ open, onOpenChange, suppliers, catalog, warehouses = [], prefillProductId = "", onSubmit, pending, error }) {
  const [form, setForm] = useState(blank);
  const [term, setTerm] = useState("");
  const [picked, setPicked] = useState(null);
  const [qty, setQty] = useState("1");
  const [unitCost, setUnitCost] = useState("");
  const [localError, setLocalError] = useState("");
  const [curveOpen, setCurveOpen] = useState(false);
  const [supplierMode, setSupplierMode] = useState("none"); // none | existing id | quick
  const [modelTerm, setModelTerm] = useState("");
  const [model, setModel] = useState(null);
  const [matrixQty, setMatrixQty] = useState({});
  const [matrixCost, setMatrixCost] = useState("");

  const activeWarehouses = useMemo(() => (warehouses ?? []).filter((w) => w.is_active !== false), [warehouses]);

  useEffect(() => {
    if (!open) return;
    setForm(blank());
    setTerm("");
    setPicked(null);
    setQty("1");
    setUnitCost("");
    setLocalError("");
    setSupplierMode("none");
    setModelTerm("");
    setMatrixQty({});
    setMatrixCost("");
    // Prefill bridge: the product just defined opens ready for its quantities.
    const prefill = prefillProductId
      ? modelsFromCatalog(catalog ?? []).find((m) => String(m.id) === String(prefillProductId))
      : null;
    setModel(prefill ?? null);
  }, [open, prefillProductId, catalog]);

  // The warehouse is explicit: preselect the shop's first (default) one
  // VISIBLE in the picker, never a silent server choice.
  useEffect(() => {
    if (!open || form.warehouseId || activeWarehouses.length === 0) return;
    setForm((prev) => ({ ...prev, warehouseId: activeWarehouses[0].id }));
  }, [open, form.warehouseId, activeWarehouses]);

  const allMatches = useMemo(() => searchCatalog(catalog ?? [], term, 1000), [catalog, term]);
  const matches = allMatches.slice(0, 8);
  const modelMatches = useMemo(() => (model ? [] : modelsFromCatalog(catalog ?? [], modelTerm).slice(0, 8)), [catalog, modelTerm, model]);
  const matrix = useMemo(() => (model ? receivingMatrix(model.variants) : null), [model]);
  const set = (field, value) => setForm((prev) => ({ ...prev, [field]: value }));
  const total = linesTotal(form.lines);

  // متوسط التكلفة الحالي للقراءة فقط: بيتحسب من الاستلامات، ومش حقل يتعدّل.
  const costVariantId = picked?.id ?? model?.variants?.[0]?.id ?? null;
  const avgCost = useQuery({
    queryKey: ["cashier", "variant-cost", costVariantId],
    queryFn: () => posApi.variantCost(costVariantId),
    enabled: open && Boolean(costVariantId),
    staleTime: 30_000,
  });

  function pick(v) {
    setPicked(v);
    setTerm("");
    setLocalError("");
  }

  function add() {
    if (!picked) {
      setLocalError("ابحث عن الصنف واختره أولًا");
      return;
    }
    const label = [picked.productName, picked.color, picked.size].filter(Boolean).join(" · ");
    const r = addLine(form.lines, { variantId: picked.id, label, qty, unitCost });
    if (!r.ok) {
      setLocalError(r.error);
      return;
    }
    setLocalError("");
    set("lines", r.lines);
    setPicked(null);
    setQty("1");
    setUnitCost("");
  }

  function handleAddCurveLines(newLines) {
    let current = form.lines;
    for (const line of newLines) {
      const r = addLine(current, {
        variantId: line.variantId,
        label: line.label,
        qty: String(line.qty),
        unitCost: String(line.unitCost),
      });
      if (r.ok) {
        current = r.lines;
      }
    }
    set("lines", current);
    setLocalError("");
  }

  function addMatrix() {
    if (!model) {
      setLocalError("اختر الموديل أولًا عشان تظهر مصفوفة اللون × المقاس");
      return;
    }
    const r = matrixLines(model.variants, matrixQty, matrixCost);
    if (!r.ok) {
      setLocalError(r.error);
      return;
    }
    let current = form.lines;
    for (const line of r.lines) {
      const merged = addLine(current, { variantId: line.variantId, label: line.label, qty: String(line.qty), unitCost: line.unitCost });
      if (!merged.ok) {
        setLocalError(merged.error);
        return;
      }
      current = merged.lines;
    }
    setLocalError("");
    set("lines", current);
    setMatrixQty({});
  }

  function submit(receiveNow) {
    const built = buildPurchaseOrder({ ...form, receiveNow });
    if (!built.ok) {
      setLocalError(built.error);
      return;
    }
    setLocalError("");
    onSubmit(built.payload);
  }

  const shown = localError || error;
  const costPreview = parseCost(unitCost);

  return (
    <Dialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent dir="rtl" className="max-h-[92vh] w-[calc(100vw-1rem)] max-w-3xl overflow-y-auto scroll-slim [&>*]:min-w-0">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">تسجيل توريد جديد</DialogTitle>
          <DialogDescription>
            «وصلت بضاعة»: الكمية تدخل المخزن المختار، وسعر شراء القطعة يدخل في متوسط تكلفة الصنف. أو احفظها مسودة «طلبت من مورد» من غير ما تتحرك كمية. المورد اختياري، والدفع منفصل ويمكن تسجيله بعد ذلك.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <Label className="mb-1.5 block text-xs text-muted-foreground">المورد (اختياري)</Label>
            <Select
              value={supplierMode}
              onValueChange={(v) => {
                setSupplierMode(v);
                if (v === "none") setForm((prev) => ({ ...prev, supplierId: "", supplierName: "" }));
                else if (v === "quick") setForm((prev) => ({ ...prev, supplierId: "" }));
                else setForm((prev) => ({ ...prev, supplierId: v, supplierName: "" }));
              }}
            >
              <SelectTrigger aria-label="المورد (اختياري)"><SelectValue placeholder="بدون مورد" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="none">بدون مورد</SelectItem>
                {suppliers.filter((s) => s.status === "active").map((s) => <SelectItem key={s.id} value={s.id}>{s.name}</SelectItem>)}
                <SelectItem value="quick">+ مورد جديد بسرعة (اكتب اسمه)</SelectItem>
              </SelectContent>
            </Select>
            {supplierMode === "quick" && (
              <Input
                className="mt-2"
                value={form.supplierName}
                maxLength={255}
                onChange={(e) => set("supplierName", e.target.value)}
                placeholder="اسم المورد"
                aria-label="اسم المورد الجديد"
              />
            )}
          </div>
          <div>
            <Label className="mb-1.5 block text-xs text-muted-foreground">المخزن اللي هتدخل فيه البضاعة</Label>
            <Select value={form.warehouseId || "none"} onValueChange={(v) => set("warehouseId", v === "none" ? "" : v)}>
              <SelectTrigger aria-label="المخزن اللي هتدخل فيه البضاعة"><SelectValue placeholder="اختر المخزن" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="none">اختر المخزن</SelectItem>
                {activeWarehouses.map((w) => <SelectItem key={w.id} value={w.id}>{w.name}</SelectItem>)}
              </SelectContent>
            </Select>
            {activeWarehouses.length === 0 && <p className="mt-1 text-[11px] text-muted-foreground">لسه مفيش مخزن ظاهر — لو ما ظهرش بعد لحظة، أعد تحميل الصفحة.</p>}
          </div>
          <div>
            <Label className="mb-1.5 block text-xs text-muted-foreground">تاريخ التوريد</Label>
            <Input type="date" lang="ar-EG" aria-label="تاريخ التوريد" value={form.date} onChange={(e) => set("date", e.target.value)} />
          </div>
        </div>

        <div className="rounded-xl border border-border p-3">
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-bold text-muted-foreground">إضافة بند</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="text-xs min-h-9 gap-3 border-primary/30 text-primary hover:bg-primary/5 font-semibold"
              onClick={() => setCurveOpen(true)}
            >
              <Layers className="h-3.5 w-3.5" />
              <span>إدخال سيريا / دستة مقاسات</span>
            </Button>
          </div>
          <div className="grid gap-3 sm:grid-cols-[1fr_90px_120px_auto]">
            <div className="relative">
              <Input
                value={picked ? [picked.productName, picked.color, picked.size].filter(Boolean).join(" · ") : term}
                onChange={(e) => {
                  setPicked(null);
                  setTerm(e.target.value);
                }}
                placeholder="ابحث بالاسم أو الباركود أو الكود"
                aria-label="بحث عن صنف لإضافته كبند"
              />
              {!picked && matches.length > 0 && (
                <ul className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-md border border-border bg-popover p-1 shadow-md">
                  {matches.map((v) => (
                    <li key={v.id}>
                      <button type="button" className="flex min-h-10 w-full items-center justify-between rounded px-2 py-1.5 text-start text-sm hover:bg-muted" onClick={() => pick(v)}>
                        <span>
                          {[v.productName, v.color, v.size].filter(Boolean).join(" · ")}
                          {v.productStatus === "draft" && <span className="ms-1.5 rounded-full border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-700">مسودة</span>}
                        </span>
                        <span className="num text-[11px] text-muted-foreground">{v.sku}</span>
                      </button>
                    </li>
                  ))}
                  {allMatches.length > matches.length && (
                    <li className="num px-2 py-1.5 text-[11px] text-muted-foreground">و{fmtInt(allMatches.length - matches.length)} نتيجة أخرى — ضيّق البحث بالاسم أو الكود</li>
                  )}
                </ul>
              )}
            </div>
            <Input inputMode="numeric" className="num" value={qty} onChange={(e) => setQty(e.target.value)} placeholder="الكمية" aria-label="كمية البند بالقطعة" />
            <Input inputMode="decimal" className="num" value={unitCost} onChange={(e) => setUnitCost(e.target.value)} placeholder="سعر شراء القطعة" aria-label="سعر شراء القطعة" />
            <Button type="button" variant="outline" onClick={add}><Plus />إضافة</Button>
          </div>
          {costPreview && <p className="num mt-1 text-[11px] text-muted-foreground">سعر شراء القطعة: {fmtMoney(costPreview)}</p>}
          {costVariantId && (
            <p className="num mt-1 text-[11px] text-muted-foreground">
              متوسط التكلفة الحالي:{" "}
              {avgCost.isLoading
                ? "جارٍ التحميل…"
                : avgCost.isError
                  ? "تعذّر تحميله الآن"
                  : avgCost.data?.avg_cost
                    ? fmtMoney(avgCost.data.avg_cost)
                    : "لسه مفيش تكلفة مسجلة"}{" "}
              (للقراءة فقط — بيتحسب من الاستلامات)
            </p>
          )}
        </div>

        <div className="rounded-xl border border-border p-3">
          <p className="mb-2 text-xs font-bold text-muted-foreground">مصفوفة لون × مقاس لموديل كامل</p>
          <div className="relative">
            <Input
              value={model ? model.name : modelTerm}
              onChange={(e) => {
                setModel(null);
                setMatrixQty({});
                setModelTerm(e.target.value);
              }}
              placeholder="ابحث باسم الموديل عشان تظهر ألوانه ومقاساته"
              aria-label="بحث عن موديل للمصفوفة"
            />
            {!model && modelTerm && modelMatches.length > 0 && (
              <ul className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-md border border-border bg-popover p-1 shadow-md">
                {modelMatches.map((m) => (
                  <li key={m.id}>
                    <button
                      type="button"
                      className="flex min-h-10 w-full items-center justify-between rounded px-2 py-1.5 text-start text-sm hover:bg-muted"
                      onClick={() => {
                        setModel(m);
                        setModelTerm("");
                        setLocalError("");
                      }}
                    >
                      <span className="font-medium">{m.name}</span>
                      <span className="num text-[11px] text-muted-foreground">{fmtInt(m.variants.length)} تركيبة</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {model && matrix && (
            <>
              <div className="mt-3 overflow-x-auto scroll-slim">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs text-muted-foreground">
                      <th className="px-2.5 py-1.5 text-start font-semibold">اللون \ المقاس</th>
                      {matrix.sizes.map((size) => (
                        <th key={size || "one"} className="px-2.5 py-1.5 text-center font-semibold">{size || "مقاس واحد"}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {matrix.colours.map((colour) => (
                      <tr key={colour || "none"}>
                        <td className="px-2.5 py-1.5 font-medium">{colour || "بلا لون"}</td>
                        {matrix.sizes.map((size) => {
                          const variant = matrix.cell(colour, size);
                          return (
                            <td key={size || "one"} className="px-1.5 py-1.5 text-center">
                              {variant ? (
                                <Input
                                  inputMode="numeric"
                                  className="num mx-auto h-9 w-16 text-center"
                                  value={matrixQty[variant.id] ?? ""}
                                  onChange={(e) => setMatrixQty((prev) => ({ ...prev, [variant.id]: e.target.value }))}
                                  placeholder="0"
                                  aria-label={`كمية ${colour || "بلا لون"} مقاس ${size || "واحد"}`}
                                />
                              ) : (
                                <span className="text-muted-foreground">—</span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mt-3 flex flex-wrap items-end gap-3">
                <div>
                  <Label className="mb-1.5 block text-xs text-muted-foreground">سعر شراء القطعة</Label>
                  <Input inputMode="decimal" className="num w-36" value={matrixCost} onChange={(e) => setMatrixCost(e.target.value)} placeholder="سعر شراء القطعة" aria-label="سعر شراء القطعة للمصفوفة" />
                </div>
                <Button type="button" variant="outline" onClick={addMatrix}><Plus />إضافة المصفوفة للبنود</Button>
                <p className="num text-[11px] text-muted-foreground">
                  {(() => {
                    const pieces = Object.values(matrixQty).reduce((s, v) => s + (parseInt(v, 10) || 0), 0);
                    return pieces > 0 ? `${fmtInt(pieces)} قطعة في المصفوفة` : "لسه ما كتبتش كميات في المصفوفة";
                  })()}
                </p>
              </div>
            </>
          )}
        </div>

        {form.lines.length === 0 && (
          <p className="text-center text-sm text-muted-foreground">لا توجد بنود بعد. ابحث عن صنف وأضفه، أو املأ مصفوفة موديل.</p>
        )}
        <div className="overflow-auto scroll-slim rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted/70 backdrop-blur">
                <tr className="text-xs text-muted-foreground">
                  <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">الصنف</th>
                  <th className="h-8 px-2.5 py-0 text-center font-semibold">الكمية</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">سعر شراء القطعة</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">الإجمالي</th>
                  <th className="w-10" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {form.lines.map((l, index) => (
                  <tr key={l.variantId}>
                    <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                    <td className="h-[34px] px-2.5 py-0 font-medium">{l.label}</td>
                    <td className="num h-[34px] px-2.5 py-0 text-center">{fmtInt(l.qty)}</td>
                    <td className="num h-[34px] px-2.5 py-0">{fmtMoney(l.unitCost)}</td>
                    <td className="num h-[34px] px-2.5 py-0 font-semibold">{fmtMoney(l.total)}</td>
                    <td className="px-2">
                      <Button type="button" variant="ghost" aria-label="حذف البند" onClick={() => set("lines", form.lines.filter((x) => x.variantId !== l.variantId))}><Trash2 /></Button>
                    </td>
                  </tr>
                ))}
                <TableFillerRows rowCount={form.lines.length} columns={5} ariaHidden />
              </tbody>
            </table>
        </div>

        <div>
          <Label className="mb-1.5 block text-xs text-muted-foreground">ملاحظة (اختياري)</Label>
          <Input value={form.note} maxLength={255} aria-label="ملاحظة (اختياري)" onChange={(e) => set("note", e.target.value)} />
        </div>

        {shown && <p role="alert" className="rounded-md border border-[#F1C7C3] bg-[#FDECEA] px-3 py-2 text-xs font-semibold text-[#B3261E]">{shown}</p>}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="num text-sm">
            {form.lines.length === 0 ? (
              <span className="text-muted-foreground">أضف بندًا واحدًا على الأقل عشان الحفظ يتفعّل</span>
            ) : (
              <>
                {fmtInt(piecesOf(form.lines))} قطعة • الإجمالي <span className="font-heading text-base font-bold">{fmtMoney(total)}</span>
              </>
            )}
          </p>
          <div className="flex flex-wrap gap-3">
            <Button variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>رجوع</Button>
            <Button variant="outline" className="font-bold" disabled={pending || form.lines.length === 0} title={pending ? "جارٍ الحفظ…" : form.lines.length === 0 ? "أضف بندًا واحدًا على الأقل أولًا" : undefined} onClick={() => submit(false)}>
              حفظ كمسودة (طلبت من مورد)
            </Button>
            <Button className="font-bold" disabled={pending || form.lines.length === 0} title={pending ? "جارٍ الحفظ…" : form.lines.length === 0 ? "أضف بندًا واحدًا على الأقل أولًا" : undefined} onClick={() => submit(true)}>
              <Save />
              {pending ? "جارٍ الحفظ..." : "حفظ واستلام البضاعة"}
            </Button>
          </div>
        </div>

        <SizeCurveModal
          open={curveOpen}
          onOpenChange={setCurveOpen}
          catalog={catalog}
          onAddLines={handleAddCurveLines}
        />
      </DialogContent>
    </Dialog>
  );
}
