import { Button } from "@/cashier/components/ui/button";
import LabelQtyInput from "@/cashier/components/labels/LabelQtyInput";
import { TD, TH } from "@/cashier/components/labels/labelStyles";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";

// أعمدة جدول طباعة الملصقات: كل منتج سطر، وعدد الملصقات رقم قابل للتحرير داخل الخلية.
export default function labelColumns({ labelsOf, uniformQty, setProductQty, onDetail }) {
  return [
    {
      key: "name",
      header: "المنتج",
      headerClassName: TH,
      className: TD,
      render: (p) => (
        <span>
          <span className="block font-semibold">{p.name}</span>
          <span className="num mt-0.5 block text-[11px] text-muted-foreground">
            {p.sku} • {p.brand}
          </span>
        </span>
      ),
    },
    {
      key: "category",
      header: "التصنيف",
      headerClassName: TH,
      className: TD,
      render: (p) => <span className="num text-[12px]">{p.category}</span>,
    },
    {
      key: "variantsCount",
      header: "الألوان والمقاسات",
      headerClassName: TH,
      className: TD,
      align: "center",
      sortValue: (p) => p.variantsCount,
      render: (p) => (
        <span className="num text-[12px]">
          {fmtInt(p.colors.length)} لون • {fmtInt(p.sizes.length)} مقاس • {fmtInt(p.variantsCount)} متغير
        </span>
      ),
    },
    {
      key: "totalStock",
      header: "الرصيد",
      headerClassName: TH,
      className: TD,
      align: "center",
      render: (p) => <span className="num font-semibold">{fmtInt(p.totalStock)}</span>,
    },
    {
      key: "sellPrice",
      header: "سعر البيع",
      headerClassName: TH,
      className: TD,
      align: "end",
      render: (p) => <span className="num font-semibold">{fmtMoney(p.sellPrice)}</span>,
    },
    {
      key: "qty",
      header: "ملصقات لكل متغير",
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
              label={`عدد الملصقات لكل متغير — ${p.name}`}
              onChange={(value) => setProductQty(p, value)}
            />
            {p.variantsCount > 1 && onDetail && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="min-h-9 px-2 text-[11px] font-semibold text-primary"
                aria-label={`تفصيل ملصقات متغيرات ${p.name}`}
                onClick={() => onDetail(p)}
              >
                تفصيل لكل متغير
              </Button>
            )}
          </span>
        );
      },
    },
    {
      key: "labels",
      header: "إجمالي الملصقات",
      headerClassName: TH,
      className: TD,
      sortable: false,
      align: "center",
      render: (p) =>
        labelsOf(p) ? (
          <span className="num font-bold text-primary">{fmtInt(labelsOf(p))}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
    },
  ];
}