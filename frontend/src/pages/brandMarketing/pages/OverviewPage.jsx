import React from "react";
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
      setError(errorAr(e));
    } finally {
      setBusy(false);
    }
  };

  const readinessText = readiness.empty_catalog
    ? "الكتالوج فارغ"
    : readiness.no_page_connected
      ? "لا صفحة مرتبطة"
      : profile
        ? "جاهز"
        : "غير مفعّل بعد";

  const summary = [
    {
      label: "حالة التسويق",
      value: profile ? ar(profile.status) : "غير مفعّل",
      hint: profile?.store_name || "فعّل التسويق لبدء تجهيز المحتوى",
      to: "/brand-marketing/chat",
      action: "فتح المحادثة",
    },
    {
      label: "بانتظار موافقتك",
      value: queueCount,
      hint: queueCount > 0 ? "منشورات جاهزة للمراجعة والاعتماد" : "لا شيء بانتظار المراجعة الآن",
      to: "/brand-marketing/review",
      action: "مراجعة المحتوى",
    },
    {
      label: "خطة الأسبوع",
      value: plan ? `${plan.items?.length ?? 0} عنصر` : "لا خطة بعد",
      hint: plan ? `أسبوع ${fmtDay(plan.week_start)} — ${ar(plan.status)}` : "تُجهَّز الخطة بعد التفعيل",
      to: "/brand-marketing/scheduling",
      action: "الجدولة",
    },
    {
      label: "الجاهزية",
      value: readinessText,
      hint: readiness.empty_catalog
        ? "أضف منتجات بصور وأسعار أولًا"
        : readiness.no_page_connected
          ? "النشر ينتظر ربط الصفحة وموافقتك"
          : "الكتالوج والصفحة جاهزان",
      to: readiness.empty_catalog ? "/cashier/products/new" : "/settings/channels",
      action: readiness.empty_catalog ? "إضافة منتج" : "إعدادات القنوات",
    },
  ];

  return (
    <Page
      title="نظرة عامة"
      subtitle={profile
        ? `${profile.store_name || "متجرك"} — ملخص التسويق كاملًا من أول نظرة`
        : "ملخص التسويق كاملًا من أول نظرة — لم يُفعَّل بعد"}
      actions={
        !profile || profile.status === "inactive" ? (
          <button type="button" className={btnPrimary} disabled={busy}
            onClick={() => act("/marketing/workspace/activate")}>
            {busy ? "جارٍ التجهيز…" : "تفعيل التسويق"}
          </button>
        ) : profile.status === "paused" ? (
          <button type="button" className={btnGhost} disabled={busy}
            onClick={() => act("/marketing/workspace/resume")}>
            {busy ? "جارٍ التجهيز…" : "استئناف التسويق"}
          </button>
        ) : (
          <button type="button" className={btnGhost} disabled={busy}
            onClick={() => act("/marketing/workspace/pause")}>
            {busy ? "جارٍ التجهيز…" : "إيقاف مؤقت"}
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
        <Section title="ما يحتاج انتباهك">
          <ul className="divide-y divide-border rounded-2xl border border-border bg-card text-sm">
            {queueCount > 0 ? (
              <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                <span className="min-w-0 flex-1">
                  <bdi>{queueCount}</bdi> منشور بانتظار موافقتك قبل النشر.
                </span>
                <Link className="font-semibold text-primary hover:underline" to="/brand-marketing/review">
                  مراجعة المحتوى
                </Link>
              </li>
            ) : null}
            {readiness.empty_catalog ? (
              <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                <span className="min-w-0 flex-1">
                  الكتالوج فارغ، ولن نخترع منتجات. أضف منتجات بصور وأسعار وسنجهّز الأفكار والمنشورات للمراجعة.
                </span>
                <Link className={btnPrimary} to="/cashier/products/new">إضافة منتج</Link>
              </li>
            ) : null}
            {readiness.no_page_connected ? (
              <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                <span className="min-w-0 flex-1">
                  لا توجد صفحة مرتبطة بعد. سنجهّز المحتوى للمراجعة، وينتظر النشر ربط الصفحة وموافقتك.
                </span>
                <Link className={btnPrimary} to="/settings/channels">ربط صفحة</Link>
              </li>
            ) : null}
          </ul>
        </Section>
      ) : profile ? (
        <p role="status" className="flex items-center gap-2 text-[13px] text-muted-foreground">
          حالة التسويق: <Pill>{ar(profile.status)}</Pill>
          لا شيء يحتاج قرارك الآن.
        </p>
      ) : null}

      {!profile ? (
        <EmptyLine>فعّل التسويق من الأعلى لنبدأ تجهيز المحتوى للمراجعة.</EmptyLine>
      ) : null}
    </Page>
  );
}
