import { useState } from "react";
import { useTenantUsers } from "@/cashier/api/useTenantUsers";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { useT } from "@/lib/i18n";
import { uiDir } from "@/cashier/lib/format";
import DenominationCount from "@/cashier/components/shifts/DenominationCount";
import { denominationTotalMinor, denominationWire, hasDenominationCount } from "@/cashier/api/denominations";

export default function ShiftHandoverDialog({
  open,
  onOpenChange,
  currentCashierId,
  expectedCash = null,
  drawerOn = false,
  pending = false,
  error = null,
  onConfirm,
}) {
  const t = useT();
  const { data: users = [], isLoading } = useTenantUsers();
  const [selectedUserId, setSelectedUserId] = useState("");
  const [counted, setCounted] = useState("");
  const [reason, setReason] = useState("");
  const [counts, setCounts] = useState({});
  const [byDenomination, setByDenomination] = useState(false);
  const countedMinor = byDenomination ? denominationTotalMinor(counts) : null;
  const effectiveCounted =
    byDenomination && hasDenominationCount(counts) && countedMinor !== null
      ? (countedMinor / 100).toFixed(2)
      : byDenomination
        ? ""
        : counted;
  // A drawer that takes payments cannot change hands uncounted: the shortage would belong to
  // whoever holds it last.
  const needsCount = drawerOn && effectiveCounted.trim() === "";

  const eligibleUsers = users.filter((u) => u.id !== currentCashierId);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!selectedUserId || needsCount) return;
    onConfirm({
      newCashierId: selectedUserId,
      countedCash: drawerOn ? effectiveCounted.trim() : undefined,
      denominations: drawerOn && byDenomination ? denominationWire(counts) : undefined,
      varianceReason: drawerOn ? reason.trim() : undefined,
    });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={uiDir()} className="max-w-md">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">{t("pos.handover.title")}</DialogTitle>
          <DialogDescription>
            {t("pos.handover.desc")}
          </DialogDescription>
        </DialogHeader>
        <form className="space-y-4" onSubmit={handleSubmit}>
          <div>
            <label className="block text-xs font-semibold mb-1 text-foreground">
              {t("pos.handover.newCashier")}
            </label>
            {isLoading ? (
              <p className="text-sm text-muted-foreground">جارٍ التحميل…</p>
            ) : (
              <select
                className="w-full h-10 px-3 rounded-md border border-border bg-card text-sm"
                value={selectedUserId}
                onChange={(e) => setSelectedUserId(e.target.value)}
                required
              >
                <option value="">{t("pos.handover.selectCashier")}</option>
                {eligibleUsers.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name} ({u.role || "staff"})
                  </option>
                ))}
              </select>
            )}
          </div>

          {drawerOn ? (
            <div className="space-y-4 rounded-lg border p-3 border-border">
              <p className="text-xs text-muted-foreground">
                {expectedCash == null
                  ? t("cashier.shifts.blindNote")
                  : <>{t("pos.handover.expected")}: <b className="num">{expectedCash}</b></>}
              </p>
              <div className="flex gap-2" role="tablist" aria-label="طريقة العدّ">
                <Button type="button" size="sm" variant={!byDenomination ? "default" : "outline"} onClick={() => setByDenomination(false)}>
                  مبلغ إجمالي
                </Button>
                <Button type="button" size="sm" variant={byDenomination ? "default" : "outline"} onClick={() => setByDenomination(true)}>
                  {t("cashier.shifts.denominations")}
                </Button>
              </div>
              {byDenomination ? <DenominationCount counts={counts} onChange={setCounts} /> : null}
              {byDenomination ? null : (
                <label className="block text-xs font-semibold text-foreground" htmlFor="handover-counted">
                  {t("pos.handover.counted")}
                </label>
              )}
              {byDenomination ? null : (
              <input
                id="handover-counted"
                dir="ltr"
                inputMode="decimal"
                className="num h-10 w-full rounded-md border border-border rounded-2xl border border-border bg-card shadow-card px-3 text-sm"
                value={counted}
                onChange={(e) => setCounted(e.target.value)}
                required
              />
              )}
              <label className="block text-xs font-semibold text-foreground" htmlFor="handover-reason">
                {t("pos.handover.reason")}
              </label>
              <input
                id="handover-reason"
                className="h-10 w-full rounded-md border border-border rounded-2xl border border-border bg-card shadow-card px-3 text-sm"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="مطلوب إن وُجد فرق"
              />
              {needsCount ? (
                <p className="text-[11px] font-semibold text-amber-700">{t("pos.handover.countFirst")}</p>
              ) : null}
            </div>
          ) : null}

          {error ? <p role="alert" className="text-xs font-semibold text-rose-600">{error}</p> : null}

          <div className="flex gap-3 pt-2">
            <Button type="button" variant="outline" className="flex-1" onClick={() => onOpenChange(false)} disabled={pending}>
              إلغاء
            </Button>
            <Button type="submit" className="flex-1 font-bold" disabled={pending || !selectedUserId || needsCount}>
              {pending ? "جارٍ التسليم…" : t("pos.handover.submit")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
