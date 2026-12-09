import { useEffect, useMemo, useState } from "react";
import { Layers, Plus, Save, Trash2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { searchCatalog } from "@/cashier/api/catalogAdapter";
import { addLine, buildPurchaseOrder, linesTotal, parseCost, piecesOf } from "@/cashier/api/purchasingAdapter";
import { shopToday } from "@/cashier/lib/period";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import SizeCurveModal from "./SizeCurveModal";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

const blank = () => ({ supplierId: "", date: shopToday(), lines: [], note: "", receiveNow: true });

// تسجيل فاتورة توريد: المورد، بنود البضاعة وتكلفتها. بتتسجل كبضاعة وصلت فعلًا (بتدخل المخزن فورًا)،
// والدفع منفصل: تقدر تدفع دلوقتي أو بعدين من تفاصيل الفاتورة.
export default function PurchaseFormDialog({ open, onOpenChange, suppliers, catalog, onSubmit, pending, error }) {
  const [form, setForm] = useState(blank);
  const [term, setTerm] = useState("");
  const [picked, setPicked] = useState(null);
  const [qty, setQty] = useState("1");
  const [unitCost, setUnitCost] = useState("");
  const [localError, setLocalError] = useState("");
  const [curveOpen, setCurveOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    setForm(blank());
    setTerm("");
    setPicked(null);
    setQty("1");
    setUnitCost("");
    setLocalError("");
  }, [open]);

  const allMatches = useMemo(() => searchCatalog(catalog ?? [], term, 1000), [catalog, term]);
  const matches = allMatches.slice(0, 8);
  const set = (field, value) => setForm((prev) => ({ ...prev, [field]: value }));
  const total = linesTotal(form.lines);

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

  function submit() {
    const built = buildPurchaseOrder(form);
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
      <DialogContent dir="rtl" className="max-h-[92vh] max-w-3xl overflow-y-auto scroll-slim">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">تسجيل توريد جديد</DialogTitle>
          <DialogDescription>
            تدخل البضاعة المخزن فور الحفظ، ويدخل سعر الشراء في متوسط تكلفة الصنف. الدفع منفصل ويمكنك تسجيله بعد ذلك.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-[3px] sm:grid-cols-3">
          <div className="sm:col-span-2">
            <Label className="mb-1.5 block text-xs text-muted-foreground">المورد</Label>
            <Select value={form.supplierId || "none"} onValueChange={(v) => set("supplierId", v === "none" ? "" : v)}>
              <SelectTrigger><SelectValue placeholder="اختر المورد" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="none">اختر المورد</SelectItem>
                {suppliers.filter((s) => s.status === "active").map((s) => <SelectItem key={s.id} value={s.id}>{s.name}</SelectItem>)}
              </SelectContent>
            </Select>
            {suppliers.length === 0 && <p className="mt-1 text-[11px] text-muted-foreground">لا يوجد موردون بعد: أضف موردًا من صفحة الموردين أولًا.</p>}
          </div>
          <div>
            <Label className="mb-1.5 block text-xs text-muted-foreground">تاريخ الفاتورة</Label>
            <Input type="date" lang="ar-EG" value={form.date} onChange={(e) => set("date", e.target.value)} />
          </div>
        </div>

        <div className="rounded-xl border border-border p-3">
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-bold text-muted-foreground">إضافة بند</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="text-xs min-h-9 gap-[3px] border-primary/30 text-primary hover:bg-primary/5 font-semibold"
              onClick={() => setCurveOpen(true)}
            >
              <Layers className="h-3.5 w-3.5" />
              <span>إدخال سيريا / دستة مقاسات</span>
            </Button>
          </div>
          <div className="grid gap-[3px] sm:grid-cols-[1fr_90px_120px_auto]">
            <div className="relative">
              <Input
                value={picked ? [picked.productName, picked.color, picked.size].filter(Boolean).join(" · ") : term}
                onChange={(e) => {
                  setPicked(null);
                  setTerm(e.target.value);
                }}
                placeholder="ابحث بالاسم أو الباركود أو الكود"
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
            <Input inputMode="numeric" className="num" value={qty} onChange={(e) => setQty(e.target.value)} placeholder="الكمية" />
            <Input inputMode="decimal" className="num" value={unitCost} onChange={(e) => setUnitCost(e.target.value)} placeholder="سعر الشراء" />
            <Button type="button" variant="outline" onClick={add}><Plus />إضافة</Button>
          </div>
          {costPreview && <p className="num mt-1 text-[11px] text-muted-foreground">سعر الوحدة: {fmtMoney(costPreview)}</p>}
        </div>

        {form.lines.length === 0 && (
          <p className="text-center text-sm text-muted-foreground">لا توجد بنود بعد. ابحث عن صنف وأضفه.</p>
        )}
        <div className="overflow-auto scroll-slim rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted/70 backdrop-blur">
                <tr className="text-xs text-muted-foreground">
                  <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">الصنف</th>
                  <th className="h-8 px-2.5 py-0 text-center font-semibold">الكمية</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">سعر الوحدة</th>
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
          <Input value={form.note} maxLength={255} onChange={(e) => set("note", e.target.value)} />
        </div>

        {shown && <p role="alert" className="rounded-md border border-[#F1C7C3] bg-[#FDECEA] px-3 py-2 text-xs font-semibold text-[#B3261E]">{shown}</p>}

        <div className="flex flex-wrap items-center justify-between gap-[3px]">
          <p className="num text-sm">
            {fmtInt(piecesOf(form.lines))} قطعة • الإجمالي <span className="font-heading text-base font-bold">{fmtMoney(total)}</span>
          </p>
          <div className="flex gap-[3px]">
            <Button variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>رجوع</Button>
            <Button className="font-bold" disabled={pending || form.lines.length === 0} onClick={submit}>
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
