import { describe, expect, it } from "vitest";
import {
  appendDeltaMessages, clampChatListWidth, deltaMessagesPath, errText, lastServerMessage,
  mapConversationMessages, mergeConversations, prependOlderMessages, reconcileFreshMessages,
  toConversation, toMessage, userKey,
} from "./inboxProviderModel";
import { formatDuration, formatWhatsAppDay, getMessageDayKey, headerContextLine } from "@/components/inbox/channelChatFormat";

describe("inbox provider model (extracted pure helpers)", () => {
  it("merge keeps loaded messages and older pages, fresh order first", () => {
    const existing = [
      { id: "a", messages: [{ id: "m1" }] },
      { id: "old", messages: [] },
    ];
    const fresh = [{ id: "b" }, { id: "a" }];
    const merged = mergeConversations(existing, fresh);
    expect(merged.map((row) => row.id)).toEqual(["b", "a", "old"]);
    expect(merged[1].messages).toEqual([{ id: "m1" }]);
  });

  it("maps message/conversation rows to the view shape", () => {
    const message = toMessage({ id: "1", direction: "outbound", body: "hi", created_at: "2026-12-25T10:00:00Z", status: "sent" });
    expect(message.side).toBe("out");
    expect(message.text).toBe("hi");
    const conversation = toConversation(
      { id: "c1", status: "waiting_ai", customer_name: "سارة", channel: "whatsapp", unread_count: 2 },
      { id: "whatsapp" },
      (key) => key,
    );
    expect(conversation.status).toBe("ai");
    expect(conversation.customer).toBe("سارة");
    expect(conversation.unread).toBe(2);
  });

  it("clamps width, keys per user, localizes fallback errors", () => {
    expect(clampChatListWidth(100)).toBe(280);
    expect(clampChatListWidth(9999)).toBe(560);
    expect(userKey("k", "u1")).toBe("k:u1");
    expect(userKey("k", null)).toBe("k");
    expect(errText(new Error("boom"), "ar", "خطأ", "Error")).toBe("boom");
    expect(errText(null, "ar", "خطأ", "Error")).toBe("خطأ");
  });
});

describe("inbox delta/reconcile helpers (extracted)", () => {
  const uuid = "123e4567-e89b-12d3-a456-426614174000";

  it("finds the last server-confirmed message and builds the delta path", () => {
    const messages = [
      { id: uuid, createdAt: "2026-12-25T10:00:00Z" },
      { id: "local-1", createdAt: "2026-12-25T10:01:00Z", unsaved: true },
    ];
    expect(lastServerMessage(messages).id).toBe(uuid);
    expect(lastServerMessage([])).toBeNull();
    expect(deltaMessagesPath("c1", null, 50)).toBe("/conversations/c1/messages?limit=50");
    const path = deltaMessagesPath("c1", messages[0], 50);
    expect(path).toContain("&after_cursor=");
    const cursor = path.split("after_cursor=")[1].replaceAll("-", "+").replaceAll("_", "/");
    expect(JSON.parse(atob(cursor))).toEqual({ created_at: messages[0].createdAt, id: uuid });
  });

  it("delta append adds only new ids and keeps identity on a no-op", () => {
    const existing = [{ id: "a" }];
    expect(appendDeltaMessages(existing, [{ id: "a" }])).toBe(existing);
    expect(appendDeltaMessages(existing, [{ id: "a" }, { id: "b" }]).map((m) => m.id)).toEqual(["a", "b"]);
    const previous = { whatsapp: [{ id: "c1", messages: existing }, { id: "c2", messages: [] }] };
    const next = mapConversationMessages(previous, "whatsapp", "c1", (m) => appendDeltaMessages(m, [{ id: "a" }]));
    expect(next.whatsapp[0]).toBe(previous.whatsapp[0]);
    expect(next.whatsapp[1]).toBe(previous.whatsapp[1]);
  });

  it("reconcile keeps older pages (poll), local reactions and echoes", () => {
    const existing = [
      { id: "old", createdAt: "2026-12-25T09:00:00Z" },
      { id: "a", createdAt: "2026-12-25T10:00:00Z", myReaction: "❤️", reactions: [{ emoji: "❤️" }] },
      { id: "echo", createdAt: "2026-12-25T10:05:00Z", unsaved: true },
    ];
    const fresh = [{ id: "a", createdAt: "2026-12-25T10:00:00Z" }, { id: "b", createdAt: "2026-12-25T10:02:00Z" }];
    const polled = reconcileFreshMessages(existing, fresh, { keepOlder: true });
    expect(polled.map((m) => m.id)).toEqual(["old", "a", "b", "echo"]);
    expect(polled[1].myReaction).toBe("❤️");
    expect(reconcileFreshMessages(existing, fresh).map((m) => m.id)).toEqual(["a", "b", "echo"]);
  });

  it("reconcile never duplicates: unsaved-old echo, empty fresh, duplicate ids", () => {
    // An unsaved echo older than the fresh window used to land in both
    // the older bucket and the echo bucket.
    const existing = [
      { id: "echo", createdAt: "2026-12-25T08:00:00Z", unsaved: true },
      { id: "old", createdAt: "2026-12-25T09:00:00Z" },
      { id: "old", createdAt: "2026-12-25T09:00:00Z" },
    ];
    const fresh = [
      { id: "a", createdAt: "2026-12-25T10:00:00Z" },
      { id: "a", createdAt: "2026-12-25T10:00:00Z" },
    ];
    const polled = reconcileFreshMessages(existing, fresh, { keepOlder: true });
    expect(polled.map((m) => m.id)).toEqual(["old", "a", "echo"]);
    // Empty fresh page (poll raced a delete): loaded rows once, echoes last.
    const emptied = reconcileFreshMessages(existing, [], { keepOlder: true });
    expect(emptied.map((m) => m.id)).toEqual(["old", "echo"]);
    expect(reconcileFreshMessages(existing, []).map((m) => m.id)).toEqual(["echo"]);
  });

  it("prepends an older page without duplicates", () => {
    expect(prependOlderMessages([{ id: "b" }], [{ id: "a" }, { id: "b" }]).map((m) => m.id))
      .toEqual(["a", "b"]);
  });
});

describe("channel chat format helpers (extracted)", () => {
  it("formats durations and day labels", () => {
    expect(formatDuration(65)).toBe("1:05");
    expect(formatDuration(NaN)).toBe("");
    expect(getMessageDayKey("")).toBe("");
    expect(formatWhatsAppDay(new Date().toISOString(), "en")).toBe("Today");
    expect(formatWhatsAppDay("not-a-date", "ar")).toBe("");
  });

  it("header context line joins handle, status and SLA", () => {
    const line = headerContextLine(
      { handle: "@sara", status: "open", slaMinutesRemaining: -5, slaStatus: "breached" },
      { name: "Instagram" },
      "en",
      (key) => key,
      [],
      null,
    );
    expect(line).toContain("@sara");
    expect(line).toContain("SLA breached by 5m");
  });
});
