import { useMemo, useState } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { modelsFromCatalog, sizeRank } from "@/cashier/lib/variantPicker";
import { parseCost, parseQuantity, parseSerialLines } from "@/cashier/api/purchasingAdapter";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { CARD_SOFT, ERROR_ALERT, useDir } from "./purchaseUi";

/**
 * Serial / dozen-pack entry as a TAB inside the purchase form (was a modal
 * over a modal). The pack is defined by its size spread — never assumed to
 * be 12 (Egyptian serials are 6, 10, ...): the person writes the spread
 * once, then the pack count multiplies it. Lines land in the shared lines
 * table where any cell can still be edited (a short pack stays honest).
 */
export function SizeCurvePanel({ catalog = [], onAddLines }) {
  const t = useOptionalT();
  const [term, setTerm] = useState("");
  const [selectedModelId, setSelectedModelId] = useState("");
  const [selectedColor, setSelectedColor] = useState("all");
  const [curveCounts, setCurveCounts] = useState({});
  const [packCount, setPackCount] = useState("1");
  const [unitCost, setUnitCost] = useState("");
  const [error, setError] = useState("");

  const models = useMemo(() => modelsFromCatalog(catalog, term), [catalog, term]);
  const activeModel = useMemo(() => models.find((m) => m.id === selectedModelId) ?? null, [models, selectedModelId]);

  const { availableColors, availableSizes, variantsByColorSize } = useMemo(() => {
    if (!activeModel) return { availableColors: [], availableSizes: [], variantsByColorSize: {} };
    const colors = new Set();
    const sizes = new Set();
    const map = {};
    for (const v of activeModel.variants) {
      const c = String(v.color ?? "").trim() || t("pur.noColour", "بلا لون");
      const s = String(v.size ?? "").trim() || t("pur.oneSize", "مقاس واحد");
      colors.add(c);
      sizes.add(s);
      map[`${c}__${s}`] = v;
    }
    const sortedSizes = [...sizes].sort((a, b) => {
      const [ra, rb] = [sizeRank(a), sizeRank(b)];
      return ra[0] - rb[0] || ra[1] - rb[1] || a.localeCompare(b, "ar");
    });
    return { availableColors: [...colors], availableSizes: sortedSizes, variantsByColorSize: map };
  }, [activeModel, t]);

  function handleSelectModel(modelId) {
    setSelectedModelId(modelId);
    setSelectedColor("all");
    setError("");
    const m = models.find((x) => x.id === modelId);
    if (!m) return;
    const initialCurve = {};
    for (const v of m.variants) {
      const s = String(v.size ?? "").trim() || t("pur.oneSize", "مقاس واحد");
      if (!initialCurve[s]) initialCurve[s] = "1";
    }
    setCurveCounts(initialCurve);
    if (m.variants[0]?.costPrice) setUnitCost(String(m.variants[0].costPrice));
  }

  // Display counts only from validated whole numbers; "2.5"/"2abc" show
  // as invalid on apply instead of being silently truncated to 2.
  const singlePackPieces = useMemo(
    () => Object.values(curveCounts).reduce((sum, val) => {
      const raw = String(val ?? "").trim();
      return sum + (!raw || /^0+(\.0+)?$/.test(raw) ? 0 : (parseQuantity(raw) ?? 0));
    }, 0),
    [curveCounts],
  );
  const packs = parseQuantity(packCount) ?? 0;
  const totalPieces = singlePackPieces * packs * (selectedColor === "all" ? Math.max(1, availableColors.length) : 1);
  const costWire = parseCost(unitCost);

  function handleApply() {
    if (!activeModel) return setError(t("pur.serialModel", "اختر الموديل"));
    const built = parseSerialLines({
      variantsByColorSize,
      colors: selectedColor === "all" ? availableColors : [selectedColor],
      sizes: availableSizes,
      curveCounts,
      packCount,
      unitCost,
    });
    if (!built.ok) return setError(built.error);
    setError("");
    onAddLines(built.lines);
  }

  return (
    <div className="space-y-3">
      <div className="relative">
        <Input
          placeholder={t("pur.searchModel", "ابحث باسم الموديل لتظهر ألوانه ومقاساته")}
          aria-label={t("pur.serialModel", "اختر الموديل")}
          value={activeModel ? activeModel.name : term}
          onChange={(e) => { setSelectedModelId(""); setTerm(e.target.value); }}
        />
        {!activeModel && term && models.length > 0 && (
          <ul className="scroll-slim absolute z-30 mt-1 max-h-48 w-full overflow-y-auto rounded-md border border-border bg-surface-subtle p-1 shadow-lg">
            {models.slice(0, 8).map((m) => (
              <li key={m.id}>
                <button type="button" className="flex min-h-10 w-full items-center justify-between rounded px-2.5 py-1.5 text-start text-sm hover:bg-muted"
                  onClick={() => handleSelectModel(m.id)}>
                  <span className="font-semibold">{m.name}</span>
                  <span className="num text-xs text-muted-foreground">{t("pur.combos", { count: fmtInt(m.variants.length), _fallback: "{count} تركيبة" })}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {activeModel && (
        <>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.serialColour", "اللون المطلوب")}</Label>
              <Select value={selectedColor} onValueChange={setSelectedColor}>
                <SelectTrigger aria-label={t("pur.serialColour", "اللون المطلوب")}><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">{t("pur.allColours", { count: availableColors.length, _fallback: "كل الألوان ({count})" })}</SelectItem>
                  {availableColors.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.packCount", "عدد السيريات / الدست")}</Label>
              <Input inputMode="numeric" className="num" value={packCount} aria-label={t("pur.packCount", "عدد السيريات / الدست")}
                onChange={(e) => setPackCount(e.target.value)} placeholder="1" />
            </div>
          </div>

          <div className={`${CARD_SOFT} p-3`}>
            <Label className="mb-2 block text-xs font-bold text-muted-foreground">{t("pur.packSpread", "توزيعة القطع للمقاس في السيريا الواحدة")}</Label>
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-5 md:grid-cols-6">
              {availableSizes.map((size) => (
                <div key={size} className="space-y-1 text-center">
                  <span className="block text-xs font-bold">{size}</span>
                  <Input inputMode="numeric" className="num text-center font-semibold" value={curveCounts[size] ?? ""} placeholder="0"
                    aria-label={`${size}`} onChange={(e) => setCurveCounts((prev) => ({ ...prev, [size]: e.target.value }))} />
                </div>
              ))}
            </div>
            <p className="num mt-2 text-[11px] text-muted-foreground">
              {t("pur.packPieces", { count: fmtInt(singlePackPieces), _fallback: "إجمالي السيريا الواحدة: {count} قطعة" })}
            </p>
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <div>
              <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.unitCost", "سعر شراء القطعة")}</Label>
              <Input inputMode="decimal" className="num w-36" placeholder="0.00" aria-label={t("pur.unitCost", "سعر شراء القطعة")}
                value={unitCost} onChange={(e) => setUnitCost(e.target.value)} />
            </div>
            <Button type="button" variant="outline" disabled={totalPieces <= 0} onClick={handleApply}>
              <Plus className="h-4 w-4" />
              {t("pur.addSerial", "إضافة السيريا للبنود")}
            </Button>
            <p className="num text-[12px] text-muted-foreground">
              {t("pur.serialTotal", { pieces: fmtInt(totalPieces), packs: fmtInt(packs), _fallback: "الإجمالي: {pieces} قطعة ({packs} سيريا)" })}
              {costWire ? ` • ${fmtMoney(String(totalPieces * Number(costWire)))}` : ""}
            </p>
          </div>
        </>
      )}
      {error && <p role="alert" className={ERROR_ALERT}>{error}</p>}
    </div>
  );
}

// Back-compat wrapper: older callers opened the serial entry as its own
// dialog. The purchase form now uses the panel as a tab.
export default function SizeCurveModal({ open, onOpenChange, catalog = [], onAddLines }) {
  const t = useOptionalT();
  const dir = useDir();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="max-h-[92vh] w-[calc(100vw-1rem)] max-w-2xl overflow-y-auto scroll-slim bg-surface-subtle">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">{t("pur.tabSerial", "سيريا / دستة")}</DialogTitle>
          <DialogDescription>{t("pur.packSpread", "توزيعة القطع للمقاس في السيريا الواحدة")}</DialogDescription>
        </DialogHeader>
        <SizeCurvePanel catalog={catalog} onAddLines={(lines) => { onAddLines(lines); onOpenChange(false); }} />
      </DialogContent>
    </Dialog>
  );
}
