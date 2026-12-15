import React from "react";
import { api } from "@/lib/api";

/** Shared bits for the Brand Marketing pages: Arabic labels, compact
 * page chrome, one-line empty states, and the data hook. No huge cards,
 * no raw ids/kinds on screen — labels are human or absent. */

export const btn =
  "inline-flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-2 disabled:cursor-not-allowed disabled:opacity-50";
export const btnPrimary = `${btn} bg-foreground text-background hover:opacity-90`;
export const btnGhost = `${btn} border border-border bg-card text-foreground hover:bg-surface`;
export const inputCls =
  "min-h-11 w-full rounded-xl border border-border bg-card px-3 py-2 text-sm text-foreground outline-none placeholder:text-muted-foreground focus:border-foreground/40";
export const cardCls = "space-y-3 rounded-2xl border border-border bg-card p-4";

export const STATUS_AR = {
  inactive: "مش مفعّل", activating: "بيتفعّل", active: "شغال", paused: "واقف مؤقتا",
  draft: "مسودة", in_review: "مستني مراجعتك", changes_requested: "مطلوب تعديل",
  approved: "معتمد", rejected: "مرفوض", scheduled: "متجدول", published: "اتنشر",
  verified: "اتنشر واتأكد", cancelled: "اتلغى", blocked: "متوقف لسبب",
  planned: "مخطط", superseded: "نسخة قديمة", running: "شغالة", done: "خلصت",
  stopped: "وقفت", ambiguous: "النتيجة مش مؤكدة", gate_pending: "بيتفحص قبل النشر",
  publishing: "بيتنشر دلوقتي", failed: "فشل", expired: "انتهى وقته",
  ok: "سليم", unreadable: "مش مقروء", unchecked: "لسه ما اتفحصش",
  owned: "ملكك", licensed: "مرخّص", unknown: "حقوقه مش مؤكدة",
  restricted: "مقيد الحقوق", connected: "مربوط", not_connected: "مش مربوط",
  in_stock: "متاح", low_stock: "كمية قليلة", out_of_stock: "نافد",
  available: "متاح", unavailable: "مش متاح", shadow_only: "وضع تجريبي بس",
  planned_not_scheduled_shadow: "موعد مخطط — مش متجدول فعليا",
  planned_not_scheduled: "موعد مخطط — لسه ما اتجدولش",
  linked_publish_record: "مربوط بسجل نشر",
};
export const CHANNEL_AR = {
  facebook: "فيسبوك", instagram: "إنستجرام", messenger: "ماسنجر",
  whatsapp: "واتساب", tiktok: "تيك توك", web: "الموقع",
};
export const KIND_AR = {
  original: "أصلية", generated: "مولّدة", rendered: "مُصيّرة", template: "قالب",
};
export const LAYER_AR = {
  constitution: "الدستور", voice: "نبرة البراند", audience: "الجمهور",
  offers: "العروض", forbidden: "الممنوعات",
};
export const GRANT_AR = {
  view_status: "يشوف الحالة", view_performance: "يشوف الأداء",
  open_screen: "يفتح شاشات", explain_provenance: "يشرح المصدر",
  request_post: "يطلب بوست", request_campaign: "يطلب حملة",
  request_week: "يطلب خطة أسبوع", request_content: "يطلب محتوى",
  pause: "يقترح إيقاف", cancel_item: "يقترح إلغاء عنصر",
  postpone_item: "يقترح تأجيل عنصر",
};

export const ar = (v) => STATUS_AR[v] || "—";
export const channelAr = (v) => CHANNEL_AR[v] || "قناة";
/** Media formats the backend actually emits (platform_specs
 * MEDIA_FORMATS: feed/carousel/story); post/reel kept for older rows.
 * Null for unknown values so callers say so instead of guessing. */
export const FORMAT_AR = {
  feed: "بوست", post: "بوست", carousel: "كاروسيل", story: "ستوري", reel: "ريل",
};
export const formatAr = (v) => FORMAT_AR[v] || null;
export const fmtDate = (v) =>
  v ? new Date(v).toLocaleString("ar-EG", { dateStyle: "medium", timeStyle: "short" }) : "مش متحدد";
export const fmtDay = (v) =>
  v ? new Date(v).toLocaleDateString("ar-EG", { weekday: "long", day: "numeric", month: "long" }) : "مش متحدد";

