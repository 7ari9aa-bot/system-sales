import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import {
  EmptyLine, Page, Pill, Section, ShadowNote, ar, btnGhost, btnPrimary,
  errorAr, fmtDay,
} from "../shared";

/** نظرة عامة — profile/readiness/queue/week-plan at a glance, with the
 * activation controls. The chat stays home; this is the status page. */
export default function OverviewPage({ workspace, enabled, reloadWorkspace, onActivity }) {
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const profile = workspace?.profile;
  const plan = workspace?.week_plan;
  const readiness = workspace?.readiness || profile?.profile || {};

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

  return (
    <Page
      title="نظرة عامة"
      subtitle={profile
        ? `${profile.store_name || "محلك"} — الحالة: ${ar(profile.status)}`
        : "لسه ما اتفعّلش"}
      actions={
        !profile || profile.status === "inactive" ? (
          <button type="button" className={btnPrimary} disabled={busy}
            onClick={() => act("/marketing/workspace/activate")}>فعّل التسويق</button>
        ) : profile.status === "paused" ? (
          <button type="button" className={btnGhost} disabled={busy}
            onClick={() => act("/marketing/workspace/resume")}>كمّل التسويق</button>
        ) : (
          <button type="button" className={btnGhost} disabled={busy}
            onClick={() => act("/marketing/workspace/pause")}>وقّف مؤقتا</button>
        )
      }
    >
      <ShadowNote mode={workspace?.mode} />
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}

      {readiness.empty_catalog ? (
        <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-border bg-card p-3 text-sm">
          <p className="min-w-0 flex-1">الكتالوج فاضي لسه، فمش هنخترع منتجات. ضيف منتجات بصور وأسعار وهنجهز الأفكار والبوستات للمراجعة.</p>
          <Link className={btnPrimary} to="/cashier/products/new">ضيف منتج</Link>
        </div>
      ) : null}
      {readiness.no_page_connected ? (
        <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-border bg-card p-3 text-sm">
          <p className="min-w-0 flex-1">مفيش صفحة مربوطة لسه. هنجهز المحتوى للمراجعة، والنشر هيستنى ربط الصفحة وموافقتك.</p>
          <Link className={btnPrimary} to="/settings/channels">اربط صفحة</Link>
        </div>
      ) : null}

      <Section title="النهارده">
        <ul className="divide-y divide-border rounded-2xl border border-border bg-card text-sm">
          <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
            <span className="min-w-0 flex-1">
              بوستات مستنية موافقتك: <bdi>{workspace?.queue_count ?? 0}</bdi>
            </span>
            <Link className="underline" to="/brand-marketing/review">مراجعة المحتوى</Link>
          </li>
          <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
            <span className="min-w-0 flex-1">
              {plan
                ? <>خطة أسبوع {fmtDay(plan.week_start)} — {ar(plan.status)} — <bdi>{plan.items?.length ?? 0}</bdi> عنصر</>
                : "لسه مفيش خطة أسبوع"}
            </span>
            <Link className="underline" to="/brand-marketing/scheduling">الجدولة</Link>
          </li>
          <li className="flex flex-wrap items-center gap-2 px-3 py-2.5">
            <span className="min-w-0 flex-1">
              حالة التسويق: <Pill>{profile ? ar(profile.status) : "مش مفعّل"}</Pill>
            </span>
            <Link className="underline" to="/brand-marketing/chat">افتح الشات</Link>
          </li>
        </ul>
      </Section>

      <Section title="اختصارات">
        <div className="flex flex-wrap gap-2">
          <Link className={btnGhost} to="/brand-marketing/library">المكتبة</Link>
          <Link className={btnGhost} to="/brand-marketing/campaigns">الحملات</Link>
          <Link className={btnGhost} to="/brand-marketing/channels">القنوات والأدوات</Link>
          <Link className={btnGhost} to="/brand-marketing/insights">الرؤى</Link>
          <Link className={btnGhost} to="/brand-marketing/settings">الإعدادات</Link>
        </div>
        {!profile ? (
          <EmptyLine>فعّل التسويق من فوق عشان نبدأ نجهز المحتوى للمراجعة.</EmptyLine>
        ) : null}
      </Section>
    </Page>
  );
}
