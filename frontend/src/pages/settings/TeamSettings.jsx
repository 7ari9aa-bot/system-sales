import React from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Users } from "lucide-react";
import { useT } from "@/lib/i18n";
import { sectionPages } from "@/components/settings/settingsManifest";
import TeamMembersSection from "./team/TeamMembersSection";
import MissingPage from "@/components/settings/MissingPage";

/** الفريق — صفحة واحدة: الأعضاء والدعوات معاً.
 *
 * الصفحة دي غلاف بس: بتقرا القسم من المسار (/settings/team/<section>) وبترسمه لوحده.
 * الأعضاء والدعوات صفحة واحدة (MembersSettings view="all"): قائمة الأعضاء + نموذج
 * الدعوة + الدعوات المعلّقة، فمفيش محررين لنفس الصفوف.
 *
 * الأدوار والمصفوفة والفرق والأقسام ونطاق الوصول اتمسحوا (2026-12-07): الأدوار بيانات
 * بيقررها المنصة مش صفحة بتتعدل هنا، والصلاحيات بيحرسها الـ API. عنوان قديم لأي صفحة
 * منهم بيقع على الصفحة الواحدة دي بدل تبويب ميت.
 */
/** The page's own screen, keyed by the manifest's slug. See WorkspaceSettings for why the page
 * LIST comes from the manifest and only the icon and the body live here. */
const VIEWS = {
  members: { icon: Users, render: () => <TeamMembersSection /> },
};

const SECTIONS = sectionPages("team").map(({ slug, labelKey }) => ({
  value: slug,
  labelKey,
  icon: VIEWS[slug]?.icon ?? Users,
  render: VIEWS[slug]?.render ?? (() => <MissingPage slug={slug} />),
}));

export const TEAM_SECTION_SLUGS = SECTIONS.map((section) => section.value);

/** القسم المطلوب، أو «الأعضاء» لو المسار بلا قسم أو بقسم غير معروف. */
export function resolveTeamSection(slug) {
  return SECTIONS.find((section) => section.value === slug) ?? SECTIONS[0];
}

export default function TeamSettings() {
  const { section } = useParams();
  const navigate = useNavigate();
  const t = useT();
  const active = resolveTeamSection(section);

  return (
    <div>
      <nav
        aria-label={t("team.sectionLabel")}
        role="tablist"
        className="mb-4 flex w-full flex-wrap justify-start gap-1 border-b border-border"
      >
        {SECTIONS.map((item) => {
          const Icon = item.icon;
          const isActive = item.value === active.value;
          return (
            <button
              key={item.value}
              type="button"
              role="tab"
              aria-selected={isActive}
              aria-current={isActive ? "page" : undefined}
              onClick={() => navigate(`/settings/team/${item.value}`)}
              className={`flex items-center gap-1.5 rounded-t-lg px-3 py-2 text-[12.5px] font-medium transition-colors ${
                isActive
                  ? "border-b-2 border-primary text-primary"
                  : "border-b-2 border-transparent text-muted-foreground hover:bg-muted"
              }`}
            >
              <Icon className="h-4 w-4" />
              {t(item.labelKey)}
            </button>
          );
        })}
      </nav>
      <div data-section={active.value}>{active.render()}</div>
    </div>
  );
}
