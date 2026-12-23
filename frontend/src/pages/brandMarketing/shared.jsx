import React from "react";
import { api } from "@/lib/api";
import { bm, bmLocale, useBmLang } from "./i18n";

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
  inactive: "غير مفعّل", activating: "جارٍ التفعيل", active: "يعمل", paused: "متوقف مؤقتًا",
  draft: "مسودة", in_review: "بانتظار مراجعتك", changes_requested: "مطلوب تعديل",
  approved: "معتمد", rejected: "مرفوض", scheduled: "مجدول", published: "نُشر",
  verified: "نُشر وتُحقق منه", cancelled: "أُلغي", blocked: "متوقف لسبب",
  planned: "مخطط", superseded: "نسخة قديمة", running: "قيد التشغيل", done: "اكتملت",
  stopped: "توقفت", ambiguous: "النتيجة غير مؤكدة", gate_pending: "يُفحص قبل النشر",
  publishing: "يُنشر الآن", failed: "فشل", expired: "انتهت مدته",
  ok: "سليم", unreadable: "غير مقروء", unchecked: "لم يُفحص بعد",
  owned: "ملكك", licensed: "مرخّص", unknown: "حقوقه غير مؤكدة",
  restricted: "مقيد الحقوق", connected: "مرتبط", not_connected: "غير مرتبط",
  in_stock: "متاح", low_stock: "كمية قليلة", out_of_stock: "نافد",
  available: "متاح", unavailable: "غير متاح", shadow_only: "وضع تجريبي فقط",
  planned_not_scheduled_shadow: "موعد مخطط — غير مجدول فعليًا",
  planned_not_scheduled: "موعد مخطط — لم يُجدول بعد",
  linked_publish_record: "مرتبط بسجل نشر",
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
  view_status: "عرض الحالة", view_performance: "عرض الأداء",
  open_screen: "فتح الشاشات", explain_provenance: "شرح المصدر",
  request_post: "طلب منشور", request_campaign: "طلب حملة",
  request_week: "طلب خطة أسبوع", request_content: "طلب محتوى",
  pause: "اقتراح إيقاف", cancel_item: "اقتراح إلغاء عنصر",
  postpone_item: "اقتراح تأجيل عنصر",
};

const STATUS_EN = {
  inactive: "Not activated", activating: "Activating", active: "On", paused: "Paused",
  draft: "Draft", in_review: "Awaiting your review", changes_requested: "Changes requested",
  approved: "Approved", rejected: "Rejected", scheduled: "Scheduled", published: "Published",
  verified: "Published and verified", cancelled: "Cancelled", blocked: "Blocked",
  planned: "Planned", superseded: "Old version", running: "Running", done: "Completed",
  stopped: "Stopped", ambiguous: "Outcome uncertain", gate_pending: "Checked before publishing",
  publishing: "Publishing now", failed: "Failed", expired: "Expired",
  ok: "OK", unreadable: "Unreadable", unchecked: "Not checked yet",
  owned: "Yours", licensed: "Licensed", unknown: "Rights unconfirmed",
  restricted: "Restricted rights", connected: "Connected", not_connected: "Not connected",
  in_stock: "In stock", low_stock: "Low stock", out_of_stock: "Out of stock",
  available: "Available", unavailable: "Not available", shadow_only: "Trial mode only",
  planned_not_scheduled_shadow: "Planned time — not actually scheduled",
  planned_not_scheduled: "Planned time — not scheduled yet",
  linked_publish_record: "Linked to a publishing record",
};
const CHANNEL_EN = {
  facebook: "Facebook", instagram: "Instagram", messenger: "Messenger",
  whatsapp: "WhatsApp", tiktok: "TikTok", web: "Website",
};
const KIND_EN = { original: "Original", generated: "Generated", rendered: "Rendered", template: "Template" };
const LAYER_EN = {
  constitution: "Constitution", voice: "Brand voice", audience: "Audience",
  offers: "Offers", forbidden: "Forbidden",
};
const GRANT_EN = {
  view_status: "View status", view_performance: "View performance",
  open_screen: "Open screens", explain_provenance: "Explain provenance",
  request_post: "Request a post", request_campaign: "Request a campaign",
  request_week: "Request a week plan", request_content: "Request content",
  pause: "Propose a pause", cancel_item: "Propose cancelling an item",
  postpone_item: "Propose postponing an item",
};
const pick = (arMap, enMap, v, lang) => (lang === "en" ? enMap[v] : arMap[v]) || null;
export const ar = (v, lang = "ar") => pick(STATUS_AR, STATUS_EN, v, lang) || "—";
export const channelAr = (v, lang = "ar") =>
  pick(CHANNEL_AR, CHANNEL_EN, v, lang) || bm(lang, "قناة", "Channel");
