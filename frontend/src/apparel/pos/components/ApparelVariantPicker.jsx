import React from "react";
import { Check } from "lucide-react";

/**
 * منتقي المقاس واللون السريع لقطاع الملابس (Apparel Variant Picker)
 * يتيح للكاشير اختيار المقاس واللون المطلوب للقطعة بلمسة واحدة
 */
export default function ApparelVariantPicker({
  variants = [],
  selectedVariant = null,
  onSelectVariant,
}) {
  if (!variants || variants.length === 0) {
    return <p className="text-xs text-muted-foreground">لا توجد مقاسات أو ألوان مسجلة لهذا المنتج</p>;
  }

  // تجميع المتغيرات حسب المقاس واللون
  return (
    <div className="space-y-3 p-3 bg-muted/20 rounded-lg border">
      <div className="text-xs font-semibold text-muted-foreground flex justify-between items-center">
        <span>اختر المقاس واللون المتاح:</span>
        {selectedVariant && (
          <span className="text-primary font-medium">
            المحدد: {selectedVariant.size || "بدون مقاس"} - {selectedVariant.color || "بدون لون"}
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2 max-h-56 overflow-y-auto p-1">
        {variants.map((v) => {
          const isSelected = selectedVariant?.id === v.id;
          const isOutOfStock = (v.stock_quantity ?? 0) <= 0;

          return (
            <button
              key={v.id}
              type="button"
              disabled={isOutOfStock}
              onClick={() => onSelectVariant(v)}
              className={`flex flex-col items-center justify-between p-2 rounded-md border text-xs transition-all relative ${
                isSelected
                  ? "border-primary bg-primary/10 text-primary font-bold shadow-sm"
                  : isOutOfStock
                  ? "border-muted-foreground/20 bg-muted/40 text-muted-foreground/50 cursor-not-allowed"
                  : "border-border hover:border-primary/50 bg-card hover:bg-accent"
              }`}
            >
              {isSelected && (
                <span className="absolute top-1 left-1 text-primary">
                  <Check className="w-3.5 h-3.5" />
                </span>
              )}

              <div className="flex items-center gap-1.5 w-full justify-center">
                {v.color_code && (
                  <span
                    className="w-3 h-3 rounded-full border border-black/20 shrink-0"
                    style={{ backgroundColor: v.color_code }}
                  />
                )}
                <span className="truncate">{v.color || "لون قياسي"}</span>
              </div>

              <div className="mt-1 font-semibold text-sm">
                {v.size || "مقاس موحد"}
              </div>

              <div className="mt-1 text-[11px] flex justify-between w-full text-muted-foreground">
                <span>{v.price ? `${v.price} ج.م` : ""}</span>
                <span className={isOutOfStock ? "text-destructive" : ""}>
                  {isOutOfStock ? "نفذ" : `باقي: ${v.stock_quantity}`}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
