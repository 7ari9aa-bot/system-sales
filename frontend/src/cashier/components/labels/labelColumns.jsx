import { Button } from "@/cashier/components/ui/button";
import LabelQtyInput from "@/cashier/components/labels/LabelQtyInput";
import { TD } from "@/cashier/components/labels/labelStyles";

// White model page: header row is white with secondary text (the old
// dark ledger header TH would be near-white text on white here).
const TH = "h-auto py-2.5 text-[12px] font-semibold text-muted-foreground";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";

// أعمدة جدول طباعة الملصقات: كل منتج سطر، وعدد الملصقات رقم قابل للتحرير داخل الخلية.
export default function labelColumns({ labelsOf, uniformQty, setProductQty, onDetail, t = (k, f) => f }) {
  return [
    {
      key: "name",
      header: t("lbl.colProduct", "المنتج"),
      headerClassName: TH,
      className: TD,
      render: (p) => (
        <span>
          <span className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">{p.name}</span>
            {p.variants.some((v) => !v.barcode) && (
              <span className="num inline-flex h-[22px] items-center rounded-full bg-amber-100 px-2.5 text-[12px] font-semibold text-amber-800">
                {t("lbl.missingBadge", { count: fmtInt(p.variants.filter((v) => !v.barcode).length), _fallback: "{count} متغير بلا باركود" })}
              </span>
            )}
          </span>
          <span className="num mt-0.5 block text-[11px] text-muted-foreground">
            {p.sku} • {p.brand}
          </span>
        </span>
      ),
    },
    {
      key: "category",
      header: t("lbl.colCategory", "التصنيف"),
      headerClassName: TH,
      className: TD,
      render: (p) => <span className="num text-[12px]">{p.category}</span>,
    },
    {
      key: "variantsCount",
      header: t("lbl.colVariants", "الألوان والمقاسات"),
      headerClassName: TH,
      className: TD,
      align: "center",
      sortValue: (p) => p.variantsCount,
      render: (p) => (
        <span className="num text-[12px]">
          {t("lbl.variantSummary", { colors: fmtInt(p.colors.length), sizes: fmtInt(p.sizes.length), variants: fmtInt(p.variantsCount), _fallback: "{colors} لون • {sizes} مقاس • {variants} متغير" })}
        </span>
      ),
    },
    {
      key: "totalStock",
      header: t("lbl.colStock", "الرصيد"),
      headerClassName: TH,
      className: TD,
      align: "center",
      render: (p) => <span className="num font-semibold">{fmtInt(p.totalStock)}</span>,
    },
    {
      key: "sellPrice",
      header: t("lbl.colPrice", "سعر البيع"),
      headerClassName: TH,
      className: TD,
      align: "end",
      render: (p) => <span className="num font-semibold">{fmtMoney(p.sellPrice)}</span>,
    },
    {
      key: "qty",
      header: t("lbl.colQty", "ملصقات لكل متغير"),
      headerClassName: TH,
      className: TD,
      sortable: false,
      align: "center",
      render: (p) => {
        const uniform = uniformQty(p);
        return (
          <span className="flex flex-col items-center gap-1">
            <LabelQtyInput
              value={uniform}
              mixed={uniform === null}
              label={t("lbl.qtyLabel", { name: p.name, _fallback: "عدد الملصقات لكل متغير — {name}" })}
              onChange={(value) => setProductQty(p, value)}
            />
            {p.variantsCount > 1 && onDetail && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="min-h-9 px-2 text-[11px] font-semibold text-primary"
                aria-label={t("lbl.detailLabel", { name: p.name, _fallback: "تفصيل ملصقات متغيرات {name}" })}
                onClick={() => onDetail(p)}
              >
                {t("lbl.detail", "تفصيل لكل متغير")}
              </Button>
            )}
          </span>
        );
      },
    },
    {
      key: "labels",
      header: t("lbl.colTotal", "إجمالي الملصقات"),
      headerClassName: TH,
      className: TD,
      sortable: false,
      align: "center",
      render: (p) =>
        labelsOf(p) ? (
          <span className="num text-[14px] font-bold text-primary">{fmtInt(labelsOf(p))}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
  ];
}