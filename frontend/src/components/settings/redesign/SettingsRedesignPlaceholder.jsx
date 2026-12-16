/**
 * Fallback for a redesign page chunk that genuinely fails to load (stale
 * deploy, dropped connection). Owner-facing: what happened in plain words
 * and what to do next — never internal build state. The route tests prove
 * this is never what normally renders.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useT } from "@/lib/i18n";

export default function SettingsRedesignPlaceholder({ title }) {
  const t = useT();
  return (
    <div className="w-full">
      <h1 className="font-display text-[21px] font-bold leading-[1.35]">
        {title || t("settings.redesign.placeholder.title", "هذه الصفحة غير متاحة الآن")}
      </h1>
      <p className="mt-2 text-[14px] leading-relaxed text-muted-foreground">
        {t(
          "settings.redesign.placeholder.body",
          "ارجع إلى الإعدادات وجرّب مرة أخرى. إن استمرت المشكلة، فتواصل مع الدعم وسنساعدك.",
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
