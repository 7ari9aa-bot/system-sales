import ReportTable from "@/cashier/components/reports/ReportTable";
import { CELL_MAIN, CELL_NUM } from "@/cashier/components/ui-kit/ledgerStyles";
import { summarizeValuation } from "@/cashier/api/inventoryValuation";
import { marginLabel } from "@/cashier/api/profitReport";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


// One margin format across reports: one decimal and the Arabic ٪, as in the profit report.
const margin = (m) => marginLabel(m);

// تقرير تقييم المخزون: قيمة الأرصدة الحالية بتكلفتها (متوسط متحرك) وبسعر بيعها، من نفس صفوف شاشة المخزون.
// التكلفة المجهولة لا تُحسب صفرًا: تظهر كعدد أصناف ناقصة، ويُحسب الهامش على الأصناف المعروفة التكلفة فقط.
export default function InventoryReportSection({ rows }) {
  const t = useOptionalT();
  const sum = summarizeValuation(rows);

  const columns = [
    { key: "category", header: localize(t, "cashier.reports.col.category", "التصنيف"), render: (r) => <span className={`${CELL_MAIN} font-semibold`}>{r.category}</span> },
    { key: "items", header: localize(t, "cashier.reports.col.itemCount", "عدد الأصناف"), align: "center", render: (r) => <span className={CELL_NUM}>{fmtInt(r.items)}</span> },
    { key: "variants", header: localize(t, "cashier.reports.col.colourSize", "لون / مقاس"), align: "center", render: (r) => <span className={CELL_NUM}>{fmtInt(r.variants)}</span> },
    { key: "pieces", header: localize(t, "cashier.reports.col.piecesAvailable", "القطع المتوفرة"), align: "center", render: (r) => <span className={CELL_NUM}>{fmtInt(r.pieces)}</span> },
    { key: "cost", header: localize(t, "cashier.reports.col.costValue", "قيمة التكلفة"), align: "end", render: (r) => <span className={`${CELL_NUM} text-muted-foreground`}>{fmtMoney(r.cost)}</span> },
    { key: "unknown", header: localize(t, "cashier.reports.col.unknownCost", "تكلفة مجهولة"), align: "center", render: (r) => <span className={`${CELL_NUM} ${r.unknownCost ? "font-semibold text-amber-600" : "text-muted-foreground"}`}>{r.unknownCost ? fmtInt(r.unknownCost) : "—"}</span> },
    { key: "retail", header: localize(t, "cashier.reports.col.retailValue", "قيمة البيع المتوقعة"), align: "end", render: (r) => <span className={`${CELL_NUM} font-semibold`}>{fmtMoney(r.retail)}</span> },
    { key: "margin", header: localize(t, "cashier.reports.col.margin", "هامش الربح"), align: "center", render: (r) => <span className={CELL_NUM}>{margin(r.margin)}</span> },
  ];

  const totals = {
    category: localize(t, "cashier.reports.total", "الإجمالي"),
    items: fmtInt(sum.items),
    variants: fmtInt(sum.variants),
    pieces: fmtInt(sum.pieces),
    cost: fmtMoney(sum.cost),
    unknown: sum.unknownCost ? fmtInt(sum.unknownCost) : "—",
    retail: fmtMoney(sum.retail),
    margin: margin(sum.margin),
  };

  const notes = [];
  if (sum.unknownCost) notes.push(localize(t, "cashier.reports.inventoryUnknownNote", "عدد الأصناف بلا تكلفة مسجّلة: {n}. لم تُحسب في قيمة التكلفة ولا في الهامش (تظهر التكلفة بعد أول فاتورة شراء).", { n: fmtInt(sum.unknownCost) }));
  if (sum.truncated) notes.push(localize(t, "cashier.reports.inventoryTruncatedNote", "عدد الأصناف وصل حد التحميل، فقد تكون الإجماليات ناقصة."));

  return (
    <ReportTable
      title={localize(t, "cashier.reports.inventoryTitle", "تقييم المخزون")}
      description={localize(t, "cashier.reports.inventoryDesc", "قيمة المخزون الحالي بالتكلفة وبسعر البيع، لحظة فتح التقرير")}
      columns={columns}
      rows={rows}
      totals={totals}
      footnote={notes.length ? notes.join(" ") : undefined}
    />
  );
}
