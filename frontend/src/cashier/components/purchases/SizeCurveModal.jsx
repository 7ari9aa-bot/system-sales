import { useMemo, useState } from "react";
import { Layers, Plus, Sparkles, X } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { modelsFromCatalog, sizeRank } from "@/cashier/lib/variantPicker";
import { parseCost } from "@/cashier/api/purchasingAdapter";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";

/**
 * نافذة إدخال سيريا / دستة مقاسات لموديل كامل.
 * تفيد تجار الملابس عند استلام أو شراء «سيريا» أو «دستة» مقاسات، فتتوزع الكميات على المقاسات.
 */
export default function SizeCurveModal({ open, onOpenChange, catalog = [], onAddLines }) {
  const [term, setTerm] = useState("");
  const [selectedModelId, setSelectedModelId] = useState("");
  const [selectedColor, setSelectedColor] = useState("all");
  const [curveCounts, setCurveCounts] = useState({});
  const [packCount, setPackCount] = useState("1");
  const [unitCost, setUnitCost] = useState("");
  const [error, setError] = useState("");

  const models = useMemo(() => modelsFromCatalog(catalog, term), [catalog, term]);
  const activeModel = useMemo(() => {
    return models.find((m) => m.id === selectedModelId) ?? null;
  }, [models, selectedModelId]);

  // استخراج الألوان والمقاسات للموديل المحدد
  const { availableColors, availableSizes, variantsByColorSize } = useMemo(() => {
    if (!activeModel) return { availableColors: [], availableSizes: [], variantsByColorSize: {} };
    const colors = new Set();
    const sizes = new Set();
    const map = {};

    for (const v of activeModel.variants) {
      const c = String(v.color ?? "").trim() || "أساسي";
      const s = String(v.size ?? "").trim() || "مقاس واحد";
      colors.add(c);
      sizes.add(s);
      map[`${c}__${s}`] = v;
    }

    const sortedSizes = [...sizes].sort((a, b) => {
      const [ra, rb] = [sizeRank(a), sizeRank(b)];
      return ra[0] - rb[0] || ra[1] - rb[1] || a.localeCompare(b, "ar");
    });

    return {
      availableColors: [...colors],
      availableSizes: sortedSizes,
      variantsByColorSize: map,
    };
  }, [activeModel]);

  // تهيئة توزيعة السيريا الافتراضية (قطعة واحدة من كل مقاس)
  function handleSelectModel(modelId) {
    setSelectedModelId(modelId);
    setError("");
    const m = models.find((x) => x.id === modelId);
    if (!m) return;
    const initialCurve = {};
    for (const v of m.variants) {
      const s = String(v.size ?? "").trim() || "مقاس واحد";
      if (!initialCurve[s]) {
        initialCurve[s] = "1";
      }
    }
    setCurveCounts(initialCurve);
    if (m.variants[0]?.costPrice) {
      setUnitCost(String(m.variants[0].costPrice));
    }
  }

  // حساب إجمالي القطع في السيريا الواحدة
  const singlePackPieces = useMemo(() => {
    return Object.values(curveCounts).reduce((sum, val) => sum + (parseInt(val, 10) || 0), 0);
  }, [curveCounts]);

  const packs = Math.max(1, parseInt(packCount, 10) || 1);
  const totalPieces = singlePackPieces * packs;
  // صفر تكلفة مسموح (بضاعة مجانية) زي باقي «وصلت بضاعة»؛ الفاضي بس هو المرفوض.
  const costWire = parseCost(unitCost);
  const cost = costWire ? Number(costWire) : 0;
  const totalCost = totalPieces * cost;

  function handleApply() {
    if (!activeModel) {
      setError("اختر الموديل أولًا");
      return;
    }
    if (singlePackPieces <= 0) {
      setError("اكتب كمية مقاس واحد على الأقل في السيريا");
      return;
    }
    if (!costWire) {
      setError("اكتب سعر شراء القطعة (الصفر مسموح لو البضاعة مجانية)");
      return;
    }

    const linesToAdd = [];
    const targetColors = selectedColor === "all" ? availableColors : [selectedColor];

    for (const color of targetColors) {
      for (const size of availableSizes) {
        const key = `${color}__${size}`;
        const variant = variantsByColorSize[key];
        const perPack = parseInt(curveCounts[size], 10) || 0;
        const totalQty = perPack * packs;

        if (variant && totalQty > 0) {
          const label = [variant.productName, variant.color, variant.size].filter(Boolean).join(" · ");
          linesToAdd.push({
            variantId: variant.id,
            label,
            qty: totalQty,
            unitCost: cost,
          });
        }
      }
    }

    if (linesToAdd.length === 0) {
      setError("لا توجد تركيبات مطابقة لهذا اللون وهذه المقاسات لإضافتها");
      return;
    }

    onAddLines(linesToAdd);
    onOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir="rtl" className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-3 font-heading text-base">
            <Layers className="h-5 w-5 text-primary" />
            <span>إدخال سيريا / دستة مقاسات للموديل</span>
          </DialogTitle>
          <DialogDescription>
            حدّد توزيعة المقاسات في السيريا الواحدة وعدد السيريات، والكميات هتتوزع على بنود الفاتورة.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {/* اختيار الموديل */}
          <div>
            <Label className="mb-1.5 block text-xs font-semibold">اختر الموديل</Label>
            <div className="relative">
              <Input
                placeholder="ابحث باسم الموديل أو الكود…"
                aria-label="بحث عن موديل للسيريا"
                value={activeModel ? activeModel.name : term}
                onChange={(e) => {
                  setSelectedModelId("");
                  setTerm(e.target.value);
                }}
              />
              {!activeModel && term && models.length > 0 && (
                <ul className="absolute z-30 mt-1 max-h-48 w-full overflow-y-auto rounded-md border border-border bg-popover p-1 shadow-lg">
                  {models.map((m) => (
                    <li key={m.id}>
                      <button
                        type="button"
                        className="flex w-full items-center justify-between rounded px-2.5 py-2 text-start text-sm hover:bg-muted"
                        onClick={() => handleSelectModel(m.id)}
                      >
                        <span className="font-semibold">{m.name}</span>
                        <span className="text-xs text-muted-foreground">{m.variants.length} تركيبات</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          {activeModel && (
            <>
              {/* اللون إن وجد */}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label className="mb-1.5 block text-xs font-semibold">اللون المطلوب</Label>
                  <Select value={selectedColor} onValueChange={setSelectedColor}>
                    <SelectTrigger aria-label="اللون المطلوب">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="all">كل الألوان ({availableColors.length} لون)</SelectItem>
                      {availableColors.map((c) => (
                        <SelectItem key={c} value={c}>
                          {c}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div>
                  <Label className="mb-1.5 block text-xs font-semibold">عدد السيريات / الدست</Label>
                  <Input
                    type="number"
                    min="1"
                    className="num"
                    value={packCount}
                    aria-label="عدد السيريات أو الدست"
                    onChange={(e) => setPackCount(e.target.value)}
                    placeholder="1"
                  />
                </div>
              </div>

              {/* توزيعة المقاسات في السيريا */}
              <div className="rounded-xl border border-border rounded-2xl border border-border bg-card shadow-card p-3">
                <Label className="mb-2 block text-xs font-bold text-muted-foreground">
                  توزيعة القطع للمقاس في السيريا الواحدة
                </Label>
                <div className="grid grid-cols-3 sm:grid-cols-5 md:grid-cols-6 gap-3">
                  {availableSizes.map((size) => (
                    <div key={size} className="space-y-1 text-center">
                      <span className="block text-xs font-bold text-foreground">{size}</span>
                      <Input
                        type="number"
                        min="0"
                        className="num text-center text-sm font-semibold"
                        value={curveCounts[size] ?? ""}
                        placeholder="0"
                        aria-label={`كمية مقاس ${size} في السيريا الواحدة`}
                        onChange={(e) =>
                          setCurveCounts((prev) => ({
                            ...prev,
                            [size]: e.target.value,
                          }))
                        }
                      />
                    </div>
                  ))}
                </div>
                <div className="mt-2 text-start text-[11.5px] text-muted-foreground">
                  إجمالي السيريا الواحدة: <strong className="text-foreground">{singlePackPieces}</strong> قطعة
                </div>
              </div>

              {/* سعر شراء القطعة */}
              <div>
                <Label className="mb-1.5 block text-xs font-semibold">سعر شراء القطعة الواحدة</Label>
                <Input
                  type="number"
                  step="any"
                  min="0"
                  className="num"
                  placeholder="سعر شراء القطعة"
                  aria-label="سعر شراء القطعة الواحدة"
                  value={unitCost}
                  onChange={(e) => setUnitCost(e.target.value)}
                />
              </div>

              {/* ملخص السيريا */}
              <div className="rounded-lg bg-primary/10 border border-primary/20 p-3 text-xs flex items-center justify-between">
                <span>
                  الإجمالي المطلوب: <strong>{fmtInt(totalPieces)}</strong> قطعة ({packs} سيريا)
                </span>
                <span className="font-heading font-bold text-sm text-primary">
                  {fmtMoney(totalCost)}
                </span>
              </div>
            </>
          )}

          {error && (
            <p role="alert" className="text-xs text-destructive font-semibold">
              {error}
            </p>
          )}

          <div className="flex justify-end gap-3 pt-2">
            <Button variant="outline" type="button" onClick={() => onOpenChange(false)}>
              إلغاء
            </Button>
            <Button
              type="button"
              disabled={!activeModel || totalPieces <= 0}
              title={!activeModel ? "اختر الموديل أولًا" : totalPieces <= 0 ? "اكتب كمية مقاس واحد على الأقل" : undefined}
              onClick={handleApply}
            >
              <Plus className="h-4 w-4" />
              إضافة السيريا للفاتورة
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
