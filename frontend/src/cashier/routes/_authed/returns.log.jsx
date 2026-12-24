import { Link } from "react-router-dom";
import { Image } from "@/cashier/components/ui/image";
import { useState } from "react";
import { Download, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import ReturnLogFilters from "@/cashier/components/returns/ReturnLogFilters";
import returnLogColumns from "@/cashier/components/returns/returnLogColumns";
import ReturnDocumentDialog from "@/cashier/components/returns/ReturnDocumentDialog";
import { conditionLabel } from "@/cashier/api/returnPlan";
import { BTN, BTN_PRIMARY, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { useReturnsLog } from "@/cashier/api/usePosSale";
import { filterReturns, summarizeReturns } from "@/cashier/api/returnsLog";
import { fmtDateTime, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { useOptionalT } from "@/lib/i18n";


const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/7efdc1ae1_generated_image.png";

const exportColumns = (t) => [
  { header: t("cashier.returns.numberLabel", "رقم المرتجع"), key: "number" },
  { header: t("cashier.returns.log.colDate", "التاريخ"), value: (r) => fmtDateTime(r.date) },
  { header: t("cashier.returns.originalInvoice", "الفاتورة الأصلية"), key: "invoiceNumber" },
  { header: t("cashier.shared.customer", "العميل"), key: "customerName" },
  { header: t("cashier.shared.cashier", "الكاشير"), key: "cashier" },
  { header: t("cashier.returns.reason", "سبب الإرجاع"), key: "reason" },
  { header: t("cashier.returns.condition", "حالة القطع"), value: (r) => (r.conditions ?? []).map((c) => conditionLabel(c)).join("، ") },
  { header: t("cashier.returns.colQty", "الكمية"), key: "qty" },
  { header: t("cashier.returns.log.colValue", "القيمة"), key: "amount" },
];

export default function ReturnsLogPage() {
  const t = useOptionalT();
  const heroAlt = t("cashier.returns.log.heroAlt", "قطعة ملابس مرتجعة مع إيصال رد على منضدة المحل");
  const [term, setTerm] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const { data: all = [], isLoading, isError, refetch } = useReturnsLog();
  const statsUnknown = isLoading || isError;
  const rows = filterReturns(all, { term, from, to });
  const summary = summarizeReturns(rows);
  const [documentId, setDocumentId] = useState(null);
  const columns = returnLogColumns(t, (r) => setDocumentId(r.id));

  return (
    <LedgerPage
      hero={
        <PageHero image={HERO_IMAGE} imageAlt={heroAlt} title={t("cashier.returns.log.title", "سجل المرتجعات")} description={t("cashier.returns.log.description", "سجل كل عمليات الإرجاع ورد المبالغ — كل سطر مرتبط بفاتورة بيعه الأصلية")}>
          <Button
            className={BTN}
            onClick={() => {
              exportCsv(t("cashier.returns.log.exportFile", "سجل-المرتجعات.csv"), exportColumns(t), rows);
              toast.success(t("cashier.returns.log.exported", { n: rows.length, _fallback: "تم تصدير {n} عملية مرتجع" }));
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">{t("cashier.returns.log.export", "تصدير السجل")}</span>
          </Button>
          <Button asChild className={BTN_PRIMARY}>
            <Link to="/cashier/returns">
              <Plus className="h-4 w-4 shrink-0 !text-white" />
              <span className="!text-white font-semibold">{t("cashier.returns.title", "تسجيل مرتجع")}</span>
            </Link>
          </Button>
        </PageHero>
      }
    >
      <ReturnLogFilters
        term={term}
        onTerm={setTerm}
        from={from}
        onFrom={setFrom}
        to={to}
        onTo={setTo}
        onReset={() => {
          setTerm("");
          setFrom("");
          setTo("");
        }}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={rows}
        pageSize={10}
        minRows={10}
        loading={isLoading}
        loadingLabel={t("cashier.returns.log.loading", "جارٍ تحميل المرتجعات…")}
        emptyTitle={isError ? t("cashier.returns.log.loadFailed", "تعذّر تحميل المرتجعات") : all.length === 0 && !isLoading ? t("cashier.returns.log.noneYet", "لا توجد مرتجعات بعد") : t("cashier.returns.log.empty", "لا توجد عمليات مرتجع مطابقة")}
        emptyDescription={isError ? t("cashier.returns.log.loadFailedHint", "تحقق من الاتصال ثم أعد المحاولة.") : all.length === 0 && !isLoading ? t("cashier.returns.log.noneYetHint", "أول مرتجع تسجّله سيظهر هنا.") : t("cashier.returns.log.emptyHint", "حاول تغيير الفلتر أو البحث برقم آخر.")}
        emptyAction={isError ? <Button variant="outline" size="sm" onClick={() => refetch()}>{t("common.retry", "إعادة المحاولة")}</Button> : null}
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={heroAlt} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {t("cashier.returns.log.summary", { count: fmtInt(summary.count), amount: fmtMoney(summary.amount), qty: fmtInt(summary.qty), _fallback: "{count} عملية • إجمالي {amount} • {qty} قطعة" })}
            </span>
          </div>
        }
      />

      <LedgerStats
        stats={[
          { label: t("cashier.returns.log.count", "عدد المرتجعات"), value: statsUnknown ? "—" : fmtInt(summary.count), hint: t("cashier.returns.log.countHint", "حسب الفلتر الحالي"), accent: true },
          { label: t("cashier.returns.log.refundedTotal", "إجمالي المبالغ المردودة"), value: statsUnknown ? "—" : fmtMoney(summary.amount), hint: t("cashier.returns.log.refundedHint", "على طريقة الدفع الأصلية") },
          { label: t("cashier.returns.log.pieces", "القطع المرتجعة"), value: statsUnknown ? "—" : fmtInt(summary.qty), hint: t("cashier.returns.log.piecesHint", "من كل الورديات") },
        ]}
      />
      <ReturnDocumentDialog receiptId={documentId} onClose={() => setDocumentId(null)} />
    </LedgerPage>
  );
}