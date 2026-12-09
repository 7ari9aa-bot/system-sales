import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import LabelQtyInput from "@/cashier/components/labels/LabelQtyInput";
import { BTN_PRIMARY } from "@/cashier/components/labels/labelStyles";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { fmtInt } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";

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
      <DialogContent dir={dir} className="max-w-lg rounded-lg border-border bg-card p-4 text-foreground">
        <DialogHeader>
          <DialogTitle className="font-heading text-[15px] font-semibold">ملصقات كل متغير — {product.name}</DialogTitle>
          <DialogDescription className="num text-[12px] text-muted-foreground">
            عدد مختلف لكل لون ومقاس. الإجمالي {fmtInt(total)} ملصقًا.
          </DialogDescription>
        </DialogHeader>
        <div className="max-h-[50vh] overflow-y-auto scroll-slim">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-muted">
              <tr className="text-[11px] text-muted-foreground">
                <th className="px-2 py-2 text-start font-semibold">اللون / المقاس</th>
                <th className="px-2 py-2 text-center font-semibold">الرصيد</th>
                <th className="px-2 py-2 text-center font-semibold">الملصقات</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EFEBE2]">
              {product.variants.map((v) => (
                <tr key={v.id}>
                  <td className="px-2 py-1.5">
                    <span className="block text-[12px] font-semibold">{[v.color, v.size].filter(Boolean).join(" / ") || "مقاس موحد"}</span>
                    <span className="num block text-[11px] text-muted-foreground">{v.barcode || t("lbl.noBarcode", "بلا باركود")}</span>
                  </td>
                  <td className="num px-2 py-1.5 text-center">{fmtInt(v.stock ?? 0)}</td>
                  <td className="px-2 py-1.5">
                    <LabelQtyInput
                      value={counts[v.id] ?? 0}
                      label={t("lbl.variantQtyLabel", { name: product.name, color: v.color, size: v.size, _fallback: "عدد ملصقات {name} {color} {size}" })}
                      onChange={(value) => onChange(v.id, value)}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Button className={cn(BTN_PRIMARY, "min-h-10 justify-center")} onClick={() => onOpenChange(false)}>
          تم
        </Button>
      </DialogContent>
    </Dialog>
  );
}
