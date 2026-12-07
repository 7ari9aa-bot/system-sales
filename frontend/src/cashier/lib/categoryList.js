// The flat category list every dropdown reads (add-product form, product list
// filter, batch intake, settings, stock filter).
//
// The apparel starter tree plants one leaf per branch, so the raw list holds
// "أحذية" three times (رجالي/نسائي/أطفال), "بناطيل" twice and "ملابس داخلية"
// twice — and a dropdown that reads the flat list shows each name that many
// times. The same name under another parent is a different shelf (the
// backend guard is (tenant, parent, name), settings map D27), so the list
// collapses only same-name rows under the SAME parent, and every entry
// carries its parent path as `label` ("رجالي / أحذية") so the picker can
// tell the siblings apart. Every merged id is kept, so a product filed
// under a sibling row still resolves to the same name.

/** Same (parent, name) categories collapsed to one entry (first id wins, all ids kept). */
export function dedupeCategories(list) {
  const byId = new Map();
  for (const c of list ?? []) {
    const name = String(c?.name ?? "").trim();
    if (!name || c?.id == null) continue;
    byId.set(c.id, { id: c.id, name, parent_id: c?.parent_id ?? null });
  }
  const kept = [];
  const byParentName = new Map();
  for (const c of byId.values()) {
    const key = `${c.parent_id ?? ""}\0${c.name.toLowerCase()}`;
    const existing = byParentName.get(key);
    if (existing) {
      existing.ids.push(c.id);
    } else {
      const parent = c.parent_id ? byId.get(c.parent_id) : null;
      const entry = {
        id: c.id,
        name: c.name,
        parent_id: c.parent_id,
        label: parent ? `${parent.name} / ${c.name}` : c.name,
        ids: [c.id],
      };
      byParentName.set(key, entry);
      kept.push(entry);
    }
  }
  return kept;
}
