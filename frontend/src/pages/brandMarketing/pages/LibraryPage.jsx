import React from "react";
import { api } from "@/lib/api";
import {
  DataState, Page, Pill, ar, btnGhost, btnPrimary, cardCls, errorAr,
  inputCls, KIND_AR, useMarketingData,
} from "../shared";

/** المكتبة — real assets with rights/check state; search + kind filter
 * go to the server (slice D filters), never a local fake list. */
export default function LibraryPage({ enabled }) {
  const [q, setQ] = React.useState("");
  const [kind, setKind] = React.useState("");
  const [debouncedQ, setDebouncedQ] = React.useState("");
  React.useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);
  const params = new URLSearchParams();
  if (debouncedQ) params.set("q", debouncedQ);
  if (kind) params.set("kind", kind);
  const lib = useMarketingData(
    `/marketing/workspace/library${params.toString() ? `?${params}` : ""}`,
    { enabled },
  );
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
      setError(errorAr(e));
    } finally {
      setBusy(false);
    }
  };

  const assets = lib.data?.assets || lib.data?.items || [];
  const templates = lib.data?.templates || [];
  const filtering = Boolean(debouncedQ || kind);

  return (
    <Page
      title="المكتبة"
      subtitle="أصول أصلية ومولّدة ومُصيّرة وقوالب — بحالة فحص وحقوق واستخدام لكل أصل."
      actions={
        <div className="flex flex-wrap gap-2">
          <input className={`${inputCls} w-52`} dir="auto" value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="دوّر في المكتبة…" aria-label="بحث في المكتبة" />
          <select className={`${inputCls} w-36`} value={kind}
            onChange={(e) => setKind(e.target.value)} aria-label="نوع الأصل">
            <option value="">كل الأنواع</option>
            {Object.entries(KIND_AR).map(([id, label]) => (
              <option key={id} value={id}>{label}</option>
            ))}
          </select>
        </div>
      }
    >
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}
      {lib.data?.counts && Object.keys(lib.data.counts).length > 0 ? (
        <p className="text-sm text-muted-foreground">
          {Object.entries(lib.data.counts).map(([k, v]) => `${KIND_AR[k] || "أصول"}: ${v}`).join(" — ")}
        </p>
      ) : null}

      <DataState
        state={lib.state === "ready" && assets.length === 0 && templates.length === 0 ? "empty" : lib.state}
        error={lib.error}
        onRetry={lib.reload}
        emptyText={filtering
          ? "مفيش أصول مطابقة لبحثك."
          : "المكتبة فاضية لسه. ضيف صور منتجات أو سجّل أصل من تحت."}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          {assets.map((a) => (
            <article key={`${a.source || "asset"}-${a.id}`} className={cardCls}>
              {a.storage_ref && /^https?:/.test(a.storage_ref) ? (
                <img src={a.storage_ref} alt={a.title || "أصل تسويقي"}
                  className="h-40 w-full rounded-xl border border-border object-contain" />
              ) : null}
              <p className="font-medium text-foreground" dir="auto">{a.title || "أصل من غير عنوان"}</p>
              <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                <Pill>{KIND_AR[a.kind] || "أصل"}</Pill>
                <span>فحص: {ar(a.check_status)}</span>
                <span>— حقوق: {ar(a.rights_status)}</span>
                <span>— استخدام: <bdi>{a.usage_count ?? 0}</bdi></span>
                {a.width ? <span>— <bdi>{a.width}×{a.height}</bdi></span> : null}
              </p>
              {a.source === "library_assets" ? (
                <div className="flex flex-wrap gap-1">
                  {["owned", "licensed", "restricted"].map((r) => (
                    <button key={r} type="button" className={btnGhost} disabled={busy}
                      aria-pressed={a.rights_status === r}
                      onClick={() => act(() => api(
                        `/marketing/workspace/library/assets/${a.id}/rights`,
                        { method: "POST", body: { rights_status: r } }))}>
                      حقوق: {ar(r)}
                    </button>
                  ))}
                </div>
              ) : null}
            </article>
          ))}
          {templates.map((t) => (
            <article key={t.id} className={cardCls}>
              <p className="font-medium text-foreground" dir="auto">{t.title}</p>
              <p className="text-xs text-muted-foreground">
                قالب — إصدار <bdi>{t.version}</bdi> — استخدام: <bdi>{t.usage_count}</bdi> —
                حقوق: {ar(t.rights_status)} — فحص: {ar(t.check_status)}
              </p>
            </article>
          ))}
        </div>
      </DataState>

      <details className={cardCls}>
        <summary className="min-h-11 cursor-pointer font-semibold text-foreground">سجّل أصل</summary>
        <div className="space-y-3 pt-2">
          <label className="block text-sm">النوع
            <select className={inputCls} value={form.kind}
              onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              <option value="generated">مولّدة</option>
              <option value="template">قالب</option>
              <option value="original">أصلية</option>
            </select>
          </label>
          <label className="block text-sm">العنوان
            <input className={inputCls} dir="auto" value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </label>
          <label className="block text-sm">مرجع التخزين
            <input className={inputCls} dir="ltr" value={form.storage_ref}
              onChange={(e) => setForm({ ...form, storage_ref: e.target.value })} />
          </label>
          <label className="block text-sm">الحقوق
            <select className={inputCls} value={form.rights_status}
              onChange={(e) => setForm({ ...form, rights_status: e.target.value })}>
              <option value="unknown">مش مؤكدة</option>
              <option value="owned">ملكي</option>
              <option value="licensed">مرخّص</option>
              <option value="restricted">مقيد</option>
            </select>
          </label>
          <button type="button" className={btnPrimary}
            disabled={busy || !form.title || !form.storage_ref}
            onClick={() => act(() => api("/marketing/workspace/library/assets",
              { method: "POST", body: form }))}>
            سجّل الأصل
          </button>
          <p className="text-xs text-muted-foreground">التسجيل مش فحص: الأصل بيبدأ «لسه ما اتفحصش» لحد ما يتقاس فعليا.</p>
        </div>
      </details>
    </Page>
  );
}
