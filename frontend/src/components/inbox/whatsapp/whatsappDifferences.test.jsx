import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import AttachMenu from "./AttachMenu";
import ChatList from "./ChatList";
import Composer from "./Composer";
import MessageMenu from "./MessageMenu";
import WhatsAppBubble from "./WhatsAppBubble";
import ChannelEmojiStickerPicker, { EMOJI_CATEGORIES } from "../ChannelEmojiStickerPicker";

const th = { out: "#d9fdd3", outText: "#111", in: "#fff", inText: "#111", tail: true };
const html = (el) => renderToStaticMarkup(el);

describe("WhatsApp differences fixes (2026-12-25 comparison)", () => {
  test("attach menu anchors to its button (left-0, compact rows)", () => {
    const out = html(React.createElement(AttachMenu, { open: true, lang: "ar", onClose() {}, onPick() {} }));
    expect(out).toContain("bottom-full left-0");
    expect(out).not.toContain("start-2");
    expect(out).toContain("h-10");
    const composer = html(React.createElement(Composer, {
      value: "", onChange() {}, onSend() {}, onToggleEmoji() {}, lang: "ar",
      lastCustomerMessageAt: new Date().toISOString(),
    }));
    expect(composer).toContain('data-testid="composer-attach"');
    expect(composer).toContain("relative shrink-0");
  });

  test("filters: All/Unread capsules + dropdown, counts separated, one row", () => {
    const rows = [{ id: "1", customer: "أحمد", initials: "أ", color: "#ddd", preview: "x", status: "waiting", unread: 2, lastAt: "2026-12-25T00:00:00Z" }];
    const out = html(React.createElement(ChatList, { rows, activeId: null, lang: "ar", onOpen() {}, onChange() {} }));
    expect(out).toContain('data-testid="chat-filters"');
    expect(out).toContain("flex-nowrap");
    expect(out).not.toContain("overflow-x-auto");
    expect(out).toContain('data-testid="filter-count-all"');
    expect(out).toContain('data-testid="filter-count-unread"');
  });

  test("bubble max width is 65% from sm up", () => {
    const out = html(React.createElement(WhatsAppBubble, {
      m: { id: "1", side: "in", text: "مرحبا", time: "10:00", status: "received", reactions: [] },
      th, lang: "ar", onReply() {},
    }));
    expect(out).toContain("sm:max-w-[65%]");
    expect(out).not.toContain("max-w-[72%]");
  });

  test("message menu offers download and retry only when real", () => {
    const base = { id: "1", side: "out", text: "hi", time: "10:00", status: "failed", reactions: [] };
    const withBoth = html(React.createElement(MessageMenu, { m: base, lang: "en", onReply() {}, onCopy() {}, onReact() {}, onDownload() {}, onRetry() {}, onClose() {} }));
    expect(withBoth).toContain('data-testid="menu-download"');
    expect(withBoth).toContain('data-testid="menu-retry"');
    const plain = html(React.createElement(MessageMenu, { m: { ...base, status: "sent" }, lang: "en", onReply() {}, onCopy() {}, onReact() {}, onRetry() {}, onClose() {} }));
    expect(plain).not.toContain("menu-download");
    expect(plain).not.toContain("menu-retry");
  });

  test("emoji panel is compact with full categories and honest GIF/sticker tabs", () => {
    expect(EMOJI_CATEGORIES.length).toBeGreaterThanOrEqual(9);
    const out = html(React.createElement(ChannelEmojiStickerPicker, {
      isOpen: true, lang: "ar", isWhatsApp: true, onClose() {}, onSelectEmoji() {}, onPickSticker() {},
    }));
    expect(out).toContain('data-testid="emoji-panel-tabs"');
    expect(out).toContain('data-testid="emoji-tab-gif"');
    expect(out).toContain('data-testid="emoji-tab-stickers"');
    expect(out).toContain("grid-cols-12");
    expect(out).toContain("500px"); // compact panel (#550); was 560px before
  });
});
