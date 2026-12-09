import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import ChannelContactDrawer from "./ChannelContactDrawer";

const render = (messages = [], extra = {}) =>
  renderToStaticMarkup(
    React.createElement(ChannelContactDrawer, {
      isOpen: true,
      onClose() {},
      onOpenCustomerProfile() {},
      ...extra,
      channel: { id: "messenger", name: "Messenger" },
      conversation: { id: "c1", customerId: "cust-1", customer: "Ahmed Adel", channel: "messenger", messages },
      lang: "ar",
    }),
  );

describe("the Messenger details panel", () => {
  test("shows the person, the profile and search actions and the folded sections", () => {
    const html = render();
    expect(html).toContain('data-testid="messenger-details"');
    expect(html).toContain("Ahmed Adel");
    expect(html).toContain('data-testid="messenger-action-profile"');
    expect(html).toContain('data-testid="messenger-action-search"');
    expect(html).toContain('data-testid="messenger-section-media"');
  });

  test("no customer record handler, no profile action (B-03)", () => {
    const html = render([], { onOpenCustomerProfile: undefined });
    expect(html).not.toContain('data-testid="messenger-action-profile"');
  });

  test("invents nothing: no phone number, no mute, no encryption claim", () => {
    const html = render();
    expect(html).not.toContain("+20 101");
    expect(html).not.toContain("كتم");
    expect(html).not.toContain("مشفر");
  });
});

describe("F22: unsafe media URLs", () => {
  test("a javascript: image in the WhatsApp drawer renders no <img> src", () => {
    const html = renderToStaticMarkup(
      React.createElement(ChannelContactDrawer, {
        isOpen: true,
        onClose() {},
        channel: { id: "whatsapp", name: "WhatsApp" },
        conversation: {
          id: "c1",
          customer: "Ahmed Adel",
          channel: "whatsapp",
          messages: [{ id: "m1", mediaUrl: "javascript:alert(1)", mediaType: "image" }],
        },
        lang: "ar",
      }),
    );
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain("<img");
  });
  test("a javascript: image in the Instagram drawer renders no <img> src", () => {
    const html = renderToStaticMarkup(
      React.createElement(ChannelContactDrawer, {
        isOpen: true,
        onClose() {},
        channel: { id: "instagram", name: "Instagram" },
        conversation: {
          id: "c1",
          customer: "Ahmed Adel",
          channel: "instagram",
          messages: [{ id: "m1", mediaUrl: "javascript:alert(1)", mediaType: "image" }],
        },
        lang: "ar",
      }),
    );
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain("<img");
  });
});
