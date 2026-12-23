import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import { changeDue, remainingToPay } from "@/cashier/api/tenderPlan";
import { fmtMoney } from "@/cashier/lib/format";

const METHOD_LABEL = { cash: "نقدي", card: "بطاقة", transfer: "تحويل", bank_transfer: "تحويل بنكي", wallet: "محفظة" };
const label = (m) => METHOD_LABEL[m] ?? m;

/**
 * تحصيل فرق الاستبدال.
 *
 * A replacement that costs more is a sale of the difference: the customer hands over money now,
 * with the same tender rules as any sale on this till (the methods it accepts, a reference where
 * the shop demands one, split across methods when the profile allows more than one). Nothing here
 * touches the server; it only builds the lines the exchange request will carry.
 */
export default function ExchangeTender({ rules, due, lines, onChange }) {
  const left = remainingToPay(due, lines);
  const change = changeDue(lines);
  const unused = (rules?.methods ?? []).filter((m) => !lines.some((l) => l.method === m));
  const patch = (i, next) => onChange(lines.map((l, j) => (j === i ? { ...l, ...next } : l)));

  return (
    <div className="w-full space-y-4 rounded-lg border border-[color:var(--ds-warning)]/40 bg-[color:var(--ds-warning-soft)] p-2" aria-label="تحصيل فرق الاستبدال">
      <p className="text-[11px] font-bold text-[color:var(--ds-warning)]">
        المطلوب تحصيله من العميل: <span className="num">{fmtMoney(Number(due))}</span>
      </p>

      {lines.map((l, i) => (
        <div key={`${l.method}-${i}`} className="space-y-1 rounded-md border border-[color:var(--ds-warning)]/30 bg-card p-2">
          <div className="flex items-center gap-2">
            <span className="w-14 text-[12px] font-semibold">{label(l.method)}</span>
            <Input
              dir="ltr"
              inputMode="decimal"
              className="num h-8 flex-1"
              value={l.amount}
              aria-label={`مبلغ ${label(l.method)}`}
              onChange={(e) => patch(i, { amount: e.target.value })}
            />
            {lines.length > 1 ? (
              <Button
                type="button"
                variant="ghost"
                className="h-8 px-2 transition-colors active:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
                aria-label="حذف"
                onClick={() => onChange(lines.filter((_, j) => j !== i))}
              >
                ×
              </Button>
            ) : null}
          </div>
          {l.method === "cash" ? (
            <Input
              dir="ltr"
              inputMode="decimal"
              className="num h-8"
              placeholder="المبلغ المستلم (اختياري)"
              value={l.tendered}
              aria-label="المبلغ المستلم"
              onChange={(e) => patch(i, { tendered: e.target.value })}
            />
          ) : null}
          {(rules?.reference_required ?? []).includes(l.method) ? (
            <Input
              dir="ltr"
              className="h-8"
              placeholder="رقم المرجع"
              value={l.reference}
              aria-label="رقم المرجع"
              onChange={(e) => patch(i, { reference: e.target.value })}
            />
          ) : null}
        </div>
      ))}

      {unused.length ? (
        <div className="flex flex-wrap gap-2">
          {unused.map((m) => (
            <Button
              key={m}
              type="button"
              variant="outline"
              className="h-7 px-2 text-[11px] transition-colors active:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => onChange([...lines, { method: m, amount: left === "0.00" ? "" : left, tendered: "", reference: "" }])}
            >
              + {label(m)}
            </Button>
          ))}
        </div>
      ) : null}

      <div className="num flex items-center justify-between text-[11px] text-[color:var(--ds-warning)]">
        <span>المتبقي</span>
        <span className="font-bold">{left}</span>
      </div>
      {Number(change) > 0 ? (
        <div className="num flex items-center justify-between text-[11px] text-success">
          <span>الباقي للعميل</span>
          <span className="font-bold">{change}</span>
        </div>
      ) : null}
    </div>
  );
}
