import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import AttachMenu from "./AttachMenu";
import ChatHeader from "./ChatHeader";
import Composer from "./Composer";
import ContactInfoPanel from "./ContactInfoPanel";
import MessageMenu from "./MessageMenu";
import WhatsAppBubble from "./WhatsAppBubble";
import ChannelEmojiStickerPicker from "../ChannelEmojiStickerPicker";
import ChatList from "./ChatList";
import { readFileSync } from "node:fs";

const th = { out: "#d9fdd3", outText: "#111", in: "#fff", inText: "#111", tail: true };
const now = new Date("2026-12-25T12:00:00Z");

describe("exact WhatsApp Web transfer geometry", () => {
  test("attach menu is 260/r16/48 rows in WhatsApp order, sticker last, no poll/event", () => {
    const out = renderToStaticMarkup(React.createElement(AttachMenu, {
      open: true, lang: "en", onClose() {}, onPick() {}, onOpenTemplates() {},
      onOpenInteractive() {}, onOpenLocation() {}, onOpenContact() {},
    }));
    expect(out).toContain("w-[260px]");
    expect(out).toContain("rounded-2xl");
    expect(out).toContain("h-12");
    const order = ["attach-document", "attach-media", "attach-camera", "attach-audio", "attach-contact", "attach-location", "attach-catalog", "attach-template", "attach-sticker"]
      .map((id) => out.indexOf(id));
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(out).not.toContain("attach-poll");
    expect(out).not.toContain("attach-event");
  });

  test("header is 64px and mirrors in Arabic", () => {
    const out = renderToStaticMarkup(React.createElement(ChatHeader, {
      conversation: { customer: "Sara", phone: "+201001234567" }, lang: "ar", now,
    }));
    expect(out).toContain('dir="rtl"');
    expect(out).toContain("h-16");
    expect(out).toContain("h-10 w-10");
  });

  test("composer capsule is 56px, mirrors in Arabic, mic not send when empty", () => {
    const out = renderToStaticMarkup(React.createElement(Composer, {
      value: "", onChange() {}, onSend() {}, onToggleEmoji() {}, lang: "ar",
      lastCustomerMessageAt: new Date(now.getTime() - 3600000).toISOString(), now,
    }));
    expect(out).toContain("min-h-14");
    expect(out).toMatch(/data-testid="composer-capsule"[^>]*dir="rtl"|dir="rtl"[^>]*data-testid="composer-capsule"/);
    expect(out).toContain('data-testid="composer-voice"');
    expect(out).not.toContain('data-testid="composer-send"');
  });

  test("grouped bubbles lose the tail; first in group keeps it; hover react circle exists", () => {
    const m = { id: "1", side: "in", text: "hi", time: "8:31 PM", reactions: [] };
    const first = renderToStaticMarkup(React.createElement(WhatsAppBubble, { m, th, lang: "en", onReply() {}, onReact() {} }));
    const grouped = renderToStaticMarkup(React.createElement(WhatsAppBubble, { m, th, lang: "en", grouped: true, onReply() {}, onReact() {} }));
    expect(first).toContain("clip-path");
    expect(grouped).not.toContain("clip-path");
    expect(first).toContain('data-testid="bubble-react"');
    expect(first).toContain('data-testid="bubble-options"');
    expect(first).toContain("lg:max-w-[65%]");
  });

  test("message menu is 248px with 44px rows and 6+plus reactions", () => {
    const out = renderToStaticMarkup(React.createElement(MessageMenu, {
      m: { text: "hi" }, lang: "en", onReply() {}, onCopy() {}, onReact() {}, onClose() {},
    }));
    expect(out).toContain("w-[248px]");
    expect(out).toContain("h-11");
    expect(out.match(/data-testid="quick-reaction"/g)).toHaveLength(6);
    expect(out).toContain('data-testid="reaction-more"');
  });

  test("contact panel is 570px with a 200px avatar", () => {
    const out = renderToStaticMarkup(React.createElement(ContactInfoPanel, {
      conversation: { customer: "Sara", phone: "+201001234567", messages: [] }, lang: "ar", now, onClose() {},
    }));
    expect(out).toContain("sm:w-[min(570px,100%)]");
    expect(out).toContain("h-[200px] w-[200px]");
  });

  test("WhatsApp emoji panel is 700x580, 12 columns, bottom emoji/GIF/sticker tabs", () => {
    const out = renderToStaticMarkup(React.createElement(ChannelEmojiStickerPicker, {
      isOpen: true, isWhatsApp: true, lang: "ar", onClose() {}, onSelectEmoji() {}, onPickSticker() {},
    }));
    expect(out).toContain("w-[min(700px,calc(100%-24px))]");
    expect(out).toContain("grid-cols-12");
    for (const id of ["picker-tab-emoji", "picker-tab-gif", "picker-tab-sticker"]) expect(out).toContain(id);
    expect(out).toContain('data-testid="emoji-search"');
  });

  test("empty list: WhatsApp header, grey active pill row without visible scrollbar", () => {
    const out = renderToStaticMarkup(React.createElement(ChatList, {
      rows: [], activeId: null, lang: "ar", onOpen() {}, onChange() {},
    }));
    expect(out).toContain('data-testid="chat-list-header"');
    expect(out).toContain('data-testid="chat-list-empty"');
    expect(out).toContain("wa-pill-row");
    expect(out).not.toContain("overflow-x-auto px-3 pb-2.5 scrollbar-thin");
    const theme = readFileSync(new URL("./whatsapp-theme.css", import.meta.url), "utf8");
    expect(theme).toContain("--wa-pill-active: #f0f2f5");
    expect(theme).not.toContain("--wa-pill-active: #d9fdd3");
  });

  test("workspace grid has a divider item so chat cannot land in the 1px track", () => {
    const src = readFileSync(new URL("../../../pages/inbox/InboxWorkspace.jsx", import.meta.url), "utf8");
    expect(src).toContain('data-testid="wa-list-divider"');
    expect(src).toContain("lg:grid-cols-[var(--inbox-chat-list-width)_1px_minmax(0,1fr)]");
  });
});
