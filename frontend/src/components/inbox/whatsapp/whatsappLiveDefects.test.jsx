import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import ChannelEmojiStickerPicker, { EMOJI_CATEGORIES } from "../ChannelEmojiStickerPicker";
import ContactInfoPanel from "./ContactInfoPanel";
import { appendLocalMessage } from "@/lib/inboxSend";

describe("live WhatsApp defects 2026-12-25", () => {
  test("emoji panel is compact and has no tofu-prone newer emoji", () => {
    const out = renderToStaticMarkup(<ChannelEmojiStickerPicker isOpen isWhatsApp lang="ar" onClose={() => {}} onSelectEmoji={() => {}} />);
    expect(out).toContain("min(380px");
    const all = EMOJI_CATEGORIES.flatMap((c) => c.emojis);
    for (const e of ["🫐", "🥸", "🪙"]) expect(all).not.toContain(e);
  });
  test("profile uses initials/avatar, no pink placeholder, no phone label without phone, shows about", () => {
    const out = renderToStaticMarkup(<ContactInfoPanel conversation={{ id: "c1", customer: "ملك أحمد", initials: "مأ", color: "#d9fdd3", phone: "", messages: [] }} customer={{ about: "متاحة للطلبات", lifetime_value: "0" }} lang="ar" onClose={() => {}} onChange={() => {}} />);
    expect(out).toContain("مأ");
    expect(out).not.toContain("#ffdae7");
    expect(out).not.toContain('data-testid="info-about-phone"');
    expect(out).toContain("متاحة للطلبات");
    expect(out).toContain("h-[120px]"); // live test: 160px avatar was huge/garbled
  });
  test("sending updates list preview time/direction/status at once", () => {
    const base = { whatsapp: [{ id: "c1", preview: "old", lastAt: "2026-12-25T01:44:00Z", messages: [] }] };
    const next = appendLocalMessage(base, "whatsapp", "c1", { id: "m1", text: "hi", createdAt: "2026-12-25T02:20:00Z", status: "sent", contentType: "text" }, "hi");
    expect(next.whatsapp[0]).toMatchObject({ preview: "hi", lastAt: "2026-12-25T02:20:00Z", lastDirection: "outbound", lastStatus: "sent" });
  });
});
