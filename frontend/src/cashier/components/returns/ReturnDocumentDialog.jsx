import { useEffect, useState } from "react";
import { toast } from "sonner";
import ReceiptDialog from "@/cashier/components/pos/ReceiptDialog";
import { posApi } from "@/cashier/api/posApi";
import { receiptFromApi } from "@/cashier/api/receiptAdapter";
import { useOptionalT } from "@/lib/i18n";

/**
 * The return/exchange document: fetched from the server record (never screen state),
 * previewed for explicit print or email. Nothing is sent automatically — the customer
 * leaves with paper proof, including while a card reversal is still pending.
 */
export default function ReturnDocumentDialog({ receiptId, onClose }) {
  const t = useOptionalT();
  const [receipt, setReceipt] = useState(null);
  useEffect(() => {
    if (!receiptId) return undefined;
    let alive = true;
    posApi
      .receipt(receiptId)
      .then((detail) => {
        if (alive) setReceipt(receiptFromApi(detail));
      })
      .catch(() => {
        if (alive) {
          toast.error(t("cashier.returns.documentFailed", "تعذّر تحميل مستند العملية للطباعة"));
          onClose?.();
        }
      });
    return () => {
      alive = false;
    };
  }, [receiptId]);
  if (!receiptId || !receipt) return null;
  return (
    <ReceiptDialog
      open
      onOpenChange={(open) => {
        if (!open) {
          setReceipt(null);
          onClose?.();
        }
      }}
      receipt={receipt}
    />
  );
}
