import { Search, X } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { useOptionalT } from "@/lib/i18n";
import { CARD } from "./purchaseUi";

const RECEIPT_STATES = ["draft", "sent", "partially_received", "received", "closed_short", "cancelled"];
const PAYMENT_STATES = ["unpaid", "partial", "paid"];

function Pick({ label, value, onChange, allLabel, options, className = "" }) {
  return (
    <Select value={value || "all"} onValueChange={onChange}>
      <SelectTrigger aria-label={label} className={`h-9 min-w-0 bg-surface text-[12px] ${className}`}>
        <SelectValue placeholder={allLabel} />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{allLabel}</SelectItem>
        {options.map(([key, text]) => (
          <SelectItem key={key} value={key}>
            {text}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

// One filter line, always visible: search widest, then supplier / receipt /
// payment (two separate facts), clear only when something is active.
export default function PurchaseFilters({ term, onTerm, supplierId, onSupplier, receipt, onReceipt, payment, onPayment, onReset, suppliers = [] }) {
  const t = useOptionalT();
  const active = Boolean(term || supplierId || receipt || payment);
  return (
    <div className={`${CARD} flex flex-wrap items-center gap-2 px-2.5 py-2`} role="search">
      <div className="relative min-w-[180px] flex-[2_1_220px]">
        <Search className="pointer-events-none absolute start-2 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={term}
          onChange={(e) => onTerm(e.target.value)}
          placeholder={t("pur.searchPh", "PO-2026-0001، شركة النيل...")}
          aria-label={t("pur.search", "بحث برقم الفاتورة أو المورد أو فاتورة المورد")}
          className="h-9 bg-surface ps-8 text-[12px]"
        />
      </div>
      <Pick label={t("pur.supplier", "المورد")} value={supplierId} onChange={onSupplier}
        allLabel={t("pur.allSuppliers", "كل الموردين")} options={suppliers.map((s) => [s.id, s.name])} className="flex-[1_1_150px]" />
      <Pick label={t("pur.receiptState", "حالة الاستلام")} value={receipt} onChange={onReceipt}
        allLabel={t("pur.allReceiptStates", "حالة الاستلام: الكل")} options={RECEIPT_STATES.map((s) => [s, t(`pur.receipt.${s}`, s)])} className="flex-[1_1_130px]" />
      <Pick label={t("pur.paymentState", "حالة الدفع")} value={payment} onChange={onPayment}
        allLabel={t("pur.allPaymentStates", "حالة الدفع: الكل")} options={PAYMENT_STATES.map((s) => [s, t(`pur.payment.${s}`, s)])} className="flex-[1_1_130px]" />
      {active && (
        <Button type="button" variant="ghost" className="h-9 shrink-0 px-2 text-[12px]" onClick={onReset}>
          <X className="h-3.5 w-3.5" />
          {t("pur.clearFilters", "مسح الفلاتر")}
        </Button>
      )}
    </div>
  );
}
