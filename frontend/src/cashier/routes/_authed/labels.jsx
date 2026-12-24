import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Printer } from "lucide-react";
import { toast } from "sonner";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LabelFilters from "@/cashier/components/labels/LabelFilters";
import LabelPreviewDialog from "@/cashier/components/labels/LabelPreviewDialog";
import VariantQtyDialog from "@/cashier/components/labels/VariantQtyDialog";
import { foldedIncludes } from "@/cashier/lib/searchText";
import labelColumns from "@/cashier/components/labels/labelColumns";
import { Button } from "@/cashier/components/ui/button";
import { Image } from "@/cashier/components/ui/image";
import { useStock } from "@/cashier/api/useStock";
import { useAssignMissingBarcodes, useBarcodeLabels, usePurchaseOrders, useSuppliers } from "@/cashier/api/usePurchasing";
import { purchasingErrorMessage } from "@/cashier/api/purchasingAdapter";
import { clampLabelQty, countsFromBarcodeLabels, labelProducts, labelRowsFromCounts } from "@/cashier/api/labelsAdapter";
import { PRODUCTS_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
import { usePersistedLabelChoices } from "@/cashier/lib/useBarcodeFormat";
import { fmtInt } from "@/cashier/lib/format";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

// Hero image shrunk/integrated in the header (HAMED: images stay, small).
const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/8ef8f131c_generated_b34f58af.jpg";
const ARRIVED = ["received", "partially_received", "closed_short"];

/**
 * Barcode printing, simplified (model: barcode-page/index.html).
 * One header, one control card (source + label choices), one table,
 * one footer total. Quantities from a purchase invoice come from the
 * server handoff — GOOD quantity received per variant, partial receipts
 * included — never the ordered quantity. Manual entry stays for reprints.
 */
export default function LabelsPage() {
  const t = useOptionalT();
  const dir = useOptionalLang() === "en" ? "ltr" : "rtl";
  const [searchParams] = useSearchParams();
  const deepPoId = searchParams.get("po") ?? "";
  const [source, setSource] = useState("invoice");
  const [term, setTerm] = useState("");
  const [category, setCategory] = useState("");
  const [counts, setCounts] = useState({});
  const [poId, setPoId] = useState(deepPoId);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [detailProduct, setDetailProduct] = useState(null);
  const choices = usePersistedLabelChoices(true);
  const access = usePermissions();
  const canAssign = mayWrite(access, PRODUCTS_WRITE);

  const stock = useStock({});
  const products = useMemo(() => labelProducts(stock.data ?? []), [stock.data]);
  // Arriving from the products page bulk bar (?products=id,id): those
  // products start with one label per variant; the merchant adjusts counts
  // here — quantities per label are this page's job, not the catalog's.
  const preselected = useRef(false);
  useEffect(() => {
    if (preselected.current || products.length === 0) return;
    const wanted = new Set((searchParams.get("products") ?? "").split(",").filter(Boolean));
    if (wanted.size === 0) return;
    preselected.current = true;
    setCounts((prev) => {
      const next = { ...prev };
      products
        .filter((p) => wanted.has(String(p.id)))
        .forEach((p) => p.variants.forEach((v) => { if (v.barcode) next[v.id] = next[v.id] ?? 1; }));
      return next;
    });
  }, [products, searchParams]);
  const categories = useMemo(
    () => [...new Set(products.map((p) => p.category).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ar")),
    [products],
  );

  const suppliers = useSuppliers();
  const supplierNames = useMemo(() => Object.fromEntries((suppliers.data ?? []).map((x) => [x.id, x.name])), [suppliers.data]);
  const variantInfo = useMemo(() => Object.fromEntries((stock.data ?? []).map((v) => [v.id, v])), [stock.data]);
  const orders = usePurchaseOrders({ suppliers: supplierNames, variants: variantInfo });
  const arrivedOrders = useMemo(
    () => (orders.data ?? []).filter((o) => ARRIVED.includes(o.receipt)),
    [orders.data],
  );
  const selectedOrder = arrivedOrders.find((o) => o.id === poId) ?? null;

  // Server handoff for the chosen invoice: copies = sound qty received.
  const handoff = useBarcodeLabels(poId, { enabled: source === "invoice" && Boolean(poId) });
  const assign = useAssignMissingBarcodes();
  const appliedFor = useRef("");
  useEffect(() => {
    if (source !== "invoice" || !poId || !handoff.data) return;
    const key = `${poId}:${handoff.dataUpdatedAt}`;
    if (appliedFor.current === key) return;
    appliedFor.current = key;
    const { counts: fromInvoice, pieces } = countsFromBarcodeLabels(handoff.data);
    setCounts(fromInvoice);
    if (pieces > 0) {
      toast.success(t("lbl.pulled", { count: fmtInt(pieces), _fallback: "تم سحب {count} ملصقًا من القطع السليمة المستلمة" }));
    }
  }, [source, poId, handoff.data, handoff.dataUpdatedAt, t]);

  const missingCount = source === "invoice" && handoff.data
    ? handoff.data.filter((r) => r.needsBarcode || !r.barcode).length
    : 0;

  const filtered = products.filter((p) => {
    if (source === "invoice" && poId) {
      const inInvoice = p.variants.some((v) => (counts[v.id] ?? 0) > 0)
        || (handoff.data ?? []).some((r) => r.productId === p.id);
      if (!inInvoice) return false;
    }
    const needle = term.trim();
    if (needle && !(foldedIncludes(p.name, needle) || foldedIncludes(p.sku, needle) || p.variants.some((v) => foldedIncludes(v.barcode, needle))))
      return false;
    if (category && p.category !== category) return false;
    return true;
  });

  const labelsOf = (p) => p.variants.reduce((s, v) => s + (counts[v.id] ?? 0), 0);
  const uniformQty = (p) => {
    const first = counts[p.variants[0]?.id] ?? 0;
    return p.variants.every((v) => (counts[v.id] ?? 0) === first) ? first : null;
  };
  const labelRows = useMemo(() => labelRowsFromCounts(products, counts), [products, counts]);
  const totalLabels = labelRows.reduce((s, r) => s + r.qty, 0);
  const variantsCount = labelRows.length;

  function setVariantQty(variantId, value) {
    const qty = clampLabelQty(value);
    setCounts((prev) => {
      const next = { ...prev };
      if (qty > 0) next[variantId] = qty;
      else delete next[variantId];
      return next;
    });
  }
  function setProductQty(product, value) {
    const qty = clampLabelQty(value);
    setCounts((prev) => {
      const next = { ...prev };
      product.variants.forEach((v) => {
        if (qty > 0) next[v.id] = qty;
        else delete next[v.id];
      });
      return next;
    });
  }

  const columns = labelColumns({ labelsOf, uniformQty, setProductQty, onDetail: setDetailProduct, t });
  const firstDay = !stock.isPending && products.length === 0;
  const printButton = (className) => (
    <Button className={className} disabled={!totalLabels} onClick={() => setPreviewOpen(true)}>
      <Printer className="h-4 w-4 shrink-0" />
      {t("lbl.previewPrint", { count: fmtInt(totalLabels), _fallback: "معاينة وطباعة {count} ملصق" })}
    </Button>
  );

  return (
    <div dir={dir} className="-m-4 flex h-[calc(100%+2rem)] min-h-0 flex-col gap-3 bg-white p-4 text-foreground [--background:0_0%_100%] [--foreground:215_25%_13%] [--card:0_0%_100%] [--card-foreground:215_25%_13%] [--muted:210_14%_96%] [--muted-foreground:210_9%_40%] [--border:210_14%_88%] [--primary:174_62%_26%] sm:-m-6 sm:h-[calc(100%+3rem)] sm:p-5 lg:-m-7 lg:h-[calc(100%+3.5rem)]">
      <header className="flex flex-wrap items-end gap-3">
        <Image src={HERO_IMAGE} alt="" className="h-11 w-16 shrink-0 overflow-hidden rounded-lg border border-border object-cover" />
        <div className="min-w-0">
          <h1 className="text-[20px] font-bold leading-7">{t("lbl.title", "طباعة الباركود")}</h1>
          <p className="text-[12px] leading-[18px] text-muted-foreground">
            {source === "invoice"
              ? t("lbl.basisInvoice", "من فاتورة توريد: ملصق لكل قطعة سليمة دخلت المحل — أو أدخل الأعداد يدويًا.")
              : t("lbl.basisManual", "يدوي: ابحث عن المنتج واكتب عدد الملصقات لكل متغير.")}
          </p>
        </div>
        <div className="ms-auto">{printButton("h-9 font-bold")}</div>
      </header>

      {stock.error ? (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>{t("lbl.loadError", "تعذّر تحميل المنتجات")}</span>
          <Button variant="outline" className="h-8" onClick={() => stock.refetch()}>{t("lbl.retry", "إعادة المحاولة")}</Button>
        </div>
      ) : null}
      {(suppliers.error || orders.error) && (
        <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
          {t("lbl.loadOrdersError", "تعذّر تحميل فواتير التوريد — السحب من فاتورة قد لا يظهر. جرّب إعادة تحميل الصفحة.")}
        </div>
      )}
      {handoff.error && source === "invoice" && poId ? (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>{purchasingErrorMessage(handoff.error)}</span>
          <Button variant="outline" className="h-8" onClick={() => handoff.refetch()}>{t("lbl.retry", "إعادة المحاولة")}</Button>
        </div>
      ) : null}
      {missingCount > 0 && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">
          <span className="num">
            {t("lbl.missingBanner", { count: fmtInt(missingCount), _fallback: "{count} صنف في الفاتورة بلا باركود — لن يُطبع له ملصق حتى يُسند له كود." })}
          </span>
          <Button
            variant="outline"
            className="ms-auto h-8 font-bold"
            disabled={!canAssign || assign.isPending}
            title={canAssign ? undefined : t("lbl.assignNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تعديل المنتجات.")}
            onClick={() => assign.mutate(
              { slot: `assign-barcodes:${poId}`, id: poId },
              {
                onSuccess: () => { appliedFor.current = ""; toast.success(t("lbl.assigned", "تم إسناد باركود للأصناف الناقصة")); },
                onError: (e) => toast.error(purchasingErrorMessage(e)),
              },
            )}
          >
            {assign.isPending ? t("lbl.assigning", "جارٍ الإسناد…") : t("lbl.assign", "إسناد باركود تلقائيًا")}
          </Button>
        </div>
      )}

      <LabelFilters
        source={source}
        onSource={setSource}
        orders={arrivedOrders}
        poId={poId}
        onPo={(value) => { appliedFor.current = ""; setPoId(value === "none" ? "" : value); }}
        term={term}
        onTerm={setTerm}
        category={category}
        onCategory={(value) => setCategory(value === "all" ? "" : value)}
        categories={categories}
        choices={choices}
      />

      <div className="min-h-0 flex-1">
        <DataTable
          className="h-full overflow-hidden rounded-xl border border-border bg-white shadow-none [&_thead_tr]:bg-white [&_tbody_tr:hover]:bg-[#f7fafa] [&_.scroll-slim]:!h-auto [&_.scroll-slim]:!flex-1"
          columns={columns}
          rows={filtered}
          loading={stock.isPending || (source === "invoice" && Boolean(poId) && handoff.isPending)}
          loadingLabel={t("lbl.loading", "جارٍ تحميل المنتجات…")}
          emptyTitle={stock.error
            ? t("lbl.loadError", "تعذّر تحميل المنتجات")
            : firstDay
              ? t("lbl.firstDayTitle", "أول مرة هنا؟ الملصقات تبدأ من الاستلام")
              : source === "invoice" && !poId
                ? t("lbl.pickInvoiceTitle", "اختر فاتورة توريد")
                : t("lbl.noMatch", "لا توجد منتجات مطابقة")}
          emptyDescription={stock.error
            ? t("lbl.retryHint", "جرّب إعادة المحاولة فوق.")
            : firstDay
              ? t("lbl.firstDayBody", "استلم فاتورة توريد وستظهر كمياتها السليمة هنا جاهزة للطباعة، أو أضف منتجاتك واطبع يدويًا.")
              : source === "invoice" && !poId
                ? t("lbl.pickInvoiceBody", "اختر فاتورة مستلمة كليًا أو جزئيًا وستُسحب كمياتها السليمة تلقائيًا.")
                : t("lbl.noMatchHint", "حاول تغيير التصنيف أو كلمة البحث.")}
        />
      </div>

      <footer className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-white px-4 py-2.5">
        <span className="text-sm text-muted-foreground">
          {t("lbl.total", "إجمالي الملصقات")}{" "}
          <b className="num text-[24px] font-bold leading-8 text-primary">{fmtInt(totalLabels)}</b>
        </span>
        <span className="num text-[12px] text-muted-foreground">
          {t("lbl.totalBasis", { variants: fmtInt(variantsCount), _fallback: "{variants} متغير مشمول" })}
          {selectedOrder && source === "invoice"
            ? ` • ${t("lbl.totalFromInvoice", { number: selectedOrder.number, _fallback: "الكميات من القطع السليمة المستلمة في {number}" })}`
            : ""}
        </span>
        <div className="ms-auto flex gap-2">
          <Button variant="outline" className="h-9 font-semibold" disabled={!totalLabels} onClick={() => setCounts({})}>
            {t("lbl.clear", "تفريغ الكميات")}
          </Button>
          {printButton("h-9 font-bold")}
        </div>
      </footer>

      <LabelPreviewDialog
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        rows={labelRows}
        choices={choices}
      />
      <VariantQtyDialog
        product={detailProduct ? (products.find((p) => p.id === detailProduct.id) ?? detailProduct) : null}
        counts={counts}
        onChange={setVariantQty}
        onOpenChange={(open) => !open && setDetailProduct(null)}
      />
    </div>
  );
}