export const kindAr = (v, lang = "ar") => pick(KIND_AR, KIND_EN, v, lang);
export const layerAr = (v, lang = "ar") => pick(LAYER_AR, LAYER_EN, v, lang);
export const grantAr = (v, lang = "ar") => pick(GRANT_AR, GRANT_EN, v, lang);
/** Media formats the backend actually emits (platform_specs
 * MEDIA_FORMATS: feed/carousel/story); post/reel kept for older rows.
 * Null for unknown values so callers say so instead of guessing. */
export const FORMAT_AR = {
  feed: "منشور", post: "منشور", carousel: "كاروسيل", story: "ستوري", reel: "ريل",
};
const FORMAT_EN = { feed: "Post", post: "Post", carousel: "Carousel", story: "Story", reel: "Reel" };
export const formatAr = (v, lang = "ar") => pick(FORMAT_AR, FORMAT_EN, v, lang);
export const fmtDate = (v, lang = "ar") =>
  v ? new Date(v).toLocaleString(bmLocale(lang), { dateStyle: "medium", timeStyle: "short" }) : bm(lang, "غير محدد", "Not set");
export const fmtDay = (v, lang = "ar") =>
  v ? new Date(v).toLocaleDateString(bmLocale(lang), { weekday: "long", day: "numeric", month: "long" }) : bm(lang, "غير محدد", "Not set");

/** Arabic-only error surface: never echo raw English detail. */
export function errorAr(e, fallback, lang = "ar") {
  const fb = fallback ?? bm(lang, "لم تكتمل العملية، حاول مرة أخرى.", "The action did not complete, try again.");
  if (e?.status === 404) return bm(lang, "تسويق البراند غير مفعّل بعد في هذه البيئة.", "Brand marketing is not activated in this environment yet.");
  if (e?.status === 403)
    return bm(lang, "تسويق البراند غير متاح لحسابك الحالي — ربما غير مشمول في خطتك أو لا تسمح به صلاحيتك.", "Brand marketing is not available to your current account — it may not be in your plan, or your permission does not allow it.");
  if (e?.status === 409) return bm(lang, "الجدولة تحتاج تفعيلًا كاملًا، الوضع الحالي تجهيز ومراجعة فقط.", "Scheduling needs full activation; the current mode is preparation and review only.");
  const msg = e?.message || "";
  if (lang !== "en" && msg && /[؀-ۿ]/.test(msg)) return msg;
  return fb;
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
    warn: "bg-warning/15 text-warning",
    ok: "bg-emerald-500/15 text-success dark:text-emerald-300",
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
  const lang = useBmLang();
  if (mode !== "shadow" && mode !== "off") return null;
  return (
    <p className="rounded-xl border border-warning/40 bg-warning/10 px-3 py-2 text-sm text-foreground" role="note">
      {mode === "shadow"
        ? bm(lang, "وضع تجريبي — تجهيز ومراجعة فقط، لا نشر ولا جدولة فعلية.", "Trial mode — preparation and review only, no real publishing or scheduling.")
        : bm(lang, "تسويق البراند متوقف الآن — لا نشر ولا جدولة فعلية.", "Brand marketing is stopped now — no real publishing or scheduling.")}
    </p>
  );
}

/**
 * Page read-model hook. Fires only when `enabled` (gates proven by the
 * shell) and `path` is set; returns { state, data, error, reload }.
 */
export function useMarketingData(path, { enabled = true } = {}) {
  const lang = useBmLang();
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
      setError(errorAr(e, bm(lang, "حدثت مشكلة في التحميل، حاول مرة أخرى بعد قليل.", "Something went wrong loading, try again shortly."), lang));
      setState("error");
      return null;
    }
  }, [enabled, path, lang]);

  React.useEffect(() => {
    reload();
  }, [reload]);

  return { state, data, error, reload, setData };
}

export function DataState({ state, error, emptyText, emptyCta, onRetry, children }) {
  const lang = useBmLang();
  if (state === "loading")
    return <p className="py-2 text-sm text-muted-foreground" aria-live="polite">{bm(lang, "جارٍ التحميل…", "Loading…")}</p>;
  if (state === "error")
    return (
      <div className="flex flex-wrap items-center gap-3 py-2 text-sm" role="alert">
        <p className="text-destructive">{error || bm(lang, "حدثت مشكلة في التحميل.", "Something went wrong loading.")}</p>
        {onRetry ? (
          <button type="button" className={btnGhost} onClick={onRetry}>{bm(lang, "حاول مرة أخرى", "Try again")}</button>
        ) : null}
      </div>
    );
  if (state === "empty") return <EmptyLine cta={emptyCta}>{emptyText}</EmptyLine>;
  return children;
}
