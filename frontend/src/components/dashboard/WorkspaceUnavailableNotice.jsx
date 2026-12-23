import React from "react";
import { Link } from "react-router-dom";
import { useI18n } from "@/lib/i18n";
import { DsButton } from "@/components/ds";
import { DASH_FOCUS } from "@/components/dashboard/DashCard";
import "@/components/ds/ds.css";

/** One clear state for a refused workspace scope — never the same 403 on
 *  every dashboard card.
 *
 *  Shown when the server refuses the stored workspace/branch scope
 *  (`workspace_unavailable`): the scope belonged to a previous account in
 *  this browser, or to a grant that no longer exists (revoked, suspended).
 *  api() has already forgotten the stored scope, so the next request goes
 *  out unscoped; this state tells the person what happened and where to
 *  look. `onRetry` re-fetches the dashboard (now unscoped); the link goes to
 *  the workspace page — the settings workspace switcher was deleted
 *  (2026-12-07), so the copy must not promise a picker. There is no
 *  create-workspace UI, so the copy must not offer to create one. */
export default function WorkspaceUnavailableNotice({ onRetry }) {
  const { lang } = useI18n();
  const isRtl = lang !== "en";

  return (
    <div
      role="alert"
      data-testid="workspace-unavailable"
      className="rounded-[var(--ds-radius-lg)] border border-[var(--ds-danger)] bg-[var(--ds-danger-soft)] px-4 py-5 text-sm text-[var(--ds-ink)]"
    >
      <h2 className="text-base font-semibold text-[var(--ds-danger)]">
        {isRtl ? "هذا التطبيق غير متاح لحسابك" : "This app isn't available to your account"}
      </h2>
      <p className="mt-2 leading-relaxed text-[var(--ds-ink-muted)]">
        {isRtl
          ? "كان المتصفح يتذكّر تطبيقًا ليس من تطبيقات حسابك، فلن نعرض بياناته. اختر تطبيقك من تطبيقاتك، أو أعد تحميل لوحة التحكم."
          : "This browser remembered an app that is not one of yours, so its data is not shown. Choose one of your apps, or reload the dashboard."}
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Link to="/choose-app" className={`ds-btn ds-btn--primary ${DASH_FOCUS}`}>
          {isRtl ? "اختر تطبيقك" : "Choose your app"}
        </Link>
        {onRetry ? (
          <DsButton variant="secondary" onClick={onRetry}>
            {isRtl ? "إعادة تحميل لوحة التحكم" : "Reload the dashboard"}
          </DsButton>
        ) : null}
      </div>
    </div>
  );
}
