import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import LabelQtyInput from "@/cashier/components/labels/LabelQtyInput";
import { BTN_PRIMARY } from "@/cashier/components/labels/labelStyles";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { fmtInt } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

/**
 * Per-variant label quantities for one product (deep-audit D-22): the table
 * sets one uniform qty for every colour/size, but a shop reprinting only the
 * sold-out size needs each variant on its own. Counts already live per
 * variant in the page state — this is the missing editor for them.
 */
export default function VariantQtyDialog({ product, counts, onChange, onOpenChange }) {
  const dir = useOptionalLang() === "en" ? "ltr" : "rtl";
  const t = useOptionalT();
  if (!product) return null;
  const total = product.variants.reduce((s, v) => s + (counts[v.id] ?? 0), 0);
  return (
    <Dialog open={!!product} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="max-w-lg rounded-lg border-border rounded-2xl border border-border bg-card shadow-card p-4 text-foreground">
        <DialogHeader>
          <DialogTitle className="font-heading text-[15px] font-semibold">{t("lbl.variantTitle", { name: product.name, _fallback: "ملصقات كل متغير — {name}" })}</DialogTitle>
          <DialogDescription className="num text-[12px] text-muted-foreground">
            {t("lbl.variantSub", { total: fmtInt(total), _fallback: "عدد مختلف لكل لون ومقاس. الإجمالي {total} ملصقًا." })}
          </DialogDescription>
        </DialogHeader>
        <div className="overflow-auto scroll-slim" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-muted">
              <tr className="text-[11px] text-muted-foreground">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">{t("lbl.colColorSize", "اللون / المقاس")}</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">{t("lbl.colStock", "الرصيد")}</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">{t("lbl.colLabels", "الملصقات")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EFEBE2]">
              {product.variants.map((v, index) => (
                <tr key={v.id}>
                  <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-[#7A766C]">{index + 1}</td>
                  <td className="h-[34px] px-2.5 py-0">
                    <span className="block text-[12px] font-semibold">{[v.color, v.size].filter(Boolean).join(" / ") || t("lbl.oneSize", "مقاس موحد")}</span>
                    <span className="num block text-[11px] text-muted-foreground">{v.barcode || t("lbl.noBarcode", "بلا باركود")}</span>
                  </td>
                  <td className="num h-[34px] px-2.5 py-0 text-center">{fmtInt(v.stock ?? 0)}</td>
                  <td className="h-[34px] px-2.5 py-0">
                    <LabelQtyInput
                      value={counts[v.id] ?? 0}
                      label={t("lbl.variantQtyLabel", { name: product.name, color: v.color, size: v.size, _fallback: "عدد ملصقات {name} {color} {size}" })}
                      onChange={(value) => onChange(v.id, value)}
                    />
                  </td>
                </tr>
              ))}
              <TableFillerRows
                rowCount={product.variants.length}
                columns={3}
                ariaHidden
                rowClassName="text-[#7A766C]/70"
                cellClassName="h-[34px] px-2.5 py-0 text-center text-[13px]"
                numberCellClassName="num h-[34px] w-10 px-2.5 py-0 text-center text-xs"
              />
            </tbody>
          </table>
        </div>
        <Button className={cn(BTN_PRIMARY, "min-h-10 justify-center")} onClick={() => onOpenChange(false)}>
          {t("lbl.done", "تم")}
        </Button>
      </DialogContent>
    </Dialog>
  );
}
