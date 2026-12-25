import React from "react";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import ChannelChat from "./ChannelChat";
import ConversationAvatar from "./ConversationAvatar";
import ChatList from "./whatsapp/ChatList";
import FbPostCard from "@/components/facebook/FbPostCard";

const theme = { out: "#0084ff", outText: "#fff", in: "#f0f0f0", inText: "#050505", chatBg: "#fff", headerBg: "#fff", headerText: "#050505", divider: "#e4e6eb", inputBg: "#fff", inputBorder: "#e4e6eb" };
const messenger = () => renderToStaticMarkup(React.createElement(ChannelChat, {
  channel: { id: "messenger", name: "Messenger", theme },
  conversation: { id: "c1", customer: "[تجريبي] ملك أحمد", channel: "messenger", messages: [{ id: "m1", side: "in", text: "اهلا", time: "٠١:٣٣", createdAt: "2026-12-25T10:00:00Z", status: "received", reactions: [] }] },
  lang: "ar", t: (k, d) => d || k, onSend() {}, onReact() {},
}));

describe("live-test defects after PR #553-#555", () => {
  test("Messenger feedback request is visible in the tools row, not only the drawer", () => {
    const html = messenger();
    expect(html).toContain('data-testid="messenger-request-feedback"');
    expect(html).toContain("اطلب تقييم العميل");
  });

  test("Messenger message right-click menu is wired through the portal with real actions", () => {
    const src = readFileSync("src/components/inbox/ChannelChat.jsx", "utf8");
    expect(src).toContain('testId="messenger-message-menu"');
    expect(src).toContain("onContextMenu={canAct");
    expect(src).toContain('data-testid="messenger-menu-reply"');
    expect(src).toContain('data-testid="messenger-menu-copy"');
    // mutual exclusion: attach/emoji/buttons never overlap
    expect(src).toContain("setAttachmentMenuOpen((v) => !v); setEmojiPickerOpen(false); setQuickOpen(false);");
    expect(src).toContain("setQuickOpen((v) => !v); setAttachmentMenuOpen(false); setEmojiPickerOpen(false);");
  });

  test("attachment menu closes on Escape and outside press", () => {
    const src = readFileSync("src/components/inbox/ChannelAttachmentMenu.jsx", "utf8");
    expect(src).toContain('e.key === "Escape"');
    expect(src).toContain('addEventListener("mousedown"');
  });

  test("WhatsApp avatar shows clean initials, not the generic glyph", () => {
    const html = renderToStaticMarkup(<ConversationAvatar conversation={{ channel: "whatsapp", customer: "[تجريبي] ملك أحمد", initials: "مأ" }} className="h-10 w-10" />);
    expect(html).toContain('data-testid="avatar-initials"');
    expect(html).toContain("مأ");
    const derived = renderToStaticMarkup(<ConversationAvatar conversation={{ channel: "whatsapp", customer: "[تجريبي] سارة محمود" }} className="h-10 w-10" />);
    expect(derived).toContain("سم");
  });

  test("WhatsApp filters are compact pills, all six visible without horizontal scroll", () => {
    const html = renderToStaticMarkup(<ChatList rows={[]} lang="ar" onOpen={() => {}} onChange={() => {}} />);
    expect(html).toContain("py-[3px]");
    expect(html).not.toContain("py-[11px]");
    expect(html).not.toContain("overflow-x-auto");
    for (const id of ["all", "unread", "waiting", "approvals", "mine", "unassigned"]) expect(html).toContain(`data-testid="tab-${id}"`);
  });

  test("tools menus focus without scrolling the thread top behind them", () => {
    for (const f of ["src/components/inbox/AssignmentMenu.jsx", "src/components/inbox/InboxTools.jsx"]) {
      const src = readFileSync(f, "utf8");
      expect(src).not.toMatch(/\.focus\(\)/);
      expect(src).not.toContain("autoFocus");
      expect(src).toContain("preventScroll: true");
    }
  });

  test("Facebook post menu offers pin xor unpin and closes on Escape", () => {
    const src = readFileSync("src/components/facebook/FbPostCard.jsx", "utf8");
    expect(src).toContain("pinned\n                ?");
    expect(src).toContain('e.key === "Escape"');
    const html = renderToStaticMarkup(<FbPostCard post={{ id: "1_2", text: "hi", reactions: 0, comments: [], isPinned: true }} pageName="Fihrist" lang="en" actions={{}} />);
    expect(html).toContain("hi");
  });

  test("Instagram empty search keeps the thread and names the search context", () => {
    const src = readFileSync("src/pages/inbox/InboxWorkspace.jsx", "utf8");
    expect(src).toContain("igListEmpty && !query.trim() ? null : current");
    expect(src).toContain("لا محادثات مطابقة لبحثك");
  });
});
