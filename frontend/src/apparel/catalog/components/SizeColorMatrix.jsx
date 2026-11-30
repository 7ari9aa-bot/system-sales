import React from "react";
import { Check, Plus, Trash2 } from "lucide-react";

export default function SizeColorMatrix({
  availableSizes = ["XS", "S", "M", "L", "XL", "XXL", "3XL"],
  availableColors = [
    { name: "أسود", hex: "#111827" },
    { name: "أبيض", hex: "#FFFFFF" },
    { name: "كحلي", hex: "#1E3A8A" },
    { name: "رمادي", hex: "#6B7280" },
    { name: "زيتي", hex: "#365314" },
    { name: "بيج", hex: "#D4B996" },
    { name: "أحمر", hex: "#DC2626" },
  ],
  selectedSizes = [],
  setSelectedSizes,
  selectedColors = [],
  setSelectedColors,
  skuPrefix = "APP",
  basePrice = 0,
}) {
  const toggleSize = (size) => {
    if (selectedSizes.includes(size)) {
      setSelectedSizes(selectedSizes.filter((s) => s !== size));
    } else {
      setSelectedSizes([...selectedSizes, size]);
    }
  };

  const toggleColor = (colorName) => {
    if (selectedColors.includes(colorName)) {
      setSelectedColors(selectedColors.filter((c) => c !== colorName));
    } else {
      setSelectedColors([...selectedColors, colorName]);
    }
  };

  const totalCombinations = selectedSizes.length * selectedColors.length;

  return (
    <div className="space-y-6 rounded-xl border border-border bg-card p-5" dir="rtl">
      <div>
        <h3 className="text-base font-bold text-foreground">مصفوفة المقاسات والألوان (Apparel Matrix)</h3>
        <p className="text-xs text-muted-foreground mt-0.5">
          حدد المقاسات والألوان لتوليد المتغيرات والباركودات تلقائياً بضغطة زر واحدة.
        </p>
      </div>

      {/* اختيار المقاسات */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <label className="text-xs font-semibold text-foreground">المقاسات المختارة ({selectedSizes.length})</label>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setSelectedSizes([...availableSizes])}
              className="text-[11px] text-primary hover:underline font-medium"
            >
              تحديد الكل
            </button>
            <span className="text-muted-foreground text-[11px]">|</span>
            <button
              type="button"
              onClick={() => setSelectedSizes([])}
              className="text-[11px] text-muted-foreground hover:underline"
            >
              إلغاء التحديد
            </button>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {availableSizes.map((size) => {
            const active = selectedSizes.includes(size);
            return (
              <button
                key={size}
                type="button"
                onClick={() => toggleSize(size)}
                className={`px-3 py-1.5 rounded-lg border text-xs font-bold transition-all ${
                  active
                    ? "border-primary bg-primary text-primary-foreground shadow-sm"
                    : "border-border bg-muted/30 text-foreground hover:border-primary/50"
                }`}
              >
                {size}
              </button>
            );
          })}
        </div>
      </div>

      {/* اختيار الألوان */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <label className="text-xs font-semibold text-foreground">الألوان المختارة ({selectedColors.length})</label>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setSelectedColors(availableColors.map((c) => c.name))}
              className="text-[11px] text-primary hover:underline font-medium"
            >
              تحديد الكل
            </button>
            <span className="text-muted-foreground text-[11px]">|</span>
            <button
              type="button"
              onClick={() => setSelectedColors([])}
              className="text-[11px] text-muted-foreground hover:underline"
            >
              إلغاء التحديد
            </button>
          </div>
        </div>
        <div className="flex flex-wrap gap-2.5">
          {availableColors.map((color) => {
            const active = selectedColors.includes(color.name);
            return (
              <button
                key={color.name}
                type="button"
                onClick={() => toggleColor(color.name)}
                className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-medium transition-all ${
                  active
                    ? "border-primary bg-primary/10 text-primary font-bold shadow-sm"
                    : "border-border bg-card text-foreground hover:border-primary/40"
                }`}
              >
                <span
                  className="h-3.5 w-3.5 rounded-full border border-black/20 shrink-0"
                  style={{ backgroundColor: color.hex }}
                />
                <span>{color.name}</span>
                {active && <Check className="h-3.5 w-3.5 text-primary" />}
              </button>
            );
          })}
        </div>
      </div>

      {/* ملخص المصفوفة ومعاينة الـ SKUs */}
      <div className="rounded-lg bg-muted/40 p-4 border border-border/60">
        <div className="flex items-center justify-between mb-2">
          <span className="text-xs font-semibold text-foreground">
            إجمالي المتغيرات المتولدة:{" "}
            <span className="text-primary font-black text-sm">{totalCombinations}</span> متغير (Size × Color)
          </span>
          <span className="text-xs text-muted-foreground">
            السعر الافتراضي: <span className="font-bold text-foreground">{Number(basePrice || 0).toFixed(2)} ج.م</span>
          </span>
        </div>

        {totalCombinations > 0 ? (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2 pt-2 border-t border-border/40">
            {selectedColors.slice(0, 3).map((col) =>
              selectedSizes.slice(0, 3).map((sz) => (
                <div
                  key={`${col}-${sz}`}
                  className="text-[11px] bg-background border border-border/60 rounded px-2.5 py-1.5 flex items-center justify-between text-muted-foreground"
                >
                  <span className="font-medium text-foreground">{col} / {sz}</span>
                  <span className="font-mono text-[10px] text-primary">{skuPrefix}-{col.slice(0, 2)}-{sz}</span>
                </div>
              ))
            )}
            {totalCombinations > 9 && (
              <div className="text-[11px] bg-background/50 border border-dashed border-border/60 rounded px-2.5 py-1.5 flex items-center justify-center text-muted-foreground font-medium">
                + {totalCombinations - 9} متغير آخر
              </div>
            )}
          </div>
        ) : (
          <p className="text-xs text-muted-foreground text-center py-2">
            يرجى اختيار مقاس واحد ولون واحد على الأقل للمعاينة.
          </p>
        )}
      </div>
    </div>
  );
}
