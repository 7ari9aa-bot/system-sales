import { useMemo, useState } from "react";
import { Image } from "@/cashier/components/ui/image";
import { toast } from "sonner";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LabelFilters from "@/cashier/components/labels/LabelFilters";
import LabelPreviewDialog from "@/cashier/components/labels/LabelPreviewDialog";
import VariantQtyDialog from "@/cashier/components/labels/VariantQtyDialog";
import { foldedIncludes } from "@/cashier/lib/searchText";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import LabelsHero from "@/cashier/components/labels/LabelsHero";
import labelColumns from "@/cashier/components/labels/labelColumns";
import { LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { Button } from "@/cashier/components/ui/button";
import { useStock } from "@/cashier/api/useStock";
import { usePurchaseOrders, useSuppliers } from "@/cashier/api/usePurchasing";
import { clampLabelQty, countsFromOrder, labelProducts } from "@/cashier/api/labelsAdapter";
import { fmtInt } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

const TOOLBAR_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/165b465a1_generated_96ece487.jpg";

export default function LabelsPage() {
  const t = useOptionalT();
  const [term, setTerm] = useState("");
  const [category, setCategory] = useState("");
  const [counts, setCounts] = useState({});
  const [poNumber, setPoNumber] = useState("");
  const [previewOpen, setPreviewOpen] = useState(false);
  const [detailProduct, setDetailProduct] = useState(null);

  // Every active variant with its real barcode, price and stock. Search and category narrow it on screen.
  const stock = useStock({});
  const products = useMemo(() => labelProducts(stock.data ?? []), [stock.data]);
  const variantsById = useMemo(() => new Map(products.flatMap((p) => p.variants).map((v) => [v.id, v])), [products]);
  const categories = useMemo(() => [...new Set(products.map((p) => p.category).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ar")), [products]);

  const suppliers = useSuppliers();
  const supplierNames = useMemo(() => Object.fromEntries((suppliers.data ?? []).map((x) => [x.id, x.name])), [suppliers.data]);
  const variantInfo = useMemo(() => Object.fromEntries((stock.data ?? []).map((v) => [v.id, v])), [stock.data]);
  const orders = usePurchaseOrders({ suppliers: supplierNames, variants: variantInfo });
  const receivedOrders = (orders.data ?? []).filter((o) => o.receipt === "received");

  const filtered = products.filter((p) => {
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

  const selected = products.filter((p) => labelsOf(p) > 0);
  const variantsCount = selected.reduce((s, p) => s + p.variants.filter((v) => (counts[v.id] ?? 0) > 0).length, 0);
  const totalLabels = selected.reduce((s, p) => s + labelsOf(p), 0);

  const labelRows = selected.flatMap((p) =>
    p.variants
      .filter((v) => (counts[v.id] ?? 0) > 0)
      .map((v) => ({
        id: v.id,
        productName: p.name,
        color: v.color,
        size: v.size,
        barcode: v.barcode,
        sellPrice: p.sellPrice,
        qty: counts[v.id] ?? 0,
      })),
  );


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

  function fillFiltered(qty) {
    setCounts((prev) => {
      const next = { ...prev };
      filtered.forEach((p) =>
        p.variants.forEach((v) => {
          if (qty > 0) next[v.id] = qty;
          else delete next[v.id];
        }),
      );
      return next;
    });
  }

  // سحب الكميات اللي دخلت المحل من فاتورة توريد — لكل لون ومقاس على حدة.
  function fillFromPurchase(number) {
    const order = receivedOrders.find((o) => o.number === number);
    if (!order) return;
    const { counts: fromOrder, skipped, pieces } = countsFromOrder(order, variantsById);
    setCounts((prev) => ({ ...prev, ...fromOrder }));
    toast.success(`تم سحب ${fmtInt(pieces)} ملصقًا من الفاتورة ${order.number}`);
    if (skipped.length) toast.warning(`${fmtInt(skipped.length)} صنفًا في الفاتورة بلا باركود، فلم يُسحب له ملصق`);
  }

  function handlePurchaseOrder(value) {
    if (value === "none") {
      setPoNumber("");
      return;
    }
    setPoNumber(value);
    fillFromPurchase(value);
  }

  const columns = labelColumns({ labelsOf, uniformQty, setProductQty, onDetail: setDetailProduct });

  function setVariantQty(variantId, value) {
    const qty = clampLabelQty(value);
    setCounts((prev) => {
      const next = { ...prev };
      if (qty > 0) next[variantId] = qty;
      else delete next[variantId];
      return next;
    });
  }

  return (
    <LedgerPage hero={<LabelsHero totalLabels={totalLabels} onPreview={() => setPreviewOpen(true)} />}>
        {stock.error ? (
          <div role="alert" className="mb-3 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
            <span>تعذّر تحميل المنتجات.</span>
            <Button variant="outline" onClick={() => stock.refetch()}>إعادة المحاولة</Button>
          </div>
        ) : null}
        <LabelFilters
          term={term}
          onTerm={setTerm}
          category={category}
          onCategory={(value) => setCategory(value === "all" ? "" : value)}
          categories={categories}
          orders={receivedOrders}
          poNumber={poNumber}
          onPo={handlePurchaseOrder}
          onQuickFill={fillFiltered}
          filteredCount={filtered.length}
          onReset={() => {
            setTerm("");
            setCategory("");
            setPoNumber("");
            setCounts({});
          }}
        />

        {(suppliers.error || orders.error) && (
          <div role="alert" className="mb-3 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
            تعذّر تحميل {suppliers.error ? "الموردين" : "فواتير التوريد"} — السحب من فاتورة قد لا يظهر. جرّب إعادة تحميل الصفحة.
          </div>
        )}
        {products.length > 0 && (
        <LedgerStats variant="strip"
          loading={stock.isPending}
          stats={[
            { label: "منتجات متاحة", value: fmtInt(products.length), hint: "الأصناف النشطة في المخزون" },
            { label: "منتجات مختارة", value: fmtInt(selected.length), hint: poNumber || category || "كل التصنيفات" },
            { label: "متغيرات مشمولة", value: fmtInt(variantsCount), hint: "لون + مقاس لكل منتج" },
            { label: "إجمالي الملصقات", value: fmtInt(totalLabels), hint: "جاهزة للطباعة الآن", accent: true },
          ]}
        />
        )}

        <DataTable
          className={LEDGER}
          toolbarClassName={LEDGER_TOOLBAR}
          footerClassName={LEDGER_FOOTER}
          columns={columns}
          rows={filtered}
          pageSize={10}
          loading={stock.isPending}
          loadingLabel="جارٍ تحميل المنتجات…"
          emptyTitle={stock.error ? t("lbl.loadError", "تعذّر تحميل المنتجات") : products.length === 0 ? t("lbl.empty", "لا توجد منتجات بعد") : "لا توجد منتجات مطابقة"}
          emptyDescription={stock.error ? t("mov.retryHint", "جرّب إعادة المحاولة فوق.") : stock.isPending ? "" : products.length === 0 ? t("lbl.emptyBody", "أضف منتجات أولًا عشان تطبع ملصقاتها.") : "حاول تغيير التصنيف أو كلمة البحث."}
          toolbar={
            <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
              <Image src={TOOLBAR_IMAGE} alt="رف تيشيرتات مطوي بالمقاسات" className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
              <span>
                {fmtInt(filtered.length)} منتجًا معروضًا • {fmtInt(selected.length)} منتجًا مختارًا • {fmtInt(totalLabels)} ملصقًا في أمر الطباعة
              </span>
            </div>
          }
        />


        <LabelPreviewDialog open={previewOpen} onOpenChange={setPreviewOpen} rows={labelRows} />
        <VariantQtyDialog
          product={detailProduct ? (products.find((p) => p.id === detailProduct.id) ?? detailProduct) : null}
          counts={counts}
          onChange={setVariantQty}
          onOpenChange={(open) => !open && setDetailProduct(null)}
        />
    </LedgerPage>
  );
}