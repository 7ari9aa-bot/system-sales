import React from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Building2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { sectionPages } from "@/components/settings/settingsManifest";
import WorkspaceDataSection from "./workspace/WorkspaceDataSection";
import MissingPage from "@/components/settings/MissingPage";

/** مساحة العمل — صفحة واحدة: بيانات مساحة العمل.
 *
 * الصفحة دي غلاف بس: بتقرا القسم من المسار (/settings/workspace/<section>) وبترسمه لوحده.
 * النظرة العامة والملكية وإدارة المساحات والافتراضات المشتركة اتمسحوا (2026-12-07):
 * إعدادات مساحة العمل (الاسم والعملة والمنطقة الزمنية) بقت API بس (workspace PUT)،
 * والتبديل بين المساحات ملوش واجهة في الإعدادات. عنوان قديم لأي صفحة منهم بيقع على
 * الصفحة الواحدة دي بدل تبويب ميت.
 *
 * مساحة العمل هنا هي الحاوية التنظيمية اللي بتضم النشاط والأعضاء والإعدادات المشتركة — مش
 * المتجر نفسه. ولازم نفرّقها عن «workspace» الداخلي في الهيكل التنظيمي (tenant → workspace →
 * location) اللي بيتدار من صفحة الفروع، رغم إن الاتنين بنفس الاسم.
 */
/** Each page's own screen. Icons and bodies are presentation, so they stay here; WHICH pages
 * exist is the manifest's answer (`sectionPages("workspace")`), never a list of this file's own.
 * A page the manifest names but nobody has written yet says so instead of rendering blank. */
const VIEWS = {
  data: { icon: Building2, render: () => <WorkspaceDataSection /> },
};

const SECTIONS = sectionPages("workspace").map(({ slug, labelKey }) => ({
  value: slug,
  labelKey,
  icon: VIEWS[slug]?.icon ?? Building2,
  render: VIEWS[slug]?.render ?? (() => <MissingPage slug={slug} />),
}));

export const WORKSPACE_SECTION_SLUGS = SECTIONS.map((section) => section.value);

/** القسم المطلوب، أو «بيانات مساحة العمل» لو المسار بلا قسم أو بقسم غير معروف. */
export function resolveWorkspaceSection(slug) {
  return SECTIONS.find((section) => section.value === slug) ?? SECTIONS[0];
}

export default function WorkspaceSettings() {
  const { section } = useParams();
  const navigate = useNavigate();
  const t = useT();
  const active = resolveWorkspaceSection(section);

  return (
    <div>
      <nav
        aria-label={t("workspace.sectionLabel")}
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
              onClick={() => navigate(`/settings/workspace/${item.value}`)}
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
