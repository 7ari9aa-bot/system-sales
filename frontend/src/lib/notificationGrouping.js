/** Shared notification grouping: bell and page must read identically. */

/** today | yesterday | week | older — calendar days in the viewer's zone. */
export function notificationGroup(createdAt, now = new Date()) {
  const date = new Date(createdAt);
  if (Number.isNaN(date.getTime())) return "older";
  const startOf = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(date)) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 7) return "week";
  return "older";
}

export const NOTIFICATION_GROUP_ORDER = ["today", "yesterday", "week", "older"];

/**
 * Collapse exact duplicates (same kind/title/body/target, e.g. a burst of
 * identical low-stock alerts) into one row carrying every id, so the list
 * reads as events, not spam. Order = first occurrence; unread if any copy
 * is unread; count shown as ×N.
 */
export function groupDuplicateNotifications(rows) {
  const byKey = new Map();
  const seenIds = new Set();
  const out = [];
  for (const row of rows || []) {
    // The same row can arrive twice (stream frame + quiet refresh); one id
    // is one notification, never a ×2.
    if (row.id != null) {
      if (seenIds.has(row.id)) continue;
      seenIds.add(row.id);
    }
    // A recurring alert (low stock re-fires daily with a new count in the
    // body) is the same event: digits are the changing detail, not identity.
    // Only stock counts change inside an otherwise identical alert; a phone
    // number in another kind is identity and must never be stripped.
    const identity = (text) => (row.kind === "low_stock"
      ? String(text || "").replace(/[0-9\u0660-\u0669]+/g, "#")
      : String(text || ""));
    const key = [row.kind, identity(row.title_ar || row.title), identity(row.body_ar || row.body),
      row.action_url || ""].join("\u0000");
    const existing = byKey.get(key);
    if (existing) {
      existing.ids.push(row.id);
      existing.count += 1;
      if (!row.read_at) existing.unread = true;
    } else {
      const grouped = { ...row, ids: [row.id], count: 1, unread: !row.read_at };
      byKey.set(key, grouped);
      out.push(grouped);
    }
  }
  return out;
}

/** Date groups of duplicate-collapsed rows, page order. */
export function groupNotifications(rows, now = new Date()) {
  const byGroup = new Map(NOTIFICATION_GROUP_ORDER.map((g) => [g, []]));
  // Band first, then collapse duplicates inside the band: collapsing
  // first swallowed yesterday's copy into today's row and its band
  // vanished, so the same event read as only-today.
  for (const row of rows || []) byGroup.get(notificationGroup(row.created_at, now)).push(row);
  for (const g of NOTIFICATION_GROUP_ORDER) byGroup.set(g, groupDuplicateNotifications(byGroup.get(g)));
  return NOTIFICATION_GROUP_ORDER.filter((g) => byGroup.get(g).length > 0)
    .map((g) => ({ id: g, rows: byGroup.get(g) }));
}
