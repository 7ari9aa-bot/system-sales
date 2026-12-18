// Conversation assignment, kept free of React so it can be tested on its
// own. The server owns the fact (POST /conversations/{id}/assign, gated on
// conversations:write, assignee must be a tenant member); this file only
// names the current assignee, sends the change, and folds the server's
// answer back into the list and the filter counts.

/** The roster row for an id, or null. */
export function assigneeOf(assignees, assigneeUserId) {
  if (!assigneeUserId) return null;
  return (assignees || []).find((member) => member.id === assigneeUserId) || null;
}

/**
 * How the current assignee reads in the header and on the assign button:
 * nobody, me, a named colleague, or — before the roster lands, or for a
 * member who has since left — an honest unnamed "assigned".
 */
export function assigneeLabel(assignees, assigneeUserId, currentUserId, lang = "ar") {
  const ar = lang === "ar";
  if (!assigneeUserId) return ar ? "غير مسندة" : "Unassigned";
  if (currentUserId && assigneeUserId === currentUserId) return ar ? "مسندة إليّ" : "Assigned to me";
  const member = assigneeOf(assignees, assigneeUserId);
  if (member?.name) return ar ? `مسندة إلى ${member.name}` : `Assigned to ${member.name}`;
  return ar ? "مسندة لموظف" : "Assigned";
}

/**
 * Send one assignment change. ``userId`` null unassigns. Resolves with the
 * assignee the SERVER recorded (its answer, not the request), and rejects
 * untouched on failure so the caller keeps the old state and says why.
 */
export async function requestAssignment(apiFn, conversationId, userId) {
  const saved = await apiFn(`/conversations/${conversationId}/assign`, {
    method: "POST",
    body: { user_id: userId ?? null },
  });
  return saved && "assignee_user_id" in saved ? saved.assignee_user_id : (userId ?? null);
}

/** The same convMap with one conversation's assignee replaced, wherever it sits. */
export function applyAssignmentToMap(convMap, conversationId, assigneeUserId) {
  let changed = false;
  const next = {};
  for (const [channelId, rows] of Object.entries(convMap || {})) {
    next[channelId] = (rows || []).map((row) => {
      if (row.id !== conversationId || row.assigneeUserId === assigneeUserId) return row;
      changed = true;
      return { ...row, assigneeUserId: assigneeUserId ?? null };
    });
  }
  return changed ? next : convMap;
}

/**
 * The mine/unassigned filter counts after one assignment moves, so the
 * chips tell the truth immediately instead of at the next poll. Counts the
 * server has not sent yet stay absent (the caller falls back to loaded
 * rows); a count never drops below zero.
 */
export function adjustAssignmentCounts(countsByChannel, channelId, previousAssignee, nextAssignee, currentUserId) {
  const counts = countsByChannel?.[channelId];
  if (!counts || previousAssignee === nextAssignee) return countsByChannel;
  const bump = (value, delta) => Math.max(0, (Number(value) || 0) + delta);
  return {
    ...countsByChannel,
    [channelId]: {
      ...counts,
      mine: bump(counts.mine, (nextAssignee && nextAssignee === currentUserId ? 1 : 0) - (previousAssignee && previousAssignee === currentUserId ? 1 : 0)),
      unassigned: bump(counts.unassigned, (nextAssignee ? 0 : 1) - (previousAssignee ? 0 : 1)),
    },
  };
}

/**
 * The channel-scoped roster loader, sequenced. Switching the open
 * conversation's channel reloads the roster for the new channel, and the
 * menu reloads it on open — without a sequence, a slow answer for the
 * channel just left lands after the new channel's answer and the menu
 * offers that channel's members (or the header loses the assignee's
 * name). Only the latest request may write; a stale failure is dropped
 * the same way, so it cannot paint an error over a roster that loaded.
 * ``invalidate`` drops whatever is in flight (the demo roster replaces it).
 */
export function createAssigneeLoader(load, { onRows, onError }) {
  let sequence = 0;
  const loader = async (channel) => {
    const mine = (sequence += 1);
    try {
      const rows = await load(channel);
      if (mine === sequence) onRows(rows);
    } catch (error) {
      if (mine === sequence) onError(error);
    }
  };
  loader.invalidate = () => { sequence += 1; };
  return loader;
}

/**
 * Assignment versions: one counter per conversation, bumped when the
 * server confirms an assignment made HERE. A list/poll answer that left
 * before that confirmation carries the old assignee; folding it in
 * verbatim would resurrect the old state until the next poll. The loader
 * snapshots the versions when its request leaves and, when the answer
 * lands, keeps the on-screen assignee for every conversation whose
 * version moved meanwhile — the server's newer answer (the assignment
 * response itself) already wrote it. A colleague's reassignment bumps
 * nothing here, so the poll still delivers it.
 */
export function assignmentVersionsChanged(versionsAtStart, currentVersions) {
  if (versionsAtStart.size !== currentVersions.size) return true;
  for (const [id, version] of currentVersions) {
    if (versionsAtStart.get(id) !== version) return true;
  }
  return false;
}

export function preserveNewerAssignments(freshRows, existingRows, versionsAtStart, currentVersions) {
  if (!assignmentVersionsChanged(versionsAtStart, currentVersions)) return freshRows;
  const existingById = new Map((existingRows || []).map((row) => [row.id, row]));
  return (freshRows || []).map((row) => {
    if (versionsAtStart.get(row.id) === currentVersions.get(row.id)) return row;
    const existing = existingById.get(row.id);
    return existing ? { ...row, assigneeUserId: existing.assigneeUserId ?? null } : row;
  });
}

/**
 * The open conversation's row, refreshed from the server by the poll even
 * when the current filter excludes it from the list answer (reassigned
 * away, archived): the preserved row must not go stale in the header.
 * Only that row's fields move — its loaded messages stay, the open
 * conversation never switches, and an assignment confirmed here while
 * the read was in flight keeps its assignee. A row the map no longer
 * holds is not resurrected.
 */
export function applyOpenRowToMap(convMap, channelId, freshRow, versionsAtStart, currentVersions) {
  const rows = convMap?.[channelId] || [];
  if (!freshRow?.id || !rows.some((row) => row.id === freshRow.id)) return convMap;
  const [preserved] = preserveNewerAssignments([freshRow], rows, versionsAtStart, currentVersions);
  return {
    ...convMap,
    [channelId]: rows.map((row) => (row.id === freshRow.id
      ? { ...preserved, messages: row.messages?.length ? row.messages : preserved.messages }
      : row)),
  };
}
