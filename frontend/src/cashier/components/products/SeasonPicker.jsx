import { useMemo, useState } from "react";
import { Input } from "@/cashier/components/ui/input";
import { Button } from "@/cashier/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { INPUT, SELECT_TRIGGER } from "@/cashier/components/products/formStyles";

const NONE = "__none__";

export const DEFAULT_SEASONS = [
  "صيفي",
  "شتوي",
  "ربيعي",
  "خريفي",
  "طوال العام",
];

function loadSavedSeasons() {
  try {
    const raw = localStorage.getItem("fihrist_custom_seasons");
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

/**
 * منتقي الموسم:
 * - خيارات جاهزة: صيفي، شتوي، ربيعي، خريفي، طوال العام.
 * - زر "+ موسم جديد" يتيح للتاجر إضافة أي موسم أو تشكيلة خاصة وحفظها لاستخدامها لاحقاً.
 */
export default function SeasonPicker({ value, onChange, placeholder = "اختر الموسم", noneLabel = "بدون موسم" }) {
  const [adding, setAdding] = useState(false);
  const [seasonName, setSeasonName] = useState("");
  const [customSeasons, setCustomSeasons] = useState(loadSavedSeasons);

  const allSeasons = useMemo(() => {
    const set = new Set([...DEFAULT_SEASONS, ...customSeasons]);
    if (value && value !== NONE) {
      set.add(value);
    }
    return Array.from(set);
  }, [customSeasons, value]);

  function handleSaveNew() {
    const clean = seasonName.trim();
    if (!clean) return;
    if (!customSeasons.includes(clean) && !DEFAULT_SEASONS.includes(clean)) {
      const next = [...customSeasons, clean];
      setCustomSeasons(next);
      try {
        localStorage.setItem("fihrist_custom_seasons", JSON.stringify(next));
      } catch {}
    }
    onChange(clean);
    setSeasonName("");
    setAdding(false);
  }

  if (adding) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Input
          autoFocus
          value={seasonName}
          onChange={(e) => setSeasonName(e.target.value)}
          placeholder="اسم الموسم (مثال: صيف 2026)"
          className={`${INPUT} min-w-0 flex-1 basis-32`}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              handleSaveNew();
            }
          }}
        />
        <Button
          type="button"
          onClick={handleSaveNew}
          disabled={!seasonName.trim()}
          className="shrink-0"
        >
          حفظ
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            setAdding(false);
            setSeasonName("");
          }}
          className="shrink-0"
        >
          إلغاء
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select
        value={value || NONE}
        onValueChange={(v) => onChange(v === NONE ? "" : v)}
      >
        <SelectTrigger className={`${SELECT_TRIGGER} min-w-0 flex-1 basis-32`}>
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>{noneLabel}</SelectItem>
          {allSeasons.map((s) => (
            <SelectItem key={s} value={s}>
              {s}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Button
        type="button"
        variant="outline"
        onClick={() => setAdding(true)}
        className="shrink-0"
      >
        + موسم جديد
      </Button>
    </div>
  );
}
