import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Lock } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import useApplicationPlanGate from "@/hooks/useApplicationPlanGate";
import { BRAND_MARKETING_APPLICATION } from "@/lib/planGate";

/**
 * Brand Marketing workspace: approval, week plan, studio, library,
 * brand brain, insights, accounts, chat — one screen, no extra pages.
 * Publishing only after merchant approval of the full preview; the
 * assistant/chat can never approve, publish, or raise autonomy.
 * Backend flag off -> 404 -> honest Arabic message.
 */

const btn =
  "min-h-12 min-w-12 rounded-lg px-4 py-2 text-sm focus-visible:outline-2 disabled:opacity-50";
const btnPrimary = `${btn} bg-black text-white`;
const btnGhost = `${btn} border`;
const cardCls = "space-y-3 rounded-xl border p-4";
const inputCls = "min-h-12 w-full rounded-lg border px-3 py-2 text-sm";

const STATUS_AR = {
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
};
const CHANNEL_AR = { facebook: "فيسبوك", instagram: "إنستجرام", messenger: "ماسنجر", whatsapp: "واتساب", web: "الموقع" };
const KIND_AR = {
  original: "أصلية", generated: "مولّدة", rendered: "مُصيّرة", template: "قالب",
};
const LAYER_AR = {
  constitution: "الدستور", voice: "نبرة البراند", audience: "الجمهور",
  offers: "العروض", forbidden: "الممنوعات",
};
const GRANT_AR = {
  view_status: "يشوف الحالة", view_performance: "يشوف الأداء",
  open_screen: "يفتح شاشات", explain_provenance: "يشرح المصدر",
  request_post: "يطلب بوست", request_campaign: "يطلب حملة",
  request_week: "يطلب خطة أسبوع", request_content: "يطلب محتوى",
  pause: "يقترح إيقاف", cancel_item: "يقترح إلغاء عنصر",
  postpone_item: "يقترح تأجيل عنصر",
};
const TABS = [
  ["approval", "الموافقة"], ["week", "خطة الأسبوع"], ["studio", "الاستوديو"],
  ["library", "المكتبة"], ["brand", "عقل البراند"], ["insights", "الرؤى"],
  ["accounts", "الحسابات"], ["chat", "الشات"],
];

/** Deep links: /brand-marketing/<tab> (and the old /marketing/<tab>,
 * redirected with its subpath intact) open that tab; ?tab= still works.
 * Unknown segments fall back to approval instead of a second 404 page —
 * while the flag is off every subpath shows the same clear screen. */
const TAB_ALIASES = { overview: "approval", "brand-brain": "brand", "week-plan": "week" };
export function tabFromPath(pathname, search = "") {
  const segment = (pathname || "").replace(/^\/(brand-marketing|marketing)\/?/, "").split("/")[0];
  const fromPath = TAB_ALIASES[segment] || segment;
  if (TABS.some(([id]) => id === fromPath)) return fromPath;
  const wanted = new URLSearchParams(search || "").get("tab");
  return TABS.some(([id]) => id === wanted) ? wanted : "approval";
}

const ar = (v) => STATUS_AR[v] || v || "—";
const channelAr = (v) => CHANNEL_AR[v] || v || "—";
const fmtDate = (v) => (v ? new Date(v).toLocaleString("ar-EG") : "مش متحدد");

/** Arabic-only error surface: never echo raw English detail. */
function errorAr(e, fallback = "العملية ما كملتش، جرّب تاني.") {
  if (e?.status === 404) return "تسويق البراند مش مفعّل لسه في البيئة دي.";
  // 403 is ambiguous here: the whole marketing router sits behind the
  // growth.marketing plan entitlement AND writes need marketing:write,
  // and the backend deliberately hides which gate closed. Blaming edit
  // permission on a plain load misled merchants whose plan lacks it.
  if (e?.status === 403)
    return "تسويق البراند مش متاح لحسابك الحالي — ممكن يكون مش داخل خطتك أو صلاحيتك ما تسمحش بيه.";
  if (e?.status === 409) return "الجدولة محتاجة تفعيل كامل، الوضع الحالي تجهيز ومراجعة بس.";
  const msg = e?.message || "";
  // Envelope message is Arabic when the backend wrote one; anything
  // Latin-heavy is a raw detail we refuse to show the merchant.
  if (msg && /[؀-ۿ]/.test(msg)) return msg;
  return fallback;
}

function Empty({ children, cta }) {
  return (
    <div className={`${cardCls} text-sm`}>
      <p>{children}</p>
      {cta}
    </div>
  );
}

function SectionState({ state, emptyText, children }) {
  if (state === "loading") return <p className={cardCls}>بنحمّل…</p>;
  if (state === "error")
    return <p className={cardCls}>حصلت مشكلة في التحميل، جرّب تاني بعد شوية.</p>;
  if (state === "empty") return <Empty>{emptyText}</Empty>;
  return children;
}

/** Decision / confirmation / clarification / provenance / status cards.
 * Decisions and confirmations execute only from these cards — free-text
 * approval in chat approves nothing. */
