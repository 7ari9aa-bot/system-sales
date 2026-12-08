/**
 * Settings page skeleton — what a transition shows instead of a white page.
 *
 * The shape matches the dense-row pages (title, subtitle, two groups of
 * rows) so the layout does not jump when the real page lands. The title is
 * the ROUTE's title (derived from the pathname in the layout), never the
 * previous page's: a stale title over new content is how the owner ends up
 * editing the wrong section. Rendered inside the shell — sidebar and
 * search stay mounted and usable while it shows.
 */
import React from "react";
import { useOptionalT } from "@/lib/i18n";

function SkeletonGroup({ rows }) {
  return (
    <div className="rs-group-wrap" aria-hidden="true">
      <div className="rs-skeleton rs-skeleton-group-title" />
      <div className="rs-group">
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="rs-row">
            <span className="rs-row-label">
              <span className="rs-skeleton rs-skeleton-label" />
              <span className="rs-skeleton rs-skeleton-helper" />
            </span>
            <span className="rs-skeleton rs-skeleton-control" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** Content-only skeleton for a settings page whose chunk already landed
 * but whose data has not: the page owns its real title, so only the
 * groups pulse — never a bare «جارٍ التحميل…» line on a void. */
export function SettingsContentSkeleton({ rows = 4 }) {
  const t = useOptionalT();
  return (
    <div data-testid="settings-content-skeleton" aria-busy="true" className="w-full max-w-[720px]">
      <p className="sr-only" role="status">{t("settings.access.checking", "جارٍ التحميل…")}</p>
      <SkeletonGroup rows={rows} />
    </div>
  );
}

export default function SettingsPageSkeleton({ title }) {
  const t = useOptionalT();
  return (
    <div data-testid="settings-page-skeleton" aria-busy="true" className="w-full max-w-[720px]">
      <h1 className="text-[20px] font-semibold leading-[1.35] tracking-tight">{title}</h1>
      <p className="sr-only" role="status">
        {t("settings.access.checking", "جارٍ التحقق من صلاحيتك…")}
      </p>
      <div className="rs-skeleton rs-skeleton-subtitle" aria-hidden="true" />
      <div className="mt-4">
        <SkeletonGroup rows={4} />
        <SkeletonGroup rows={3} />
      </div>
    </div>
  );
}
