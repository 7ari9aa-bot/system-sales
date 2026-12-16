import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Check, Palette, Plus, Wand2, X } from "lucide-react";
import FormField from "@/cashier/components/products/FormField";
import { CHIP, CHIP_ON, CHIPS, DOT, PRIMARY_BTN, SECTION, SECTION_HEAD, SECTION_TITLE, SWATCH_DOT } from "@/cashier/components/products/formStyles";
import { SHOP_OPTIONS_KEY, useShopOptions } from "@/cashier/api/useShopOptions";
import { catalogApi } from "@/cashier/api/catalogApi";
import { cn } from "@/cashier/lib/utils";

// The browser used to keep its own colour list under this key (D27). It is
// no longer read: the backend palette is the single source. What is still
// stored here is merged into the backend once, on first mount, and the key
// is then dropped — a shop that added colours in an old browser keeps them,
// and no browser list can ever shadow the palette again.
const CUSTOM_COLORS_STORAGE_KEY = "fihrist_custom_colors";

// «أحمر» و« أحمر » و«Red»/«red» لون واحد: التكرار كان بيولّد شريحة تانية
// وتركيبات مكررة لنفس اللون. المفتاح للمقارنة بس، والاسم المعروض زي ما هو.
const colourKey = (name) => String(name ?? "").trim().replace(/\s+/g, " ").toLowerCase();

