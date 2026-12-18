import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { currencySign } from "@/cashier/lib/format";

const FIELD = "num h-8 w-[84px] text-center font-bold";

// خصم الفاتورة: نسبة مئوية أو مبلغ ثابت بعملة المحل.
export default function PosInvoiceDiscounts({
  pct,
  onPctChange,
  amount,
  onAmountChange,
  maxDiscount = 100,
  disabled = false,
  note = "",
  couponCode = "",
  onCouponChange,
  offerNote = "",
}) {
  return (
    <div className="flex shrink-0 flex-col gap-1 rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-3 py-1.5">
      <span className="text-[11px] font-semibold text-muted-foreground">خصم الفاتورة</span>

      <div className="flex items-start gap-3">
        <div className="flex flex-col gap-0.5">
          <Label htmlFor="invoice-discount-pct" className="text-[11px] font-medium text-muted-foreground">
            خصم %
          </Label>
          <Input
            id="invoice-discount-pct"
            type="number"
            inputMode="decimal"
            min={0}
            max={maxDiscount}
            value={pct}
            disabled={disabled}
            onChange={(e) => onPctChange(e.target.value)}
            className={FIELD}
          />
        </div>

        <div className="flex flex-col gap-0.5">
          <Label htmlFor="invoice-discount-amount" className="text-[11px] font-medium text-muted-foreground">
            خصم عادي ({currencySign()})
          </Label>
          <Input
            id="invoice-discount-amount"
            type="number"
            inputMode="decimal"
            min={0}
            value={amount}
            disabled={disabled}
            onChange={(e) => onAmountChange(e.target.value)}
            className={FIELD}
          />
        </div>
      </div>
      {onCouponChange ? (
        <div className="mt-1 flex flex-col gap-0.5">
          <Label htmlFor="invoice-coupon-code" className="text-[11px] font-medium text-muted-foreground">
            رمز الخصم
          </Label>
          <Input
            id="invoice-coupon-code"
            type="text"
            autoComplete="off"
            maxLength={31}
            value={couponCode}
            disabled={disabled}
            onChange={(e) => onCouponChange(e.target.value)}
            placeholder="أدخل الرمز إن وُجد"
            className="num h-8 w-[180px] text-center font-bold uppercase"
          />
        </div>
      ) : null}
      {offerNote ? <p role="status" className="max-w-[210px] text-[11px] font-semibold text-emerald-700">{offerNote}</p> : null}
      {note ? <p role="status" className="max-w-[210px] text-[11px] font-semibold text-amber-700">{note}</p> : null}
    </div>
  );
}