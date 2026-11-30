import { useMemo, useState } from "react";
import { Check, Palette, Plus, Wand2, X } from "lucide-react";
import FormField from "@/cashier/components/products/FormField";
import { CHIP, CHIP_ON, CHIPS, DOT, PRIMARY_BTN, SECTION, SECTION_HEAD, SECTION_TITLE, SWATCH_DOT } from "@/cashier/components/products/formStyles";
import { useShopOptions } from "@/cashier/api/useShopOptions";
import { catalogApi } from "@/cashier/api/catalogApi";
import { cn } from "@/cashier/lib/utils";

const CUSTOM_COLORS_STORAGE_KEY = "fihrist_custom_colors";

function loadCustomColors() {
  try {
    const raw = localStorage.getItem(CUSTOM_COLORS_STORAGE_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function saveCustomColors(list) {
  try {
    localStorage.setItem(CUSTOM_COLORS_STORAGE_KEY, JSON.stringify(list));
  } catch {}
}

const QUICK_SWATCHES = [
  { name: "أوف وايت", hex: "#FAF8F5" },
  { name: "بيج", hex: "#E8DCB8" },
  { name: "هافان", hex: "#A45A2A" },
  { name: "كشمير", hex: "#D4A5A5" },
  { name: "بترولي", hex: "#1A5B66" },
  { name: "زيتي", hex: "#526343" },
  { name: "عنابي", hex: "#661824" },
  { name: "مستردة", hex: "#D4A017" },
  { name: "كحلي داكن", hex: "#121F38" },
];

// اختيار الألوان والمقاسات مع دعم إضافة ألوان مخصصة وحفظها للمستقبل.
export default function ProductVariantsPicker({ colors, onToggleColor, sizes, onToggleSize, presetSizes, canGenerate, onGenerate }) {
  const { options } = useShopOptions();
  const [customColors, setCustomColors] = useState(loadCustomColors);
  const [isAddingColor, setIsAddingColor] = useState(false);
  const [newColorName, setNewColorName] = useState("");
  const [newColorHex, setNewColorHex] = useState("#A45A2A");

  const allColours = useMemo(() => {
    const seen = new Set();
    const result = [];
    for (const c of [...options.colours, ...customColors]) {
      if (c?.name && !seen.has(c.name)) {
        seen.add(c.name);
        result.push(c);
      }
    }
    // وأي لون كان مسجلاً سابقاً في المنتج ولم يعد في القوائم يظهر كخيار
    for (const name of colors) {
      if (name && !seen.has(name)) {
        seen.add(name);
        result.push({ name, hex: "#A1A1AA" });
      }
    }
    return result;
  }, [options.colours, customColors, colors]);

  function handleSaveCustomColor() {
    const trimmed = newColorName.trim();
    if (!trimmed) return;
    const exists = allColours.some((c) => c.name.toLowerCase() === trimmed.toLowerCase());
    let nextList = customColors;
    if (!exists) {
      const entry = { name: trimmed, hex: newColorHex || "#A1A1AA" };
      nextList = [...customColors, entry];
      setCustomColors(nextList);
      saveCustomColors(nextList);
      // مزامنة الألوان مع المتجر في الخلفية إن أمكن
      try {
        catalogApi.saveShopColours(nextList).catch(() => {});
      } catch {}
    }
    if (!colors.includes(trimmed)) {
      onToggleColor(trimmed);
    }
    setNewColorName("");
    setIsAddingColor(false);
  }

  return (
    <div className={SECTION}>
      <div className={SECTION_HEAD}>
        <span className={DOT} />
        <h2 className={SECTION_TITLE}>الألوان والمقاسات</h2>
      </div>

      <FormField label="الألوان المتاحة (يمكنك اختيار لون جاهز أو إضافة أي لون خاص بك)">
        <div className={CHIPS}>
          {allColours.map((c) => (
            <button
              key={c.name}
              type="button"
              aria-pressed={colors.includes(c.name)}
              onClick={() => onToggleColor(c.name)}
              className={cn(CHIP, "group", colors.includes(c.name) && CHIP_ON)}
            >
              <span className={SWATCH_DOT} style={{ backgroundColor: c.hex ?? "#A1A1AA" }} />
              {c.name}
            </button>
          ))}

          <button
            type="button"
            onClick={() => setIsAddingColor((prev) => !prev)}
            className="flex h-[46px] items-center gap-1.5 rounded-[11px] border border-dashed border-[#f97316] bg-[#fff6ee] px-3 text-[13px] font-bold text-[#f97316] transition-colors hover:bg-[#ffeedd]"
          >
            <Plus className="h-4 w-4" />
            + إضافة لون مخصص
          </button>
        </div>

        {isAddingColor && (
          <div className="mt-2.5 rounded-2xl border border-[#f5a766] bg-[#fffaf5] p-4 text-sm shadow-sm animate-up">
            <div className="flex items-center justify-between gap-2 border-b border-[#fed7aa] pb-2">
              <span className="font-bold text-[#9a3412] flex items-center gap-1.5">
                <Palette className="h-4 w-4" /> إضافة لون جديد للمتجر وحفظه
              </span>
              <button
                type="button"
                onClick={() => setIsAddingColor(false)}
                className="text-[#9a3412] hover:bg-orange-100 p-1 rounded-md"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-[#7c2d12]">اسم اللون (كما يظهر للعميل)</span>
                <input
                  type="text"
                  placeholder="مثال: كشمير، هافان، بترولي، موف هادئ…"
                  value={newColorName}
                  onChange={(e) => setNewColorName(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); handleSaveCustomColor(); } }}
                  className="h-10 rounded-lg border border-[#fed7aa] bg-white px-3 text-sm focus:border-[#f97316] focus:outline-none"
                  autoFocus
                />
              </label>

              <div className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-[#7c2d12]">درجة اللون</span>
                <div className="flex items-center gap-2">
                  <input
                    type="color"
                    value={newColorHex}
                    onChange={(e) => setNewColorHex(e.target.value)}
                    className="h-10 w-12 cursor-pointer rounded-lg border border-[#fed7aa] bg-white p-0.5"
                    title="اختر الدرجة بالظبط"
                  />
                  <div className="flex flex-wrap gap-1.5">
                    {QUICK_SWATCHES.map((qs) => (
                      <button
                        key={qs.name}
                        type="button"
                        onClick={() => { setNewColorHex(qs.hex); if (!newColorName) setNewColorName(qs.name); }}
                        className={cn(
                          "h-7 w-7 rounded-full border border-black/10 transition-transform hover:scale-110",
                          newColorHex === qs.hex && "ring-2 ring-primary ring-offset-1"
                        )}
                        style={{ backgroundColor: qs.hex }}
                        title={qs.name}
                      />
                    ))}
                  </div>
                </div>
              </div>
            </div>

            <div className="mt-3.5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setIsAddingColor(false)}
                className="h-9 rounded-lg border border-[#fed7aa] bg-white px-3.5 text-xs font-semibold text-[#7c2d12] hover:bg-orange-50"
              >
                إلغاء
              </button>
              <button
                type="button"
                onClick={handleSaveCustomColor}
                disabled={!newColorName.trim()}
                className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-[#f97316] px-4 text-xs font-bold text-white shadow hover:bg-[#ea6a0c] disabled:opacity-50"
              >
                <Check className="h-4 w-4" /> حفظ واستخدام هذا اللون
              </button>
            </div>
          </div>
        )}
      </FormField>

      <FormField label="المقاسات">
        <div className={CHIPS}>
          {presetSizes.map((s) => (
            <button key={s} type="button" aria-pressed={sizes.includes(s)} onClick={() => onToggleSize(s)} className={cn(CHIP, sizes.includes(s) && CHIP_ON)}>
              {s}
            </button>
          ))}
        </div>
      </FormField>

      <button type="button" className={`${PRIMARY_BTN} self-start`} disabled={!canGenerate} onClick={onGenerate}>
        <Wand2 className="h-4 w-4" />
        توليد جدول المتغيرات ({colors.length} لون × {sizes.length} مقاس)
      </button>
    </div>
  );
}