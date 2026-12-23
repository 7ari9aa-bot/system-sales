import React from "react";
import { bm, useBmLang } from "../i18n";
import { api } from "@/lib/api";
import {
  DataState, Page, Pill, ar, btnGhost, btnPrimary, cardCls, errorAr,
  inputCls, KIND_AR, kindAr, useMarketingData,
} from "../shared";

/** المكتبة — real assets with rights/check state; search + kind filter
 * go to the server (slice D filters), never a local fake list. */
export default function LibraryPage({ enabled }) {
  const lang = useBmLang();
  const [q, setQ] = React.useState("");
  const [kind, setKind] = React.useState("");
  const [debouncedQ, setDebouncedQ] = React.useState("");
  React.useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);
  const PAGE_SIZE = 50;
  const params = new URLSearchParams();
  if (debouncedQ) params.set("q", debouncedQ);
  if (kind) params.set("kind", kind);
  params.set("limit", String(PAGE_SIZE));
  params.set("offset", "0");
  const lib = useMarketingData(`/marketing/workspace/library?${params}`, { enabled });
  // Extra pages appended by «عرض المزيد»; reset whenever the filter (and
  // therefore the first page) changes.
  const [extra, setExtra] = React.useState({ assets: [], hasMore: false, total: null, truncated: false });
  const [loadingMore, setLoadingMore] = React.useState(false);
  const filterKey = `${debouncedQ}|${kind}`;
  const lastFilterRef = React.useRef(filterKey);
  React.useEffect(() => {
    if (lastFilterRef.current !== filterKey) {
      lastFilterRef.current = filterKey;
      setExtra({ assets: [], hasMore: false, total: null, truncated: false });
    }
  }, [filterKey]);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [form, setForm] = React.useState({ kind: "generated", title: "", storage_ref: "", rights_status: "unknown" });

  const act = async (fn) => {
    if (!enabled || busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
      await lib.reload();
    } catch (e) {
      setError(errorAr(e, undefined, lang));
    } finally {
      setBusy(false);
    }
  };

  // One source only: templates already ride inside assets/items as
  // kind="template"; rendering data.templates too duplicated every one.
  const firstPage = lib.data?.assets || lib.data?.items || [];
  const seen = new Set(firstPage.map((a) => `${a.source || "asset"}-${a.id}`));
  const assets = [
    ...firstPage,
    ...extra.assets.filter((a) => !seen.has(`${a.source || "asset"}-${a.id}`)),
  ];
  const total = extra.total ?? lib.data?.total ?? assets.length;
  const hasMore = extra.assets.length > 0 || extra.total != null
    ? extra.hasMore
    : Boolean(lib.data?.has_more);
  const truncated = Boolean(lib.data?.truncated || extra.truncated);
  const filtering = Boolean(debouncedQ || kind);

  const loadMore = async () => {
    if (!enabled || loadingMore || !hasMore) return;
    setLoadingMore(true);
    setError("");
    try {
      const next = new URLSearchParams();
      if (debouncedQ) next.set("q", debouncedQ);
      if (kind) next.set("kind", kind);
      next.set("limit", String(PAGE_SIZE));
      next.set("offset", String(assets.length));
      const data = await api(`/marketing/workspace/library?${next}`);
      setExtra((current) => ({
        assets: [...current.assets, ...(data?.assets || data?.items || [])],
        hasMore: Boolean(data?.has_more),
        total: data?.total ?? current.total,
        truncated: Boolean(data?.truncated),
      }));
    } catch (e) {
      setError(errorAr(e, undefined, lang));
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <Page
      title={bm(lang, "المكتبة", "Library")}
      subtitle={bm(lang, "أصول أصلية ومولّدة ومُصيّرة وقوالب — بحالة فحص وحقوق واستخدام لكل أصل.", "Original, generated and rendered assets and templates — with check, rights and usage state for each.")}
      actions={
        <div className="flex flex-wrap gap-2">
          <input className={`${inputCls} w-52`} dir="auto" value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={bm(lang, "ابحث في المكتبة…", "Search the library…")} aria-label={bm(lang, "بحث في المكتبة", "Search the library")} />
          <select className={`${inputCls} w-36`} value={kind}
            onChange={(e) => setKind(e.target.value)} aria-label={bm(lang, "نوع الأصل", "Asset type")}>
            <option value="">{bm(lang, "كل الأنواع", "All types")}</option>
            {Object.keys(KIND_AR).map((id) => (
              <option key={id} value={id}>{kindAr(id, lang)}</option>
            ))}
          </select>
        </div>
      }
    >
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}
      {lib.state === "ready" && lib.data?.counts
        && Object.values(lib.data.counts).some((v) => v > 0) ? (
        <p className="text-sm text-muted-foreground">
          {Object.entries(lib.data.counts)
            .filter(([, v]) => v > 0)
            .map(([k, v]) => `${kindAr(k, lang) || bm(lang, "أصول", "Assets")}: ${v}`).join(" — ")}
        </p>
      ) : null}

      <DataState
        state={lib.state === "ready" && assets.length === 0 ? "empty" : lib.state}
        error={lib.error}
        onRetry={lib.reload}
        emptyText={filtering
          ? bm(lang, "لا توجد أصول مطابقة لبحثك.", "No assets match your search.")
          : bm(lang, "المكتبة فارغة بعد. أضف صور منتجات أو سجّل أصلًا من الأسفل.", "The library is empty. Add product images or register an asset below.")}
      >
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {assets.map((a) => (
            <article key={`${a.source || "asset"}-${a.id}`} className={cardCls}>
              {a.storage_ref && /^https?:/.test(a.storage_ref) ? (
                <img src={a.storage_ref} alt={a.title || bm(lang, "أصل تسويقي", "Marketing asset")}
                  className="h-28 w-full rounded-xl border border-border object-cover" />
              ) : (
                <p className="grid h-28 place-items-center rounded-xl border border-dashed border-border text-xs text-muted-foreground">
{bm(lang, "لا توجد صورة معاينة", "No preview image")}
</p>
              )}
              <p className="font-medium text-foreground" dir="auto">{a.title || bm(lang, "أصل دون عنوان", "Untitled asset")}</p>
              <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                <Pill>{kindAr(a.kind, lang) || bm(lang, "أصل", "Asset")}</Pill>
                <span>{bm(lang, "فحص:", "Check:")} {ar(a.check_status, lang)}</span>
                <span>{bm(lang, "— حقوق:", "— Rights:")} {ar(a.rights_status, lang)}</span>
                <span>{bm(lang, "— استخدام:", "— Usage:")} <bdi>{a.usage_count ?? 0}</bdi></span>
                {a.width ? <span>— <bdi>{a.width}×{a.height}</bdi></span> : null}
                {a.version != null ? <span>{bm(lang, "— إصدار", "— Version")} <bdi>{a.version}</bdi></span> : null}
              </p>
              {a.source === "library_assets" ? (
                <div className="flex flex-wrap gap-1">
                  {["owned", "licensed", "restricted"].map((r) => (
                    <button key={r} type="button" className={btnGhost} disabled={busy}
                      aria-pressed={a.rights_status === r}
                      onClick={() => act(() => api(
                        `/marketing/workspace/library/assets/${a.id}/rights`,
                        { method: "POST", body: { rights_status: r } }))}>
{bm(lang, "حقوق:", "Rights:")} {ar(r, lang)}
                    </button>
                  ))}
                </div>
              ) : null}
            </article>
          ))}
        </div>
      </DataState>

      {lib.state === "ready" && assets.length > 0 ? (
        <div className="space-y-2 text-center">
          <p className="text-sm text-muted-foreground" data-testid="bm-library-total">
{bm(lang, "عرض", "Showing")} <bdi>{assets.length}</bdi> {bm(lang, "من", "of")} <bdi>{total}</bdi> {bm(lang, "أصل", "assets")}
{hasMore ? bm(lang, " — يوجد المزيد بعد", " — more available") : ""}
          </p>
          {truncated ? (
            <p
              className="rounded-xl border border-warning/40 bg-warning/10 px-3 py-2 text-sm"
              role="note"
              data-testid="bm-library-truncated"
            >
{bm(lang, "المكتبة كبيرة، وهذه النتائج من أول جزء فُحص فقط — ابحث أو صفِّ بالنوع للوصول إلى بقية الأصول.", "The library is large and these results are from the first part checked only — search or filter by type to reach the rest.")}
</p>
          ) : null}
          {hasMore ? (
            <button type="button" className={btnGhost} disabled={loadingMore}
              onClick={loadMore} data-testid="bm-library-more">
              {loadingMore ? bm(lang, "جارٍ التحميل…", "Loading…") : bm(lang, "عرض المزيد", "Show more")}
            </button>
          ) : null}
        </div>
      ) : null}

      {/* Registering waits for the library read (ready or honestly
          empty); under loading/error it was an action button before
          any data existed. */}
      {lib.state === "ready" || lib.state === "empty" ? (
      <details className={cardCls}>
        <summary className="min-h-11 cursor-pointer font-semibold text-foreground">{bm(lang, "سجّل أصل", "Register an asset")}</summary>
        <div className="space-y-3 pt-2">
          <label className="block text-sm">{bm(lang, "النوع", "Type")}
<select className={inputCls} value={form.kind}
              onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              <option value="generated">{bm(lang, "مولّدة", "Generated")}</option>
              <option value="template">{bm(lang, "قالب", "Template")}</option>
              <option value="original">{bm(lang, "أصلية", "Original")}</option>
            </select>
          </label>
          <label className="block text-sm">{bm(lang, "العنوان", "Title")}
<input className={inputCls} dir="auto" value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </label>
          <label className="block text-sm">{bm(lang, "مرجع التخزين", "Storage reference")}
<input className={inputCls} dir="ltr" value={form.storage_ref}
              onChange={(e) => setForm({ ...form, storage_ref: e.target.value })} />
          </label>
          <label className="block text-sm">{bm(lang, "الحقوق", "Rights")}
<select className={inputCls} value={form.rights_status}
              onChange={(e) => setForm({ ...form, rights_status: e.target.value })}>
              <option value="unknown">{bm(lang, "غير مؤكدة", "Unconfirmed")}</option>
              <option value="owned">{bm(lang, "ملكي", "Mine")}</option>
              <option value="licensed">{bm(lang, "مرخّص", "Licensed")}</option>
              <option value="restricted">{bm(lang, "مقيد", "Restricted")}</option>
            </select>
          </label>
          <button type="button" className={btnPrimary}
            disabled={busy || !form.title || !form.storage_ref}
            onClick={() => act(() => api("/marketing/workspace/library/assets",
              { method: "POST", body: form }))}>
{bm(lang, "سجّل الأصل", "Register the asset")}
</button>
          <p className="text-xs text-muted-foreground">{bm(lang, "التسجيل ليس فحصًا: يبدأ الأصل «لم يُفحص بعد» حتى يُقاس فعليًا.", "Registering is not checking: the asset starts as \"not checked yet\" until it is actually measured.")}</p>
        </div>
      </details>
      ) : null}
    </Page>
  );
}
