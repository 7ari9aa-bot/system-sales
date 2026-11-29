import { Link } from "react-router-dom";
import { ChevronLeft, Loader2, Settings2 } from "lucide-react";
import { useAppShell } from "@/lib/appShell";
import { useT } from "@/lib/i18n";
import { apparelSettingsRows } from "@/applications/apparel/settingsSections";

/**
 * The shop's settings, inside the shop.
 *
 * `/apparel/settings` used to forward to the till settings page, so a merchant who pressed
 * "الإعدادات" left the application and landed on POS settings. Here the application answers for
 * itself: one row per settings section the server says belongs to this shop's application, each
 * opening the settings centre on that section.
 *
 * The list comes from the shell answer, never from a table written here, so a section this shop
 * did not buy is not offered, and a section added to the manifest appears without a code change.
 */
export default function ApparelSettings() {
  const { shell, error } = useAppShell();
  const t = useT();
  // Slugs from the server joined with the one section table: label and page come from there,
  // so a row can never point at a section the Settings Center does not draw.
  const sections = apparelSettingsRows(shell?.settings_sections);

  return (
    <div className="mx-auto max-w-3xl space-y-4 py-2">
      <div className="flex items-center gap-2">
        <Settings2 className="h-5 w-5 text-muted-foreground" />
        <h1 className="text-[17px] font-semibold">إعدادات المحل</h1>
      </div>
      <p className="text-[13px] text-muted-foreground">
        كل إعداد يخص متجرك في مكان واحد. اضغط على أي قسم عشان تفتحه.
      </p>

      {sections === null && !error && (
        <div className="flex items-center gap-2 rounded-xl border border-border bg-surface px-4 py-6 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          بنجيب أقسام الإعدادات بتاعت متجرك…
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-border bg-surface px-4 py-6 text-[13px] text-muted-foreground">
          ما قدرناش نجيب أقسام الإعدادات دلوقتي. جرّب تحديث الصفحة.
        </div>
      )}

      {sections && sections.length === 0 && (
        <div className="rounded-xl border border-border bg-surface px-4 py-6 text-[13px] text-muted-foreground">
          مفيش أقسام إعدادات مفتوحة لمتجرك.
        </div>
      )}

      {sections && sections.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-border bg-card">
          {sections.map((section) => (
            <Link
              key={section.slug}
              to={section.to}
              className="flex items-center justify-between gap-3 border-b border-border px-4 py-3 text-[13.5px] last:border-0 hover:bg-surface"
            >
              <span className="min-w-0 truncate">{t(section.labelKey)}</span>
              <ChevronLeft className="h-4 w-4 shrink-0 text-muted-foreground" />
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
