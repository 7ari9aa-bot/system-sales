import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { customerInitials } from "@/lib/customerIdentity";
import AttachPreview from "./whatsapp/AttachPreview";
import ChatList from "./whatsapp/ChatList";
import ChatListRow from "./whatsapp/ChatListRow";
import ContactInfoPanel from "./whatsapp/ContactInfoPanel";

describe("live-test failures after PR #551/#552", () => {
  test("initials come from the real name, not the [تجريبي] tag", () => {
    expect(customerInitials("[تجريبي] ملك أحمد")).toBe("مأ");
    expect(customerInitials("[تجريبي] سارة محمود")).toBe("سم");
    expect(customerInitials("  (VIP) Sara Ahmed")).toBe("SA");
    expect(customerInitials("ملك أحمد")).toBe("مأ");
    expect(customerInitials("")).toBe("—");
  });

  test("voice preview is a compact WhatsApp bubble card, not a full-screen native player", () => {
    const file = new File(["x"], "voice-1798198885298.m4a", { type: "audio/mp4" });
    const out = renderToStaticMarkup(
      <AttachPreview file={file} kind="audio" audioUrl="blob:voice" lang="ar" onSend={() => {}} onCancel={() => {}} />,
    );
    expect(out).toContain('data-testid="voice-preview"');
    expect(out).toContain('data-testid="voice-preview-wave"');
    expect(out).toContain('data-testid="voice-preview-speed"');
    expect(out).toContain('data-testid="voice-preview-toggle"');
    expect(out).not.toContain("voice-1798198885298.m4a");
    expect(out).not.toContain("controls");
    expect(out).not.toContain('data-testid="attach-caption"');
    expect(out).not.toContain("inset-0");
    expect(out).toContain("الصوتية بتتبعت من غير تعليق");
  });

  test("all six WhatsApp filters wrap into view instead of clipping in a scroll strip", () => {
    const out = renderToStaticMarkup(
      <ChatList rows={[]} lang="ar" onOpen={() => {}} onChange={() => {}} />,
    );
    expect(out).toContain("flex flex-wrap");
    expect(out).not.toContain("overflow-x-auto");
    for (const id of ["all", "unread", "waiting", "approvals", "mine", "unassigned"]) {
      expect(out).toContain(`data-testid="tab-${id}"`);
    }
  });

  test("mixed-direction preview is bidi-isolated and start-aligned", () => {
    const out = renderToStaticMarkup(
      <ChatListRow lang="ar" active={false} onOpen={() => {}} onChange={() => {}}
        row={{ id: "c1", customer: "[تجريبي] ملك أحمد", initials: "مأ", preview: "تمام Order #12345 جاهز", lastAt: new Date().toISOString(), unread: 0, lastDirection: "inbound" }} />,
    );
    expect(out).toContain("<bdi>تمام Order #12345 جاهز</bdi>");
    expect(out).toContain("unicode-bidi:isolate");
    expect(out).toContain("text-start");
  });

  test("profile avatar is compact and phone/about render when known", () => {
    const out = renderToStaticMarkup(
      <ContactInfoPanel lang="ar" onClose={() => {}} onChange={() => {}}
        conversation={{ id: "c1", customer: "[تجريبي] ملك أحمد", initials: "مأ", phone: "201001234567", about: "أهلًا، ده حساب الشغل", messages: [] }} />,
    );
    expect(out).toContain("h-[120px] w-[120px]");
    expect(out).not.toContain("[م");
    expect(out).toContain('data-testid="contact-phone"');
    expect(out).toContain("أهلًا، ده حساب الشغل");
  });

  test("context menus render in a portal, motion is observable, reduced-motion disables it", async () => {
    const { readFileSync } = await import("node:fs");
    const portal = readFileSync("src/components/inbox/ContextMenuPortal.jsx", "utf8");
    expect(portal).toContain("createPortal");
    expect(portal).toContain("document.body");
    const css = readFileSync("src/components/inbox/channel-theme.css", "utf8");
    expect(css).toContain("inbox-msg-in .34s");
    expect(css).toContain("inbox-panel-in .38s");
    expect(css).toContain("inbox-menu-in .26s");
    const reduced = css.slice(css.indexOf("@media (prefers-reduced-motion:reduce)"));
    expect(reduced).toContain("animation:none");
  });
});
