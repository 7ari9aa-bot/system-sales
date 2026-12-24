import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, CalendarClock, Download, PackageCheck, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import PurchaseFilters from "@/cashier/components/purchases/PurchaseFilters";
import purchaseColumns from "@/cashier/components/purchases/purchaseColumns";
import PurchaseFormDialog from "@/cashier/components/purchases/PurchaseFormDialog";
import PurchaseDetailsDialog from "@/cashier/components/purchases/PurchaseDetailsDialog";
import { BarcodeHandoffDialog, PurchaseDocumentDialog } from "@/cashier/components/purchases/PurchaseDocumentDialog";
import { CARD, ERROR_ALERT, WARN_ALERT, useDir, useStateLabels } from "@/cashier/components/purchases/purchaseUi";
import SupplierHistoryDialog from "@/cashier/components/suppliers/SupplierHistoryDialog";
import SupplierPaymentDialog from "@/cashier/components/suppliers/SupplierPaymentDialog";
import { useWorkingSession } from "@/cashier/api/useShifts";
import { mayPurchase, usePermissions } from "@/cashier/lib/usePermissions";
import { filterOrders, orderFromApi, purchasingErrorMessage } from "@/cashier/api/purchasingAdapter";
import { posApi } from "@/cashier/api/posApi";
import {
  useApprovePurchaseOrder, useCancelGoodsReceipt, useCancelPurchaseOrder, useCloseShortPurchaseOrder,
  useConfirmGoodsReceipt, useCreateGoodsReceipt, useCreatePurchaseOrder, useGoodsReceipts,
  usePaySupplier, usePayablesAging, usePostGoodsReceipt, usePurchaseOrder, usePurchaseOrders,
  usePurchasesSummary, usePurchasingCatalog, useReceivePurchaseOrder, useReverseSupplierPayment,
  useSendPurchaseOrder, useSupplier, useSupplierPayments, useSupplierReturns, useSuppliers,
  useUpdatePurchaseOrder,
} from "@/cashier/api/usePurchasing";
import { useWarehouses } from "@/cashier/api/useCatalogWrite";
import { shopToday } from "@/cashier/lib/period";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

// Warm ledger surface (no pure white, no dark hero): the table is the big
// surface and fills the remaining height; its own thin scrollbar appears
// only on overflow.
const TABLE_SURFACE =
  "ledger-rows overflow-hidden rounded-lg border border-border bg-surface-subtle !shadow-none [&_thead_tr]:bg-muted [&_thead_tr:hover]:bg-muted [&_tbody_tr]:border-b [&_tbody_tr]:border-border [&_tbody_tr:hover]:bg-surface";

/**
 * Purchases — the sole goods entry. Compact header (no hero), one filter
 * line, summary stated ONCE, table fills the height. Invoice and supplier
 * profiles are deep-linked (?invoice=<id> / ?supplier=<id>) and cross-link.
 */
