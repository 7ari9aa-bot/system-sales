import { CHANNELS } from "@/lib/channels";

/** "?channel=messenger" on /inbox opens that channel. Unknown ids are ignored. */
export function channelFromSearch(search) {
  if (!search) return null;
  const id = new URLSearchParams(search).get("channel");
  return id === "all" || (id && CHANNELS.some((channel) => channel.id === id)) ? id : null;
}

/** "?conversation=<id>" on /inbox opens that conversation. */
export function conversationFromSearch(search) {
  if (!search) return null;
  return new URLSearchParams(search).get("conversation") || null;
}

/**
 * The /inbox link that opens a given channel. List state and the open
 * conversation/customer belong to the channel being left, so they do
 * not ride along (live19/live20).
 */
export function inboxPathFor(channelId, search = "") {
  const params = new URLSearchParams(search || "");
  // Switching channel starts a fresh list: a filter/search/folder typed on
  // one channel must not silently filter the next (nor resurrect on refresh).
  params.delete("filter"); params.delete("q"); params.delete("folder");
  // The open conversation/customer belong to the previous channel: keeping
  // them reopened that chat (or a dead id) under the new channel's URL.
  params.delete("conversation"); params.delete("customer");
  if (channelId === "all") params.delete("channel");
  else params.set("channel", channelId);
  const qs = params.toString();
  return qs ? `/inbox?${qs}` : "/inbox";
}

/** Same address with the open conversation set (or cleared). */
export function inboxPathWithConversation(search, conversationId) {
  const params = new URLSearchParams(search || "");
  if (conversationId) params.set("conversation", conversationId);
  else params.delete("conversation");
  const qs = params.toString();
  return qs ? `/inbox?${qs}` : "/inbox";
}

export const INBOX_FILTERS = ["all", "unread", "waiting", "approvals", "mine", "unassigned"];
export const INSTAGRAM_FOLDERS = ["primary", "general", "requests", "archived"];

/** Filter/search/folder live in the address: refresh/share/back reopen the same list. */
export function listStateFromSearch(search) {
  const params = new URLSearchParams(search || "");
  const filter = params.get("filter");
  const folder = params.get("folder");
  return {
    filter: INBOX_FILTERS.includes(filter) ? filter : "all",
    query: params.get("q") || "",
    folder: INSTAGRAM_FOLDERS.includes(folder) ? folder : "primary",
  };
}

export function inboxPathWithListState(search, { filter, query, folder } = {}) {
  const params = new URLSearchParams(search || "");
  if (filter && filter !== "all") params.set("filter", filter); else params.delete("filter");
  if (query?.trim()) params.set("q", query); else params.delete("q");
  if (folder && folder !== "primary") params.set("folder", folder); else params.delete("folder");
  const qs = params.toString();
  return qs ? `/inbox?${qs}` : "/inbox";
}
