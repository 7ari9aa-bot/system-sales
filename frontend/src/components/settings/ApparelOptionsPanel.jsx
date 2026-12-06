/** The shop's own size sets and colours — the apparel case the map asks this section to survive.
 *
 * A shop that sells clothing does not want a hundred free-text attributes: it wants "Shirts:
 * S–XXL" and "Colours: white, navy, olive" defined once, and thousands of products pointing at
 * them. That is exactly what `GET/PUT /catalog/apparel/options` already stores, so this page
 * edits it rather than inventing a parallel attribute model.
 *
 * Saving replaces the whole list; resetting goes back to the built-in defaults the shop started
 * with (`DELETE /catalog/apparel/options`), which is why the button says so before it acts.
 *
 * Seasons and collections (G13, phase 6) are managed lists of their own
 * (`/catalog/apparel/seasons`, `/catalog/apparel/collections`): one spelling each,
 * renamed or retired per row. Retiring keeps old products' labels; deleting is
 * only for a row nothing points at.
 */
import React from "react";
import { Check, Loader2, Plus, RotateCcw, Save, Trash2 } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/dashboard/ui";

const EMPTY_SET = { name: "", sizes: "" };

/** One managed list — seasons or collections — edited a row at a time (G13, phase 6).
 * Each row is its own API call, so a rename never rewrites the other rows. */
function ManagedListCard({ kind, title, desc, emptyText, rows, setRows, isAr }) {
  const [newName, setNewName] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");

  const add = async () => {
    const name = newName.trim();
    if (!name || busy) return;
    setBusy(true);
    setError("");
    try {
      const created = await api(`/catalog/apparel/${kind}s`, {
        method: "POST",
        body: { name },
      });
      setRows((cur) => [...cur, created]);
      setNewName("");
    } catch (e) {
      setError(e?.message || "");
    } finally {
      setBusy(false);
    }
  };

  const rename = async (row, name) => {
    const clean = name.trim();
    if (!clean || clean === row.name) {
      setRows((cur) => cur.map((r) => (r.id === row.id ? { ...r, name: row.name } : r)));
      return;
    }
    try {
      const updated = await api(`/catalog/apparel/${kind}s/${row.id}`, {
        method: "PATCH",
        body: { name: clean },
      });
      setRows((cur) => cur.map((r) => (r.id === row.id ? updated : r)));
    } catch (e) {
      setError(e?.message || "");
      setRows((cur) => cur.map((r) => (r.id === row.id ? { ...r, name: row.name } : r)));
    }
  };

  const toggleActive = async (row) => {
    try {
      const updated = await api(`/catalog/apparel/${kind}s/${row.id}/active`, {
        method: "PATCH",
        body: { is_active: !row.is_active },
      });
      setRows((cur) => cur.map((r) => (r.id === row.id ? updated : r)));
    } catch (e) {
      setError(e?.message || "");
    }
  };

  const remove = async (row) => {
    try {
      await api(`/catalog/apparel/${kind}s/${row.id}`, { method: "DELETE" });
      setRows((cur) => cur.filter((r) => r.id !== row.id));
    } catch (e) {
      setError(e?.message || "");
    }
  };

  return (
    <SettingCard title={title} desc={desc}>
      {rows.length === 0 && (
        <p className="py-2 text-[13px] text-muted-foreground">{emptyText}</p>
      )}
      <div className="space-y-2">
        {rows.map((row) => (
          <div key={row.id} className="flex flex-wrap items-center gap-2">
            <Input
              className="w-40"
              value={row.name}
              aria-label={isAr ? "الاسم" : "Name"}
              onChange={(e) =>
                setRows((cur) =>
                  cur.map((r) => (r.id === row.id ? { ...r, name: e.target.value } : r)),
                )
              }
              onBlur={(e) => rename(row, e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.target.blur();
              }}
            />
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => toggleActive(row)}
            >
              {row.is_active
                ? isAr
                  ? "إيقاف"
                  : "Retire"
                : isAr
                  ? "إعادة"
                  : "Restore"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-label={isAr ? "حذف" : "Delete"}
              onClick={() => remove(row)}
            >
              <Trash2 className="h-4 w-4" />
            </Button>
            {!row.is_active && <Badge tone="muted">{isAr ? "متوقف" : "Retired"}</Badge>}
          </div>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Input
          className="w-40"
          value={newName}
          aria-label={isAr ? "اسم جديد" : "New name"}
          placeholder={isAr ? "اسم جديد" : "New name"}
          onChange={(e) => setNewName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") add();
          }}
        />
        <Button type="button" variant="outline" size="sm" disabled={busy} onClick={add}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
          <span className="ms-1.5">{isAr ? "إضافة" : "Add"}</span>
        </Button>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-[12.5px] text-destructive">
          {error}
        </p>
      )}
    </SettingCard>
  );
}

