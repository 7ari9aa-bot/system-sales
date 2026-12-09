import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Input } from "@/cashier/components/ui/input";
import { Button } from "@/cashier/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { INPUT, SELECT_TRIGGER } from "@/cashier/components/products/formStyles";
import { SHOP_SEASONS_KEY, useShopSeasons } from "@/cashier/api/useShopOptions";
import { catalogApi } from "@/cashier/api/catalogApi";

// Kept here so existing imports keep working; the list itself lives in
// shopOptions.js next to the other built-in fallbacks.
export { DEFAULT_SEASONS } from "@/cashier/lib/shopOptions";

const NONE = "__none__";

// The browser used to keep its own season list under this key (G13). It is
// no longer read: the managed list is the single source. What is still
// stored here is merged into the backend once, on first mount, and the key
// is then dropped.
const CUSTOM_SEASONS_STORAGE_KEY = "fihrist_custom_seasons";

function loadStoredCustomSeasons() {
  try {
    const raw = localStorage.getItem(CUSTOM_SEASONS_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((s) => typeof s === "string" && s.trim()) : [];
  } catch {
    return [];
  }
}

/**
 * منتقي الموسم:
 * - الخيارات من قائمة المواسم المُدارة للمتجر (أو المواسم الافتراضية إن لم يحفظ المتجر قائمته بعد).
 * - زر "+ موسم جديد" يضيف الموسم إلى قائمة المتجر في الخلفية، فيظهر لكل الأجهزة.
 */
export default function SeasonPicker({ value, onChange, placeholder = "اختر الموسم", noneLabel = "بدون موسم" }) {
  const { seasons } = useShopSeasons();
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [seasonName, setSeasonName] = useState("");
  const migratedRef = useRef(false);

  // One-time migration of the old browser list into the managed list.
  useEffect(() => {
    if (migratedRef.current) return;
    migratedRef.current = true;
    const stored = loadStoredCustomSeasons();
    if (!stored.length) {
      try { localStorage.removeItem(CUSTOM_SEASONS_STORAGE_KEY); } catch {}
      return;
    }
    (async () => {
      for (const name of stored) {
        try { await catalogApi.addShopSeason(name); } catch {}
      }
      try { localStorage.removeItem(CUSTOM_SEASONS_STORAGE_KEY); } catch {}
      queryClient.invalidateQueries({ queryKey: SHOP_SEASONS_KEY });
    })();
  }, [queryClient]);

  // A season the product already carries but the list no longer offers
  // still shows, so the product never loses its season silently.
  const allSeasons = useMemo(() => {
    const set = new Set(seasons);
    if (value && value !== NONE) {
      set.add(value);
    }
    return Array.from(set);
  }, [seasons, value]);

  async function handleSaveNew() {
    const clean = seasonName.trim();
    if (!clean) return;
    // Save to the managed list first: a season added here must exist for
    // the next product on the next device, not just in this browser.
    try {
      await catalogApi.addShopSeason(clean);
      queryClient.invalidateQueries({ queryKey: SHOP_SEASONS_KEY });
    } catch {
      // A duplicate (409) means the season is already there; anything
      // else still picks it for this product, the list just stays as is.
    }
    onChange(clean);
    setSeasonName("");
    setAdding(false);
  }

  if (adding) {
    return (
      <div className="flex flex-wrap items-center gap-[3px]">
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
    <div className="flex flex-wrap items-center gap-[3px]">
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
