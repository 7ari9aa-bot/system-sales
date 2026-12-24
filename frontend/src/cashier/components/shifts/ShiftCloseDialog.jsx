import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Textarea } from "@/cashier/components/ui/textarea";
import { fmtMoney, fmtMoneyDeduction, uiDir } from "@/cashier/lib/format";
import { closeProblems, countsDrawer, gapMinor, methodGapMinor, methodProblems, methodsToCount, readCountedCash } from "@/cashier/api/closePlan";
import DenominationCount from "./DenominationCount";
import { denominationTotalMinor, denominationWire, hasDenominationCount } from "@/cashier/api/denominations";
import { useOptionalT } from "@/lib/i18n";

// إغلاق اليوم: تسجيل لما حدث فقط (رصيد البداية + الفواتير − المرتجعات)، وليس جردًا للدرج.
// `preview` = the backend's close-preview (every figure computed from the ledger, not on the client).
/** Arabic number agreement: 1 = singular, 2 = dual, 3-10 = plural noun, 11+ = singular noun. */
export function heldInvoicesPhrase(n) {
  if (n === 1) return "توجد فاتورة معلقة";
  if (n === 2) return "توجد فاتورتان معلقتان";
  if (n >= 3 && n <= 10) return `توجد ${n} فواتير معلقة`;
  return `توجد ${n} فاتورة معلقة`;
}

