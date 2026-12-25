import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { InstagramBubble } from "./instagram/InstagramBubble";
import ChannelEmojiStickerPicker from "./ChannelEmojiStickerPicker";
import ContactInfoPanel from "./whatsapp/ContactInfoPanel";
import ChatListRow from "./whatsapp/ChatListRow";
import { appendLocalMessage } from "@/lib/inboxSend";

const th = { out: "#4A5DF9", outText: "#fff", in: "#F3F5F7", inText: "#000", bubbleRadius: 18 };

describe("WhatsApp retest + Instagram batch 1 (2026-12-25)", () => {
  test("send re-times, re-previews and lifts the row at once on every channel", () => {
    const base = { instagram: [
      { id: "old", preview: "a", time: "01:00", lastAt: "2026-12-25T01:00:00Z", unread: 2, messages: [] },
      { id: "c1", preview: "b", time: "02:00", lastAt: "2026-12-25T02:00:00Z", unread: 1, messages: [] },
    ] };
    const next = appendLocalMessage(base, "instagram", "c1",
      { id: "m1", text: "hi", time: "03:04", createdAt: "2026-12-25T03:04:00Z", status: "sent", contentType: "text" }, "hi");
    expect(next.instagram[0]).toMatchObject({ id: "c1", preview: "hi", time: "03:04", lastAt: "2026-12-25T03:04:00Z", lastDirection: "outbound", unread: 0 });
    expect(next.instagram[1].id).toBe("old");
  });

  test("WhatsApp row at 280px keeps name/preview clear of the options overlay", () => {
    const out = renderToStaticMarkup(
      <ChatListRow lang="ar" active={false} onOpen={() => {}} onChange={() => {}}
        row={{ id: "c1", customer: "اسم طويل جدًا للعميلة صاحبة المحل", preview: "معاينة طويلة جدًا لآخر رسالة وصلت من العميلة", lastAt: new Date().toISOString(), unread: 3, lastDirection: "inbound" }} />,
    );
    expect(out).toContain("pe-6");
    expect(out).toContain("h-10 w-10");
    expect(out).toContain('title="معاينة طويلة جدًا لآخر رسالة وصلت من العميلة"');
  });

  test("profile shows the phone once and a real about", () => {
    const out = renderToStaticMarkup(
      <ContactInfoPanel lang="ar" onClose={() => {}} onChange={() => {}}
        conversation={{ id: "c1", customer: "ملك", initials: "م", phone: "201001234567", about: "متاحة للطلبات", messages: [] }} />,
    );
    expect(out.match(/data-testid="contact-phone"/g)).toHaveLength(1);
    expect(out).not.toContain('data-testid="info-about-phone"');
    expect(out).toContain("متاحة للطلبات");
  });

  test("Instagram bubble: gradient out, small avatar by incoming, sent only from real state", () => {
    const mine = renderToStaticMarkup(<InstagramBubble th={th} lang="ar" showSent m={{ id: "1", side: "out", text: "hi", contentType: "text", reactions: [] }} />);
    expect(mine).toContain("linear-gradient(135deg,#4a5df9");
    expect(mine).toContain('data-testid="ig-sent"');
    expect(mine).toContain("تم الإرسال");
    const theirs = renderToStaticMarkup(<InstagramBubble th={th} lang="ar" peerInitials="س" m={{ id: "2", side: "in", text: "hi", contentType: "text", reactions: [] }} />);
    expect(theirs).toContain('data-testid="ig-peer-avatar"');
    expect(theirs).not.toContain('data-testid="ig-sent"');
    const queued = renderToStaticMarkup(<InstagramBubble th={th} lang="ar" m={{ id: "3", side: "out", text: "hi", contentType: "text", status: "queued", reactions: [] }} />);
    expect(queued).not.toContain('data-testid="ig-sent"');
    expect(queued).not.toContain('data-testid="ig-seen"');
  });

  test("Instagram emoji panel is compact in px, not rem", () => {
    const out = renderToStaticMarkup(<ChannelEmojiStickerPicker isOpen lang="ar" closeOnSelect onClose={() => {}} onSelectEmoji={() => {}} />);
    expect(out).toContain("min(340px");
    expect(out).not.toContain("sm:w-96");
  });
});

describe("inbox motion (WhatsApp/Instagram life)", () => {
  test("animations exist and reduced-motion disables them", async () => {
    const { readFileSync } = await import("node:fs");
    const css = readFileSync("src/components/inbox/channel-theme.css", "utf8");
    for (const name of ["inbox-msg-in", "inbox-panel-in", "inbox-menu-in", "inbox-send-pop", "inbox-typing-dot"]) {
      expect(css).toContain(`@keyframes ${name}`);
    }
    const reduced = css.slice(css.indexOf("@media (prefers-reduced-motion:reduce)"));
    expect(reduced).toContain(".inbox-msg-in");
    expect(reduced).toContain("animation:none");
    expect(reduced).toContain("transition:none");
  });
});