function Card({ card, busy, onDecide, onConfirm, onSelect, onNavigate }) {
  if (!card) return null;
  if (card.kind === "decision") {
    return (
      <article className="space-y-2 rounded-xl border-2 border-black/60 p-4" aria-label="كارت قرار">
        <h3 className="font-semibold">{card.title}</h3>
        {card.headline ? <p className="text-sm" dir="auto">{card.headline}</p> : null}
        <p className="text-xs opacity-70">نسخة رقم <bdi>{card.revision}</bdi> — {card.note}</p>
        <div className="flex flex-wrap gap-2">
          {card.actions.map((a) => (
            <button key={a.id} className={a.id === "approved" ? btnPrimary : btnGhost}
              disabled={busy} onClick={() => onDecide(card.spec_id, a.id)}>
              {a.label}
            </button>
          ))}
        </div>
      </article>
    );
  }
  if (card.kind === "confirmation") {
    return (
      <article className="space-y-2 rounded-xl border-2 border-amber-600/60 p-4" aria-label="كارت تأكيد">
        <h3 className="font-semibold">{card.title}</h3>
        {card.preview?.diff ? (
          <ul className="space-y-1 text-sm">
            {card.preview.diff.map((d, i) => (
              <li key={i}><bdi dir="ltr">{d.path}</bdi>: <span dir="auto">{String(d.before ?? "—")}</span> ← <span dir="auto">{String(d.after ?? "—")}</span></li>
            ))}
          </ul>
        ) : null}
        {card.preview?.effect ? <p className="text-sm">{card.preview.effect}</p> : null}
        <p className="text-xs opacity-70">
          {card.note} التأكيد بينتهي {new Date(card.expires_at).toLocaleTimeString("ar-EG")}.
        </p>
        <button className={btnPrimary} disabled={busy}
          onClick={() => onConfirm(card.confirmation_token)}>أكّد التنفيذ</button>
      </article>
    );
  }
  if (card.kind === "clarification") {
    return (
      <article className="space-y-2 rounded-xl border p-4" aria-label="اختيار العنصر">
        <h3 className="font-semibold">{card.title}</h3>
        <p className="text-sm opacity-80">{card.reason}</p>
        <div className="flex flex-wrap gap-2">
          {(card.candidates || []).map((c) => (
            <button key={`${c.kind}-${c.id}`} className={btnGhost} disabled={busy}
              onClick={() => onSelect(c)}><span dir="auto">{c.headline || c.title || c.id}</span></button>
          ))}
        </div>
      </article>
    );
  }
  if (card.kind === "provenance") {
    return (
      <article className="space-y-2 rounded-xl border p-4 text-sm" aria-label="مصدر العنصر">
        <h3 className="font-semibold">{card.title}</h3>
        {card.source ? (
          <p>المصدر: {card.source} — كتبه <bdi>{card.authored_by}</bdi>
            {card.backdrop_generated ? " — الخلفية مولّدة بالذكاء الاصطناعي" : ""}
            {card.product_image_locked ? " — صورة المنتج حقيقية ومقفولة" : ""}</p>
        ) : null}
        {card.facts_note ? <p className="opacity-80">{card.facts_note}</p> : null}
        {(card.revisions || []).map((r) => (
          <p key={r.revision} className="text-xs opacity-70">
            نسخة <bdi>{r.revision}</bdi> بواسطة <bdi>{r.author}</bdi>
            {r.changed_paths?.length ? ` — اتغيّر: ${r.changed_paths.join("، ")}` : ""}
          </p>
        ))}
        {card.approval ? (
          <p>الموافقة: {card.approval.live
            ? `سارية من ${card.approval.decided_by}` : "مش سارية على النسخة الحالية"}</p>
        ) : null}
      </article>
    );
  }
  if (card.kind === "status" || card.kind === "performance") {
    return (
      <article className="space-y-2 rounded-xl border p-4 text-sm" aria-label={card.title}>
        <h3 className="font-semibold">{card.title}</h3>
        {card.profile_status ? <p>حالة التسويق: {ar(card.profile_status)}</p> : null}
        {card.queue_count !== undefined ? <p>بوستات مستنية موافقتك: <bdi>{card.queue_count}</bdi></p> : null}
        {card.publish_counts ? (
          <p>النشر: {Object.entries(card.publish_counts)
            .map(([k, v]) => `${ar(k)}: ${v}`).join(" — ") || "لسه مفيش نشر"}</p>
        ) : null}
        {card.unknown_note ? (
          <p className="rounded-lg border border-amber-600/60 p-2">{card.unknown_note}</p>
        ) : null}
        {card.scope ? <p className="text-xs opacity-70">{card.scope}</p> : null}
      </article>
    );
  }
  if (card.kind === "navigation") {
    return (
      <article className="space-y-2 rounded-xl border p-4 text-sm" aria-label="فتح شاشة">
        <h3 className="font-semibold">{card.title}</h3>
        {card.reason ? <p className="opacity-80">{card.reason}</p> : null}
        <button className={btnGhost} disabled={busy} onClick={() => onNavigate(card)}>
          افتح الشاشة
        </button>
      </article>
    );
  }
  if (["request", "result", "refusal"].includes(card.kind)) {
    return (
      <article className="space-y-1 rounded-xl border p-4 text-sm" aria-label={card.title}>
        <h3 className="font-semibold">{card.title}</h3>
        {card.note ? <p className="opacity-80">{card.note}</p> : null}
        {card.reason ? <p className="opacity-80">{card.reason}</p> : null}
        {card.navigation ? (
          <button className={btnGhost} disabled={busy}
            onClick={() => onNavigate(card.navigation)}>افتح الشاشة</button>
        ) : null}
      </article>
    );
  }
  if (card.kind === "element") {
    return (
      <p className="rounded-lg bg-black/5 p-2 text-xs">
        العنصر المحدد: <span dir="auto">{card.element?.headline || card.element?.id}</span> — {ar(card.element?.status)}
      </p>
    );
  }
  return null;
}

