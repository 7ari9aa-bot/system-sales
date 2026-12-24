import { useMemo, useState } from "react";
import { Image } from "@/cashier/components/ui/image";
import { Download, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import SupplierReturnFilters from "@/cashier/components/supplier-returns/SupplierReturnFilters";
import SupplierReturnDialog from "@/cashier/components/supplier-returns/SupplierReturnDialog";
import supplierReturnColumns from "@/cashier/components/supplier-returns/supplierReturnColumns";
import { BTN, BTN_PRIMARY, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { sumMoney } from "@/cashier/api/money";
import {
  RETURN_STATUS_LABEL,
  SETTLEMENT_LABEL,
  buildReturnAcceptance,
  purchasingErrorMessage,
  returnsSummary,
} from "@/cashier/api/purchasingAdapter";
import { useWorkingSession } from "@/cashier/api/useShifts";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
import { foldedIncludes } from "@/cashier/lib/searchText";
import { useOptionalT } from "@/lib/i18n";
import {
  useAcceptSupplierReturn,
  useCreateSupplierReturn,
  usePurchaseOrders,
  usePurchasingCatalog,
  useRejectSupplierReturn,
  useSupplierReturns,
  useSuppliers,
} from "@/cashier/api/usePurchasing";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/933844b43_generated_image.png";
const HERO_ALT = "صندوق مرتجع مغلق على منضدة المخزن";


const EXPORT_COLUMNS = [
  { header: "رقم المرتجع", key: "number" },
  { header: "التاريخ", value: (r) => fmtDate(r.date) },
  { header: "المورد", key: "supplierName" },
  { header: "فاتورة التوريد", key: "poNumber" },
  { header: "الأصناف", value: (r) => r.items.map((i) => `${i.name} ${i.color} ${i.size} ×${i.qty}`.replace(/\s+/g, " ")).join(" ; ") },
  { header: "الكمية", key: "qty" },
  { header: "القيمة", key: "amount" },
  { header: "التسوية", value: (r) => SETTLEMENT_LABEL[r.settlement] ?? "—" },
  // A return under review or refused is not money: Excel must not sum it as such.
  { header: "قرار المورد", value: (r) => RETURN_STATUS_LABEL[r.status] ?? "—" },
];

export default function SupplierReturnsPage() {
  const t = useOptionalT();
  const suppliers = useSuppliers();
  const names = useMemo(() => Object.fromEntries((suppliers.data ?? []).map((s) => [s.id, s.name])), [suppliers.data]);
  const catalog = usePurchasingCatalog();
  const variants = useMemo(() => Object.fromEntries((catalog.data ?? []).map((v) => [v.id, v])), [catalog.data]);
  const orders = usePurchaseOrders({ suppliers: names, variants });
  const orderNumbers = useMemo(() => Object.fromEntries((orders.data ?? []).map((o) => [o.id, o.number])), [orders.data]);
  const returns = useSupplierReturns({ suppliers: names, variants, orders: orderNumbers });
  const create = useCreateSupplierReturn();
  const accept = useAcceptSupplierReturn();
  // A cash settlement comes back over the counter, so it goes into the OPEN drawer.
  const { data: working } = useWorkingSession();
  const sessionId = working?.status === "open" ? (working.session?.id ?? null) : null;
  const reject = useRejectSupplierReturn();

  const [term, setTerm] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [settlement, setSettlement] = useState("");
  const [status, setStatus] = useState("");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [confirming, setConfirming] = useState(null); // { ret, accepted }
  const access = usePermissions();
  const canWrite = mayWrite(access, INVENTORY_WRITE);
  const writeTitle = canWrite ? undefined : t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل مرتجعات الموردين");

  const records = returns.data ?? [];
  const rows = records.filter((r) => {
    const needle = term.trim();
    if (needle && !(foldedIncludes(r.number, needle) || foldedIncludes(r.supplierName, needle) || r.items.some((i) => foldedIncludes(i.name, needle)))) return false;
    if (supplierId && r.supplierId !== supplierId) return false;
    if (settlement && r.settlement !== settlement) return false;
    if (status && r.status !== status) return false;
    return true;
  });
  const summary = returnsSummary(records);
  const decision = accept.isPending ? accept.variables?.id : reject.isPending ? reject.variables?.id : null;
  const decisionError = [accept.error, reject.error].find(Boolean);

  function submit(payload) {
    if (!canWrite) { toast.error(t("sret.createNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل مرتجعات الموردين.")); return; }
    create.mutate(
      { slot: "create", payload },
      {
        onSuccess: (ret) => {
          setDialogOpen(false);
          toast.success(`تم تسجيل المرتجع ${ret.number}: البضاعة خرجت من المخزن وبانتظار قرار المورد`);
        },
      },
    );
  }

  function decide(ret, accepted) {
    if (!canWrite) { toast.error(t("sret.decisionNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية قبول أو رفض مرتجعات الموردين.")); return; }
    const slot = `${accepted ? "accept" : "reject"}:${ret.id}`;
    if (!accepted) {
      reject.mutate({ slot, id: ret.id }, { onSuccess: () => toast.success(`تم رفض المرتجع ${ret.number}: البضاعة رجعت للمخزن`) });
      return;
    }
    const body = buildReturnAcceptance(ret, { sessionId });
    if (!body.ok) {
      toast.error(body.error);
      return;
    }
    accept.mutate(
      { slot, id: ret.id, payload: body.payload },
      {
        onSuccess: () =>
          toast.success(
            ret.settlement === "cash"
              ? `تم قبول المرتجع ${ret.number} والفلوس دخلت درج الوردية`
              : `تم قبول المرتجع ${ret.number}: التسوية على حساب المورد`,
          ),
      },
    );
  }

  const columns = supplierReturnColumns({ t, onAccept: (r) => setConfirming({ ret: r, accepted: true }), onReject: (r) => setConfirming({ ret: r, accepted: false }), busyId: decision, canWrite });
  const shownAmount = sumMoney(rows.filter((r) => r.status === "accepted").map((r) => r.amount));
  const shownQty = rows.reduce((s, r) => s + r.qty, 0);

  return (
    <LedgerPage
      hero={
        <PageHero compact
          image={HERO_IMAGE}
          imageAlt={HERO_ALT}
          title="مرتجعات الموردين"
          description="البضاعة التي عادت إلى المورد تخرج من المخزن فوراً. والتسوية النقدية تدخل درج الوردية المفتوحة عند القبول، والآجلة تُسجَّل على حساب المورد."
        >
          <Button
            className={BTN}
            onClick={() => {
              exportCsv("مرتجعات-الموردين.csv", EXPORT_COLUMNS, rows);
              toast.success(`تم تصدير ${rows.length} مرتجعًا`);
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">{t("pur.exportCsv", "تصدير ملف CSV")}</span>
          </Button>
          <Button
            className={BTN_PRIMARY}
            disabled={!canWrite}
            title={writeTitle}
            data-testid={canWrite ? undefined : "supplier-return-create-readonly"}
            onClick={() => {
              create.reset();
              setDialogOpen(true);
            }}
          >
            <Plus className="h-4 w-4 shrink-0 !text-white" />
            <span className="!text-white font-semibold">تسجيل مرتجع للمورد</span>
          </Button>
        </PageHero>
      }
    >
      {returns.error ? (
        <div role="alert" className="mb-3 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>تعذّر تحميل المرتجعات: {purchasingErrorMessage(returns.error)}</span>
          <Button variant="outline" onClick={() => returns.refetch()}>
            إعادة المحاولة
          </Button>
        </div>
      ) : null}
      {decisionError ? (
        <div role="alert" className="mb-3 rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          {purchasingErrorMessage(decisionError)}
        </div>
      ) : null}

      <SupplierReturnFilters
        term={term}
        onTerm={setTerm}
        supplierId={supplierId}
        onSupplier={setSupplierId}
        settlement={settlement}
        onSettlement={setSettlement}
        status={status}
        onStatus={setStatus}
        suppliers={suppliers.data ?? []}
        onReset={() => {
          setTerm("");
          setSupplierId("");
          setSettlement("");
          setStatus("");
        }}
      />

      <LedgerStats variant="strip"
        loading={returns.isLoading}
        stats={[
          { label: t("sret.countAll", "عدد المرتجعات (الكل)"), value: fmtInt(summary.count), hint: t("sret.qtyHint", { qty: fmtInt(summary.qty), _fallback: "{qty} قطعة خرجت من المخزن — لا تتغير بالفلاتر" }) },
          { label: t("sret.creditAll", "خصم من الحساب (الكل)"), value: fmtMoney(summary.credit), hint: "مرتجعات المورد قبلها" },
          { label: t("sret.cashAll", "تسوية نقدية (الكل)"), value: fmtMoney(summary.cash), hint: "دخلت درج الوردية عند القبول واتخصمت من المستحق للمورد" },
          { label: t("sret.pendingAll", "بانتظار المورد (الكل)"), value: fmtInt(summary.review), hint: `قيمتها ${fmtMoney(summary.pendingAmount)} (ليست مالاً بعد)`, accent: true },
        ]}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={rows}
        pageSize={10}
        loading={returns.isLoading}
        loadingLabel="جارٍ تحميل مرتجعات الموردين…"
        emptyTitle={returns.error ? t("sret.loadError", "تعذّر تحميل المرتجعات") : records.length === 0 ? "لا توجد مرتجعات للموردين بعد" : "لا توجد مرتجعات مطابقة"}
        emptyDescription={returns.error ? "الأرقام غير معروضة لأن التحميل توقف — جرّب إعادة المحاولة أعلاه." : "سجّل مرتجعًا جديدًا، أو غيّر الفلاتر."}
        emptyAction={
          !returns.error && records.length === 0 && canWrite ? (
            <Button className={BTN_PRIMARY} onClick={() => setDialogOpen(true)}>
              <Plus />
              تسجيل مرتجع للمورد
            </Button>
          ) : null
        }
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {fmtInt(rows.length)} مرتجعًا معروضًا • مقبول بقيمة {fmtMoney(shownAmount)} • {fmtInt(shownQty)} قطعة
            </span>
          </div>
        }
      />


      <SupplierReturnDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        suppliers={(suppliers.data ?? []).filter((s) => s.status === "active")}
        orders={orders.data ?? []}
        catalog={catalog.data ?? []}
        onSubmit={submit}
        pending={create.isPending}
        error={create.error ? purchasingErrorMessage(create.error) : ""}
      />

      <ConfirmDialog
        open={!!confirming}
        onOpenChange={(next) => !next && setConfirming(null)}
        title={confirming?.accepted ? t("sret.confirmAcceptTitle", { number: confirming.ret.number, _fallback: "قبول المرتجع {number}؟" }) : t("sret.confirmRejectTitle", { number: confirming?.ret.number ?? "", _fallback: "رفض المرتجع {number}؟" })}
        description={
          confirming?.accepted
            ? confirming.ret.settlement === "cash"
              ? t("sret.confirmCashBody", { amount: fmtMoney(confirming.ret.amount), _fallback: "المورد قبل المرتجع والتسوية نقدية ({amount}): الفلوس هتدخل درج الوردية المفتوحة. القرار لا يمكن التراجع عنه." })
              : t("sret.confirmCreditBody", { amount: fmtMoney(confirming.ret.amount), _fallback: "المورد قبل المرتجع ({amount}): التسوية هتتسجل على حساب المورد. القرار لا يمكن التراجع عنه." })
            : t("sret.confirmRejectBody", "المورد رفض المرتجع: البضاعة هترجع للمخزن. القرار لا يمكن التراجع عنه.")
        }
        confirmLabel={confirming?.accepted ? "قبول المرتجع" : "رفض المرتجع"}
        tone={confirming?.accepted ? "primary" : "danger"}
        onConfirm={() => {
          const { ret, accepted } = confirming;
          setConfirming(null);
          decide(ret, accepted);
        }}
      />
    </LedgerPage>
  );
}
