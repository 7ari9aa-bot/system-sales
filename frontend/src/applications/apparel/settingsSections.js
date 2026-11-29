import { sectionBySlug } from "@/components/settings/settingsManifest";

/**
 * The shop's settings rows, from the server's answer and the one section table.
 *
 * `/applications/shell` answers with section SLUGS (`store`, `catalog`, `purchasing` …) — the
 * sections this shop's applications declare and its plan paid for. The slug alone is not a row:
 * the label and the page live in `settingsManifest.js`, which is also what the Settings Center
 * itself navigates by. So the shop's index is a join of the two, never a second table:
 *
 *   - an unknown slug is DROPPED (a server section with no page would be a dead link; the
 *     agreement test fails on that drift instead of the merchant finding it);
 *   - an empty answer is empty, not "everything" — the server decides what the shop has.
 */
export function apparelSettingsRows(sections) {
  if (!Array.isArray(sections)) return null;
  return sections
    .map((slug) => sectionBySlug(slug))
    .filter(Boolean)
    .map((section) => ({ slug: section.slug, labelKey: section.labelKey, to: section.to }));
}
