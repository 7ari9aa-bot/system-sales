import { Link } from "react-router-dom";
import { useState } from "react";
import { ArrowLeftRight, Download } from "lucide-react";
import { toast } from "sonner";
import { useOptionalT } from "@/lib/i18n";
import { Button } from "@/cashier/components/ui/button";
import { Image } from "@/cashier/components/ui/image";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import MovementFilters from "@/cashier/components/inventory/MovementFilters";
import movementColumns from "@/cashier/components/inventory/movementColumns";
import { BTN, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { useAllMovements } from "@/cashier/api/useMovements";
import { movementTotals } from "@/cashier/api/movementsAdapter";
import { MOVEMENT_TYPES, arabicCount, fmtDateTime, fmtInt, localDay } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { foldedIncludes } from "@/cashier/lib/searchText";


const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/3dfcc7412_generated_image.png";
const HERO_ALT = "صناديق وملابس على رفوف المخزن مع سجل جرد";

const EXPORT_COLUMNS = [
  { header: "التاريخ", value: (m) => fmtDateTime(m.date) },
  { header: "المنتج", key: "productName" },
  { header: "اللون", key: "color" },
  { header: "المقاس", key: "size" },
  { header: "كود الصنف (SKU)", key: "sku" },
  { header: "نوع الحركة", value: (m) => MOVEMENT_TYPES[m.reason]?.label ?? m.label },
  { header: "داخل", key: "qtyIn" },
  { header: "خارج", key: "qtyOut" },
  { header: "الرصيد", key: "balance" },
  { header: "المستند", key: "doc" },
  { header: "الموظف", value: (m) => m.staff ?? "" },
];

export default function MovementsPage() {
  const t = useOptionalT();
  const [term, setTerm] = useState("");
  const [type, setType] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  // The type filter runs on the server and the hook walks the whole ledger page by page, so search,
  // dates, totals and the export all describe every movement the shop has, not the newest window.
  const { data: loaded = [], isPending, error: loadError, refetch } = useAllMovements({ reason: type });
  const rows = loaded.filter((m) => {
    const needle = term.trim();
    if (needle && !(foldedIncludes(m.productName, needle) || foldedIncludes(m.sku, needle) || foldedIncludes(m.doc, needle))) return false;
    const day = localDay(m.date);
    if (from && day < from) return false;
    if (to && day > to) return false;
    return true;
  });

  const totals = movementTotals(rows);

  const columns = movementColumns();

  return (
    <LedgerPage
      hero={
        <PageHero
          image={HERO_IMAGE}
          imageAlt={HERO_ALT}
          title="سجل حركة الأصناف والمخزون"
          description="سجل تفصيلي يوضح كل قطعة دخلت أو خرجت من المحل (بيع، توريد، مرتجع، تسوية جرد) مع بيان الرصيد المتبقي بعد الحركة ورقم المستند المسؤول."
        >
          <Button
            className={BTN}
            onClick={() => {
              exportCsv("حركة-الأصناف.csv", EXPORT_COLUMNS, rows);
              toast.success(`تم تصدير ${rows.length} حركة بنجاح`);
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">{t("pur.exportCsv", "تصدير CSV")}</span>
          </Button>
          <Button asChild className={BTN}>
            <Link to="/cashier/inventory">
              <ArrowLeftRight className="h-4 w-4 shrink-0 !text-foreground" />
              <span className="!text-foreground font-medium">العودة لشاشة المخزون</span>
            </Link>
          </Button>
        </PageHero>
      }
    >
      {loadError ? (
        <div role="alert" className="mb-3 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>تعذّر تحميل بيانات حركة الأصناف، يُرجى المحاولة مجدداً.</span>
          <Button variant="outline" onClick={() => refetch()}>إعادة المحاولة</Button>
        </div>
      ) : null}

      <MovementFilters
        term={term}
        onTerm={setTerm}
        type={type}
        onType={(value) => setType(value === "all" ? "" : value)}
        from={from}
        onFrom={setFrom}
        to={to}
        onTo={setTo}
        onReset={() => {
          setTerm("");
          setType("");
          setFrom("");
          setTo("");
        }}
      />

      <LedgerStats variant="strip"
        loading={isPending}
        stats={[
          { label: "عدد الحركات", value: fmtInt(rows.length), hint: `${fmtInt(totals.docs)} مستندًا مرتبطًا`, accent: true },
          { label: "إجمالي الداخل", value: fmtInt(totals.in), hint: "توريد ومرتجعات وتحويلات" },
          { label: "إجمالي الخارج", value: fmtInt(totals.out), hint: "بيع وتحويلات وتسويات" },
          { label: "صافي الحركة", value: fmtInt(totals.in - totals.out), hint: "الفرق بين الداخل والخارج" },
        ]}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={rows}
        pageSize={10}
        loading={isPending}
        loadingLabel="جارٍ تحميل الحركات…"
        emptyTitle={loadError ? t("mov.loadError", "تعذّر تحميل الحركات") : "لا توجد حركات مطابقة"}
        emptyDescription={loadError ? t("mov.retryHint", "جرّب إعادة المحاولة فوق.") : isPending ? "" : t("mov.emptyFilteredBody", "حاول تغيير كلمة البحث أو نوع الحركة أو نطاق التاريخ.")}
        emptyAction={
          <Button
            variant="outline"
            size="sm"
            className="min-h-9"
            onClick={() => {
              setTerm("");
              setType("");
              setFrom("");
              setTo("");
            }}
          >
            مسح الفلاتر
          </Button>
        }
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {arabicCount(rows.length, { zero: "لا حركات", one: "حركة واحدة", two: "حركتان", few: "حركات", many: "حركة" })} • داخل {fmtInt(totals.in)} • خارج {fmtInt(totals.out)} • صافي {arabicCount(totals.in - totals.out, { zero: "لا قطع", one: "قطعة واحدة", two: "قطعتان", few: "قطع", many: "قطعة" })}
            </span>
          </div>
        }
      />

    </LedgerPage>
  );
}