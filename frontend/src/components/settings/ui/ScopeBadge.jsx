/**
 * ScopeBadge — the map's principle 1 (§4.0): every settings section shows its
 * scope badge. Personal / Workspace / Store, in one surface, always labelled.
 *
 * Pattern: Notion's "My …" vs workspace grouping and Slack's three surfaces
 * (personal preferences / workspace settings / org admin), with GitHub's rule
 * that the scope is stated, not implied. The labels are inline bilingual
 * literals on purpose: this round may not edit ar.js/en.js (UX round owns
 * them). The keys still to add are listed in the design-system report:
 * `settings.scope.personal`, `settings.scope.workspace`, `settings.scope.store`.
 */
import React from "react";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { sectionByPath, sectionBySlug } from "@/components/settings/settingsManifest";

/**
 * The scope of a manifest section, from the map's §4.1 grouping:
 *   A. personal — section 01 (my account: profile, preferences, my notifications,
 *      my security);
 *   B. workspace — sections 02 (workspace), 03 (team), 12 (channels — the map moves
 *      integrations to the workspace), 18 (security & governance), 19 (billing),
 *      20 (developers);
 *   C. store — everything operational: 04–11, 13–17.
 * The scope lives on the manifest section itself (`scope`), so this is a lookup,
 * not a second list to drift.
 */
export function scopeForSection(slug) {
  if (!slug) return null;
  if (slug === "profile") return "personal";
  const section = sectionBySlug(slug);
  return section?.scope || null;
}

/**
 * The scope of a settings pathname, for pages that have no section prop
 * (hand-built pages, unlisted screens). `/settings/agents` is per-store even
 * though it is not a manifest section; `/settings/all` edits every scope at
 * once, so it carries no badge rather than a wrong one.
 */
export function scopeForPath(pathname) {
  const path = (pathname || "").replace(/\/+$/, "");
  if (path === "/settings/agents" || path.startsWith("/settings/agents/")) return "store";
  if (path === "/settings/all") return null;
  const section = sectionByPath(path);
  if (!section) return null;
  return section.scope || (section.personal ? "personal" : null);
}

const SCOPE_LABELS = {
  personal: { ar: "حسابي", en: "Personal" },
  workspace: { ar: "مساحة العمل", en: "Workspace" },
  store: { ar: "المتجر", en: "Store" },
};

const SCOPE_TITLES = {
  personal: {
    ar: "إعداداتك أنت فقط — لا تغيّر المتجر",
    en: "Your settings only — they don't change the store",
  },
  workspace: {
    ar: "إعدادات مساحة العمل — تسري على كل المتاجر",
    en: "Workspace settings — they apply to every store",
  },
  store: {
    ar: "إعدادات هذا المتجر",
    en: "This store's settings",
  },
};

/** One pill, three tones, no rainbow: neutral for personal/store, the single accent for workspace. */
export function ScopeBadge({ scope, className }) {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  if (!scope || !SCOPE_LABELS[scope]) return null;
  return (
    <span
      data-testid="settings-scope-badge"
      data-scope={scope}
      title={SCOPE_TITLES[scope][isAr ? "ar" : "en"]}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 rounded-[var(--st-radius-pill,999px)] border px-2.5 py-0.5 text-[11.5px] font-medium whitespace-nowrap",
        scope === "workspace"
          ? "border-transparent bg-[var(--st-accent-soft)] text-[var(--st-accent)]"
          : "border-[var(--st-border)] bg-[var(--st-surface-muted)] text-[var(--st-text-muted)]",
        className
      )}
    >
      {SCOPE_LABELS[scope][isAr ? "ar" : "en"]}
    </span>
  );
}