export default function ApparelOptionsPanel() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [customised, setCustomised] = React.useState(false);
  // [{ name, sizes }] — sizes kept as the comma string the owner typed.
  const [sets, setSets] = React.useState([]);
  // [{ name, hex }]
  const [colours, setColours] = React.useState([]);
  // [{ id, name, position, is_active }] — seasons and collections (G13, phase 6).
  const [seasons, setSeasons] = React.useState([]);
  const [collections, setCollections] = React.useState([]);

  const load = React.useCallback(async () => {
    const [res, seasonsRes, collectionsRes] = await Promise.all([
      api("/catalog/apparel/options"),
      api("/catalog/apparel/seasons"),
      api("/catalog/apparel/collections"),
    ]);
    setCustomised(Boolean(res?.customised));
    const sizeSets = res?.size_sets || {};
    setSets(
      Object.entries(sizeSets).map(([name, sizes]) => ({
        name,
        sizes: Array.isArray(sizes) ? sizes.join(", ") : String(sizes ?? ""),
      })),
    );
    setColours(
      (Array.isArray(res?.colours) ? res.colours : []).map((c) => ({
        name: c?.name ?? "",
        hex: c?.hex ?? "",
      })),
    );
    setSeasons(Array.isArray(seasonsRes) ? seasonsRes : []);
    setCollections(Array.isArray(collectionsRes) ? collectionsRes : []);
  }, []);

  React.useEffect(() => {
    let alive = true;
    load()
      .catch((e) => alive && setError(e?.message || t("settings.catalog.options.loadError")))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [load, t]);

  const patchSet = (i, changes) =>
    setSets((cur) => cur.map((s, idx) => (idx === i ? { ...s, ...changes } : s)));
  const patchColour = (i, changes) =>
    setColours((cur) => cur.map((c, idx) => (idx === i ? { ...c, ...changes } : c)));

  async function run(fn, okMessage) {
    setSaving(true);
    setNotice("");
    setError("");
    try {
      await fn();
      await load();
      setNotice(okMessage);
    } catch (e) {
      setError(e?.message || t("settings.catalog.options.saveError"));
    } finally {
      setSaving(false);
    }
  }

  const saveSizeSets = () => {
    const payload = {};
    for (const s of sets) {
      const name = s.name.trim();
      if (!name) continue;
      payload[name] = s.sizes
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
    }
    return run(
      () =>
        api("/catalog/apparel/options/size-sets", {
          method: "PUT",
          body: { size_sets: payload },
        }),
      t("settings.catalog.options.saved"),
    );
  };

  const saveColours = () =>
    run(
      () =>
        api("/catalog/apparel/options/colours", {
          method: "PUT",
          body: {
            colours: colours
              .filter((c) => c.name.trim())
              .map((c) => ({ name: c.name.trim(), hex: c.hex.trim() || null })),
          },
        }),
      t("settings.catalog.options.saved"),
    );

  const resetAll = () =>
    run(() => api("/catalog/apparel/options", { method: "DELETE" }), t("settings.catalog.options.reset"));

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-6 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.catalog.options.loading")}
      </div>
    );
  }

  return (
    <>
      {/* G12, phase 6: a variant has exactly two axes — size × colour. A third axis
          (fit, length, …) is not built, and the product form cannot invent one: the
          matrix, the SKU and the stock counts all assume two. This note states the
          limit where the owner edits the axes, instead of letting them discover it
          in the product form. */}
      <SettingCard title={isAr ? "محورا التركيبة" : "Variant axes"}>
        <p className="py-1 text-[13px] text-muted-foreground">
          {isAr
            ? "كل تركيبة (variant) لها محوران فقط: المقاس × اللون. لا يوجد محور ثالث — لو منتجك يحتاج تمييزًا إضافيًا (مثل القَصّة)، سجّله كمنتج منفصل أو ضمن اسم المقاس."
            : "Every variant has exactly two axes: size × colour. There is no third axis — if a product needs a further distinction (such as fit), record it as a separate product or inside the size name."}
        </p>
      </SettingCard>

      <SettingCard
        title={t("settings.catalog.options.sizes.title")}
        desc={t("settings.catalog.options.sizes.desc")}
      >
        {sets.length === 0 && (
          <p className="py-2 text-[13px] text-muted-foreground">
            {t("settings.catalog.options.sizes.empty")}
          </p>
        )}
        <div className="space-y-2">
          {sets.map((s, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <Input
                className="w-40"
                value={s.name}
                aria-label={t("settings.catalog.options.setName")}
                placeholder={t("settings.catalog.options.setName")}
                onChange={(e) => patchSet(i, { name: e.target.value })}
              />
              <Input
                className="min-w-48 flex-1"
                dir="ltr"
                value={s.sizes}
                aria-label={t("settings.catalog.options.setSizes")}
                placeholder="S, M, L, XL"
                onChange={(e) => patchSet(i, { sizes: e.target.value })}
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={t("settings.catalog.options.removeSet")}
                onClick={() => setSets((cur) => cur.filter((_, idx) => idx !== i))}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setSets((cur) => [...cur, { ...EMPTY_SET }])}
          >
            <Plus className="h-4 w-4" />
            <span className="ms-1.5">{t("settings.catalog.options.addSet")}</span>
          </Button>
          <Button type="button" size="sm" disabled={saving} onClick={saveSizeSets}>
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            <span className="ms-1.5">{t("policies.save")}</span>
          </Button>
        </div>
      </SettingCard>

      <SettingCard
        title={t("settings.catalog.options.colours.title")}
        desc={t("settings.catalog.options.colours.desc")}
      >
        {colours.length === 0 && (
          <p className="py-2 text-[13px] text-muted-foreground">
            {t("settings.catalog.options.colours.empty")}
          </p>
        )}
        <div className="space-y-2">
          {colours.map((c, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <Input
                className="w-40"
                value={c.name}
                aria-label={t("settings.catalog.options.colourName")}
                placeholder={t("settings.catalog.options.colourName")}
                onChange={(e) => patchColour(i, { name: e.target.value })}
              />
              <Input
                className="w-28"
                dir="ltr"
                value={c.hex}
                aria-label={t("settings.catalog.options.colourHex")}
                placeholder="#ffffff"
                onChange={(e) => patchColour(i, { hex: e.target.value })}
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={t("settings.catalog.options.removeColour")}
                onClick={() => setColours((cur) => cur.filter((_, idx) => idx !== i))}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setColours((cur) => [...cur, { name: "", hex: "" }])}
          >
            <Plus className="h-4 w-4" />
            <span className="ms-1.5">{t("settings.catalog.options.addColour")}</span>
          </Button>
          <Button type="button" size="sm" disabled={saving} onClick={saveColours}>
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            <span className="ms-1.5">{t("policies.save")}</span>
          </Button>
          {customised && (
            <Button type="button" variant="ghost" size="sm" disabled={saving} onClick={resetAll}>
              <RotateCcw className="h-4 w-4" />
              <span className="ms-1.5">{t("settings.catalog.options.resetAction")}</span>
            </Button>
          )}
          {!customised && <Badge tone="muted">{t("settings.catalog.options.builtIn")}</Badge>}
        </div>
        {notice && (
          <p className="mt-2 flex items-center gap-1 text-[12.5px] text-emerald-600">
            <Check className="h-3.5 w-3.5" /> {notice}
          </p>
        )}
        {error && (
          <p role="alert" className="mt-2 text-[12.5px] text-destructive">
            {error}
          </p>
        )}
      </SettingCard>

      <ManagedListCard
        kind="season"
        title={isAr ? "المواسم" : "Seasons"}
        desc={
          isAr
            ? "قائمة واحدة لكل موسم (مثل SS26) يختار منها نموذج المنتج بدل كتابة نص حر — فلا يظهر نفس الموسم بثلاث طرق كتابة مختلفة."
            : "One entry per season (such as SS26) that the product form offers instead of free text — so the same season never appears spelled three ways."
        }
        emptyText={isAr ? "لا مواسم بعد — أضف أول موسم." : "No seasons yet — add the first one."}
        rows={seasons}
        setRows={setSeasons}
        isAr={isAr}
      />

      <ManagedListCard
        kind="collection"
        title={isAr ? "المجموعات" : "Collections"}
        desc={
          isAr
            ? "قائمة واحدة لكل مجموعة (مثل رمضان) يختار منها نموذج المنتج بدل كتابة نص حر."
            : "One entry per collection (such as Ramadan) that the product form offers instead of free text."
        }
        emptyText={
          isAr ? "لا مجموعات بعد — أضف أول مجموعة." : "No collections yet — add the first one."
        }
        rows={collections}
        setRows={setCollections}
        isAr={isAr}
      />
    </>
  );
}
