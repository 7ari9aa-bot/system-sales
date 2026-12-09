import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import ChannelContactDrawer from "./ChannelContactDrawer";

const render = (channel, conversation, lang = "ar") =>
  renderToStaticMarkup(
    React.createElement(ChannelContactDrawer, {
      isOpen: true,
      onClose() {},
      channel,
      conversation,
      lang,
      onOpenCustomerProfile() {},
    }),
  );

describe("contact drawer honesty (B-01/B-02)", () => {
  test("Telegram invents no phone, handle or online state", () => {
    const html = render(
      { id: "telegram", name: "Telegram" },
      { id: "c1", customer: "أحمد الشريف", channel: "telegram", messages: [] },
    );
    expect(html).not.toContain("+20 101 234 5678");
    expect(html).not.toContain("@أحمد_الشريف");
    expect(html).not.toContain("online");
    expect(html).toContain("لا توجد بيانات تواصل إضافية");
  });

  test("Telegram shows the real phone and handle when the server sent them", () => {
    const html = render(
      { id: "telegram", name: "Telegram" },
      {
        id: "c1",
        customer: "Ahmed",
        channel: "telegram",
        phone: "+201012345678",
        handle: "@ahmed_real",
        customerId: "cust-1",
        messages: [],
      },
    );
    expect(html).toContain("+201012345678");
    expect(html).toContain("@ahmed_real");
    expect(html).toContain("فتح سجل العميل الكامل");
  });

  test("Web Chat opens a real panel with a close button, not a blank drawer", () => {
    const html = render(
      { id: "webchat", name: "Web Chat" },
      { id: "c1", customer: "زائر", channel: "webchat", messages: [] },
    );
    expect(html).toContain("معلومات زائر الموقع");
    expect(html).toContain('aria-label="إغلاق"');
    expect(html).toContain("لا يوجد سجل عميل مرتبط");
  });

  test("Instagram handle comes from the conversation, never from the name", () => {
    const html = render(
      { id: "instagram", name: "Instagram" },
      { id: "c1", customer: "Mona Adel", channel: "instagram", handle: "@mona.shop", messages: [] },
    );
    expect(html).toContain("@mona.shop");
    expect(html).not.toContain("@mona_adel");
  });
});