export default function ShiftCloseDialog({ open, onOpenChange, shift, heldCount = 0, preview, previewLoading = false, onSubmit, pending = false, error = null, drawer = null, rules = null }) {
  const [counted, setCounted] = useState("");
  const [reason, setReason] = useState("");
  // {method: typed amount} for the card / wallet / transfer terminals.
  const [countedMethods, setCountedMethods] = useState({});
  const [denomCounts, setDenomCounts] = useState({});
  const [byDenomination, setByDenomination] = useState(false);
  const [nextFloat, setNextFloat] = useState("");
  const [depositDestination, setDepositDestination] = useState("safe");
  const t = useOptionalT();
  // A counted drawer belongs to ONE close: reopening (or closing another
  // shift) must never pre-fill the previous count or variance reason.
  const shiftId = shift?.id;
  useEffect(() => {
    if (open) {
      setCounted("");
      setReason("");
      setCountedMethods({});
      setDenomCounts({});
      setByDenomination(false);
      setNextFloat("");
      setDepositDestination("safe");
    }
  }, [open, shiftId]);
  if (!shift) return null;

  // A till that takes payments has a drawer to count. One that does not closes exactly as it always has.
  const tillRules = { take_payments: preview?.take_payments };
  const counts = countsDrawer(tillRules);
  // Blind count: the server withholds the expected figure from a cashier (no
  // pos:override) until the count is committed — the dialog must not wait for it.
  const blind = Boolean(preview?.blind || drawer?.blind);
  const countedMinor = byDenomination ? denominationTotalMinor(denomCounts) : null;
  const effectiveCounted =
    byDenomination && hasDenominationCount(denomCounts) && countedMinor !== null
      ? (countedMinor / 100).toFixed(2)
      : byDenomination
        ? ""
        : counted;
  const expected = drawer?.expected_cash ?? null;
  const gap = gapMinor(effectiveCounted, expected);
  const problems = closeProblems({
    rules: tillRules,
    counted: effectiveCounted,
    expected,
    reason,
    reasonRequired: rules?.reasonRequired ?? true,
    threshold: rules?.threshold ?? 0,
    // Whether this user is a manager is the server's call: it refuses a gap over the limit with the reason why.
    canApprove: true,
    blind,
  });
  // Blind: the gap is unknown until the server judges the count, so the reason
  // field is offered up front (sent only if typed; the server enforces the rule).
  const needsReason = counts && (blind || (gap !== null && gap !== 0 && (rules?.reasonRequired ?? true)));
  // A shop that settles methods at close must count every non-cash method the shift collected on.
  const byMethod = preview?.by_method ?? {};
  const settleMethods = Boolean(preview?.settle_payment_methods);
  const methods = methodsToCount(byMethod);
  const methodGaps = methodProblems({ byMethod, countedMethods, settle: settleMethods });
  const methodLabel = (m) => ({ card: "البطاقة", wallet: "المحفظة", transfer: "التحويل", bank_transfer: "التحويل البنكي", cash: "النقدية" }[m] ?? m);

  const floatText = readCountedCash(nextFloat);
  const allocationBad =
    String(nextFloat).trim() !== "" &&
    (floatText === null ||
      effectiveCounted === "" ||
      Math.round(Number(floatText) * 100) > Math.round(Number(effectiveCounted) * 100));
  const depositMinor =
    floatText !== null && effectiveCounted !== ""
      ? Math.round(Number(effectiveCounted) * 100) - Math.round(Number(floatText) * 100)
      : null;

  const ready = Boolean(preview) && !previewLoading;
  const money = (v) => (!ready ? "…" : v == null ? "بعد الإغلاق" : fmtMoney(Number(v)));

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={uiDir()} className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">إغلاق اليوم {shift.number}</DialogTitle>
          <DialogDescription>
            {shift.employee} • رصيد البداية {fmtMoney(shift.openingCash)}{blind ? " • عدّ أعمى: المتوقع يظهر بعد الإغلاق" : ` • الرصيد الدفتري لنهاية اليوم ${money(preview?.closing_balance)}`}
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3">
          <div className="rounded-xl border border-border bg-muted/40 p-3 text-xs">
            <div className="num flex justify-between py-0.5">
              <span className="text-muted-foreground">رصيد بداية اليوم</span>
              <span>{money(preview?.opening_balance ?? shift.openingCash)}</span>
            </div>
            <div className="num flex justify-between py-0.5">
              <span className="text-muted-foreground">إجمالي الفواتير ({ready ? preview.invoice_count : "…"})</span>
              <span>{money(preview?.sales_total)}</span>
            </div>
            <div className="num flex justify-between py-0.5">
              <span className="text-muted-foreground">إجمالي المرتجعات ({ready ? preview.return_count : "…"})</span>
              <span className="text-destructive">{!ready ? "…" : preview?.returns_total == null ? "بعد الإغلاق" : fmtMoneyDeduction(preview.returns_total)}</span>
            </div>
            <div className="num mt-1 flex justify-between border-t border-border pt-1.5 font-bold">
              <span>الرصيد الدفتري لنهاية اليوم</span>
              <span>{money(preview?.closing_balance)}</span>
            </div>
          </div>
          {counts ? (
            <div className="grid gap-3 rounded-xl border border-border p-3 text-xs" data-testid="drawer-count">
              <div className="num flex justify-between py-0.5">
                <span className="text-muted-foreground">المتوقع في الدرج</span>
                <span>{blind ? "يظهر بعد الإغلاق" : expected == null ? "…" : fmtMoney(Number(expected))}</span>
              </div>
              <div className="flex gap-2" role="tablist" aria-label="طريقة العدّ">
                <Button type="button" size="sm" variant={!byDenomination ? "default" : "outline"} onClick={() => setByDenomination(false)}>
                  مبلغ إجمالي
                </Button>
                <Button type="button" size="sm" variant={byDenomination ? "default" : "outline"} onClick={() => setByDenomination(true)}>
                  {t("cashier.shifts.denominations", "عدّ الفئات")}
                </Button>
              </div>
              {byDenomination ? (
                <DenominationCount counts={denomCounts} onChange={setDenomCounts} />
              ) : (
                <label className="grid gap-1">
                  <span className="font-semibold">النقدية الفعلية في الدرج (عدّها بإيدك)</span>
                  <Input inputMode="decimal" dir="ltr" value={counted} onChange={(e) => setCounted(e.target.value)} placeholder="0.00" aria-label="النقدية الفعلية" />
                </label>
              )}
              <div className="grid gap-1.5 rounded-lg bg-[hsl(var(--surface))] p-2.5">
                <span className="font-semibold">{t("cashier.shifts.nextFloat", "عهدة اليوم التالي (تبقى بالدرج)")}</span>
                <div className="flex gap-2">
                  <Input
                    inputMode="decimal"
                    dir="ltr"
                    className="num"
                    value={nextFloat}
                    onChange={(e) => setNextFloat(e.target.value)}
                    placeholder="اختياري"
                    aria-label={t("cashier.shifts.nextFloat", "عهدة اليوم التالي (تبقى بالدرج)")}
                  />
                  <select
                    value={depositDestination}
                    onChange={(e) => setDepositDestination(e.target.value)}
                    aria-label={t("cashier.shifts.depositTo", "وجهة الترحيل")}
                    className="h-9 rounded-md border border-input bg-background px-2 text-xs"
                  >
                    <option value="safe">{t("cashier.shifts.dest.safe", "الخزنة")}</option>
                    <option value="bank">{t("cashier.shifts.dest.bank", "البنك")}</option>
                    <option value="owner">{t("cashier.shifts.dest.owner", "المالك")}</option>
                  </select>
                </div>
                {depositMinor !== null && !allocationBad ? (
                  <p className="num text-[11px] text-muted-foreground">
                    {t("cashier.shifts.deposit", "المبلغ المُرحَّل")}: {fmtMoney(depositMinor / 100)} • {t("cashier.shifts.allocationHint", "العهدة + المُرحَّل = المعدود بالكامل.")}
                  </p>
                ) : null}
                {allocationBad ? (
                  <p role="alert" className="text-[11px] font-semibold text-destructive">
                    عهدة اليوم التالي لا يمكن أن تتجاوز المعدود.
                  </p>
                ) : null}
              </div>
              {gap !== null ? (
                <div className={`num flex justify-between font-bold ${gap === 0 ? "text-success" : "text-destructive"}`} data-testid="drawer-gap">
                  <span>{gap === 0 ? "الدرج مطابق" : gap < 0 ? "عجز" : "زيادة"}</span>
                  <span>{gap === 0 ? "" : fmtMoney(Math.abs(gap) / 100)}</span>
                </div>
              ) : null}
              {needsReason ? (
                <label className="grid gap-1">
                  <span className="font-semibold">سبب الفرق (مطلوب)</span>
                  <Textarea rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} aria-label="سبب الفرق" />
                </label>
              ) : null}
              {gap !== null && gap !== 0 && (rules?.threshold ?? 0) > 0 && Math.abs(gap) > Math.round(rules.threshold * 100) ? (
                <p className="text-[11px] leading-relaxed text-warning">الفرق أكبر من الحد المسموح ({fmtMoney(rules.threshold)}): الإغلاق يحتاج مديرًا بصلاحية الموافقة.</p>
              ) : null}
            </div>
          ) : null}
          {methods.length ? (
            <div className="grid gap-3 rounded-xl border border-border p-3 text-xs" data-testid="method-count">
              <p className="font-semibold">تسوية وسائل الدفع</p>
              {methods.map((m) => {
                const expectedM = byMethod[m] ?? null;
                const g = expectedM == null ? null : methodGapMinor(countedMethods[m], expectedM);
                return (
                  <div key={m} className="grid gap-1">
                    <div className="num flex justify-between py-0.5">
                      <span className="text-muted-foreground">{methodLabel(m)} — المتوقع</span>
                      <span>{expectedM == null ? "يظهر بعد الإغلاق" : fmtMoney(Number(expectedM))}</span>
                    </div>
                    <Input
                      inputMode="decimal"
                      dir="ltr"
                      value={countedMethods[m] ?? ""}
                      onChange={(e) => setCountedMethods((all) => ({ ...all, [m]: e.target.value }))}
                      placeholder={settleMethods ? "مطلوب" : "اختياري"}
                      aria-label={`المعدود ${methodLabel(m)}`}
                    />
                    {g !== null ? (
                      <div className={`num flex justify-between font-semibold ${g === 0 ? "text-success" : "text-destructive"}`}>
                        <span>{g === 0 ? "مطابق" : g < 0 ? "ناقص" : "زيادة"}</span>
                        <span>{g === 0 ? "" : fmtMoney(Math.abs(g) / 100)}</span>
                      </div>
                    ) : null}
                  </div>
                );
              })}
              {settleMethods ? (
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  عدّ كل وسيلة تم تحصيلها في الوردية: الإغلاق مرفوض لو وسيلة ناقصة.
                </p>
              ) : null}
              {methodGaps.length ? (
                <ul className="list-inside list-disc text-[11px] font-semibold text-destructive">
                  {methodGaps.map((t) => (
                    <li key={t}>{t}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
          {counts ? null : (
            <p className="text-[11px] leading-relaxed text-muted-foreground">
              الإغلاق يسجّل ما حدث في اليوم فقط. لا يُطلب عدّ الدرج ولا يُحسب عجز أو زيادة.
            </p>
          )}

          {heldCount > 0 ? (
            <div role="status" className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2.5 text-xs text-warning">
              <p className="font-semibold">
                {`تنبيه: ${heldInvoicesPhrase(heldCount)} على هذه الوردية.`}
              </p>
              <p className="mt-1 leading-relaxed">
                لن تُصفَّر عند الإغلاق: ستنتقل إلى الوردية التالية على نفس جهاز الكاشير ويمكن استكمالها هناك.
              </p>
              <Link
                to="/cashier/pos?held=1"
                className="mt-2 inline-flex h-8 items-center rounded-md border border-warning/40 rounded-2xl border border-border bg-card shadow-card px-3 text-xs font-bold text-warning hover:bg-warning/10"
              >
                مراجعة الفواتير المعلقة
              </Link>
            </div>
          ) : null}
          {error ? <p role="alert" className="text-xs font-semibold text-destructive">{error}</p> : null}
        </div>

        <DialogFooter className="gap-3">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            إلغاء
          </Button>
          <Button
            className="font-bold"
            disabled={!ready || pending || allocationBad || (counts && ((!blind && expected == null) || problems.length > 0)) || methodGaps.length > 0}
            onClick={() =>
              onSubmit(
                counts
                  ? {
                      counted: effectiveCounted,
                      expected,
                      reason,
                      countedMethods,
                      settle: settleMethods,
                      denominations: byDenomination ? denominationWire(denomCounts) : undefined,
                      nextFloat,
                      depositDestination,
                    }
                  : undefined,
              )
            }
          >
            {pending ? "جارٍ الإغلاق…" : "تأكيد إغلاق اليوم"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}