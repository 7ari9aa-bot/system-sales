// The flat category list every dropdown reads (add-product form, product list
// filter, batch intake, settings, stock filter).
//
// The apparel starter tree plants one leaf per branch, so the raw list holds
// "أحذية" three times (رجالي/نسائي/أطفال), "بناطيل" twice and "ملابس داخلية"
// twice — and a dropdown that reads the flat list shows each name that many
// times. The list itself collapses same-name rows to the first one, in
// first-seen order. Every merged id is kept, so a product filed under a
// sibling row still resolves to the same name.

/** Same-name categories collapsed to one entry (first id wins, all ids kept). */
export function dedupeCategories(list) {
  const kept = [];
  const byName = new Map();
  for (const c of list ?? []) {
    const name = String(c?.name ?? "").trim();
    if (!name) continue;
    const existing = byName.get(name);
    if (existing) {
      existing.ids.push(c.id);
    } else {
      const entry = { id: c.id, name, ids: [c.id] };
      byName.set(name, entry);
      kept.push(entry);
    }
  }
  return kept;
}
