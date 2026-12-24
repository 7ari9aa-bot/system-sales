import { useMemo, useState } from "react";
import { Image } from "@/cashier/components/ui/image";
import { Download, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import SupplierFilters from "@/cashier/components/suppliers/SupplierFilters";
import SupplierHistoryDialog from "@/cashier/components/suppliers/SupplierHistoryDialog";
import supplierColumns from "@/cashier/components/suppliers/supplierColumns";
import { BTN, BTN_PRIMARY, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { arabicCount, fmtDate, fmtInt, fmtMoney, SUPPLIER_STATUS } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { foldedIncludes } from "@/cashier/lib/searchText";



const EXPORT_COLUMNS = [
  { header: "المورد", key: "name" },
  { header: "التخصص", key: "company" },
  { header: "المسؤول", key: "agent" },
  { header: "الهاتف", key: "phone" },
  { header: "المدينة", key: "city" },
  { header: "عدد الأصناف", key: "items" },
  { header: "آخر توريد", value: (r) => fmtDate(r.lastDeal) },
  { header: "إجمالي التوريد", key: "total" },
  { header: "مرتجعات مخصومة", key: "credit" },
  // The backend balance is already net of accepted credit returns.
  { header: "المستحق", key: "balance" },
  { header: "الحالة", value: (r) => SUPPLIER_STATUS[r.status]?.label ?? "—" },
];

import SupplierFormDialog from "@/cashier/components/suppliers/SupplierFormDialog";
import SupplierPaymentDialog from "@/cashier/components/suppliers/SupplierPaymentDialog";
import { useCatalog } from "@/cashier/api/usePosSale";
import { sumMoney, toMinor } from "@/cashier/api/money";
import { purchasingErrorMessage, suppliersSummary } from "@/cashier/api/purchasingAdapter";
import { INVENTORY_WRITE, mayPurchase, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
import { shopToday } from "@/cashier/lib/period";
import { useNavigate } from "react-router-dom";
import { useOptionalT } from "@/lib/i18n";
import { useCreateSupplier, usePaySupplier, usePurchaseOrders, useSupplierPayments, useSupplierReturns, useSuppliers, useUpdateSupplier } from "@/cashier/api/usePurchasing";
const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/58b7350d6_generated_image.png";
const HERO_ALT = "أرفف قماش مطوي في مخزن البوتيك";
export default function SuppliersPage() {
  const t = useOptionalT();
  const { data: rows = [], isLoading, error: loadError, refetch } = useSuppliers();
  const names = useMemo(() => Object.fromEntries(rows.map((s) => [s.id, s.name])), [rows]);
  const [historySupplier, setHistorySupplier] = useState(null);
  // The history dialog is the only reader of catalog/orders/returns here:
  // loading all three for every visit made the page pay for a dialog nobody
  // opened (deep-audit D-15).
  const historyOpen = !!historySupplier;
  const catalog = useCatalog({ enabled: historyOpen });
  const variants = useMemo(() => Object.fromEntries((catalog.data ?? []).map((v) => [v.id, v])), [catalog.data]);
  const orders = usePurchaseOrders({ suppliers: names, variants, enabled: historyOpen });
  const returns = useSupplierReturns({ suppliers: names, variants, enabled: historyOpen });
  const payments = useSupplierPayments();
  const navigate = useNavigate();

  const createSupplier = useCreateSupplier();
  const updateSupplier = useUpdateSupplier();
  const paySupplier = usePaySupplier();

  const [term, setTerm] = useState("");
  const [city, setCity] = useState("");
  const [status, setStatus] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [paying, setPaying] = useState(null); // { supplier, order }

  const cities = useMemo(() => [...new Set(rows.map((s) => s.city).filter(Boolean))], [rows]);
  const visible = rows.filter((s) => {
    const needle = term.trim();
    if (needle && !(foldedIncludes(s.name, needle) || foldedIncludes(s.agent, needle) || foldedIncludes(s.phone, needle) || foldedIncludes(s.company, needle))) return false;
    if (city && s.city !== city) return false;
    if (status && s.status !== status) return false;
    return true;
  });

  const summary = suppliersSummary(rows);
  const lastDeal = rows.map((r) => r.lastDeal).filter(Boolean).sort().slice(-1)[0] ?? null;
  const shownTotal = sumMoney(visible.map((r) => r.total));
  const shownOwed = sumMoney(visible.filter((r) => toMinor(r.balance) > 0).map((r) => r.balance));
  function openAdd() {
    createSupplier.reset();
    updateSupplier.reset();
    setEditing(null);
    setFormOpen(true);
  }

  // المورد وسداد المورد بيتكتبوا على `inventory:write` في الخادم (purchasing/router.py).
  const access = usePermissions();
  const canWrite = mayWrite(access, INVENTORY_WRITE);
  const columns = supplierColumns({
    t,
    onHistory: setHistorySupplier,
    canWrite,
    onEdit: (supplier) => {
      createSupplier.reset();
      updateSupplier.reset();
      setEditing(supplier);
      setFormOpen(true);
    },
  });

  function submitSupplier(body) {
    if (!canWrite) {
      toast.error("اطلب من صاحب المحل يفتح لك صلاحية إضافة وتعديل الموردين.");
      return;
    }
    const done = () => {
      setFormOpen(false);
      toast.success(editing ? "تم حفظ بيانات المورد" : `تمت إضافة المورد ${body.name}`);
    };
    if (editing) updateSupplier.mutate({ id: editing.id, body }, { onSuccess: done });
    else createSupplier.mutate({ slot: "create-supplier", payload: body }, { onSuccess: done });
  }

  function submitPayment(payload) {
    if (!mayPurchase(access, "pay")) {
      toast.error("اطلب من صاحب المحل يفتح لك صلاحية سداد الموردين.");
      return;
    }
    paySupplier.mutate(
      { slot: `pay:${paying.supplier.id}:${paying.order?.id ?? "account"}`, payload },
      {
        onSuccess: () => {
          setPaying(null);
          toast.success("تم تسجيل الدفعة");
        },
      },
    );
  }

  const saveError = purchasingErrorMessage(editing ? updateSupplier.error : createSupplier.error);
  const supplierError = (editing ? updateSupplier.error : createSupplier.error) ? saveError : null;

  return (
    <LedgerPage
      hero={
        <PageHero
          image={HERO_IMAGE}
          imageAlt={HERO_ALT}
          title="جدول الموردين"
          description="التوريدات، آخر تعامل، والرصيد المستحق لكل مورد بعد خصم مرتجعاته المقبولة — محسوب من المستندات نفسها"
        >
          <Button
            className={BTN_PRIMARY}
            disabled={!canWrite}
            title={canWrite ? undefined : "اطلب من صاحب المحل يفتح لك صلاحية إضافة الموردين"}
            data-testid={canWrite ? undefined : "supplier-create-readonly"}
            onClick={openAdd}
          >
            <Plus className="h-4 w-4 shrink-0 !text-white" />
            <span className="!text-white font-semibold">إضافة مورد</span>
          </Button>
          <Button
            className={BTN}
            onClick={() => {
              exportCsv("الموردون.csv", EXPORT_COLUMNS, visible);
              toast.success(`تم تصدير ${arabicCount(visible.length, { zero: "لا موردين", one: "مورد واحد", two: "موردين", few: "موردين", many: "موردًا" })}`);
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">تصدير القائمة</span>
          </Button>
        </PageHero>
      }
    >
      {loadError ? (
        <div role="alert" className="mb-3 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>تعذّر تحميل الموردين: {purchasingErrorMessage(loadError)}</span>
          <Button variant="outline" onClick={() => refetch()}>إعادة المحاولة</Button>
        </div>
      ) : null}

      <SupplierFilters
        term={term}
        onTerm={setTerm}
        city={city}
        onCity={(value) => setCity(value === "all" ? "" : value)}
        status={status}
        onStatus={(value) => setStatus(value === "all" ? "" : value)}
        cities={cities}
        onReset={() => {
          setTerm("");
          setCity("");
          setStatus("");
        }}
      />

      <LedgerStats variant="strip"
        loading={isLoading}
        stats={[
          { label: t("sup.countAll", "عدد الموردين (الكل)"), value: fmtInt(summary.count), hint: arabicCount(summary.active, { zero: "لا موردين نشطين", one: "مورد نشط واحد", two: "موردان نشطان", few: "موردين نشطين", many: "موردًا نشطًا" }) },
          { label: t("sup.totalAll", "إجمالي التوريدات (الكل)"), value: fmtMoney(summary.total), hint: t("sup.totalHint", "قيمة الفواتير المستلمة — لا تتغير بالفلاتر") },
          {
            label: "إجمالي المستحق",
            value: fmtMoney(summary.owed),
            hint: toMinor(summary.inCredit) < 0 ? `بعد خصم المرتجعات • رصيد لصالح المحل ${fmtMoney(summary.inCredit)}` : "بعد خصم المرتجعات المقبولة",
            accent: true,
          },
          { label: "آخر توريد", value: lastDeal ? fmtDate(lastDeal) : "—", hint: "أحدث شحنة وصلت للمخزن" },
        ]}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={visible}
        pageSize={10}
        loading={isLoading}
        loadingLabel="جارٍ تحميل الموردين…"
        emptyTitle={loadError ? t("sup.loadError", "تعذّر تحميل الموردين") : rows.length === 0 ? "لا يوجد موردون بعد" : "لا يوجد موردون مطابقون"}
        emptyDescription={loadError ? "الأرقام غير معروضة لأن التحميل توقف — جرّب إعادة المحاولة أعلاه." : rows.length === 0 ? "اضغط «إضافة مورد» لتسجيل أول مورد." : "حاول تغيير المدينة أو الحالة أو كلمة البحث."}
        emptyAction={
          !loadError && rows.length === 0 && canWrite ? (
            <Button className={BTN_PRIMARY} onClick={openAdd}>
              <Plus className="h-4 w-4 shrink-0 !text-white" />
              <span className="!text-white font-semibold">إضافة مورد</span>
            </Button>
          ) : null
        }
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {arabicCount(visible.length, { zero: "لا موردين معروضين", one: "مورد واحد معروض", two: "موردان معروضان", few: "موردين معروضين", many: "موردًا معروضًا" })} • إجمالي التوريدات {fmtMoney(shownTotal)} • المستحق {fmtMoney(shownOwed)}
            </span>
          </div>
        }
      />


      <SupplierHistoryDialog
        open={!!historySupplier}
        onOpenChange={(open) => !open && setHistorySupplier(null)}
        supplier={historySupplier ? (rows.find((s) => s.id === historySupplier.id) ?? historySupplier) : null}
        canWrite={canWrite}
        canPay={mayPurchase(access, "pay")}
        todayIso={shopToday()}
        orders={orders.data ?? []}
        returns={returns.data ?? []}
        payments={historyOpen ? (payments.data ?? []) : []}
        onInvoice={(o) => navigate(`/cashier/purchases?invoice=${o.id}`)}
        onPay={(supplier, order) => {
          paySupplier.reset();
          setPaying({ supplier, order });
        }}
      />

      <SupplierFormDialog
        open={formOpen}
        onOpenChange={setFormOpen}
        supplier={editing}
        onSubmit={submitSupplier}
        pending={createSupplier.isPending || updateSupplier.isPending}
        error={supplierError}
      />

      <SupplierPaymentDialog
        open={!!paying}
        onOpenChange={(open) => !open && setPaying(null)}
        supplier={paying?.supplier ?? null}
        order={paying?.order ?? null}
        onSubmit={submitPayment}
        pending={paySupplier.isPending}
        error={paySupplier.error ? purchasingErrorMessage(paySupplier.error) : null}
      />
    </LedgerPage>
  );
}
