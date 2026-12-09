/**
 * Manager-PIN approval prompt (D15, settings round 2).
 *
 * Shown when a cashier tries an override-gated action (voiding an
 * invoice, passing the discount ceiling, approving a variance, working
 * another cashier's shift) and the backend refuses because they are not
 * a manager. A manager picks their own name and enters their PIN; a
 * correct PIN mints a 10-minute grant (kept in memory only) and the
 * caller retries the refused action once. A wrong PIN, a manager without
 * a PIN and a manager without the override permission are all refused
 * identically — the prompt shows one generic message on purpose, so it
 * never hints which half failed. Five wrong guesses lock the manager
 * for 15 minutes; the lockout message says so.
 */
import { useEffect, useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { managerPins } from "@/cashier/api/managerPins";
import { uiDir } from "@/cashier/lib/format";

export default function ManagerPinPrompt({ open, onOpenChange, onGranted, actionLabel }) {
  const [managers, setManagers] = useState([]);
  const [managerId, setManagerId] = useState("");
  const [pin, setPin] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return;
    setPin("");
    setError(null);
    let alive = true;
    managerPins
      .listManagers()
      .then((rows) => {
        if (!alive) return;
        const list = Array.isArray(rows) ? rows : [];
        setManagers(list);
        if (list.length === 1) setManagerId(list[0].user_id);
      })
      .catch((e) => alive && setError(e?.message || "تعذّر قراءة المديرين."));
    return () => {
      alive = false;
    };
  }, [open ]);

  async function submit(e) {
    e?.preventDefault?.();
    if (!managerId || pin.length < 4 || loading) return;
    setLoading(true);
    setError(null);
    try {
      await managerPins.verifyPin({ managerUserId: managerId, pin });
      onOpenChange(false);
      onGranted?.();
    } catch (err) {
      setError(err?.message || "الرقم السري غير صحيح.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={uiDir()} className="max-w-sm">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">موافقة مدير</DialogTitle>
          <DialogDescription>
            {actionLabel
              ? `هذا الإجراء يحتاج موافقة مدير: ${actionLabel}.`
              : "هذا الإجراء يحتاج موافقة مدير."}{" "}
            يختار المدير اسمه ويدخل رقمه السري؛ الموافقة صالحة عشر دقائق.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-[3px]">
          <label className="grid gap-1">
            <span className="text-xs font-semibold">المدير</span>
            <select
              value={managerId}
              onChange={(e) => setManagerId(e.target.value)}
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              aria-label="المدير"
            >
              <option value="">— اختر المدير —</option>
              {managers.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1">
            <span className="text-xs font-semibold">الرقم السري (٤–٨ أرقام)</span>
            <Input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
              maxLength={8}
              placeholder="••••"
              aria-label="الرقم السري"
            />
          </label>
          {error ? (
            <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700">
              {error}
            </p>
          ) : null}
          <DialogFooter className="gap-[3px]">
            <Button variant="outline" type="button" onClick={() => onOpenChange(false)} disabled={loading}>
              رجوع
            </Button>
            <Button type="submit" disabled={loading || !managerId || pin.length < 4}>
              {loading ? "جارٍ التحقق…" : "تأكيد بموافقة المدير"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
