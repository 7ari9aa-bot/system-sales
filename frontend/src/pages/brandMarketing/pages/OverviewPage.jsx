import React from "react";
import { bm, useBmLang } from "../i18n";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import {
  EmptyLine, Page, Pill, Section, ShadowNote, ar, btnGhost, btnPrimary,
  errorAr, fmtDay,
} from "../shared";

/** نظرة عامة — the merchant's complete summary at first glance (HAMED,
 * 2026-12-16: important, improve it, never delete it): marketing status,
 * what waits for approval, the week plan and readiness in one summary
 * strip, then only what needs a decision. The chat stays home; this is
 * the status page. All copy is formal Arabic. */
export default function OverviewPage({ workspace, enabled, reloadWorkspace, onActivity }) {
  const lang = useBmLang();
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const profile = workspace?.profile;
  const plan = workspace?.week_plan;
  const readiness = workspace?.readiness || profile?.profile || {};
  const queueCount = workspace?.queue_count ?? 0;

  const act = async (path) => {
    if (!enabled || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(path, { method: "POST" });
      await reloadWorkspace?.();
      onActivity?.();
    } catch (e) {
      setError(errorAr(e, undefined, lang));
    } finally {
      setBusy(false);
    }
  };

  const readinessText = readiness.empty_catalog
    ? bm(lang, "الكتالوج فارغ", "Catalog is empty")
    : readiness.no_page_connected
      ? bm(lang, "لا صفحة مرتبطة", "No page connected")
      : profile
        ? bm(lang, "جاهز", "Ready")
        : bm(lang, "غير مفعّل بعد", "Not activated yet");

  const summary = [
    {
      label: bm(lang, "حالة التسويق", "Marketing status"),
      value: profile ? ar(profile.status, lang) : bm(lang, "غير مفعّل", "Not activated"),
      hint: profile?.store_name || bm(lang, "فعّل التسويق لبدء تجهيز المحتوى", "Activate marketing to start preparing content"),
      to: "/brand-marketing/chat",
      action: bm(lang, "فتح المحادثة", "Open the chat"),
    },
    {
      label: bm(lang, "بانتظار موافقتك", "Awaiting your approval"),
      value: queueCount,
      hint: queueCount > 0 ? bm(lang, "منشورات جاهزة للمراجعة والاعتماد", "Posts ready for review and approval") : bm(lang, "لا شيء بانتظار المراجعة الآن", "Nothing awaiting review now"),
      to: "/brand-marketing/review",
      action: bm(lang, "مراجعة المحتوى", "Content review"),
    },
    {
      label: bm(lang, "خطة الأسبوع", "Week plan"),
      value: plan ? bm(lang, `${plan.items?.length ?? 0} عنصر`, `${plan.items?.length ?? 0} items`) : bm(lang, "لا خطة بعد", "No plan yet"),
      hint: plan ? bm(lang, `أسبوع ${fmtDay(plan.week_start, lang)} — ${ar(plan.status, lang)}`, `Week of ${fmtDay(plan.week_start, lang)} — ${ar(plan.status, lang)}`) : bm(lang, "تُجهَّز الخطة بعد التفعيل", "The plan is prepared after activation"),
      to: "/brand-marketing/scheduling",
      action: bm(lang, "الجدولة", "Scheduling"),
    },
    {
      label: bm(lang, "الجاهزية", "Readiness"),
      value: readinessText,
      hint: readiness.empty_catalog
        ? bm(lang, "أضف منتجات بصور وأسعار أولًا", "Add products with images and prices first")
        : readiness.no_page_connected
          ? bm(lang, "النشر ينتظر ربط الصفحة وموافقتك", "Publishing waits for the page to be connected and your approval")
          : bm(lang, "الكتالوج والصفحة جاهزان", "Catalog and page are ready"),
      to: readiness.empty_catalog ? "/cashier/products/new" : "/settings/channels",
      action: readiness.empty_catalog ? bm(lang, "إضافة منتج", "Add a product") : bm(lang, "إعدادات القنوات", "Channel settings"),
    },
  ];

  return (
    <Page
      title={bm(lang, "نظرة عامة", "Overview")}
      subtitle={profile
        ? bm(lang, `${profile.store_name || "متجرك"} — ملخص التسويق كاملًا من أول نظرة`, `${profile.store_name || "Your store"} — the full marketing summary at a glance`)
        : bm(lang, "ملخص التسويق كاملًا من أول نظرة — لم يُفعَّل بعد", "The full marketing summary at a glance — not activated yet")}
      actions={
        !profile || profile.status === "inactive" ? (
          <button type="button" className={btnPrimary} disabled={busy}
            onClick={() => act("/marketing/workspace/activate")}>
            {busy ? bm(lang, "جارٍ التجهيز…", "Preparing…") : bm(lang, "تفعيل التسويق", "Activate marketing")}
          </button>
        ) : profile.status === "paused" ? (
          <button type="button" className={btnGhost} disabled={busy}
            onClick={() => act("/marketing/workspace/resume")}>
            {busy ? bm(lang, "جارٍ التجهيز…", "Preparing…") : bm(lang, "استئناف التسويق", "Resume marketing")}
          </button>
        ) : (
          <button type="button" className={btnGhost} disabled={busy}
            onClick={() => act("/marketing/workspace/pause")}>
            {busy ? bm(lang, "جارٍ التجهيز…", "Preparing…") : bm(lang, "إيقاف مؤقت", "Pause")}
          </button>
        )
      }
    >
      <ShadowNote mode={workspace?.mode} />
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}

      {/* الملخص الكامل في شريط واحد: الحالة، الانتظار، الخطة، الجاهزية. */}
      <div
        data-testid="marketing-overview-summary"
        className="grid grid-cols-2 divide-border rounded-2xl border border-border bg-card lg:grid-cols-4 lg:divide-x lg:divide-x-reverse"
      >
        {summary.map((cell) => (
          <div key={cell.label} className="min-w-0 px-4 py-3">
            <span className="block truncate text-[11px] text-muted-foreground">{cell.label}</span>
            <b className="block truncate text-[17px] font-bold leading-7">
              <bdi>{cell.value}</bdi>
            </b>
            <span className="block truncate text-[11px] leading-4 text-muted-foreground" title={cell.hint}>
              {cell.hint}
            </span>
            <Link className="mt-1 inline-block text-[12px] font-semibold text-primary hover:underline" to={cell.to}>
              {cell.action}
            </Link>
          </div>
        ))}
      </div>

      {readiness.empty_catalog || readiness.no_page_connected || queueCount > 0 ? (
        <Section title={bm(lang, "ما يحتاج انتباهك", "What needs your attention")}>
          <ul className="divide-y divide-border rounded-2xl border border-border bg-card text-sm">
            {queueCount > 0 ? (
              <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                <span className="min-w-0 flex-1">
                  <bdi>{queueCount}</bdi> {bm(lang, "منشور بانتظار موافقتك قبل النشر.", "posts awaiting your approval before publishing.")}
</span>
                <Link className="font-semibold text-primary hover:underline" to="/brand-marketing/review">
{bm(lang, "مراجعة المحتوى", "Content review")}
</Link>
              </li>
            ) : null}
            {readiness.empty_catalog ? (
              <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                <span className="min-w-0 flex-1">
{bm(lang, "الكتالوج فارغ، ولن نخترع منتجات. أضف منتجات بصور وأسعار وسنجهّز الأفكار والمنشورات للمراجعة.", "The catalog is empty, and we will not invent products. Add products with images and prices and we will prepare ideas and posts for review.")}
</span>
                <Link className={btnPrimary} to="/cashier/products/new">{bm(lang, "إضافة منتج", "Add a product")}</Link>
              </li>
            ) : null}
            {readiness.no_page_connected ? (
              <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                <span className="min-w-0 flex-1">
{bm(lang, "لا توجد صفحة مرتبطة بعد. سنجهّز المحتوى للمراجعة، وينتظر النشر ربط الصفحة وموافقتك.", "No page connected yet. We will prepare content for review; publishing waits for the page connection and your approval.")}
</span>
                <Link className={btnPrimary} to="/settings/channels">{bm(lang, "ربط صفحة", "Connect a page")}</Link>
              </li>
            ) : null}
          </ul>
        </Section>
      ) : profile ? (
        <p role="status" className="flex items-center gap-2 text-[13px] text-muted-foreground">
{bm(lang, "حالة التسويق:", "Marketing status:")} <Pill>{ar(profile.status, lang)}</Pill>
{bm(lang, "لا شيء يحتاج قرارك الآن.", "Nothing needs your decision now.")}
</p>
      ) : null}

      {!profile ? (
        <EmptyLine>{bm(lang, "فعّل التسويق من الأعلى لنبدأ تجهيز المحتوى للمراجعة.", "Activate marketing above so we can start preparing content for review.")}</EmptyLine>
      ) : null}
    </Page>
  );
}
