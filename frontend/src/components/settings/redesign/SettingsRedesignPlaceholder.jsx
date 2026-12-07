/**
 * Temporary stand-in for a redesign page whose sibling file has not landed yet.
 *
 * The shell's routes lazy-load page components from
 * frontend/src/pages/settings/redesign/ — the sibling workers create those files, and
 * the coordinator wires them at integration. Until then, a missing module resolves to
 * this component instead of a blank screen or a crash. It is honest about what it is
 * (the page is being built) and links back to the settings home. Delete it at
 * integration once every route has a real page.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useT } from "@/lib/i18n";

export default function SettingsRedesignPlaceholder({ title }) {
  const t = useT();
  return (
    <div className="max-w-[720px]">
      <h1 className="font-display text-[21px] font-bold">
        {title || t("settings.redesign.placeholder.title", "هذه الصفحة قيد التجهيز")}
      </h1>
      <p className="mt-2 text-[14px] leading-relaxed text-muted-foreground">
        {t(
          "settings.redesign.placeholder.body",
          "صفحة الإعدادات هذه تُبنى الآن، وستظهر هنا فور اكتمالها.",
        )}
      </p>
      <Link
        to="/settings/shop"
        className="mt-4 inline-block rounded-lg bg-primary px-3 py-2 text-[13px] font-medium text-primary-foreground"
      >
        {t("settings.redesign.placeholder.back", "ارجع للإعدادات")}
      </Link>
    </div>
  );
}
