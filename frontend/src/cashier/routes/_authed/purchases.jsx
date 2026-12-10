import { useMemo, useState } from "react";
import { Image } from "@/cashier/components/ui/image";
import { Download, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import PurchaseFilters from "@/cashier/components/purchases/PurchaseFilters";
import purchaseColumns from "@/cashier/components/purchases/purchaseColumns";
import PurchaseFormDialog from "@/cashier/components/purchases/PurchaseFormDialog";
import PurchaseDetailsDialog from "@/cashier/components/purchases/PurchaseDetailsDialog";
import SupplierPaymentDialog from "@/cashier/components/suppliers/SupplierPaymentDialog";
import { useWorkingSession } from "@/cashier/api/useShifts";
import { BTN, BTN_PRIMARY, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
import {
  PAYMENT_LABEL,
  RECEIPT_LABEL,
  filterOrders,
  purchasesSummary,
  purchasingErrorMessage,
} from "@/cashier/api/purchasingAdapter";
import {
  useCancelPurchaseOrder,
  useCreatePurchaseOrder,
  usePaySupplier,
  usePurchaseOrders,
  usePurchasingCatalog,
  useReceivePurchaseOrder,
  useSuppliers,
} from "@/cashier/api/usePurchasing";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { useOptionalT } from "@/lib/i18n";
const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/eb4cf191f_generated_image.png";
const HERO_ALT = "صناديق بضاعة جديدة تصل إلى مخزن البوتيك";


const EXPORT_COLUMNS = [
  { header: "رقم الفاتورة", key: "number" },
  { header: "التاريخ", value: (r) => fmtDate(r.date) },
  { header: "المورد", key: "supplierName" },
  { header: "عدد القطع", key: "pieces" },
  { header: "الإجمالي", key: "total" },
  { header: "المدفوع", key: "paid" },
  { header: "المستحق", key: "balance" },
  // Two separate facts: a cancelled or draft invoice must not look like a received one in Excel.
  { header: "الاستلام", value: (r) => RECEIPT_LABEL[r.receipt] ?? "—" },
  { header: "الدفع", value: (r) => (r.receipt === "received" ? (PAYMENT_LABEL[r.payment] ?? "—") : "—") },
];

export default function PurchasesPage() {
  const t = useOptionalT();
  const suppliers = useSuppliers();
  const names = useMemo(() => Object.fromEntries((suppliers.data ?? []).map((s) => [s.id, s.name])), [suppliers.data]);
  const catalog = usePurchasingCatalog();
  const variants = useMemo(() => Object.fromEntries((catalog.data ?? []).map((v) => [v.id, v])), [catalog.data]);
  const orders = usePurchaseOrders({ suppliers: names, variants });

  const createOrder = useCreatePurchaseOrder();
  const receiveOrder = useReceivePurchaseOrder();
  const cancelOrder = useCancelPurchaseOrder();
  const paySupplier = usePaySupplier();
  // The OPEN till, so a cash payment to a supplier can leave its drawer.
  const { data: working } = useWorkingSession();
  const sessionId = working?.status === "open" ? (working.session?.id ?? null) : null;

  const [term, setTerm] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [receipt, setReceipt] = useState("");
  const [payment, setPayment] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [detailsId, setDetailsId] = useState(null);
  const [paying, setPaying] = useState(null);

  const access = usePermissions();
  const canWrite = mayWrite(access, INVENTORY_WRITE);
  const writeTitle = canWrite ? undefined : t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل التوريدات");
  const rows = orders.data ?? [];
  const visible = filterOrders(rows, { term, supplierId, receipt, payment });
  const summary = purchasesSummary(visible);
  // Re-read from the list so the dialog shows the new balance right after a payment.
  const details = detailsId ? (rows.find((o) => o.id === detailsId) ?? null) : null;
  const columns = purchaseColumns({ t, onDetails: (o) => setDetailsId(o.id) });
  // تسجيل/استلام/إلغاء/سداد التوريد على inventory:write في الخادم.
  const refuseWrite = () => toast.error(t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل التوريدات."));
  const actionError = [receiveOrder.error, cancelOrder.error].find(Boolean);

  function submitOrder(payload) {
    if (!canWrite) return refuseWrite();
    // One intention = one key: a retry after a lost response replays instead of receiving the goods twice.
    createOrder.mutate(
      { slot: "create", payload },
      {
        onSuccess: (order) => {
          setFormOpen(false);
          toast.success(`تم تسجيل فاتورة التوريد ${order.number} بقيمة ${fmtMoney(order.total)}`);
        },
      },
    );
  }

  function receive(order) {
    if (!canWrite) return refuseWrite();
    receiveOrder.mutate(
      { slot: `receive:${order.id}`, id: order.id },
      { onSuccess: () => toast.success(`تم استلام البضاعة وتحديث المخزن (${order.number})`) },
    );
  }

  function cancel(order) {
    if (!canWrite) return refuseWrite();
    cancelOrder.mutate(
      { slot: `cancel:${order.id}`, id: order.id },
      {
        onSuccess: () => {
          setDetailsId(null);
          toast.success(`تم إلغاء الفاتورة ${order.number}`);
        },
      },
    );
  }

  function submitPayment(payload) {
    if (!canWrite) return refuseWrite();
    paySupplier.mutate(
      { slot: `pay:${paying.order.id}`, payload },
      {
        onSuccess: () => {
          setPaying(null);
          toast.success("تم تسجيل الدفعة");
        },
      },
    );
  }

  const paySupplierRow = paying ? (suppliers.data ?? []).find((s) => s.id === paying.order.supplierId) : null;

  // المشتريات بتتكتب على `inventory:write` في الخادم (purchasing/router.py):
  // الموظف اللي معاه قراءة بس ما يشوفش أزرار فلوس ومخزون تاخد 403 في الآخر (D-06).

  return (
    <LedgerPage
      hero={
        <PageHero
          image={HERO_IMAGE}
          imageAlt={HERO_ALT}
          title="جدول فواتير التوريد"
          description="البضاعة الداخلة للمحل: البنود والقطع، تكلفة كل فاتورة، وما سُدَّد وما تبقّى للموردين"
        >
          <Button
            className={BTN}
            onClick={() => {
              exportCsv("المشتريات.csv", EXPORT_COLUMNS, visible);
              toast.success(`تم تصدير ${visible.length} فاتورة توريد`);
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">{t("pur.exportCsv", "تصدير ملف CSV")}</span>
          </Button>
          <Button
            className={BTN_PRIMARY}
            disabled={!canWrite}
            title={writeTitle}
            data-testid={canWrite ? undefined : "purchase-create-readonly"}
            onClick={() => {
              createOrder.reset();
              setFormOpen(true);
            }}
          >
            <Plus className="h-4 w-4 shrink-0 !text-white" />
            <span className="!text-white font-semibold">تسجيل توريد جديد</span>
          </Button>
        </PageHero>
      }
    >
      {(suppliers.error || catalog.error) && (
        <div role="alert" className="mb-3 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
          تعذّر تحميل {suppliers.error ? "الموردين" : "كتالوج الأصناف"} — تسجيل توريد جديد قد يفتح ناقصًا. جرّب إعادة تحميل الصفحة.
        </div>
      )}
      {orders.error ? (
        <div role="alert" className="mb-3 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>تعذّر تحميل الفواتير: {purchasingErrorMessage(orders.error)}</span>
          <Button variant="outline" onClick={() => orders.refetch()}>إعادة المحاولة</Button>
        </div>
      ) : null}

      <PurchaseFilters
        term={term}
        onTerm={setTerm}
        supplierId={supplierId}
        onSupplier={(v) => setSupplierId(v === "all" ? "" : v)}
        receipt={receipt}
        onReceipt={(v) => setReceipt(v === "all" ? "" : v)}
        payment={payment}
        onPayment={(v) => setPayment(v === "all" ? "" : v)}
        suppliers={suppliers.data ?? []}
        onReset={() => {
          setTerm("");
          setSupplierId("");
          setReceipt("");
          setPayment("");
        }}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={visible}
        pageSize={10}
        loading={orders.isLoading}
        loadingLabel="جارٍ تحميل فواتير التوريد…"
        emptyTitle={orders.error ? "تعذّر تحميل الفواتير" : rows.length === 0 ? "لا توجد فواتير توريد بعد" : "لا توجد فواتير توريد مطابقة"}
        emptyDescription={orders.error ? "الأرقام مش معروضة عشان التحميل وقف — جرّب إعادة المحاولة فوق." : rows.length === 0 ? "سجّل أول توريد ليدخل المخزن ويُحتسب في تكلفة الأصناف." : "حاول تغيير المورد أو حالة الاستلام أو الدفع."}
        emptyAction={
          !orders.error && rows.length === 0 && canWrite ? (
          <Button
            className={BTN_PRIMARY}
            disabled={!canWrite}
            onClick={() => {
              createOrder.reset();
              setFormOpen(true);
            }}
          >
            <Plus />
            تسجيل توريد جديد
          </Button>
          ) : null
        }
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {fmtInt(visible.length)} فاتورة معروضة • إجمالي المستلم {fmtMoney(summary.total)} • المستحق {fmtMoney(summary.balance)}
            </span>
          </div>
        }
        footerNote={`${visible.length} فاتورة • إجمالي المستلم ${fmtMoney(summary.total)}`}
      />

      <LedgerStats
        loading={orders.isLoading}
        stats={[
          { label: t("pur.countShown", "عدد فواتير التوريد المعروضة"), value: fmtInt(summary.count), hint: `${fmtInt(summary.unpaidCount)} فاتورة مستلمة لم تُسدَّد بالكامل` },
          { label: t("pur.totalShown", "إجمالي المشتريات المعروضة"), value: fmtMoney(summary.total), hint: t("pur.piecesHint", { pieces: fmtInt(summary.pieces), _fallback: "{pieces} قطعة دخلت المحل — حسب الفلاتر الحالية" }) },
          { label: t("pur.paidShown", "المدفوع للموردين (المعروض)"), value: fmtMoney(summary.paid), hint: t("pur.paidHint", "إجمالي ما سُدَّد من الفواتير المستلمة المعروضة") },
          { label: t("pur.balanceShown", "المستحق على المحل (المعروض)"), value: fmtMoney(summary.balance), hint: t("pur.balanceHint", "أرصدة لم تُسدد بعد في النتائج المعروضة"), accent: true },
        ]}
      />

      <PurchaseFormDialog
        open={formOpen}
        onOpenChange={setFormOpen}
        suppliers={suppliers.data ?? []}
        catalog={catalog.data ?? []}
        onSubmit={submitOrder}
        pending={createOrder.isPending}
        error={createOrder.error ? purchasingErrorMessage(createOrder.error) : null}
      />

      <PurchaseDetailsDialog
        open={!!details}
        onOpenChange={(open) => {
          if (!open) {
            setDetailsId(null);
            receiveOrder.reset();
            cancelOrder.reset();
          }
        }}
        order={details}
        canWrite={canWrite}
        busy={receiveOrder.isPending || cancelOrder.isPending}
        error={actionError ? purchasingErrorMessage(actionError) : null}
        onReceive={receive}
        onCancel={cancel}
        onPay={(order) => {
          paySupplier.reset();
          setPaying({ order });
        }}
      />

      <SupplierPaymentDialog
        open={!!paying}
        onOpenChange={(open) => !open && setPaying(null)}
        supplier={paySupplierRow}
        order={paying ? (rows.find((o) => o.id === paying.order.id) ?? paying.order) : null}
        onSubmit={submitPayment}
        sessionId={sessionId}
        pending={paySupplier.isPending}
        error={paySupplier.error ? purchasingErrorMessage(paySupplier.error) : null}
      />
    </LedgerPage>
  );
}
