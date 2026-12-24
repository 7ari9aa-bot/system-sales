import { useEffect, useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { fmtMoney, uiDir } from "@/cashier/lib/format";
import { useOpenChoice } from "@/cashier/api/useShifts";
import { parseOpeningBalance } from "@/cashier/api/shiftState";
import DenominationCount from "./DenominationCount";
import { denominationTotalMinor, denominationWire, hasDenominationCount } from "@/cashier/api/denominations";

const EMPTY = { openingCash: "", registerId: "" };

// بداية اليوم: رصيد الدرج الفعلي إجباري، ولا توجد قيمة افتراضية.
export default function ShiftOpenDialog({ open, onOpenChange, onSubmit, pending = false, error = null }) {
  const [form, setForm] = useState(EMPTY);
  const [counts, setCounts] = useState({});
  const [byDenomination, setByDenomination] = useState(false);

  useEffect(() => {
    if (open) { setForm(EMPTY); setCounts({}); setByDenomination(false); }
  }, [open]);

  const choice = useOpenChoice(open);
  const free = choice.data?.status === "choose" ? choice.data.free : [];
  const mustPick = free.length > 1; // one free drawer is taken for you; a real choice is never guessed
  const countedMinor = byDenomination ? denominationTotalMinor(counts) : null;
  const opening = byDenomination
    ? countedMinor === null || !hasDenominationCount(counts)
      ? null
      : (countedMinor / 100).toFixed(2)
    : parseOpeningBalance(form.openingCash);
  const canSubmit = opening !== null && !pending && (!mustPick || Boolean(form.registerId));

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={uiDir()} className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">بداية اليوم</DialogTitle>
          <DialogDescription>عُدّ النقدية الموجودة في الدرج الآن وسجّل المبلغ الفعلي. لا يمكن البيع قبل تسجيله.</DialogDescription>
        </DialogHeader>

        <div className="grid gap-3">
          <div className="flex gap-2" role="tablist" aria-label="طريقة العدّ">
            <Button type="button" size="sm" variant={!byDenomination ? "default" : "outline"} onClick={() => setByDenomination(false)}>
              مبلغ إجمالي
            </Button>
            <Button type="button" size="sm" variant={byDenomination ? "default" : "outline"} onClick={() => setByDenomination(true)}>
              عدّ الفئات
            </Button>
          </div>
          {byDenomination ? (
            <DenominationCount counts={counts} onChange={setCounts} />
          ) : (
            <div>
              <Label className="mb-1.5 block text-xs text-muted-foreground">رصيد الدرج في بداية اليوم</Label>
              <Input inputMode="decimal" autoComplete="off" placeholder="0.00" value={form.openingCash} onChange={(e) => setForm((prev) => ({ ...prev, openingCash: e.target.value }))} className="num" />
            </div>
          )}
          {mustPick ? (
            <div>
              <Label htmlFor="open-register" className="mb-1.5 block text-xs text-muted-foreground">جهاز الكاشير</Label>
              <select
                id="open-register"
                value={form.registerId}
                onChange={(e) => setForm((prev) => ({ ...prev, registerId: e.target.value }))}
                className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="">اختر الجهاز…</option>
                {free.map((r) => (
                  <option key={r.id} value={r.id}>{r.name || r.code}</option>
                ))}
              </select>
            </div>
          ) : choice.data?.status === "none" ? (
            <p role="status" className="text-xs font-semibold text-amber-700">
              {choice.data.reason === "all_busy" ? "كل أجهزة الكاشير بدأ عليها يوم مفتوح." : "لا يوجد جهاز كاشير نشط بعد؛ سيُجهَّز عند أول فتح."}
            </p>
          ) : null}
          {error ? <p role="alert" className="text-xs font-semibold text-rose-600">{error}</p> : null}
          {opening === null ? (
            <p role={String(form.openingCash ?? "").trim() === "" ? "status" : "alert"} className="text-xs text-muted-foreground">
              {String(form.openingCash ?? "").trim() === ""
                ? byDenomination
                  ? "عُدّ الفئات لتفعيل زر البدء."
                  : "اكتب رصيد الدرج لتفعيل زر البدء (اكتب 0 لو الدرج فاضي)."
                : "أدخل رقماً صحيحاً (مثال: 250 أو 250.50)."}
            </p>
          ) : null}
        </div>

        <DialogFooter className="flex-wrap gap-3 sm:justify-between">
          <p className="num text-xs text-muted-foreground">
            رصيد الافتتاح: <span className="font-bold text-foreground">{opening === null ? "—" : fmtMoney(Number(opening))}</span>
          </p>
          <div className="flex gap-3">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              إلغاء
            </Button>
            <Button
              className="font-bold"
              disabled={!canSubmit}
              onClick={() => onSubmit({ openingCash: opening, registerId: form.registerId || null, denominations: byDenomination ? denominationWire(counts) : undefined })}
            >
              {pending ? "جارٍ البدء…" : "ابدأ اليوم"}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}