export default function BrandMarketing() {
  const { activeApp, isLoadingAuth } = useAuth();
  // Apparel-only rollout: NO marketing API call fires until the active
  // app is proven apparel. A non-apparel shop gets the not-available
  // screen (the API 404s for it server-side too), and an unknown app
  // (activeApp null: auth still loading, or no app chosen yet) waits /
  // asks for a choice instead of probing the API and eating a 404/403.
  // Every api() in this page funnels through load / loadScreen / act /
  // sendChat, and each of those re-checks marketingAllowed, so a deep link
  // straight to a screen tab — or an app switch mid-session — cannot
  // slip a call past the gate.
  const apparelProven = activeApp?.vertical === "apparel";
  const apparelOnlyBlocked = Boolean(activeApp) && !apparelProven;
  // Plan gate (HAMED): an apparel shop whose plan does not include
  // growth.marketing gets the locked screen naming the lowest plan that
  // opens it, and NO marketing API call fires. Unknown entitlement data
  // (subscription read failed) also fires no marketing API and claims no
  // plan — it offers a retry instead of accusing a paying owner.
  const marketingGate = useApplicationPlanGate({
    enabled: apparelProven,
    cacheKey: activeApp?.workspace_id || activeApp?.tenant_id || activeApp?.id,
    applicationKey: BRAND_MARKETING_APPLICATION,
    locale: "ar",
  });
  const marketingAllowed =
    apparelProven && marketingGate.known && !marketingGate.locked;
  const [data, setData] = useState(null);
  const [queue, setQueue] = useState([]);
  const [approved, setApproved] = useState([]);
  const [scheduleForms, setScheduleForms] = useState({});
  const [tab, setTab] = useState("approval");
  const [error, setError] = useState("");
  const [errorStatus, setErrorStatus] = useState(null);
  const location = useLocation();
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [chat, setChat] = useState([]);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState(null);
  const [screens, setScreens] = useState({});
  const [screenState, setScreenState] = useState({});
  const [reasons, setReasons] = useState({});
  const [confirming, setConfirming] = useState(null);
  const [itemDecisions, setItemDecisions] = useState({});
  const sendingRef = useRef(false);

  const load = useCallback(async () => {
    if (!marketingAllowed) return;
    try {
      const workspace = await api("/marketing/workspace");
      setData(workspace);
      const q = await api("/marketing/workspace/queue?status=in_review");
      setQueue(q.items || []);
      // Approved posts leave the review queue; without this list they
      // had no path to scheduling at all (live-review blocker).
      const a = await api("/marketing/workspace/queue?status=approved");
      setApproved(a.items || []);
      setError("");
      setErrorStatus(null);
    } catch (e) {
      setErrorStatus(e?.status ?? null);
      setError(errorAr(e, "حصلت مشكلة واحنا بنحمّل مساحة التسويق، جرّب تاني."));
    }
  }, [marketingAllowed]);

  const loadScreen = useCallback(async (name) => {
    if (!marketingAllowed) return;
    const paths = {
      library: "/marketing/workspace/library",
      brand: "/marketing/workspace/brand-brain",
      insights: "/marketing/workspace/insights",
      accounts: "/marketing/workspace/accounts",
      studio: "/marketing/workspace/library",
    };
    if (!paths[name]) return;
    setScreenState((s) => ({ ...s, [name]: "loading" }));
    try {
      const result = await api(paths[name]);
      setScreens((s) => ({ ...s, [name]: result }));
      setScreenState((s) => ({ ...s, [name]: result.empty ? "empty" : "ready" }));
    } catch (e) {
      setScreenState((s) => ({ ...s, [name]: "error" }));
      setError(errorAr(e));
    }
  }, [marketingAllowed]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setTab(tabFromPath(location.pathname, location.search));
    const kind = params.get("selected_kind");
    const id = params.get("selected_id");
    if (kind && id) setSelected({ kind, id });
    if (marketingAllowed) load();
  }, [load, location.pathname, location.search, marketingAllowed]);

  useEffect(() => {
    if (!marketingAllowed) return;
    if (["library", "brand", "insights", "accounts", "studio"].includes(tab)) {
      loadScreen(tab);
    }
  }, [tab, loadScreen, marketingAllowed]);

  const act = async (fn, reloadScreen = null) => {
    if (!marketingAllowed) return null;
    setBusy(true);
    try {
      const result = await fn();
      await load();
      if (reloadScreen) await loadScreen(reloadScreen);
      setError("");
      return result;
    } catch (e) {
      setError(errorAr(e));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const decide = (specId, decision) => {
    if (decision === "changes_requested" && !(reasons[specId] || "").trim()) {
      setError("اكتب سبب التعديل الأول عشان يتجهز صح.");
      return;
    }
    if (decision === "rejected" && confirming !== `reject:${specId}`) {
      setConfirming(`reject:${specId}`);
      return;
    }
    setConfirming(null);
    act(() =>
      api(`/marketing/workspace/posts/${specId}/decision`, {
        method: "POST",
        body: { decision, reason: reasons[specId] || null },
      }),
    );
  };

  const schedule = (post) => {
    const form = scheduleForms[post.spec_id] || {};
    const targets = (post.preview?.targets || []).filter((t) => t.account_connected);
    const target = targets[Number(form.target || 0)] || targets[0];
    const when = form.when || (post.preview?.scheduled_at || "").slice(0, 16);
    if (!target || !when) {
      setError("اختار حساب مربوط وموعد للجدولة الأول.");
      return;
    }
    act(() =>
      api(`/marketing/workspace/posts/${post.spec_id}/schedule`, {
        method: "POST",
        body: {
          platform: target.channel,
          account_id: target.account_id,
          scheduled_at: new Date(when).toISOString(),
        },
      }),
    );
  };

  const confirm = (token) =>
    act(async () => {
      const result = await api("/marketing/control/confirm", {
        method: "POST",
        body: { confirmation_token: token },
      });
      setChat((c) => [...c, { role: "assistant", body: result.title, cards: [result] }]);
    });

  const navigate = (card) => {
    if (card.tab && card.tab !== "overview") setTab(card.tab);
    if (card.selected) setSelected(card.selected);
  };

  const selectCandidate = (candidate) => {
    setSelected({
      kind: candidate.kind,
      id: candidate.id,
      revision: candidate.revision,
      spec_hash: candidate.spec_hash,
    });
    setTab("chat");
  };

  const sendChat = async (intent = null, textOverride = null) => {
    if (!marketingAllowed) return;
    // One in-flight send only: double-tap/Enter must not duplicate.
    if (sendingRef.current) return;
    const text = (textOverride ?? message).trim();
    if (!text && !intent) return;
    sendingRef.current = true;
    setSending(true);
    setMessage("");
    if (text) setChat((c) => [...c, { role: "merchant", body: text }]);
    try {
      const reply = await api("/marketing/workspace/chat", {
        method: "POST",
        body: {
          message: text || intent,
          intent,
          context: { screen: tab, selected },
        },
      });
      setChat((c) => [
        ...c,
        { role: "assistant", body: reply.body, cards: reply.cards || [] },
      ]);
      await load();
    } catch (e) {
      setChat((c) => [
        ...c,
        { role: "assistant", body: errorAr(e, "مش قادر أرد دلوقتي، جرّب تاني بعد شوية.") },
      ]);
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  };

  if (apparelOnlyBlocked) {
    return (
      <main dir="rtl" className="mx-auto max-w-3xl space-y-4 p-6">
        <h1 className="text-2xl font-bold">404 — الصفحة غير موجودة</h1>
        <p className="text-sm opacity-80">الرابط ده مش متاح لمحلك.</p>
        <Link className={btnPrimary} to="/dashboard">ارجع للوحة التحكم</Link>
      </main>
    );
  }
  if (!activeApp) {
    // App not proven yet: no API call above has fired. While auth is
    // still loading this is just the loading state; once loaded with
    // still no active app, the merchant picks the shop first (the
    // deep link survives via the choice screen's returnTo on sign-in,
    // and re-entering this link after choosing opens the same tab).
    if (isLoadingAuth) {
      return (
        <main dir="rtl" className="mx-auto max-w-3xl p-6">
          <p aria-live="polite">بنجهز مساحة التسويق…</p>
        </main>
      );
    }
    return (
      <main dir="rtl" className="mx-auto max-w-3xl space-y-4 p-6">
        <h1 className="text-2xl font-bold">تسويق البراند</h1>
        <p className="text-sm opacity-80">
          اختار المحل الأول عشان نفتح مساحة التسويق.
        </p>
        <div className="flex flex-wrap gap-2">
          <Link className={btnPrimary}
            to={`/choose-app?returnTo=${encodeURIComponent(location.pathname + location.search)}`}>
            اختار المحل
          </Link>
          <Link className={btnGhost} to="/dashboard">ارجع للوحة التحكم</Link>
        </div>
      </main>
    );
  }
  if (apparelProven && marketingGate.loading) {
    return (
      <main dir="rtl" className="mx-auto max-w-3xl p-6">
        <p aria-live="polite">بنجهز مساحة التسويق…</p>
      </main>
    );
  }
  if (apparelProven && marketingGate.locked) {
    return (
      <main dir="rtl" className="mx-auto max-w-3xl space-y-4 p-6">
        <h1 className="text-2xl font-bold">تسويق البراند</h1>
        <div className="space-y-3 rounded-xl border p-4" role="alert">
          <p className="flex flex-wrap items-center gap-2 font-semibold">
            <Lock
              className="h-5 w-5 shrink-0"
              style={{ color: marketingGate.color.fg }}
              aria-hidden="true"
            />
            تسويق البراند مش داخل خطتك الحالية.
          </p>
          <p className="text-sm opacity-80">
            الميزة دي متاحة من خطة{" "}
            <span
              data-testid="brand-marketing-required-plan"
              className="inline-block rounded-md border px-1.5 py-0.5 font-semibold"
              style={{
                backgroundColor: marketingGate.color.bg,
                color: marketingGate.color.fg,
                borderColor: marketingGate.color.border,
              }}
            >
              {marketingGate.label}
            </span>{" "}
            وطالع. رقّي الخطة من صفحة الخطط وهتفتح مساحة التسويق من نفس
            الرابط ده، من غير ما بيانات محلك تتأثر.
          </p>
          <div className="flex flex-wrap gap-2">
            <Link className={btnPrimary} to={marketingGate.billingUrl}>
              شوف الخطط
            </Link>
            <Link className={btnGhost} to="/dashboard">ارجع للوحة التحكم</Link>
          </div>
        </div>
      </main>
    );
  }
  if (apparelProven && !marketingGate.known) {
    return (
      <main dir="rtl" className="mx-auto max-w-3xl space-y-4 p-6">
        <h1 className="text-2xl font-bold">تسويق البراند</h1>
        <div className="space-y-3 rounded-xl border p-4" role="alert">
          <p className="font-semibold">مش قادرين نتأكد من خطة محلك دلوقتي.</p>
          <p className="text-sm opacity-80">
            ما فتحناش مساحة التسويق ولا طلبنا بياناتها لحد ما نتأكد، عشان
            ما نقولكش معلومة غلط عن خطتك.
          </p>
          <div className="flex flex-wrap gap-2">
            <button className={btnPrimary} onClick={marketingGate.retry}>
              جرّب تاني
            </button>
            <Link className={btnGhost} to="/dashboard">ارجع للوحة التحكم</Link>
          </div>
        </div>
      </main>
    );
  }
  if (error && !data) {
    // Flag off (API 404) is a state, not a broken page: say plainly that
    // Brand Marketing is not activated in this environment yet, that
    // nothing was published or lost, and where to go meanwhile. Every
    // /brand-marketing/* and old /marketing/* deep link lands here —
    // never on a generic 404.
    const flagOff = errorStatus === 404;
    const forbidden = errorStatus === 403;
    return (
      <main dir="rtl" className="mx-auto max-w-3xl space-y-4 p-6">
        <h1 className="text-2xl font-bold">تسويق البراند</h1>
        <div className="space-y-3 rounded-xl border p-4" role="alert">
          <p className="font-semibold">{error}</p>
          {flagOff ? (
            <p className="text-sm opacity-80">
              المساحة دي لسه ما اتفعّلتش هنا، فمفيش بوستات بتتجهز أو بتتنشر
              دلوقتي، ومفيش حاجة من بيانات محلك اتأثرت. أول ما تتفعّل هتفتح
              من نفس الرابط ده على طول.
            </p>
          ) : null}
          {forbidden ? (
            <p className="text-sm opacity-80">
              لو الخطة هي السبب هتلاقي التفاصيل في صفحة الخطط، ولو
              الصلاحية هي السبب اطلب صلاحية التسويق من صاحب المحل.
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {forbidden ? (
              <Link className={btnPrimary} to="/settings/plans">شوف الخطط</Link>
            ) : null}
            <Link className={btnPrimary} to="/dashboard">ارجع للوحة التحكم</Link>
            <Link className={btnGhost} to="/settings/channels">إعدادات القنوات</Link>
            <Link className={btnGhost} to="/website">موقعي</Link>
            {!flagOff ? (
              <button className={btnGhost} onClick={load}>جرّب تاني</button>
            ) : null}
          </div>
        </div>
      </main>
    );
  }
  if (!data) {
    return (
      <main dir="rtl" className="mx-auto max-w-3xl p-6">
        <p aria-live="polite">بنجهز مساحة التسويق…</p>
      </main>
    );
  }

  const profile = data.profile;
  const plan = data.week_plan;
  const readiness = data.readiness || profile?.profile || {};
  const tabs = TABS.map(([id, label]) => [
    id,
    id === "approval" ? `${label} (${data.queue_count})` : label,
  ]);

  return (
    <main dir="rtl" className="mx-auto max-w-6xl space-y-4 p-4 sm:p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">تسويق البراند</h1>
          <p className="text-sm opacity-70">
            {profile
              ? `${profile.store_name || "محلك"} — الحالة: ${ar(profile.status)}`
              : "لسه ما اتفعّلش"}
          </p>
        </div>
        <div className="flex gap-2">
          {!profile || profile.status === "inactive" ? (
            <button className={btnPrimary} disabled={busy}
              onClick={() => act(() => api("/marketing/workspace/activate", { method: "POST" }))}>
              فعّل التسويق
            </button>
          ) : profile.status === "paused" ? (
            <button className={btnGhost} disabled={busy}
              onClick={() => act(() => api("/marketing/workspace/resume", { method: "POST" }))}>
              كمّل التسويق
            </button>
          ) : (
            <button className={btnGhost} disabled={busy}
              onClick={() => act(() => api("/marketing/workspace/pause", { method: "POST" }))}>
              وقّف مؤقتا
            </button>
          )}
        </div>
      </header>

      {error ? <p className="rounded-xl border p-3 text-sm" role="alert">{error}</p> : null}
      {readiness.empty_catalog ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border p-3 text-sm">
          <p>الكتالوج فاضي لسه، فمش هنخترع منتجات. ضيف منتجات بصور وأسعار وهنجهز الأفكار والبوستات للمراجعة.</p>
          <Link className={btnPrimary} to="/cashier/products/new">ضيف منتج</Link>
        </div>
      ) : null}
      {readiness.no_page_connected ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border p-3 text-sm">
          <p>مفيش صفحة مربوطة لسه. هنجهز المحتوى للمراجعة، والنشر هيستنى ربط الصفحة وموافقتك.</p>
          <Link className={btnPrimary} to="/settings/channels">اربط صفحة</Link>
        </div>
      ) : null}

      <nav className="flex flex-wrap gap-2" role="tablist" aria-label="أقسام التسويق">
        {tabs.map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`min-h-12 min-w-12 rounded-full px-4 py-2 text-sm focus-visible:outline-2 ${
              tab === id ? "bg-black text-white" : "border"}`}>
            {label}
          </button>
        ))}
      </nav>

      {tab === "approval" && (
        <section className="space-y-3" aria-label="بوستات مستنية موافقتك">
          {queue.length === 0 ? (
            <Empty>مفيش بوستات مستنية موافقتك دلوقتي. أول ما يتجهز بوست هيظهر هنا بمعاينة كاملة قبل أي نشر.</Empty>
          ) : (
            queue.map((post) => {
              const p = post.preview || {};
              return (
                <article key={post.spec_id} className={cardCls}>
                  <h2 className="font-semibold" dir="auto">
                    {p.headline || post.spec?.copy?.headline || post.spec_id}
                  </h2>
                  {(p.targets || []).map((t) => (
                    <div key={t.channel} className="space-y-2">
                      <p className="text-sm">
                        القناة: {channelAr(t.channel)} — الحساب:{" "}
                        {t.account_connected
                          ? <span dir="auto">{t.account_name || t.account_id}</span>
                          : "مش مربوط"}
                        {" "}— الشكل: {t.media_format === "carousel" ? "كاروسيل" : t.media_format === "story" ? "ستوري" : "بوست"}
                      </p>
                      <div className="flex flex-wrap gap-2">
                        {(t.images || []).map((img, i) => (
                          img.storage_ref ? (
                            <img key={i} src={img.storage_ref} alt={`صورة البوست ${i + 1}`}
                              className="h-40 w-auto rounded-lg border object-contain" />
                          ) : (
                            <p key={i} className="rounded-lg border p-3 text-xs">الصورة لسه ما اتصيّرتش</p>
                          )
                        ))}
                        {(t.images || []).length === 0 ? (
                          <p className="rounded-lg border p-3 text-xs">لسه مفيش صورة مصيّرة للبوست ده</p>
                        ) : null}
                      </div>
                    </div>
                  ))}
                  {p.caption ? (
                    <p className="whitespace-pre-line rounded-lg bg-black/5 p-3 text-sm" dir="auto">{p.caption}</p>
                  ) : null}
                  <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
                    <div><dt className="opacity-60">المنتج</dt>
                      <dd dir="auto">{p.product_title || "—"}</dd></div>
                    <div><dt className="opacity-60">السعر</dt>
                      <dd><bdi>{p.price ?? "مش معروف"}</bdi> {p.currency || ""}</dd></div>
                    <div><dt className="opacity-60">المخزون</dt>
                      <dd>{ar(p.availability)}{p.stock_count != null ? <> — <bdi>{p.stock_count}</bdi> قطعة</> : null}</dd></div>
                    <div><dt className="opacity-60">الموعد</dt>
                      <dd>{fmtDate(p.scheduled_at)}</dd></div>
                    <div><dt className="opacity-60">دعوة الإجراء</dt>
                      <dd dir="auto">{p.cta || "—"}</dd></div>
                    <div><dt className="opacity-60">الحالة</dt>
                      <dd>{ar(post.status)} — نسخة <bdi>{post.revision}</bdi></dd></div>
                  </dl>
                  {p.backdrop_generated ? (
                    <p className="text-xs opacity-70">الخلفية مولّدة بالذكاء الاصطناعي، وصورة المنتج حقيقية ومقفولة.</p>
                  ) : null}
                  {(p.missing || []).length ? (
                    <p className="rounded-lg border border-amber-600/60 p-2 text-sm">
                      ناقص قبل النشر: {p.missing.map((m) => ({
                        image: "صورة مصيّرة", price: "سعر معروف",
                        account: "حساب مربوط", scheduled_at: "موعد مجدول",
                      }[m] || m)).join("، ")}.
                    </p>
                  ) : null}
                  <label className="block text-sm">
                    سبب التعديل (لازم لو طلبت تعديل)
                    <input className={inputCls} dir="auto"
                      value={reasons[post.spec_id] || ""}
                      onChange={(e) => setReasons((r) => ({ ...r, [post.spec_id]: e.target.value }))}
                      placeholder="مثلا: غيّر العنوان وخلّيه أقصر" />
                  </label>
                  {confirming === `reject:${post.spec_id}` ? (
                    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-red-600/60 p-3 text-sm" role="alert">
                      <p>متأكد إنك هترفض البوست ده وتوقّفه؟</p>
                      <button className={btnPrimary} disabled={busy}
                        onClick={() => decide(post.spec_id, "rejected")}>أيوه، ارفض ووقّف</button>
                      <button className={btnGhost} onClick={() => setConfirming(null)}>لأ، ارجع</button>
                    </div>
                  ) : null}
                  <div className="flex flex-wrap gap-2">
                    <button className={btnPrimary} disabled={busy}
                      onClick={() => decide(post.spec_id, "approved")}>أوافق على المعاينة دي</button>
                    <button className={btnGhost} disabled={busy}
                      onClick={() => decide(post.spec_id, "changes_requested")}>عدّل وارجع لي</button>
                    <button className={btnGhost} disabled={busy}
                      onClick={() => decide(post.spec_id, "rejected")}>ارفض ووقّف</button>
                    <button className={btnGhost} disabled={busy}
                      onClick={() => selectCandidate({
                        kind: "spec", id: post.spec_id,
                        revision: post.revision, spec_hash: post.spec_hash,
                      })}>
                      اتكلم عن البوست ده
                    </button>
                  </div>
                  <p className="text-xs opacity-60">
                    النشر بعد موافقتك على المعاينة دي بس، وأي تعديل بيرجع للمراجعة.
                  </p>
                </article>
              );
            })
          )}
        </section>
      )}

      {tab === "approval" && approved.length > 0 && (
        <section className="space-y-3" aria-label="بوستات معتمدة مستنية الجدولة">
          <h2 className="font-semibold">معتمدة ومستنية الجدولة</h2>
          {data.mode !== "on" ? (
            <p className="rounded-xl border border-amber-600/60 p-3 text-sm">
              الوضع الحالي تجهيز ومراجعة بس، فالجدولة هتتفتح مع التفعيل الكامل.
              البوستات المعتمدة محفوظة هنا لحد ما تتجدول.
            </p>
          ) : null}
          {approved.map((post) => {
            const p = post.preview || {};
            const targets = (p.targets || []).filter((t) => t.account_connected);
            const form = scheduleForms[post.spec_id] || {};
            return (
              <article key={post.spec_id} className={cardCls}>
                <h3 className="font-semibold" dir="auto">{p.headline || post.spec_id}</h3>
                <p className="text-sm opacity-70">
                  {ar(post.status)} — نسخة <bdi>{post.revision}</bdi>
                  {p.scheduled_at ? <> — الموعد المقترح {fmtDate(p.scheduled_at)}</> : null}
                </p>
                {targets.length === 0 ? (
                  <p className="text-sm">مفيش حساب مربوط للبوست ده، اربط صفحة الأول.</p>
                ) : (
                  <div className="flex flex-wrap items-end gap-2">
                    <label className="block text-sm">القناة والحساب
                      <select className={inputCls} value={form.target || "0"}
                        onChange={(e) => setScheduleForms((f) => ({
                          ...f, [post.spec_id]: { ...form, target: e.target.value } }))}>
                        {targets.map((t, i) => (
                          <option key={`${t.channel}-${t.account_id}`} value={i}>
                            {channelAr(t.channel)} — {t.account_name || t.account_id}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="block text-sm">موعد النشر
                      <input type="datetime-local" className={inputCls}
                        value={form.when || (p.scheduled_at || "").slice(0, 16)}
                        onChange={(e) => setScheduleForms((f) => ({
                          ...f, [post.spec_id]: { ...form, when: e.target.value } }))} />
                    </label>
                    <button className={btnPrimary} disabled={busy || data.mode !== "on"}
                      onClick={() => schedule(post)}>
                      جدول البوست
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </section>
      )}

      {tab === "week" && (
        <section className="space-y-3" aria-label="خطة الأسبوع">
          <button className={btnPrimary} disabled={busy || !profile}
            onClick={() => act(() => api("/marketing/workspace/week-plan", { method: "POST" }))}>
            جهّز خطة الأسبوع
          </button>
          {!plan ? (
            <Empty>لسه مفيش خطة أسبوع. جهّزها وهنرتب منتجاتك الجاهزة على أيام الأسبوع للمراجعة.</Empty>
          ) : (
            <>
              <p className="text-sm opacity-70">
                أسبوع يبدأ {new Date(plan.week_start).toLocaleDateString("ar-EG")} — الحالة: {ar(plan.status)}
              </p>
              {plan.items.length === 0 ? (
                <Empty cta={<Link className={btnPrimary} to="/cashier/products/new">ضيف منتج جاهز</Link>}>
                  الخطة فاضية عشان مفيش منتجات جاهزة للتسويق لسه، ومش هنوافق على خطة فاضية.
                </Empty>
              ) : (
                <ul className="space-y-2">
                  {plan.items.map((item) => (
                    <li key={item.id} className={`${cardCls} text-sm`}>
                      <p>
                        {fmtDate(item.scheduled_at)} — {channelAr(item.channel)} — {ar(item.status)}
                        {item.account_id ? <> — الحساب <bdi>{item.account_id}</bdi></> : " — مفيش حساب مربوط"}
                        {item.note ? ` — ${item.note}` : ""}
                      </p>
                      {plan.status === "in_review" && item.status === "planned" ? (
                        <div className="flex flex-wrap gap-2" role="group" aria-label="قرار العنصر">
                          <button className={itemDecisions[item.id] === "approved" ? btnPrimary : btnGhost}
                            aria-pressed={itemDecisions[item.id] === "approved"}
                            onClick={() => setItemDecisions((d) => ({ ...d, [item.id]: "approved" }))}>
                            أوافق على العنصر
                          </button>
                          <button className={itemDecisions[item.id] === "rejected" ? btnPrimary : btnGhost}
                            aria-pressed={itemDecisions[item.id] === "rejected"}
                            onClick={() => setItemDecisions((d) => ({ ...d, [item.id]: "rejected" }))}>
                            ارفض العنصر
                          </button>
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
              {plan.status === "in_review" && plan.items.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  <button className={btnPrimary} disabled={busy}
                    onClick={() => act(() => api(`/marketing/workspace/week-plan/${plan.id}/decision`, {
                      method: "POST",
                      body: { decision: "approved", item_decisions: itemDecisions },
                    }))}>
                    ابعت قرارات العناصر
                  </button>
                  {confirming === "reject-plan" ? (
                    <>
                      <button className={btnPrimary} disabled={busy}
                        onClick={() => { setConfirming(null); act(() => api(`/marketing/workspace/week-plan/${plan.id}/decision`, {
                          method: "POST", body: { decision: "rejected" },
                        })); }}>
                        أيوه، ارفض الخطة كلها
                      </button>
                      <button className={btnGhost} onClick={() => setConfirming(null)}>لأ، ارجع</button>
                    </>
                  ) : (
                    <button className={btnGhost} disabled={busy}
                      onClick={() => setConfirming("reject-plan")}>ارفض الخطة</button>
                  )}
                </div>
              ) : null}
              <p className="text-xs opacity-60">
                موافقة الخطة مش موافقة نشر: كل بوست بيعدي على معاينته وموافقتك لوحده.
              </p>
            </>
          )}
        </section>
      )}

      {tab === "studio" && (
        <section className="space-y-3" aria-label="الاستوديو">
          <div className={`${cardCls} text-sm`}>
            <h2 className="font-semibold">الاستوديو</h2>
            <p>
              صورة المنتج الحقيقية مقفولة زي ما هي، والخلفية بس هي اللي ممكن
              تتولد. السعر والتوفر بييجوا من الكتالوج وقت التجهيز والموافقة
              والنشر، فلو اتغيروا البوست بيرجع لمراجعتك.
            </p>
            <p>بوستات مستنية مراجعتك: <bdi>{data.queue_count}</bdi></p>
            <button className={btnGhost} onClick={() => setTab("approval")}>
              افتح قائمة الموافقة
            </button>
          </div>
          <SectionState state={screenState.studio}
            emptyText="لسه مفيش صور مصيّرة من الاستوديو. أول ما يتجهز بوست هتظهر صوره هنا.">
            <div className="grid gap-3 sm:grid-cols-2">
              {(screens.studio?.assets || []).filter((a) => a.kind === "rendered").map((a) => (
                <article key={a.id} className={cardCls}>
                  {a.storage_ref ? (
                    <img src={a.storage_ref} alt={a.title}
                      className="h-48 w-full rounded-lg border object-contain" />
                  ) : <p className="text-sm">الصورة لسه من غير مرجع تخزين</p>}
                  <p className="text-sm" dir="auto">{a.title}</p>
                  <p className="text-xs opacity-70">
                    {channelAr(a.channel)} — <bdi>{a.width}×{a.height}</bdi> — فحص: {ar(a.check_status)}
                  </p>
                </article>
              ))}
            </div>
          </SectionState>
        </section>
      )}

      {tab === "library" && (
        <LibraryTab state={screenState.library} data={screens.library}
          busy={busy} act={act} />
      )}
      {tab === "brand" && (
        <BrandTab state={screenState.brand} data={screens.brand}
          busy={busy} act={act} />
      )}
      {tab === "insights" && (
        <InsightsTab state={screenState.insights} data={screens.insights}
          busy={busy} act={act} />
      )}
      {tab === "accounts" && (
        <AccountsTab state={screenState.accounts} data={screens.accounts}
          busy={busy} act={act} />
      )}

      {tab === "chat" && (
        <section className="space-y-3" aria-label="شات التسويق">
          {selected ? (
            <p className="rounded-lg bg-black/5 p-2 text-sm">
              بتتكلم عن: {selected.kind} — <bdi>{selected.id}</bdi>
              <button className="ms-2 min-h-12 underline" onClick={() => setSelected(null)}>
                إلغاء التحديد
              </button>
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2" aria-label="إجراءات سريعة">
            {[
              ["view_status", "ايه الحالة؟"],
              ["view_performance", "الأداء"],
              ["explain_provenance", "ده جه منين؟"],
              ["request_post", "جهّز بوست"],
              ["request_campaign", "جهّز حملة"],
              ["request_week", "خطة الأسبوع"],
            ].map(([intent, label]) => (
              <button key={intent} className={`${btnGhost} rounded-full`}
                disabled={busy || sending} onClick={() => sendChat(intent, label)}>
                {label}
              </button>
            ))}
          </div>
          <div className="min-h-40 space-y-3 rounded-xl border p-4"
            aria-live="polite" aria-label="محادثة التسويق">
            {chat.length === 0 ? (
              <p className="text-sm opacity-70">
                اطلب فكرة أو بوست، وطلبك هيتسجل. الشات ما بينشرش ولا
                بيوافق بدالك، والموافقة من كارت القرار بس. المسودة اللي
                تتجهز بتدخل طابور موافقتك، ولو لسه مفيش قائمة تحضير
                شغالة هنقولك إن الطلب اتسجل بس.
              </p>
            ) : (
              chat.map((m, i) => (
                <div key={i} className="space-y-2">
                  <p dir="auto"
                    className={`whitespace-pre-line rounded-lg p-2 text-sm ${
                      m.role === "merchant" ? "bg-black/5" : "border"}`}>
                    {m.body}
                  </p>
                  {(m.cards || []).map((card, j) => (
                    <Card key={j} card={card} busy={busy} onDecide={decide}
                      onConfirm={confirm} onSelect={selectCandidate}
                      onNavigate={navigate} />
                  ))}
                </div>
              ))
            )}
            {sending ? <p className="text-sm opacity-70">بيرد…</p> : null}
          </div>
          {confirming?.startsWith("reject:") ? (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-red-600/60 p-3 text-sm" role="alert">
              <p>متأكد إنك هترفض البوست ده وتوقّفه؟</p>
              <button className={btnPrimary} disabled={busy}
                onClick={() => decide(confirming.slice("reject:".length), "rejected")}>
                أيوه، ارفض ووقّف
              </button>
              <button className={btnGhost} onClick={() => setConfirming(null)}>لأ، ارجع</button>
            </div>
          ) : null}
          <div className="flex gap-2">
            <input className="min-h-12 min-w-0 flex-1 rounded-lg border px-3 py-2"
              value={message} onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && sendChat()}
              placeholder="اكتب طلبك للتسويق…" aria-label="رسالة لشات التسويق"
              dir="auto" disabled={sending} />
            <button className={btnPrimary} onClick={() => sendChat()} disabled={sending}>
              {sending ? "بيتبعت…" : "ابعت"}
            </button>
          </div>
        </section>
      )}
    </main>
  );
}

function LibraryTab({ state, data, busy, act }) {
  const [form, setForm] = useState({ kind: "generated", title: "", storage_ref: "", rights_status: "unknown" });
  const assets = data?.assets || [];
  return (
    <section className="space-y-3" aria-label="مكتبة الأصول">
      <div className={cardCls}>
        <h2 className="font-semibold">المكتبة</h2>
        <p className="text-sm opacity-80">
          أصول أصلية من صور منتجاتك، ومولّدة، ومُصيّرة من الاستوديو،
          وقوالب — بحالة فحص وحقوق واستخدام لكل أصل.
        </p>
        {data?.counts ? (
          <p className="text-sm">
            {Object.entries(data.counts).map(([k, v]) => `${KIND_AR[k] || k}: ${v}`).join(" — ")}
          </p>
        ) : null}
      </div>
      <SectionState state={state}
        emptyText="المكتبة فاضية لسه. ضيف صور منتجات أو سجّل أصل مولّد أو قالب من تحت.">
        <div className="grid gap-3 sm:grid-cols-2">
          {assets.map((a) => (
            <article key={`${a.source}-${a.id}`} className={cardCls}>
              {a.storage_ref && /^https?:/.test(a.storage_ref) ? (
                <img src={a.storage_ref} alt={a.title || "أصل تسويقي"}
                  className="h-40 w-full rounded-lg border object-contain" />
              ) : null}
              <p className="font-medium" dir="auto">{a.title}</p>
              <p className="text-xs opacity-70">
                {KIND_AR[a.kind] || a.kind} — فحص: {ar(a.check_status)} —
                حقوق: {ar(a.rights_status)} — استخدام: <bdi>{a.usage_count ?? 0}</bdi>
                {a.quality ? ` — جودة: ${a.quality}` : ""}
                {a.width ? <> — <bdi>{a.width}×{a.height}</bdi></> : null}
              </p>
              {a.sha256 ? <p className="text-xs opacity-50">بصمة: <bdi dir="ltr">{a.sha256.slice(0, 12)}…</bdi></p> : null}
              {a.source === "library_assets" ? (
                <div className="flex flex-wrap gap-2">
                  {["owned", "licensed", "restricted"].map((r) => (
                    <button key={r} className={btnGhost} disabled={busy}
                      aria-pressed={a.rights_status === r}
                      onClick={() => act(() => api(
                        `/marketing/workspace/library/assets/${a.id}/rights`,
                        { method: "POST", body: { rights_status: r } }), "library")}>
                      حقوق: {ar(r)}
                    </button>
                  ))}
                </div>
              ) : null}
            </article>
          ))}
          {(data?.templates || []).map((t) => (
            <article key={t.id} className={cardCls}>
              <p className="font-medium" dir="auto">{t.title}</p>
              <p className="text-xs opacity-70">
                قالب — إصدار <bdi>{t.version}</bdi> — استخدام: <bdi>{t.usage_count}</bdi> —
                حقوق: {ar(t.rights_status)} — فحص: {ar(t.check_status)}
              </p>
            </article>
          ))}
        </div>
      </SectionState>
      <div className={cardCls}>
        <h3 className="font-semibold">سجّل أصل</h3>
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
        <button className={btnPrimary} disabled={busy || !form.title || !form.storage_ref}
          onClick={() => act(() => api("/marketing/workspace/library/assets",
            { method: "POST", body: form }), "library")}>
          سجّل الأصل
        </button>
        <p className="text-xs opacity-60">التسجيل مش فحص: الأصل بيبدأ «لسه ما اتفحصش» لحد ما يتقاس فعليا.</p>
      </div>
    </section>
  );
}

function BrandTab({ state, data, busy, act }) {
  const [entry, setEntry] = useState({ layer: "constitution", text: "" });
  const [golden, setGolden] = useState({ title: "", expected: "" });
  const constitution = data?.constitution;
  const layers = constitution?.layers || [];
  const saveEntries = (entries) =>
    act(() => api("/marketing/workspace/brand-brain/constitution",
      { method: "POST", body: { entries } }), "brand");
  return (
    <section className="space-y-3" aria-label="عقل البراند">
      <SectionState state={state}
        emptyText="لسه مفيش دستور براند. اكتب أول قاعدة تحت وهتبقى النسخة الأولى.">
        <>
          <div className={cardCls}>
            <h2 className="font-semibold">
              دستور البراند — نسخة <bdi>{constitution?.version}</bdi> ({ar(constitution?.status)})
            </h2>
            {Object.keys(LAYER_AR).map((layer) => {
              const items = layers.filter((e) => e.layer === layer);
              if (!items.length) return null;
              return (
                <div key={layer}>
                  <h3 className="font-medium">{LAYER_AR[layer]}</h3>
                  <ul className="list-inside list-disc space-y-1 text-sm">
                    {items.map((e) => (
                      <li key={e.id} dir="auto">
                        {e.text}
                        {e.source === "inferred" && !e.confirmed
                          ? " (مستنتج، لسه ما أكدتوش)" : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
            {(data?.versions || []).length > 1 ? (
              <p className="text-xs opacity-70">
                إصدارات سابقة: {data.versions.slice(1).map(
                  (v) => `نسخة ${v.version} (${ar(v.status)})`).join("، ")}
              </p>
            ) : null}
          </div>
          {(data?.unconfirmed_inferred || []).map((e) => (
            <div key={e.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-amber-600/60 p-3 text-sm">
              <p dir="auto">مستنتج ومحتاج تأكيدك: {e.text}</p>
              <button className={btnPrimary} disabled={busy}
                onClick={() => act(() => api("/marketing/workspace/brand-brain/confirm-inferred",
                  { method: "POST", body: { entry_id: e.id, accept: true } }), "brand")}>
                أكّد
              </button>
              <button className={btnGhost} disabled={busy}
                onClick={() => act(() => api("/marketing/workspace/brand-brain/confirm-inferred",
                  { method: "POST", body: { entry_id: e.id, accept: false } }), "brand")}>
                ارفض الاستنتاج
              </button>
            </div>
          ))}
          <div className={cardCls}>
            <h3 className="font-semibold">المجموعة الذهبية</h3>
            {(constitution?.golden_set || []).length === 0 ? (
              <p className="text-sm opacity-80">لسه مفيش أمثلة ذهبية. ضيف مثال بيمثل الشغل الصح عشان التقييم يقيس عليه.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {constitution.golden_set.map((g) => (
                  <li key={g.id}><span dir="auto">{g.title}</span> — المتوقع: <span dir="auto">{g.expected}</span></li>
                ))}
              </ul>
            )}
            <label className="block text-sm">عنوان المثال
              <input className={inputCls} dir="auto" value={golden.title}
                onChange={(e) => setGolden({ ...golden, title: e.target.value })} />
            </label>
            <label className="block text-sm">النتيجة المتوقعة
              <input className={inputCls} dir="auto" value={golden.expected}
                onChange={(e) => setGolden({ ...golden, expected: e.target.value })} />
            </label>
            <button className={btnGhost} disabled={busy || !golden.title || !golden.expected}
              onClick={() => act(() => api("/marketing/workspace/brand-brain/golden",
                { method: "POST", body: golden }), "brand")}>
              ضيف للمجموعة الذهبية
            </button>
          </div>
          <div className={cardCls}>
            <h3 className="font-semibold">سجل الملاحظات</h3>
            {(data?.feedback_ledger || []).length === 0 ? (
              <p className="text-sm opacity-80">لسه مفيش قرارات أو ملاحظات مسجلة.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {data.feedback_ledger.map((f) => (
                  <li key={f.id}>
                    {ar(f.kind)} — {f.actor_kind === "merchant" ? "إنت" : "المساعد"}
                    {f.spec_id ? <> على <bdi>{f.spec_id}</bdi></> : null}
                    {f.reason ? <>: <span dir="auto">{f.reason}</span></> : null}
                    {" "}({fmtDate(f.created_at)})
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      </SectionState>
      <div className={cardCls}>
        <h3 className="font-semibold">ضيف قاعدة للدستور</h3>
        <label className="block text-sm">الطبقة
          <select className={inputCls} value={entry.layer}
            onChange={(e) => setEntry({ ...entry, layer: e.target.value })}>
            {Object.entries(LAYER_AR).map(([id, label]) => (
              <option key={id} value={id}>{label}</option>
            ))}
          </select>
        </label>
        <label className="block text-sm">القاعدة
          <input className={inputCls} dir="auto" value={entry.text}
            onChange={(e) => setEntry({ ...entry, text: e.target.value })}
            placeholder="مثلا: ما نعلنش خصم إلا لو موجود فعليا" />
        </label>
        <button className={btnPrimary} disabled={busy || !entry.text.trim()}
          onClick={() => saveEntries([...layers, { ...entry, source: "merchant" }])}>
          احفظ كنسخة جديدة
        </button>
        <p className="text-xs opacity-60">كل حفظ بيعمل نسخة جديدة، والقديمة بتفضل محفوظة.</p>
      </div>
    </section>
  );
}

function InsightsTab({ state, data, busy, act }) {
  const [exp, setExp] = useState({ name: "", hypothesis: "", metric: "" });
  const cost = data?.cost || {};
  return (
    <section className="space-y-3" aria-label="رؤى التسويق">
      <SectionState state={state}
        emptyText="لسه مفيش بيانات أداء. أول ما يتنشر بوست أو تتسجل تجربة هتظهر الأرقام هنا من سجلاتها الحقيقية.">
        <>
          <div className={cardCls}>
            <h2 className="font-semibold">الأداء</h2>
            <p className="text-sm">
              اتنشر: <bdi>{data?.published_or_verified ?? 0}</bdi> —
              متجدول: <bdi>{data?.scheduled ?? 0}</bdi> —
              نتيجة مش مؤكدة: <bdi>{data?.ambiguous ?? 0}</bdi>
            </p>
            <p className="text-sm">
              {Object.entries(data?.publish_counts || {})
                .map(([k, v]) => `${ar(k)}: ${v}`).join(" — ") || "لسه مفيش سجلات نشر"}
            </p>
            {(data?.ambiguous || 0) > 0 ? (
              <p className="rounded-lg border border-amber-600/60 p-2 text-sm" role="alert">
                فيه نشر نتيجته مش مؤكدة: ما تعيدش النشر، استنى التحقق من المنصة الأول.
              </p>
            ) : null}
            <p className="text-xs opacity-70">{data?.scope_note}</p>
          </div>
          <div className={cardCls}>
            <h3 className="font-semibold">أحدث النشر</h3>
            {(data?.recent_publishes || []).length === 0 ? (
              <p className="text-sm opacity-80">لسه مفيش نشر مجدول أو منشور.</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {data.recent_publishes.map((r) => (
                  <li key={r.id} className="rounded-lg border p-3">
                    {channelAr(r.platform)} — {ar(r.status)} — موعد {fmtDate(r.scheduled_at)}
                    {r.provider_permalink ? (
                      <> — <a className="underline" href={r.provider_permalink} target="_blank" rel="noreferrer">رابط المنشور</a></>
                    ) : null}
                    <p className="whitespace-pre-line opacity-80" dir="auto">{r.caption}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className={cardCls}>
            <h3 className="font-semibold">تكلفة البوست المقبول</h3>
            {cost.cost_per_accepted_post_usd ? (
              <p className="text-sm">
                <bdi>{cost.cost_per_accepted_post_usd}</bdi> دولار للبوست المقبول
                (إجمالي <bdi>{cost.total_cost_usd}</bdi> على <bdi>{cost.accepted_posts}</bdi> بوست مقبول
                {cost.unpriced_calls ? <>، وفيه <bdi>{cost.unpriced_calls}</bdi> نداء سعره مش معروف ومش محسوب</> : null})
              </p>
            ) : (
              <p className="text-sm opacity-80">{cost.note || "لسه مفيش بيانات تكلفة كافية."}</p>
            )}
          </div>
          <div className={cardCls}>
            <h3 className="font-semibold">التجارب</h3>
            {(data?.experiments || []).length === 0 ? (
              <p className="text-sm opacity-80">لسه مفيش تجارب مسجلة.</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {data.experiments.map((e) => (
                  <li key={e.id} className="rounded-lg border p-3">
                    <span dir="auto">{e.name}</span> — {ar(e.status)} — بيقيس: <span dir="auto">{e.metric}</span>
                    <p className="opacity-80" dir="auto">{e.hypothesis}</p>
                    {e.result?.summary ? <p dir="auto">النتيجة: {e.result.summary}</p> : null}
                    {e.status === "planned" ? (
                      <button className={btnGhost} disabled={busy}
                        onClick={() => act(() => api(
                          `/marketing/workspace/insights/experiments/${e.id}`,
                          { method: "POST", body: { status: "running" } }), "insights")}>
                        ابدأ التجربة
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            <label className="block text-sm">اسم التجربة
              <input className={inputCls} dir="auto" value={exp.name}
                onChange={(e) => setExp({ ...exp, name: e.target.value })} />
            </label>
            <label className="block text-sm">الفرضية
              <input className={inputCls} dir="auto" value={exp.hypothesis}
                onChange={(e) => setExp({ ...exp, hypothesis: e.target.value })} />
            </label>
            <label className="block text-sm">المقياس
              <input className={inputCls} dir="auto" value={exp.metric}
                onChange={(e) => setExp({ ...exp, metric: e.target.value })} />
            </label>
            <button className={btnGhost}
              disabled={busy || !exp.name || !exp.hypothesis || !exp.metric}
              onClick={() => act(() => api("/marketing/workspace/insights/experiments",
                { method: "POST", body: exp }), "insights")}>
              سجّل تجربة
            </button>
          </div>
          <div className={cardCls}>
            <h3 className="font-semibold">سجل الثقة</h3>
            <p className="text-sm">محاولات مرفوضة: <bdi>{data?.refused_actions ?? 0}</bdi></p>
            {(data?.trust_ledger || []).length === 0 ? (
              <p className="text-sm opacity-80">لسه مفيش أفعال مسجلة.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {data.trust_ledger.map((t, i) => (
                  <li key={i}>
                    {t.actor_kind === "merchant" ? "إنت" : t.actor_kind === "assistant" ? "المساعد" : "النظام"}
                    {" — "}<bdi dir="ltr">{t.action}</bdi>
                    {" — "}{t.allowed ? "اتنفذ/اتسجل" : "اترفض"}
                    {" "}({fmtDate(t.created_at)})
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      </SectionState>
    </section>
  );
}

function AccountsTab({ state, data, busy, act }) {
  const [stepUp, setStepUp] = useState(null);
  const autonomy = data?.autonomy || {};
  return (
    <section className="space-y-3" aria-label="حسابات وإعدادات التسويق">
      <SectionState state={state} emptyText="لسه مفيش بيانات حسابات.">
        <>
          <div className={cardCls}>
            <h2 className="font-semibold">الحسابات المربوطة</h2>
            {(data?.channels || []).map((c) => (
              <div key={c.platform} className="rounded-lg border p-3 text-sm">
                <p>
                  {channelAr(c.platform)} — {c.connected ? "مربوط" : "مش مربوط"}
                  {c.display_name ? <> — <span dir="auto">{c.display_name}</span></> : null}
                  {c.account_id ? <> — <bdi>{c.account_id}</bdi></> : null}
                </p>
                <p className="opacity-80">{c.publish_note}</p>
                {!c.connected ? (
                  <Link className={btnGhost} to="/settings/channels">اربط من إعدادات القنوات</Link>
                ) : null}
              </div>
            ))}
          </div>
          <div className={cardCls}>
            <h3 className="font-semibold">صلاحيات المساعد</h3>
            <p className="text-sm opacity-80">
              اسحب أي صلاحية والمساعد هيترفض فورا ويتسجل الرفض. الموافقة
              والنشر والجدولة وترقية الاستقلالية مش قابلة للمنح أصلا.
            </p>
            {Object.entries(data?.assistant_grants || {}).map(([cap, granted]) => (
              <div key={cap} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 text-sm">
                <span>{GRANT_AR[cap] || cap}</span>
                <button className={granted ? btnGhost : btnPrimary} disabled={busy}
                  aria-pressed={granted}
                  onClick={() => act(() => api(
                    "/marketing/workspace/accounts/assistant-grants",
                    { method: "POST", body: { capability: cap, granted: !granted } }),
                    "accounts")}>
                  {granted ? "مسموحة — اسحبها" : "مسحوبة — رجّعها"}
                </button>
              </div>
            ))}
          </div>
          <div className={cardCls}>
            <h3 className="font-semibold">
              الاستقلالية: <bdi>{autonomy.code}</bdi> — {autonomy.label_ar}
            </h3>
            <p className="text-sm opacity-80">{autonomy.upgrade_rule}</p>
            <ul className="space-y-1 text-sm">
              {(autonomy.levels || []).map((l) => (
                <li key={l.level}>
                  <bdi>{l.code}</bdi> — {l.label_ar}
                  {l.level === autonomy.level ? " (الحالي)" : ""}
                </li>
              ))}
            </ul>
            {stepUp !== null ? (
              <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-600/60 p-3 text-sm" role="alert">
                <p>تأكيد ترقية الاستقلالية لـ<bdi>A{stepUp}</bdi>؟ دي خطوة واحدة وبتتسجل باسمك.</p>
                <button className={btnPrimary} disabled={busy}
                  onClick={() => { const level = stepUp; setStepUp(null); act(() => api(
                    "/marketing/workspace/accounts/autonomy",
                    { method: "POST", body: { level, step_up_confirmed: true } }),
                    "accounts"); }}>
                  أكّد الترقية
                </button>
                <button className={btnGhost} onClick={() => setStepUp(null)}>إلغاء</button>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {autonomy.level < 3 ? (
                  <button className={btnPrimary} disabled={busy}
                    onClick={() => setStepUp(autonomy.level + 1)}>
                    رقّي لـA{autonomy.level + 1}
                  </button>
                ) : null}
                {autonomy.level > 0 ? (
                  <button className={btnGhost} disabled={busy}
                    onClick={() => act(() => api(
                      "/marketing/workspace/accounts/autonomy",
                      { method: "POST", body: { level: autonomy.level - 1, step_up_confirmed: false } }),
                      "accounts")}>
                    نزّل لـA{autonomy.level - 1} فورا
                  </button>
                ) : null}
              </div>
            )}
          </div>
        </>
      </SectionState>
    </section>
  );
}
