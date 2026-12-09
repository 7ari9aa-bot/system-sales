import { useState } from "react";
import { Barcode, Check, Plus, RefreshCw, Trash2, Wand2, X } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import { colorHex } from "@/cashier/lib/uiConstants";
import { MAX_VARIANTS_PER_PRODUCT } from "@/cashier/lib/productLimits";
import { useContainerWide } from "@/cashier/hooks/use-is-wide";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

const AUTO_HINT = "يتولّد تلقائيًا عند الحفظ";

/** A row that already exists in the backend (new rows get a local `row-` id). Its stock changes by count, not here. */
const isSaved = (row) => !String(row.id).startsWith("row-");

function computeSizeSummary(rows) {
  const map = new Map();
  for (const r of rows) {
    const s = r.size || "بدون مقاس";
    if (!map.has(s)) map.set(s, { count: 0, stock: 0, colors: new Set() });
    const entry = map.get(s);
    entry.count += 1;
    entry.stock += Number(r.stock || 0);
    if (r.color) entry.colors.add(r.color);
  }
  return Array.from(map.entries()).map(([size, data]) => ({
    size,
    colorsCount: data.colors.size,
    stock: data.stock,
    combinations: data.count,
  }));
}

// جدول تركيبات اللون × المقاس مع SKU والباركود والرصيد الافتتاحي.
export default function VariantsMatrix(props) {
  // نسخة واحدة بس في الـDOM: الجدول على الكارت العريض، والكروت على الموبايل.
  const [wrapRef, wide] = useContainerWide(860);
  const [isAddingCustom, setIsAddingCustom] = useState(false);
  const [customColor, setCustomColor] = useState("");
  const [customSize, setCustomSize] = useState("");
  const [customThird, setCustomThird] = useState("");

  return (
    <VariantsMatrixBody
      {...props}
      wide={wide}
      wrapRef={wrapRef}
      isAddingCustom={isAddingCustom}
      setIsAddingCustom={setIsAddingCustom}
      customColor={customColor}
      setCustomColor={setCustomColor}
      customSize={customSize}
      setCustomSize={setCustomSize}
      customThird={customThird}
      setCustomThird={setCustomThird}
    />
  );
}