/** Arabic-only error surface: never echo raw English detail. */
export function errorAr(e, fallback = "العملية ما كملتش، جرّب تاني.") {
  if (e?.status === 404) return "تسويق البراند مش مفعّل لسه في البيئة دي.";
  if (e?.status === 403)
    return "تسويق البراند مش متاح لحسابك الحالي — ممكن يكون مش داخل خطتك أو صلاحيتك ما تسمحش بيه.";
  if (e?.status === 409) return "الجدولة محتاجة تفعيل كامل، الوضع الحالي تجهيز ومراجعة بس.";
  const msg = e?.message || "";
  if (msg && /[؀-ۿ]/.test(msg)) return msg;
  return fallback;
}

/** Compact page chrome: title row + scrollable content column. */
export function Page({ title, subtitle, actions, children }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto" data-testid="bm-page">
      {/* pb-28 clears the floating voice orb on full-height pages. */}
      <div className="mx-auto w-full max-w-4xl space-y-4 px-4 pb-28 pt-5 sm:px-6">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-xl font-bold text-foreground">{title}</h1>
            {subtitle ? <p className="mt-0.5 text-sm text-muted-foreground">{subtitle}</p> : null}
          </div>
          {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
        </header>
        {children}
      </div>
    </div>
  );
}

/** One quiet line, never a huge card. */
export function EmptyLine({ children, cta }) {
  return (
    <div className="flex flex-wrap items-center gap-3 py-2 text-sm text-muted-foreground">
      <p>{children}</p>
      {cta}
    </div>
  );
}

export function Section({ title, children, action }) {
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[15px] font-semibold text-foreground">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Pill({ children, tone = "muted" }) {
  const tones = {
    muted: "bg-surface text-muted-foreground",
    warn: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
    ok: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
    bad: "bg-destructive/10 text-destructive",
  };
  return (
    <span className={`inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-xs font-medium ${tones[tone] || tones.muted}`}>
      {children}
    </span>
  );
}

/** The one shadow warning per screen. Unknown mode (data not loaded
 * yet) shows nothing instead of guessing, and "off" is not labelled
 * as the trial mode. Pages must not repeat this warning in footers
 * or section notes. */
export function ShadowNote({ mode }) {
  if (mode !== "shadow" && mode !== "off") return null;
  return (
    <p className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-foreground" role="note">
      {mode === "shadow"
        ? "وضع تجريبي — تجهيز ومراجعة بس، مفيش نشر ولا جدولة فعلية."
        : "تسويق البراند مقفول دلوقتي — مفيش نشر ولا جدولة فعلية."}
    </p>
  );
}

/**
 * Page read-model hook. Fires only when `enabled` (gates proven by the
 * shell) and `path` is set; returns { state, data, error, reload }.
 */
export function useMarketingData(path, { enabled = true } = {}) {
  const [state, setState] = React.useState("loading");
  const [data, setData] = React.useState(null);
  const [error, setError] = React.useState("");
  const seqRef = React.useRef(0);
  const pathRef = React.useRef(null);

  const reload = React.useCallback(async () => {
    if (!enabled || !path) return null;
    const seq = ++seqRef.current;
    // A new path (filter/search change) is a new question: show the
    // loading state instead of presenting the previous answer as if
    // it matched the new filter. A same-path reload after a mutation
    // keeps the ready data on screen (no flicker).
    const pathChanged = pathRef.current !== path;
    pathRef.current = path;
    setState((s) => (pathChanged || s !== "ready" ? "loading" : s));
    try {
      const result = await api(path);
      if (seqRef.current !== seq) return null;
      setData(result);
      setError("");
      setState(result?.empty ? "empty" : "ready");
      return result;
    } catch (e) {
      if (seqRef.current !== seq) return null;
      setError(errorAr(e, "حصلت مشكلة في التحميل، جرّب تاني بعد شوية."));
      setState("error");
      return null;
    }
  }, [enabled, path]);

  React.useEffect(() => {
    reload();
  }, [reload]);

  return { state, data, error, reload, setData };
}

export function DataState({ state, error, emptyText, emptyCta, onRetry, children }) {
  if (state === "loading")
    return <p className="py-2 text-sm text-muted-foreground" aria-live="polite">بنحمّل…</p>;
  if (state === "error")
    return (
      <div className="flex flex-wrap items-center gap-3 py-2 text-sm" role="alert">
        <p className="text-destructive">{error || "حصلت مشكلة في التحميل."}</p>
        {onRetry ? (
          <button type="button" className={btnGhost} onClick={onRetry}>جرّب تاني</button>
        ) : null}
      </div>
    );
  if (state === "empty") return <EmptyLine cta={emptyCta}>{emptyText}</EmptyLine>;
  return children;
}
