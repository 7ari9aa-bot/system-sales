import React from "react";
import { Link } from "react-router-dom";
import { useI18n } from "@/lib/i18n";

/** One clear state for a refused workspace scope — never the same 403 on
 *  every dashboard card.
 *
 *  Shown when the server refuses the stored workspace/branch scope
 *  (`workspace_unavailable`): the scope belonged to a previous account in
 *  this browser, or to a grant that no longer exists. api() has already
 *  forgotten the stored scope, so the next request goes out unscoped; this
 *  state tells the person what happened and where to pick a workspace.
 *  `onRetry` re-fetches the dashboard (now unscoped); the picker link goes
 *  to the workspace settings, where the person can choose or create one. */
export default function WorkspaceUnavailableNotice({ onRetry }) {
  const { lang } = useI18n();
  const isRtl = lang !== "en";

  return (
    <div
      role="alert"
      data-testid="workspace-unavailable"
      className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-5 text-sm"
    >
      <h2 className="text-base font-semibold text-destructive">
        {isRtl ? "مساحة العمل غير متاحة" : "Workspace unavailable"}
      </h2>
      <p className="mt-2 text-muted-foreground">
        {isRtl
          ? "مساحة العمل المحفوظة في هذا المتصفح لا تنتمي إلى حسابك الحالي، فتم إيقاف عرض بياناتها. اختر مساحة عمل من حسابك، أو أنشئ واحدة جديدة، ثم أعد تحميل لوحة التحكم."
          : "The workspace saved in this browser does not belong to your current account, so its data is not shown. Choose one of your workspaces, or create a new one, then reload the dashboard."}
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Link
          to="/settings/workspace"
          className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
        >
          {isRtl ? "اختيار مساحة عمل" : "Choose a workspace"}
        </Link>
        {onRetry ? (
          <button type="button" onClick={onRetry} className="text-sm text-primary hover:underline">
            {isRtl ? "إعادة تحميل لوحة التحكم" : "Reload the dashboard"}
          </button>
        ) : null}
      </div>
    </div>
  );
}