/** الجسم نفسه دالة نقية من الـprops، عشان يتحسب من غير هوكس (وبيتقاس بالـhook فوق). */
export function VariantsMatrixBody({
  rows,
  onChange,
  onRemoveRow,
  onAddRow,
  onGenerate,
  onGenerateBarcodes,
  defaultSell,
  // The product's third-axis name (G12): the merchant names it in the
  // picker (length, fit, pack). It arrives as a prop because a product can
  // have a named axis before any generated row carries a third value.
  thirdAxis = "",
  wide = false,
  wrapRef,
  isAddingCustom = false,
  setIsAddingCustom,
  customColor = "",
  setCustomColor,
  customSize = "",
  setCustomSize,
  customThird = "",
  setCustomThird,
}) {
  const sizeSummary = computeSizeSummary(rows);
  // The third axis (G12): the column appears only when a row carries a
  // third value; its header is the merchant's axis name (length, fit...).
  const hasThird = rows.some((r) => String(r.third ?? "").trim());
  const thirdAxisName =
    String(thirdAxis ?? "").trim() ||
    rows.find((r) => String(r.thirdAxis ?? "").trim())?.thirdAxis ||
    "المحور الثالث";
  // A custom combination needs a third value exactly when the product has
  // a named third axis; without one the form stays colour × size.
  const hasAxis = String(thirdAxis ?? "").trim() !== "";

  if (rows.length === 0) {
    // Density contract holds even before generation: the empty matrix
    // shows its 10 numbered filler slots (aria-hidden, non-interactive —
    // they are not combinations and must not enter the editing flow).
    return (
      <div className="space-y-[3px]">
        <EmptyState
          icon={Wand2}
          title="لم يتم توليد التركيبات بعد"
          description="اختر الألوان والمقاسات ثم اضغط «توليد جدول المقاسات والألوان» لعرض كل تركيبة بباركودها ورصيدها، أو أضف تركيبة خاصة مباشرة."
          compact
        />
        <div className="scroll-slim overflow-auto rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
          <table className="w-full min-w-[820px] text-sm">
            <thead className="sticky top-0 z-10">
              <tr className="bg-muted text-xs text-muted-foreground">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">اللون</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">المقاس</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">كود الصنف</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">الباركود</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">سعر البيع</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">الرصيد</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">حد التنبيه</th>
                {onRemoveRow && <th className="h-8 w-10 px-2.5 py-0 text-center font-semibold">إجراء</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              <TableFillerRows rowCount={0} columns={7 + (onRemoveRow ? 1 : 0)} ariaHidden />
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  return (
    <div ref={wrapRef} className="space-y-[3px]">
      <div className="flex flex-wrap items-center justify-between gap-[3px]">
        <div className="space-y-1">
          <p className="num text-xs font-semibold text-foreground">
            {rows.length} تركيبة متوفرة للموديل · الحد {MAX_VARIANTS_PER_PRODUCT} تركيبة للمنتج الواحد
          </p>
          {/* D22: one number drives the low-stock alert — this per-variant level,
              or the shop-wide default when it is 0. The replenishment suggestion
              sizes itself from the same number; there is no second threshold. */}
          <p className="text-[11px] text-muted-foreground">
            حد التنبيه هو الرقم الوحيد لنقص المخزون: عند وصول رصيد التركيبة إليه يظهر التنبيه، والصفر يعني
            استخدام الحد العام للمحل.
          </p>
          {sizeSummary.length > 0 && (
            <div className="flex flex-wrap items-center gap-[3px] text-[11px] text-muted-foreground">
              <span>توزيع المقاسات:</span>
              {sizeSummary.map((s) => (
                <span
                  key={s.size}
                  className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/40 px-2 py-0.5"
                >
                  <strong className="text-foreground">{s.size}</strong>
                  <span>({s.colorsCount} ألوان — {s.stock} قطعة)</span>
                </span>
              ))}
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-[3px]">
          {onAddRow && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="gap-[3px]"
              onClick={() => setIsAddingCustom((v) => !v)}
            >
              <Plus className="h-3.5 w-3.5 text-primary" />
              إضافة تركيبة خاصة
            </Button>
          )}
          <Button type="button" variant="outline" size="sm" className="gap-[3px]" onClick={onGenerate}>
            <RefreshCw className="h-3.5 w-3.5" />
            إعادة التوليد
          </Button>
          <Button type="button" variant="outline" size="sm" className="gap-[3px]" onClick={onGenerateBarcodes}>
            <Barcode className="h-3.5 w-3.5" />
            توليد الباركودات
          </Button>
        </div>
      </div>

      {isAddingCustom && (
        <div className="flex flex-wrap items-center gap-[3px] rounded-xl border border-primary/30 bg-primary/5 p-3 animate-up text-xs">
          <span className="font-bold text-foreground">إضافة تركيبة خاصة بالموديل:</span>
          <Input
            placeholder="اسم اللون (مثال: كشمير)"
            value={customColor}
            onChange={(e) => setCustomColor(e.target.value)}
            className="h-8 w-36 text-xs bg-background"
          />
          <Input
            placeholder="المقاس (مثال: سنتين)"
            value={customSize}
            onChange={(e) => setCustomSize(e.target.value)}
            className="h-8 w-28 text-xs bg-background"
          />
          {hasAxis && (
            <Input
              placeholder={`قيمة ${thirdAxisName}`}
              value={customThird}
              onChange={(e) => setCustomThird(e.target.value)}
              className="h-8 w-28 text-xs bg-background"
            />
          )}
          <Button
            type="button"
            size="sm"
            className="h-8 gap-1 text-xs"
            disabled={!customColor.trim() || !customSize.trim() || (hasAxis && !customThird.trim())}
            onClick={() => {
              onAddRow?.(
                hasAxis
                  ? { color: customColor.trim(), size: customSize.trim(), third: customThird.trim() }
                  : { color: customColor.trim(), size: customSize.trim() }
              );
              setCustomColor("");
              setCustomSize("");
              setCustomThird("");
              setIsAddingCustom(false);
            }}
          >
            <Check className="h-3.5 w-3.5" /> إضافة التركيبة
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-8 text-xs"
            onClick={() => setIsAddingCustom(false)}
          >
            إلغاء
          </Button>
        </div>
      )}

      {!wide && (
      <ul className="space-y-[3px]">
        {rows.map((row) => (
          <li key={row.id} data-variant-card className="space-y-[3px] rounded-xl border border-border bg-card p-3">
            <div className="flex items-center justify-between gap-[3px]">
              <div className="flex items-center gap-[3px]">
                <ColorSwatch color={row.color} hex={colorHex(row.color)} />
                <span className="num rounded-md bg-muted px-2 py-0.5 text-sm font-bold">{row.size}</span>
                {row.third ? (
                  <span className="num rounded-md bg-muted px-2 py-0.5 text-sm font-bold" title={row.thirdAxis || ""}>{row.third}</span>
                ) : null}
              </div>
              {onRemoveRow && (
                <button
                  type="button"
                  onClick={() => onRemoveRow(row.id)}
                  className="flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                  title="حذف هذه التركيبة غير المتوفرة"
                  aria-label={`حذف تركيبة ${row.color} مقاس ${row.size}`}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            <div className="grid grid-cols-2 gap-[3px]">
              <label className="col-span-2 space-y-1">
                <span className="text-[11px] font-semibold text-muted-foreground">كود الصنف</span>
                <Input value={row.sku} onChange={(e) => onChange(row.id, { sku: e.target.value })} className="num h-8 w-full text-xs" />
              </label>
              <label className="col-span-2 space-y-1">
                <span className="text-[11px] font-semibold text-muted-foreground">الباركود</span>
                <Input
                  value={row.barcode}
                  placeholder={row.autoBarcode ? AUTO_HINT : "اضغط «توليد الباركودات»"}
                  onChange={(e) => onChange(row.id, { barcode: e.target.value, autoBarcode: false })}
                  className="num h-8 w-full text-xs"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] font-semibold text-muted-foreground">سعر البيع</span>
                <Input type="number" value={row.sellPrice} onChange={(e) => onChange(row.id, { sellPrice: Number(e.target.value) })} className="num h-8 w-full" />
              </label>
              <div className="space-y-1">
                <span className="text-[11px] font-semibold text-muted-foreground">رصيد افتتاحي</span>
                {isSaved(row) ? (
                  <p className="flex h-8 items-center text-xs text-muted-foreground" title="الرصيد الحالي؛ يتغيّر من الجرد أو حركات المخزون">{row.stock == null ? "من الجرد" : `${row.stock} قطعة (من الجرد)`}</p>
                ) : (
                  <Input
                    type="number"
                    min={0}
                    value={row.stock}
                    onChange={(e) => onChange(row.id, { stock: Number(e.target.value) })}
                    className="num h-8 w-full text-center"
                  />
                )}
              </div>
            </div>
          </li>
        ))}
      </ul>
      )}

      {wide && (
      <div className="scroll-slim overflow-auto rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
        <table className="w-full min-w-[820px] text-sm">
          <thead className="sticky top-0 z-10">
            <tr className="bg-muted text-xs text-muted-foreground">
              <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
              <th className="h-8 px-2.5 py-0 text-start font-semibold">اللون</th>
              <th className="h-8 px-2.5 py-0 text-center font-semibold">المقاس</th>
              {hasThird && <th className="h-8 px-2.5 py-0 text-center font-semibold">{thirdAxisName}</th>}
              <th className="h-8 px-2.5 py-0 text-start font-semibold">كود الصنف</th>
              <th className="h-8 px-2.5 py-0 text-start font-semibold">الباركود</th>
              <th className="h-8 px-2.5 py-0 text-start font-semibold">سعر البيع</th>
              <th className="h-8 px-2.5 py-0 text-center font-semibold">الرصيد</th>
              <th className="h-8 px-2.5 py-0 text-center font-semibold">حد التنبيه</th>
              {onRemoveRow && <th className="h-8 px-2.5 py-0 text-center font-semibold w-10">إجراء</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((row, index) => (
              <tr key={row.id} className="transition-colors hover:bg-accent/30">
                <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                <td className="h-[34px] px-2.5 py-0">
                  <ColorSwatch color={row.color} hex={colorHex(row.color)} />
                </td>
                <td className="h-[34px] px-2.5 py-0 text-center font-semibold">{row.size}</td>
                {hasThird && <td className="h-[34px] px-2.5 py-0 text-center font-semibold">{row.third || "—"}</td>}
                <td className="h-[34px] px-2.5 py-0">
                  <Input value={row.sku} onChange={(e) => onChange(row.id, { sku: e.target.value })} className="num h-8 w-[170px] text-xs" />
                </td>
                <td className="h-[34px] px-2.5 py-0">
                  <Input
                    value={row.barcode}
                    placeholder={row.autoBarcode ? AUTO_HINT : "اضغط «توليد الباركودات»"}
                    onChange={(e) => onChange(row.id, { barcode: e.target.value, autoBarcode: false })}
                    className="num h-8 w-[150px] text-xs"
                  />
                </td>
                <td className="h-[34px] px-2.5 py-0">
                  <Input
                    type="number"
                    value={row.sellPrice}
                    onChange={(e) => onChange(row.id, { sellPrice: Number(e.target.value) })}
                    className="num h-8 w-24"
                  />
                </td>
                <td className="h-[34px] px-2.5 py-0 text-center">
                  {isSaved(row) ? (
                    <span className="text-xs text-muted-foreground" title="الرصيد الحالي؛ يتغيّر من الجرد أو حركات المخزون">{row.stock == null ? "من الجرد" : `${row.stock} قطعة (من الجرد)`}</span>
                  ) : (
                    <Input
                      type="number"
                      min={0}
                      value={row.stock}
                      onChange={(e) => onChange(row.id, { stock: Number(e.target.value) })}
                      className="num mx-auto h-8 w-20 text-center"
                    />
                  )}
                </td>
                <td className="h-[34px] px-2.5 py-0 text-center">
                  <Input
                    type="number"
                    min={0}
                    value={row.reorderLevel ?? 0}
                    onChange={(e) => onChange(row.id, { reorderLevel: e.target.value })}
                    className="num mx-auto h-8 w-20 text-center"
                    title="عند وصول الرصيد إلى هذا الرقم يظهر تنبيه نقص؛ والقيمة صفر تعني استخدام الحد العام للمحل. هذا هو الرقم الوحيد الذي يقرأه تنبيه نقص المخزون."
                  />
                </td>
                {onRemoveRow && (
                  <td className="h-[34px] px-2.5 py-0 text-center">
                    <button
                      type="button"
                      onClick={() => onRemoveRow(row.id)}
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                      title="حذف هذه التركيبة غير المتوفرة"
                      aria-label={`حذف تركيبة ${row.color} مقاس ${row.size}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                )}
              </tr>
            ))}
            <TableFillerRows
              rowCount={rows.length}
              columns={7 + (hasThird ? 1 : 0) + (onRemoveRow ? 1 : 0)}
              ariaHidden
            />
          </tbody>
        </table>
      </div>
      )}

      <p className="text-[11px] text-muted-foreground">
        سعر البيع الافتراضي: {defaultSell || "—"} ج.م — يمكنك تعديل رصيد أو سعر أي تركيبة على حدة، أو حذف التركيبات غير المنتجة.
      </p>
    </div>
  );
}