function loadStoredCustomColors() {
  try {
    const raw = localStorage.getItem(CUSTOM_COLORS_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((c) => c?.name) : [];
  } catch {
    return [];
  }
}

// اختيار الألوان والمقاسات مع دعم إضافة ألوان مخصصة وحفظها للمستقبل.
export default function ProductVariantsPicker({ colors, onToggleColor, sizes, onToggleSize, presetSizes, canGenerate, onGenerate, thirdAxis = "", onThirdAxisChange = () => {}, thirds = [], onToggleThird = () => {} }) {
  const { options } = useShopOptions();
  const queryClient = useQueryClient();
  const [isAddingColor, setIsAddingColor] = useState(false);
  const [newColorName, setNewColorName] = useState("");
  const [newColorHex, setNewColorHex] = useState("#A45A2A");
  const [newThirdValue, setNewThirdValue] = useState("");
  const [newSize, setNewSize] = useState("");
  const migratedRef = useRef(false);

  // One-time migration of the old browser list into the backend palette.
  // The add endpoint merges one colour at a time and never replaces the
  // palette, so a stored list can be sent whole; the key is dropped only
  // after the merge succeeds, so a failed network leaves it for next time.
  useEffect(() => {
    if (migratedRef.current) return;
    migratedRef.current = true;
    const stored = loadStoredCustomColors();
    if (!stored.length) {
      try { localStorage.removeItem(CUSTOM_COLORS_STORAGE_KEY); } catch {}
      return;
    }
    catalogApi.saveShopColours(stored).then(() => {
      try { localStorage.removeItem(CUSTOM_COLORS_STORAGE_KEY); } catch {}
      queryClient.invalidateQueries({ queryKey: SHOP_OPTIONS_KEY });
    }).catch(() => {});
  }, [queryClient]);

  // The backend palette is the single source of colours. A colour the
  // product already carries but the palette no longer lists still shows
  // as a chip (grey dot) so the product never loses a colour silently.
  const allColours = useMemo(() => {
    const seen = new Set();
    const result = [];
    for (const c of options.colours) {
      const key = colourKey(c?.name);
      if (key && !seen.has(key)) {
        seen.add(key);
        result.push(c);
      }
    }
    for (const name of colors) {
      const key = colourKey(name);
      if (key && !seen.has(key)) {
        seen.add(key);
        result.push({ name: String(name).trim(), hex: "#A1A1AA" });
      }
    }
    return result;
  }, [options.colours, colors]);

  // Quick swatches come from the backend palette, not a hardcoded list:
  // the old list carried a stale beige (#E8DCB8) the backend had already
  // corrected to #D6C3A5, and a third list is how the three drifted apart.
  const quickSwatches = useMemo(() => {
    const seen = new Set();
    return options.colours
      .filter((c) => {
        const key = colourKey(c?.name);
        if (!key || seen.has(key)) return false;
        seen.add(key);
        return true;
      })
      .slice(0, 9);
  }, [options.colours]);

  async function handleSaveCustomColor() {
    const trimmed = newColorName.trim().replace(/\s+/g, " ");
    if (!trimmed) return;
    // لون موجود أصلاً (ولو بمسافات/حالة أحرف مختلفة) بيُستخدم باسمه الأصلي،
    // مش بيتنسخ لون تاني شبهه في التركيبات.
    const existing = allColours.find((c) => colourKey(c.name) === colourKey(trimmed));
    if (!existing) {
      // Merge one colour into the shop palette; the endpoint is a no-op
      // for a colour that is already there and never replaces the list.
      try {
        await catalogApi.saveShopColours([{ name: trimmed, hex: newColorHex || "#A1A1AA" }]);
        queryClient.invalidateQueries({ queryKey: SHOP_OPTIONS_KEY });
      } catch {}
    }
    const chosen = existing?.name ?? trimmed;
    if (!colors.some((c) => colourKey(c) === colourKey(chosen))) {
      onToggleColor(chosen);
    }
    setNewColorName("");
    setIsAddingColor(false);
  }

  // Custom sizes (deep-audit D-08): a shop whose saved preset has no pants
  // numbers — or any size the preset lacks — types it here, exactly like
  // the mobile intake's free-text axis. Selected non-preset sizes render
  // as removable chips so they are never invisible.
  const customSizes = sizes.filter((s) => !presetSizes.includes(s));
  function addCustomSize() {
    const value = newSize
      .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
      .trim()
      .replace(/\s+/g, " ");
    if (!value) return;
    if (!sizes.includes(value)) onToggleSize(value);
    setNewSize("");
  }

  return (
    <div className={SECTION}>
      <div className={SECTION_HEAD}>
        <span className={DOT} />
        <h2 className={SECTION_TITLE}>الألوان والمقاسات</h2>
      </div>

      <FormField label="الألوان المتاحة (يمكنك اختيار لون جاهز أو إضافة أي لون خاص بك)">
        <div className={CHIPS}>
          {allColours.map((c) => {
            const selected = colors.some((name) => colourKey(name) === colourKey(c.name));
            return (
            <button
              key={c.name}
              type="button"
              aria-pressed={selected}
              onClick={() => onToggleColor(c.name)}
              className={cn(CHIP, "group", selected && CHIP_ON)}
            >
              <span className={SWATCH_DOT} style={{ backgroundColor: c.hex ?? "#A1A1AA" }} />
              {c.name}
            </button>
            );
          })}

          <button
            type="button"
            onClick={() => setIsAddingColor((prev) => !prev)}
            className="flex h-[46px] items-center gap-3 rounded-[11px] border border-[#C2410C] px-3 text-[13px] font-bold text-[#C2410C] transition-colors border-dashed bg-primary-soft hover:bg-[#ffeedd]"
          >
            <Plus className="h-4 w-4" />
            إضافة لون مخصص
          </button>
        </div>

        {isAddingColor && (
          <div className="mt-2.5 rounded-2xl border border-[#f5a766] bg-[#fffaf5] p-4 text-sm shadow-sm animate-up">
            <div className="flex items-center justify-between gap-3 border-b border-[#fed7aa] pb-2">
              <span className="font-bold text-[#9a3412] flex items-center gap-3">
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
                  className="h-10 rounded-lg border border-[#fed7aa] rounded-2xl border border-border bg-card shadow-card px-3 text-sm focus:border-[#C2410C] focus:outline-none"
                  autoFocus
                />
              </label>

              <div className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-[#7c2d12]">درجة اللون</span>
                <div className="flex items-center gap-3">
                  <input
                    type="color"
                    value={newColorHex}
                    onChange={(e) => setNewColorHex(e.target.value)}
                    className="h-10 w-12 cursor-pointer rounded-lg border border-[#fed7aa] rounded-2xl border border-border bg-card shadow-card p-0.5"
                    title="اختر الدرجة تمامًا"
                  />
                  <div className="flex flex-wrap gap-3">
                    {quickSwatches.map((qs) => (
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

            <div className="mt-3.5 flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setIsAddingColor(false)}
                className="h-9 rounded-lg border border-[#fed7aa] rounded-2xl border border-border bg-card shadow-card px-3.5 text-xs font-semibold text-[#7c2d12] hover:bg-orange-50"
              >
                إلغاء
              </button>
              <button
                type="button"
                onClick={handleSaveCustomColor}
                disabled={!newColorName.trim()}
                className="inline-flex h-9 items-center gap-3 rounded-lg bg-[#C2410C] px-4 text-xs font-bold text-white shadow hover:bg-[#A94C08] disabled:opacity-50"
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
          {customSizes.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed="true"
              aria-label={`إزالة المقاس المخصص ${s}`}
              title="مقاس مخصص — اضغط للإزالة"
              onClick={() => onToggleSize(s)}
              className={cn(CHIP, CHIP_ON)}
            >
              {s} <X className="h-3.5 w-3.5" />
            </button>
          ))}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <input
            type="text"
            value={newSize}
            onChange={(e) => setNewSize(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addCustomSize(); } }}
            placeholder="مقاس مخصص — مثال: 32 أو 34 أو XXL"
            aria-label="مقاس مخصص"
            className="num h-10 w-56 rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-3 text-sm focus:border-[#C2410C] focus:outline-none"
          />
          <button
            type="button"
            onClick={addCustomSize}
            disabled={!newSize.trim()}
            className="inline-flex min-h-10 items-center gap-3 rounded-lg border border-[#C2410C] px-3 text-[13px] font-bold text-[#C2410C] transition-colors disabled:opacity-50 border-dashed bg-primary-soft hover:bg-[#ffeedd]"
          >
            <Plus className="h-4 w-4" />
            إضافة مقاس
          </button>
        </div>
      </FormField>

      {/* المحور الثالث (اختياري، G12): الطول أو القصّة أو العبوة — قيمة لكل
          تركيبة، فالبنطلون يتباع بطولين والمقاس واللون نفسهما. بدون اسم
          للمحور لا تُولَّد قيم ثالثة. */}
      <FormField label="محور ثالث (اختياري — مثال: الطول، القصّة، العبوة)">
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="text"
            value={thirdAxis}
            onChange={(e) => onThirdAxisChange(e.target.value)}
            placeholder="اسم المحور (الطول…)"
            aria-label="اسم المحور الثالث"
            className="h-10 min-w-0 flex-1 basis-32 rounded-lg border border-input bg-background px-3 text-sm focus:outline-none"
          />
          <input
            type="text"
            value={newThirdValue}
            onChange={(e) => setNewThirdValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                const v = newThirdValue.trim();
                if (v && thirdAxis.trim() && !thirds.includes(v)) onToggleThird(v);
                setNewThirdValue("");
              }
            }}
            placeholder="قيمة جديدة (مثال: 32)"
            aria-label="قيمة جديدة للمحور الثالث"
            disabled={!thirdAxis.trim()}
            className="h-10 min-w-0 flex-1 basis-32 rounded-lg border border-input bg-background px-3 text-sm focus:outline-none disabled:opacity-50"
          />
          <button
            type="button"
            onClick={() => {
              const v = newThirdValue.trim();
              if (v && thirdAxis.trim() && !thirds.includes(v)) onToggleThird(v);
              setNewThirdValue("");
            }}
            disabled={!thirdAxis.trim() || !newThirdValue.trim()}
            className="inline-flex h-10 items-center gap-3 rounded-lg bg-[#C2410C] px-4 text-xs font-bold text-white shadow hover:bg-[#A94C08] disabled:opacity-50"
          >
            <Plus className="h-4 w-4" /> إضافة قيمة
          </button>
        </div>
        {thirds.length > 0 && (
          <div className={CHIPS}>
            {thirds.map((t) => (
              <button
                key={t}
                type="button"
                aria-pressed={true}
                onClick={() => onToggleThird(t)}
                className={cn(CHIP, CHIP_ON)}
              >
                {t}
                <X className="h-3.5 w-3.5" />
              </button>
            ))}
          </div>
        )}
      </FormField>

      <button type="button" className={`${PRIMARY_BTN} self-start`} disabled={!canGenerate} onClick={onGenerate}>
        <Wand2 className="h-4 w-4" />
        توليد جدول المقاسات والألوان ({colors.length} لون × {sizes.length} مقاس{thirds.length > 0 ? ` × ${thirds.length} ${thirdAxis}` : ""})
      </button>
    </div>
  );
}