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
