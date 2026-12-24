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
import ExchangeLogFilters from "@/cashier/components/exchanges/ExchangeLogFilters";
import exchangeLogColumns from "@/cashier/components/exchanges/exchangeLogColumns";
import ReturnDocumentDialog from "@/cashier/components/returns/ReturnDocumentDialog";
import { BTN, BTN_PRIMARY, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { useExchangesLog } from "@/cashier/api/usePosSale";
import { filterExchanges, settlementOf, summarizeExchanges } from "@/cashier/api/exchangesLog";
import { arabicCount, fmtDateTime, fmtInt, fmtMoney, SETTLEMENT_TYPES } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { useT } from "@/lib/i18n";


const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/bb4a26da7_generated_image.png";
const HERO_ALT = "عمليتا استبدال ورد قطعتين ملابس على منضدة المحل";

const EXPORT_COLUMNS = [
  { header: "رقم الاستبدال", key: "number" },
  { header: "إيصال المرتجع", key: "returnReceiptNumber" },
  { header: "التاريخ", value: (r) => fmtDateTime(r.date) },
  { header: "الفاتورة الأصلية", key: "invoiceNumber" },
  { header: "العميل", key: "customerName" },
  { header: "الكاشير", key: "cashier" },
  { header: "الصنف المرتجع", key: "returnedItem" },
  { header: "الصنف البديل", key: "newItem" },
  { header: "قيمة المستبدل", key: "returnedValue" },
  { header: "قيمة البديل", key: "newValue" },
  { header: "الفرق", value: (r) => settlementOf(r).difference },
  { header: "التسوية", value: (r) => SETTLEMENT_TYPES[settlementOf(r).kind]?.label ?? "—" },
];

export default function ExchangesLogPage() {
  const t = useT();
  const [term, setTerm] = useState("");
  const [settlement, setSettlement] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [documentId, setDocumentId] = useState(null);

  const { data: all = [], isLoading, isError, refetch } = useExchangesLog();
  const rows = filterExchanges(all, { term, settlement, from, to });
  const summary = summarizeExchanges(rows);
  const statsUnknown = isLoading || isError;

  const columns = exchangeLogColumns((r) => setDocumentId(r.id));

  return (
    <LedgerPage
      hero={
        <PageHero image={HERO_IMAGE} imageAlt={HERO_ALT} title="سجل الاستبدال" description="سجل عمليات استبدال الأصناف مع فرق التحصيل أو الرد لكل عملية">
          <Button
            className={BTN}
            disabled={rows.length === 0 || statsUnknown}
            title={rows.length === 0 ? t("cashier.exchanges.log.exportEmpty", "لا توجد عمليات معروضة للتصدير") : undefined}
            onClick={() => {
              exportCsv("سجل-الاستبدال.csv", EXPORT_COLUMNS, rows);
              toast.success(t("cashier.exchanges.log.exported", { n: rows.length, _fallback: "تم تصدير {n} عملية استبدال (المعروضة بعد الفلاتر، من كل الورديات) كملف CSV" }));
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">تصدير السجل</span>
          </Button>
          <Button asChild className={BTN_PRIMARY}>
            <Link to="/cashier/exchanges">
              <Plus className="h-4 w-4 shrink-0 !text-white" />
              <span className="!text-white font-semibold">تسجيل استبدال</span>
            </Link>
          </Button>
        </PageHero>
      }
    >
      <ExchangeLogFilters
        term={term}
        onTerm={setTerm}
        settlement={settlement}
        onSettlement={(value) => setSettlement(value === "all" ? "" : value)}
        from={from}
        onFrom={setFrom}
        to={to}
        onTo={setTo}
        onReset={() => {
          setTerm("");
          setSettlement("");
          setFrom("");
          setTo("");
        }}
      />

      <DataTable
        className={LEDGER}
        tableClassName="min-w-[1120px]"
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={rows}
        pageSize={10}
        loading={isLoading}
        loadingLabel="جارٍ تحميل سجل الاستبدال…"
        emptyTitle={isError ? t("cashier.exchanges.log.loadFailed", "تعذّر تحميل سجل الاستبدال") : term || settlement ? t("cashier.exchanges.log.noneMatch", "لا توجد عمليات استبدال مطابقة لبحثك") : all.length === 0 && !isLoading ? t("cashier.exchanges.log.noneYet", "لا توجد عمليات استبدال بعد") : t("cashier.exchanges.log.noneMatch", "لا توجد عمليات استبدال مطابقة")}
        emptyDescription={isError ? t("cashier.exchanges.log.loadFailedHint", "تحقق من الاتصال ثم أعد المحاولة.") : term || settlement ? "جرّب كلمة بحث تانية أو امسح البحث والفلتر." : all.length === 0 && !isLoading ? t("cashier.exchanges.log.noneYetHint", "أول عملية استبدال تسجّلها ستظهر هنا.") : "حاول تغيير الفلتر أو البحث برقم آخر."}
        emptyAction={isError ? <Button variant="outline" size="sm" onClick={() => refetch()}>إعادة المحاولة</Button> : null}
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span className="flex flex-wrap items-center gap-x-1.5">
              {statsUnknown ? (
                <span>{isLoading ? "جارٍ تحميل العمليات…" : "تعذّر تحميل العمليات"}</span>
              ) : (
                <>
                  <span>{arabicCount(rows.length, { zero: "لا عمليات", one: "عملية واحدة", two: "عمليتان", few: "عمليات", many: "عملية" })}</span>
                  <span aria-hidden="true">•</span>
                  <span>تم تحصيل {fmtMoney(rows.reduce((s, r) => s + Math.max(0, settlementOf(r).difference), 0))}</span>
                  <span aria-hidden="true">•</span>
                  <span>تم رد {fmtMoney(rows.reduce((s, r) => s + Math.max(0, -settlementOf(r).difference), 0))}</span>
                </>
              )}
            </span>
          </div>
        }
      />

      <LedgerStats
        stats={[
          { label: "عدد عمليات الاستبدال", value: statsUnknown ? "—" : fmtInt(summary.count), hint: t("cashier.exchanges.log.countHint", "حسب الفلتر الحالي — من كل الورديات"), accent: true },
          { label: "قيمة الأصناف البديلة", value: statsUnknown ? "—" : fmtMoney(summary.newValue), hint: t("cashier.exchanges.log.newValueHint", "سعر بيع الأصناف المسلّمة") },
          { label: "صافي فروق التحصيل", value: statsUnknown ? "—" : fmtMoney(summary.net), hint: t("cashier.exchanges.log.netHint", "تحصيل فرق ناقص المبالغ المردودة") },
          { label: "عمليات بفارق صفر", value: statsUnknown ? "—" : fmtInt(summary.even), hint: t("cashier.exchanges.log.evenHint", "استبدال بدون تحصيل أو رد") },
        ]}
      />
      <ReturnDocumentDialog receiptId={documentId} onClose={() => setDocumentId(null)} />
    </LedgerPage>
  );
}