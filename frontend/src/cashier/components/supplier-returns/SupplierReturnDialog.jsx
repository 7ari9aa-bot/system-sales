import { useEffect, useMemo, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { Textarea } from "@/cashier/components/ui/textarea";
import { searchCatalog } from "@/cashier/api/catalogAdapter";
import { addMoney, mulMoney } from "@/cashier/api/money";
import { RETURN_SETTLEMENTS, SETTLEMENT_LABEL, buildReturn, parseCost, parseQuantity } from "@/cashier/api/purchasingAdapter";
import { fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

const emptyLine = () => ({ variantId: "", search: "", qty: "1", unitCost: "" });

// التسوية مشروحة بأثرها الحقيقي: الخصم يقلل المستحق، النقدي يدخل الدرج
// ولا يقلل المستحق، والاستبدال بلا مال حتى تصل فاتورة البديل.
const SETTLEMENT_HINT = {
  credit: "تُخصم من حساب المورد عند موافقته، فيقل المستحق له. لا حركة على الدرج.",
  cash: "المورد يرد المال نقدًا فيدخل درج الوردية المفتوحة عند القبول. المستحق للمورد لا يتغير بهذا المبلغ.",
  replace: "المورد يرسل بضاعة بدلًا منها. لا يتحرك مال، ونتتبع فاتورة البديل حتى تصل وتدخل من المشتريات.",
};

// تسجيل مرتجع لمورد ببنود متعددة. البضاعة تخرج من المخزن فورًا، والفلوس
// لا تتحرك إلا عندما يقبل المورد. مع فاتورة: السعر سعر الفاتورة والمتاح
// للإرجاع محدد منها. بدون فاتورة: سعر الشراء يُكتب لكل بند.
export default function SupplierReturnDialog({ open, onOpenChange, suppliers, orders, catalog, onSubmit, pending, error }) {
  const t = useOptionalT();
  const [supplierId, setSupplierId] = useState("");
  const [orderId, setOrderId] = useState("");
  const [settlement, setSettlement] = useState("credit");
  const [note, setNote] = useState("");
  const [lines, setLines] = useState([emptyLine()]);
  const [localError, setLocalError] = useState("");

  useEffect(() => {
    if (!open) return;
    setSupplierId(""); setOrderId(""); setSettlement("credit"); setNote("");
    setLines([emptyLine()]); setLocalError("");
  }, [open]);

  const supplierOrders = useMemo(
    () => orders.filter((o) => o.supplierId === supplierId && ["received", "partially_received", "closed_short"].includes(o.receipt)),
    [orders, supplierId],
  );
  const order = supplierOrders.find((o) => o.id === orderId) ?? null;
  const orderCandidates = useMemo(
    () => (order ? order.items.map((i) => ({
      id: i.variantId,
      label: [i.name, i.color, i.size].filter(Boolean).join(" · "),
      max: i.quantityReceivedGood ?? i.quantityReceived ?? 0,
      cost: i.unitCost,
    })) : []),
    [order],
  );

  const setLine = (idx, patch) => setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, ...patch } : l)));
  const lineValue = (l) => {
    const qty = parseQuantity(l.qty);
    const price = order ? orderCandidates.find((c) => c.id === l.variantId)?.cost : parseCost(l.unitCost);
    return qty && price ? mulMoney(price, qty) : null;
  };
  const total = lines.reduce((sum, l) => {
    const v = lineValue(l);
    return v ? addMoney(sum, v) : sum;
  }, "0.00");
  const hasValue = lines.some((l) => lineValue(l));

  function submit() {
    const built = buildReturn({
      supplierId, orderId: orderId || null, settlement, note,
      lines: lines.map((l) => ({ variantId: l.variantId, qty: l.qty, unitCost: l.unitCost })),
    });
    if (!built.ok) { setLocalError(built.error); return; }
    if (order) {
      for (const [i, l] of lines.entries()) {
        const cand = orderCandidates.find((c) => c.id === l.variantId);
        const qty = parseQuantity(l.qty);
        if (cand && qty > cand.max) {
          setLocalError(`البند ${i + 1}: السليم المستلم على هذه الفاتورة ${cand.max} فقط`);
          return;
        }
      }
    }
    setLocalError("");
    onSubmit(built.payload);
  }

  const sel = (value, onChange, placeholder, items) => (
    <Select value={value || "none"} onValueChange={(v) => onChange(v === "none" ? "" : v)}>
      <SelectTrigger><SelectValue placeholder={placeholder} /></SelectTrigger>
      <SelectContent>
        <SelectItem value="none">{placeholder}</SelectItem>
        {items.map(([k, label]) => <SelectItem key={k} value={k}>{label}</SelectItem>)}
      </SelectContent>
    </Select>
  );

  const shown = localError || error;
  return (
    <Dialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent dir="rtl" className="max-h-[92vh] max-w-3xl overflow-y-auto bg-white">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">{t("sret.createTitle", "تسجيل مرتجع للمورد")}</DialogTitle>
          <DialogDescription>
            {t("sret.createHint", "تخرج البضاعة من المخزن فورًا. يتحرك المال عند قبول المورد فقط.")}
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <Label className="mb-1.5 block text-xs text-muted-foreground">{t("sret.supplier", "المورد")}</Label>
            {sel(supplierId, (v) => { setSupplierId(v); setOrderId(""); setLines([emptyLine()]); },
              t("sret.pickSupplier", "اختر المورد"),
              suppliers.filter((s) => s.status === "active").map((s) => [s.id, s.name]))}
          </div>
          <div>
            <Label className="mb-1.5 block text-xs text-muted-foreground">{t("sret.invoiceOptional", "فاتورة التوريد (اختياري)")}</Label>
            {sel(orderId, (v) => { setOrderId(v); setLines([emptyLine()]); },
              t("sret.noInvoiceLink", "بدون ربط بفاتورة"),
              supplierOrders.map((o) => [o.id, o.number]))}
          </div>
        </div>

        <div className="flex flex-col gap-2">
          <Label className="text-xs font-semibold text-muted-foreground">{t("sret.lines", "البنود")}</Label>
          {lines.map((l, idx) => {
            const chosen = order
              ? orderCandidates.find((c) => c.id === l.variantId)
              : (catalog ?? []).find((v) => v.id === l.variantId);
            const chosenLabel = order ? chosen?.label
              : chosen ? [chosen.productName, chosen.color, chosen.size].filter(Boolean).join(" · ") : "";
            const candidates = order ? [] : searchCatalog(catalog ?? [], l.search, 8);
            return (
              <div key={idx} className="grid items-end gap-2 sm:grid-cols-[1fr_90px_130px_110px_36px]">
                <div>
                  <Label className="mb-1 block text-[11px] text-muted-foreground">
                    {order ? t("sret.lineFromInvoice", "الصنف (من بنود الفاتورة)") : t("sret.lineItem", "الصنف")}
                  </Label>
                  {order ? (
                    sel(l.variantId, (v) => setLine(idx, { variantId: v }), t("sret.pickItem", "اختر الصنف"),
                      orderCandidates.map((c) => [c.id, `${c.label} (سليم مستلم ${c.max})`]))
                  ) : (
                    <div className="relative">
                      <Input value={chosenLabel || l.search} placeholder={t("sret.searchItem", "ابحث بالاسم أو الباركود أو الكود")}
                        onChange={(e) => setLine(idx, { variantId: "", search: e.target.value })} />
                      {!l.variantId && candidates.length > 0 && l.search.trim() && (
                        <ul className="absolute z-20 mt-1 max-h-48 w-full overflow-y-auto rounded-md border border-border bg-popover p-1 shadow-md">
                          {candidates.map((v) => (
                            <li key={v.id}>
                              <button type="button" className="min-h-10 w-full rounded px-2 py-1.5 text-start text-sm hover:bg-muted"
                                onClick={() => setLine(idx, { variantId: v.id, search: "" })}>
                                {[v.productName, v.color, v.size].filter(Boolean).join(" · ")}
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
                <div>
                  <Label className="mb-1 block text-[11px] text-muted-foreground">{t("sret.colQty", "الكمية")}</Label>
                  <Input inputMode="numeric" className="num" value={l.qty} onChange={(e) => setLine(idx, { qty: e.target.value })} />
                </div>
                <div>
                  <Label className="mb-1 block text-[11px] text-muted-foreground">{t("sret.unitCost", "سعر الشراء للقطعة")}</Label>
                  {order ? (
                    <p className="num flex h-9 items-center rounded-md border border-dashed border-border px-3 text-sm text-muted-foreground">
                      {chosen ? fmtMoney(chosen.cost) : "—"}
                    </p>
                  ) : (
                    <Input inputMode="decimal" className="num" value={l.unitCost} placeholder="0.00"
                      onChange={(e) => setLine(idx, { unitCost: e.target.value })} />
                  )}
                </div>
                <div>
                  <Label className="mb-1 block text-[11px] text-muted-foreground">{t("sret.lineValue", "القيمة")}</Label>
                  <p className="num flex h-9 items-center px-1 text-sm font-semibold">
                    {lineValue(l) ? fmtMoney(lineValue(l)) : "—"}
                  </p>
                </div>
                <Button variant="outline" className="h-9 px-2 text-rose-700" disabled={lines.length === 1}
                  aria-label={t("sret.removeLine", "حذف البند")}
                  onClick={() => setLines((prev) => prev.filter((_, i) => i !== idx))}>
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            );
          })}
          <Button variant="outline" className="w-fit" onClick={() => setLines((prev) => [...prev, emptyLine()])}>
            <Plus className="h-4 w-4" />{t("sret.addLine", "إضافة بند")}
          </Button>
        </div>

        <div>
          <Label className="mb-1.5 block text-xs font-semibold text-muted-foreground">
            {t("sret.settlementOnAccept", "التسوية عند قبول المورد")}
          </Label>
          <div className="grid gap-2 sm:grid-cols-3" role="group" aria-label={t("sret.settlement", "التسوية")}>
            {RETURN_SETTLEMENTS.map((k) => (
              <button key={k} type="button" aria-pressed={settlement === k} onClick={() => setSettlement(k)}
                className={`rounded-lg border p-3 text-start ${settlement === k ? "border-primary bg-primary-soft" : "border-border bg-white"}`}>
                <b className="block text-sm">{SETTLEMENT_LABEL[k]}</b>
                <span className="mt-0.5 block text-[11px] leading-4 text-muted-foreground">{SETTLEMENT_HINT[k]}</span>
              </button>
            ))}
          </div>
        </div>

        <div>
          <Label className="mb-1.5 block text-xs text-muted-foreground">{t("sret.note", "ملاحظات")}</Label>
          <Textarea rows={2} maxLength={255} value={note} onChange={(e) => setNote(e.target.value)}
            placeholder={t("sret.notePlaceholder", "ملاحظة على الإرجاع أو الاتفاق مع المورد")} />
        </div>

        {shown && <p role="alert" className="rounded-md border border-[#F1C7C3] bg-[#FDECEA] px-3 py-2 text-xs font-semibold text-[#B3261E]">{shown}</p>}
        <DialogFooter className="flex-wrap gap-3 sm:justify-between">
          <p className="num text-sm">{t("sret.returnValue", "قيمة المرتجع")}: <span className="font-heading text-base font-bold">{hasValue ? fmtMoney(total) : "—"}</span></p>
          <div className="flex gap-3">
            <Button variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>{t("sret.back", "رجوع")}</Button>
            <Button className="font-bold" disabled={pending} onClick={submit}>
              {pending ? t("sret.saving", "جارٍ التسجيل...") : t("sret.createTitle", "تسجيل المرتجع")}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