export default function PurchasesPage() {
  const t = useOptionalT();
  const dir = useDir();
  const labels = useStateLabels();
  const todayIso = shopToday();
  const [searchParams, setSearchParams] = useSearchParams();
  const prefillProductId = searchParams.get("product") ?? "";
  const invoiceId = searchParams.get("invoice") ?? "";
  const supplierProfileId = searchParams.get("supplier") ?? "";

  const [term, setTerm] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [receipt, setReceipt] = useState("");
  const [payment, setPayment] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [paying, setPaying] = useState(null); // { supplierId, order }
  const [documentOrder, setDocumentOrder] = useState(null);
  const [barcodeOrder, setBarcodeOrder] = useState(null);
  const [reversing, setReversing] = useState(null);

  const access = usePermissions();
  const canWrite = mayPurchase(access, "write");
  const canPay = mayPurchase(access, "pay");

  const suppliers = useSuppliers();
  const names = useMemo(() => Object.fromEntries((suppliers.data ?? []).map((s) => [s.id, s.name])), [suppliers.data]);
  // Catalog is only for the entry form: fetch it when the form opens (or a
  // product prefill is coming), not on every read-only visit.
  const catalog = usePurchasingCatalog({ enabled: formOpen || Boolean(prefillProductId) });
  const orders = usePurchaseOrders({ suppliers: names });
  const warehouses = useWarehouses();
  const { data: working } = useWorkingSession();
  const sessionId = working?.status === "open" ? (working.session?.id ?? null) : null;

  const createOrder = useCreatePurchaseOrder();
  const approveOrder = useApprovePurchaseOrder();
  const updateOrder = useUpdatePurchaseOrder();
  const receiveOrder = useReceivePurchaseOrder();
  const cancelOrder = useCancelPurchaseOrder();
  const closeShort = useCloseShortPurchaseOrder();
  const sendOrder = useSendPurchaseOrder();
  const paySupplier = usePaySupplier();
  const reversePayment = useReverseSupplierPayment();
  const createReceipt = useCreateGoodsReceipt();
  const confirmReceipt = useConfirmGoodsReceipt();
  const postReceipt = usePostGoodsReceipt();
  const cancelReceipt = useCancelGoodsReceipt();

  const rows = useMemo(
    () => [...(orders.data ?? [])].sort((a, b) => String(b.date).localeCompare(String(a.date))),
    [orders.data],
  );
  const visible = filterOrders(rows, { term, supplierId, receipt, payment });
  // Header numbers are the SERVER ledger (summary + aging), never a
  // re-sum of the loaded/filtered list page.
  const summaryQuery = usePurchasesSummary();
  const summary = summaryQuery.data;
  const agingQuery = usePayablesAging();
  const aging = agingQuery.data;
  const agingRows = aging
    ? [
        ["current", t("pur.agingCurrent", "حالي")], ["d1_30", "1–30"], ["d31_60", "31–60"],
        ["d61_90", "61–90"], ["d90plus", "+90"], ["noDueDate", t("pur.agingNoDue", "بلا استحقاق")],
      ].filter(([key]) => aging[key].count > 0)
    : [];
  const overdueDocs = (aging?.documents ?? []).filter((d) => (d.daysOverdue ?? 0) > 0);
  const dueSoonDocs = (aging?.documents ?? []).filter(
    (d) => d.dueDate && d.dueDate >= todayIso && (d.daysOverdue ?? 0) <= 0
      && d.dueDate <= new Date(Date.parse(`${todayIso}T00:00:00Z`) + 3 * 86_400_000).toISOString().slice(0, 10),
  );
  const sumDocs = (docs) => docs.reduce((acc, d) => acc + Number(d.balance), 0).toFixed(2);

  // Deep links fetch the ONE document/supplier: they must open even when
  // the row is not on the loaded list page.
  const deepOrder = usePurchaseOrder(invoiceId, { suppliers: names, enabled: Boolean(invoiceId) });
  const details = invoiceId
    ? (deepOrder.data ?? rows.find((o) => o.id === invoiceId) ?? null)
    : null;
  const deepSupplier = useSupplier(supplierProfileId, { enabled: Boolean(supplierProfileId) });
  const profileSupplier = supplierProfileId
    ? (deepSupplier.data ?? (suppliers.data ?? []).find((s) => s.id === supplierProfileId) ?? null)
    : null;
  const receipts = useGoodsReceipts(invoiceId || null, { enabled: Boolean(invoiceId) });
  const profileOpen = Boolean(invoiceId || supplierProfileId);
  const payments = useSupplierPayments({
    enabled: profileOpen,
    supplierId: supplierProfileId || "",
    purchaseOrderId: invoiceId || "",
  });
  const profileOrders = usePurchaseOrders({
    suppliers: names, supplierId: supplierProfileId, enabled: Boolean(supplierProfileId),
  });
  const returns = useSupplierReturns({
    suppliers: names, supplierId: supplierProfileId, enabled: Boolean(supplierProfileId),
  });

  useEffect(() => {
    if (prefillProductId && canWrite) setFormOpen(true);
    if (prefillProductId && !canWrite) {
      toast.error(t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل التوريدات."));
      setSearchParams({}, { replace: true });
    }
  }, [prefillProductId, canWrite]);

  const setParam = (key, value) => {
    const next = new URLSearchParams(searchParams);
    next.delete("invoice");
    next.delete("supplier");
    if (value) next.set(key, value);
    setSearchParams(next, { replace: false });
  };
  const refuseWrite = () => toast.error(t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل التوريدات."));
  const refusePay = () => toast.error(t("pur.readOnlyPay", "تسجيل الدفعات يتطلب صلاحية دفع الموردين من صاحب المحل — العرض فقط."));

  function submitOrder(payload) {
    if (!canWrite) return refuseWrite();
    if (editing) {
      updateOrder.mutate(
        { slot: `edit:${editing.id}`, id: editing.id, payload: (({ receive_now, ...rest }) => rest)(payload) },
        {
          onSuccess: (order) => {
            setFormOpen(false);
            setEditing(null);
            // An edit can auto-approve (approval not required / under
            // threshold): report the status the server returned.
            toast.success(order.status === "approved"
              ? t("pur.toastApproved", { number: order.number, _fallback: "حُفظ التعديل واعتُمد الطلب {number}" })
              : t("pur.toastEdited", { number: order.number, _fallback: "حُفظ تعديل المسودة {number}" }));
          },
        },
      );
      return;
    }
    createOrder.mutate(
      { slot: "create", payload },
      {
        onSuccess: (order) => {
          setFormOpen(false);
          if (prefillProductId) setSearchParams({}, { replace: true });
          toast.success(payload.receive_now
            ? t("pur.toastReceived", { number: order.number, amount: fmtMoney(order.grand_total ?? order.total), _fallback: "وصلت البضاعة: فاتورة التوريد {number} بقيمة {amount} دخلت المخزن" })
            : order.status === "approved"
              ? t("pur.toastApproved", { number: order.number, _fallback: "اعتُمد الطلب {number} وجاهز للإرسال" })
              : t("pur.toastDraft", { number: order.number, amount: fmtMoney(order.grand_total ?? order.total), _fallback: "حُفظت مسودة طلب {number} بقيمة {amount}" }));
          if (payload.receive_now) setBarcodeOrder(orderFromApi(order, { suppliers: names }));
        },
      },
    );
  }

  const partialBusy = createReceipt.isPending || confirmReceipt.isPending || postReceipt.isPending || cancelReceipt.isPending;
  const partialError = [createReceipt.error, confirmReceipt.error, postReceipt.error, cancelReceipt.error].find(Boolean);
  const actionError = [receiveOrder.error, cancelOrder.error, closeShort.error, approveOrder.error].find(Boolean);

  const [exporting, setExporting] = useState(false);
  async function exportPurchasesCsv() {
    // Server CSV with the same filters, every matching row — not the
    // loaded page re-exported client-side.
    const query = new URLSearchParams();
    if (supplierId) query.set("supplier_id", supplierId);
    if (receipt) query.set("status", receipt);
    if (term.trim()) query.set("search", term.trim());
    if (payment) query.set("payment", payment);
    setExporting(true);
    try {
      const csv = await posApi.exportPurchaseOrdersCsv(query.toString());
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "purchases.csv";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
      const count = Math.max(0, csv.trim().split("\n").length - 1);
      toast.success(t("pur.exported", { count: fmtInt(count), _fallback: "تم تصدير {count} فاتورة توريد" }));
    } catch (e) {
      toast.error(purchasingErrorMessage(e));
    } finally {
      setExporting(false);
    }
  }

  const columns = purchaseColumns({
    t, labels, todayIso,
    onDetails: (o) => setParam("invoice", o.id),
    onSupplier: (o) => setParam("supplier", o.supplierId),
  });
  const paySupplierRow = paying ? (suppliers.data ?? []).find((s) => s.id === paying.supplierId) : null;
  const partialLoad = suppliers.error ? t("pur.suppliersWord", "الموردين")
    : catalog.error && formOpen ? t("pur.catalogWord", "كتالوج الأصناف")
    : warehouses.error ? t("pur.warehousesWord", "المخازن") : null;

  return (
    <div dir={dir} className="flex h-full min-h-0 flex-col gap-2 bg-muted/40 p-2 text-foreground sm:p-3">
      {/* Compact header — no hero waste on a daily work page */}
      <header className="flex flex-wrap items-center gap-2">
        <div className="min-w-0 flex-1">
          <h1 className="font-heading text-lg font-bold leading-tight">{t("pur.title", "المشتريات")}</h1>
          <p className="truncate text-[12px] text-muted-foreground">{t("pur.subtitle", "مدخل البضاعة الوحيد: توريدات، مستحق للموردين، واستلام")}</p>
        </div>
        <Button variant="outline" className="h-10 bg-surface-subtle" disabled={exporting} onClick={exportPurchasesCsv}>
          <Download className="h-4 w-4" />{t("pur.exportCsv", "تصدير ملف CSV")}
        </Button>
        <Button className="h-10 font-bold" disabled={!canWrite}
          title={canWrite ? undefined : t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل التوريدات.")}
          data-testid={canWrite ? undefined : "purchase-create-readonly"}
          onClick={() => { createOrder.reset(); setEditing(null); setFormOpen(true); }}>
          <Plus className="h-4 w-4" />{t("pur.new", "تسجيل توريد جديد")}
        </Button>
      </header>

      {partialLoad && (
        <div role="alert" className={WARN_ALERT}>
          {t("pur.loadPartial", { what: partialLoad, _fallback: "تعذّر تحميل {what} — تسجيل توريد جديد قد يفتح ناقصًا." })}
        </div>
      )}
      {orders.error && (
        <div role="alert" className={`flex items-center justify-between gap-2 ${ERROR_ALERT}`}>
          <span>{t("pur.loadError", "تعذّر تحميل الفواتير")}: {purchasingErrorMessage(orders.error)}</span>
          <Button variant="outline" className="h-8" onClick={() => orders.refetch()}>{t("pur.retry", "إعادة المحاولة")}</Button>
        </div>
      )}

      {invoiceId && !details && !deepOrder.isLoading && (deepOrder.isError || !orders.isLoading) && (
        <div role="alert" className={WARN_ALERT}>{t("pur.emptyFilteredTitle", "لا توجد فواتير مطابقة")}: {invoiceId}</div>
      )}
      <PurchaseFilters
        term={term} onTerm={setTerm}
        supplierId={supplierId} onSupplier={(v) => setSupplierId(v === "all" ? "" : v)}
        receipt={receipt} onReceipt={(v) => setReceipt(v === "all" ? "" : v)}
        payment={payment} onPayment={(v) => setPayment(v === "all" ? "" : v)}
        suppliers={suppliers.data ?? []}
        onReset={() => { setTerm(""); setSupplierId(""); setReceipt(""); setPayment(""); }}
      />

      {/* Summary ONCE: owed is the big number; alerts + aging ride the same strip */}
      <div className={`${CARD} scroll-slim flex items-center gap-4 overflow-x-auto px-3 py-2`}>
        <div className="shrink-0 rounded-md bg-primary-soft px-3 py-1">
          <p className="text-[11px] text-muted-foreground">{t("pur.due", "المستحق")}</p>
          <p className="num font-heading text-xl font-bold leading-tight">{summaryQuery.isLoading || !summary ? "…" : fmtMoney(summary.openPayable)}</p>
        </div>
        <div className="shrink-0">
          <p className="text-[11px] text-muted-foreground">{t("pur.totalReceived", "إجمالي المستلم")}</p>
          <p className="num text-sm font-bold">{summaryQuery.isLoading || !summary ? "…" : fmtMoney(summary.totalReceived)}</p>
          <p className="num text-[11px] text-muted-foreground">{fmtInt(summary?.piecesReceived ?? 0)} {t("pur.pieces", "قطعة")}</p>
        </div>
        <div className="shrink-0">
          <p className="text-[11px] text-muted-foreground">{t("pur.paid", "المدفوع")}</p>
          <p className="num text-sm font-bold text-success">{summaryQuery.isLoading || !summary ? "…" : fmtMoney(summary.paid)}</p>
          <p className="num text-[11px] text-muted-foreground">{t("pur.unpaidInvoices", { count: fmtInt(summary?.unpaidCount ?? 0), _fallback: "{count} لم تُسدَّد بالكامل" })}</p>
        </div>
        <div className="shrink-0">
          <p className="text-[11px] text-muted-foreground">{t("pur.invoices", "فاتورة")}</p>
          <p className="num text-sm font-bold">{fmtInt(summary?.invoicesTotal ?? 0)}</p>
        </div>
        {agingRows.length > 0 && (
          <div className="shrink-0 border-s border-border ps-4">
            <p className="text-[11px] text-muted-foreground">{t("pur.aging", "أعمار المستحق")}</p>
            <p className="num whitespace-nowrap text-[12px]">
              {agingRows.map(([key, label]) => `${label}: ${fmtMoney(aging[key].amount)}`).join(" • ")}
            </p>
          </div>
        )}
        <div className="ms-auto flex shrink-0 flex-col gap-0.5 text-[12px] font-semibold">
          {overdueDocs.length > 0 && (
            <span className="flex items-center gap-1 text-destructive">
              <AlertTriangle className="h-3.5 w-3.5" />
              {t("pur.overdueAlert", { count: fmtInt(overdueDocs.length), amount: fmtMoney(summary?.overdue ?? sumDocs(overdueDocs)), _fallback: "{count} فاتورة متأخرة الاستحقاق بقيمة {amount}" })}
            </span>
          )}
          {dueSoonDocs.length > 0 && (
            <span className="flex items-center gap-1">
              <CalendarClock className="h-3.5 w-3.5" />
              {t("pur.dueSoonAlert", { count: fmtInt(dueSoonDocs.length), amount: fmtMoney(sumDocs(dueSoonDocs)), _fallback: "{count} تستحق خلال ٣ أيام بقيمة {amount}" })}
            </span>
          )}
          {(summary?.partialPendingOrders ?? 0) > 0 && (
            <span className="flex items-center gap-1 text-muted-foreground">
              <PackageCheck className="h-3.5 w-3.5" />
              {t("pur.partialAlert", { count: fmtInt(summary.partialPendingOrders), _fallback: "{count} استلام جزئي بانتظار الباقي" })}
            </span>
          )}
        </div>
      </div>

      <DataTable
        className={TABLE_SURFACE}
        columns={columns}
        rows={visible}
        loading={orders.isLoading}
        loadingLabel={t("pur.loading", "جارٍ تحميل فواتير التوريد…")}
        emptyTitle={orders.error ? t("pur.loadError", "تعذّر تحميل الفواتير") : rows.length === 0 ? t("pur.emptyTitle", "لا توجد فواتير توريد بعد") : t("pur.emptyFilteredTitle", "لا توجد فواتير مطابقة")}
        emptyDescription={orders.error ? t("pur.retry", "إعادة المحاولة") : rows.length === 0 ? t("pur.emptyBody", "سجّل أول توريد ليدخل المخزن") : t("pur.emptyFilteredBody", "حاول تغيير المورد أو حالة الاستلام أو الدفع.")}
        emptyAction={!orders.error && rows.length === 0 && canWrite ? (
          <Button className="font-bold" onClick={() => { setEditing(null); setFormOpen(true); }}>
            <Plus className="h-4 w-4" />{t("pur.new", "تسجيل توريد جديد")}
          </Button>
        ) : null}
        onRowClick={(o) => setParam("invoice", o.id)}
        footerNote={`${fmtInt(visible.length)} ${t("pur.invoices", "فاتورة")}`}
      />

      <PurchaseFormDialog
        open={formOpen}
        onOpenChange={(next) => {
          setFormOpen(next);
          if (!next) {
            setEditing(null);
            if (prefillProductId) setSearchParams({}, { replace: true });
          }
        }}
        suppliers={suppliers.data ?? []}
        catalog={catalog.data ?? []}
        warehouses={warehouses.data ?? []}
        prefillProductId={prefillProductId}
        initial={editing}
        onSubmit={submitOrder}
        pending={createOrder.isPending || updateOrder.isPending}
        error={(editing ? updateOrder.error : createOrder.error)
          ? purchasingErrorMessage(editing ? updateOrder.error : createOrder.error) : null}
      />

      <PurchaseDetailsDialog
        open={Boolean(details)}
        onOpenChange={(open) => { if (!open) setParam("invoice", ""); }}
        order={details}
        canWrite={canWrite}
        canPay={canPay}
        todayIso={todayIso}
        busy={receiveOrder.isPending || cancelOrder.isPending || closeShort.isPending || approveOrder.isPending}
        error={actionError ? purchasingErrorMessage(actionError) : null}
        partialBusy={partialBusy}
        partialError={partialError ? purchasingErrorMessage(partialError) : null}
        receipts={receipts.data ?? []}
        receiptsState={{ loading: receipts.isLoading, error: receipts.error }}
        payments={payments.data ?? []}
        paymentsState={{ loading: profileOpen && payments.isLoading, error: payments.error }}
        onSupplier={(o) => setParam("supplier", o.supplierId)}
        onEdit={(o) => { setEditing(o); setFormOpen(true); }}
        onApprove={(o) => canWrite
          ? approveOrder.mutate({ slot: `approve:${o.id}`, id: o.id },
              { onSuccess: () => toast.success(t("pur.toastApproved", { number: o.number, _fallback: "اعتُمد الطلب {number} وجاهز للإرسال" })) })
          : refuseWrite()}
        onPrintSend={(o) => setDocumentOrder(o)}
        onBarcode={(o) => setBarcodeOrder(o)}
        onReversePayment={(p) => (canPay ? setReversing(p) : refusePay())}
        onReceive={(o) => canWrite
          ? receiveOrder.mutate({ slot: `receive:${o.id}`, id: o.id },
              { onSuccess: () => toast.success(t("pur.toastReceivedAll", { number: o.number, _fallback: "تم استلام البضاعة وتحديث المخزن ({number})" })) })
          : refuseWrite()}
        onCancel={(o) => canWrite
          ? cancelOrder.mutate({ slot: `cancel:${o.id}`, id: o.id },
              { onSuccess: () => { setParam("invoice", ""); toast.success(t("pur.toastCancelled", { number: o.number, _fallback: "تم إلغاء الفاتورة {number}" })); } })
          : refuseWrite()}
        onCloseShort={(o, reason) => !String(reason ?? "").trim()
          ? toast.error(t("pur.closeReason", "السبب"))
          : canWrite
          ? closeShort.mutate({ slot: `close-short:${o.id}`, id: o.id, payload: { reason: reason || undefined } },
              { onSuccess: () => toast.success(t("pur.toastClosedShort", { number: o.number, _fallback: "أُغلقت الفاتورة {number} على الناقص" })) })
          : refuseWrite()}
        onPartialDraft={(o, payload) => canWrite
          ? createReceipt.mutate({ slot: `gr-draft:${o.id}`, orderId: o.id, payload },
              { onSuccess: (r) => toast.success(t("pur.toastReceiptDraft", { number: r.number, _fallback: "حُفظت مسودة استلام {number}" })) })
          : refuseWrite()}
        onPartialConfirm={(o, payload) => canWrite
          ? confirmReceipt.mutate({ slot: `gr-confirm:${o.id}`, orderId: o.id, payload },
              { onSuccess: (r) => toast.success(t("pur.toastReceiptConfirmed", { number: r.number, _fallback: "تم تأكيد الاستلام {number}" })) })
          : refuseWrite()}
        onPostReceipt={(r) => canWrite
          ? postReceipt.mutate({ slot: `gr-post:${r.id}`, receiptId: r.id },
              { onSuccess: () => toast.success(t("pur.toastReceiptConfirmed", { number: r.number, _fallback: "تم تأكيد الاستلام {number}" })) })
          : refuseWrite()}
        onCancelReceipt={(r) => canWrite
          ? cancelReceipt.mutate({ slot: `gr-cancel:${r.id}`, receiptId: r.id },
              { onSuccess: () => toast.success(t("pur.toastReceiptCancelled", { number: r.number, _fallback: "أُلغيت مسودة الاستلام {number}" })) })
          : refuseWrite()}
        onPay={(o) => {
          if (!canPay) return refusePay();
          paySupplier.reset();
          setPaying({ supplierId: o.supplierId, order: o });
        }}
      />

      <SupplierHistoryDialog
        open={Boolean(profileSupplier)}
        onOpenChange={(open) => { if (!open) setParam("supplier", ""); }}
        supplier={profileSupplier}
        orders={profileOrders.data ?? rows}
        returns={returns.data ?? []}
        payments={payments.data ?? []}
        canWrite={canWrite}
        canPay={canPay}
        todayIso={todayIso}
        onInvoice={(o) => setParam("invoice", o.id)}
        onReversePayment={(p) => (canPay ? setReversing(p) : refusePay())}
        onPay={(supplier, order) => {
          if (!canPay) return refusePay();
          paySupplier.reset();
          setPaying({ supplierId: supplier.id, order });
        }}
      />

      <SupplierPaymentDialog
        open={Boolean(paying && paySupplierRow)}
        onOpenChange={(open) => !open && setPaying(null)}
        supplier={paySupplierRow}
        order={paying?.order ? (rows.find((o) => o.id === paying.order.id) ?? paying.order) : null}
        sessionId={sessionId}
        pending={paySupplier.isPending}
        error={paySupplier.error ? purchasingErrorMessage(paySupplier.error) : null}
        onSubmit={(payload) => {
          if (!canPay) return refusePay();
          paySupplier.mutate(
            { slot: `pay:${paying.order?.id ?? paying.supplierId}`, payload },
            { onSuccess: () => { setPaying(null); toast.success(t("pur.toastPaid", "تم تسجيل الدفعة")); } },
          );
        }}
      />

      <PurchaseDocumentDialog
        open={Boolean(documentOrder)}
        onOpenChange={(open) => !open && setDocumentOrder(null)}
        order={documentOrder ? (rows.find((o) => o.id === documentOrder.id) ?? documentOrder) : null}
        supplierPhone={(suppliers.data ?? []).find((s) => s.id === documentOrder?.supplierId)?.phone ?? ""}
        busy={sendOrder.isPending}
        canWrite={canWrite}
        onMarkSent={(o, channel = "manual") => canWrite
          ? sendOrder.mutate({ slot: `send:${o.id}:${channel}:${o.sentCount ?? 0}`, id: o.id, payload: { channel } },
              { onSuccess: () => toast.success(t("pur.toastSent", { number: o.number, _fallback: "عُلّم الطلب {number} كمُرسل" })) })
          : refuseWrite()}
      />

      <BarcodeHandoffDialog
        open={Boolean(barcodeOrder)}
        onOpenChange={(open) => !open && setBarcodeOrder(null)}
        canWrite={canWrite}
        order={barcodeOrder ? (rows.find((o) => o.id === barcodeOrder.id) ?? barcodeOrder) : null}
      />

      <ConfirmDialog
        open={Boolean(reversing)}
        onOpenChange={(open) => !open && setReversing(null)}
        title={t("pur.reverseTitle", { amount: reversing ? fmtMoney(reversing.amount) : "", _fallback: "عكس دفعة {amount}؟" })}
        description={t("pur.reverseBody", "تُسجَّل دفعة عكسية بنفس المبلغ ويعود المستحق كما كان.")}
        confirmLabel={t("pur.reversePayment", "عكس الدفعة")}
        tone="danger"
        onConfirm={() => {
          const p = reversing;
          setReversing(null);
          reversePayment.mutate(
            { slot: `reverse:${p.id}`, id: p.id, payload: sessionId && p.session_id ? { session_id: sessionId } : {} },
            {
              onSuccess: () => toast.success(t("pur.toastReversed", "عُكست الدفعة وعاد المستحق")),
              onError: (e) => toast.error(purchasingErrorMessage(e)),
            },
          );
        }}
      />
    </div>
  );
}
