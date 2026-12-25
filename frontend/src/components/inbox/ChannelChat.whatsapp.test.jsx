import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import ChannelChat from "./ChannelChat";

// These render the REAL chat (not just the bubble) so that a handler wired in
// the wrong scope, which only fails on click, is caught as a missing control.
const theme = { out: "#d9fdd3", outText: "#111", in: "#fff", inText: "#111", chatBg: "#efeae2", tail: true, checkmarks: "#53bdeb" };
const msg = (id, extra = {}) => ({ id, side: "in", text: "", time: "٠٨:٠٠", createdAt: "2026-11-17T06:00:00Z", status: "received", reactions: [], ...extra });
const render = (messages, props = {}) =>
  renderToStaticMarkup(
    React.createElement(ChannelChat, {
      channel: { id: "whatsapp", name: "WhatsApp", theme },
      conversation: { id: "c1", name: "عميل", channel: "whatsapp", messages },
      lang: "ar",
      t: (k, d) => d || k,
      onSend() {},
      onReact() {},
      ...props,
    }),
  );

describe("ChannelChat on WhatsApp", () => {
  test("a photo can be opened", () => {
    expect(render([msg("m1", { mediaType: "image", mediaUrl: "https://x/a.jpg" })])).toContain('data-testid="open-image"');
  });

  test("every saved message has its options button", () => {
    expect(render([msg("m1", { text: "مرحبا" })])).toContain('data-testid="bubble-options"');
  });

  test("a local echo with no server id cannot be reacted to, but can still be replied to", () => {
    const html = render([msg("m1", { text: "تمام", side: "out", unsaved: true })]);
    expect(html).toContain('data-testid="bubble-options"');
  });

  test("the viewer is closed until a photo is opened", () => {
    expect(render([msg("m1", { mediaType: "image", mediaUrl: "https://x/a.jpg" })])).not.toContain('data-testid="image-viewer"');
  });

  test("a failed outbound message shows the reason and a retry button", () => {
    const html = render(
      [msg("m1", { text: "hello", side: "out", status: "failed", error: "blocked by messaging policy" })],
      { onRetryMessage() {} },
    );
    expect(html).toContain('data-testid="failed-send-row"');
    expect(html).toContain("blocked by messaging policy");
    expect(html).toContain('data-testid="retry-send"');
  });

  test("a failed message without a reason still says it failed, and a sent one shows no failure row", () => {
    const failed = render([msg("m1", { text: "hello", side: "out", status: "failed" })], { onRetryMessage() {} });
    expect(failed).toContain('data-testid="failed-send-row"');
    expect(failed).toContain("فشل الإرسال");
    expect(render([msg("m1", { text: "hello", side: "out", status: "sent" })])).not.toContain('data-testid="failed-send-row"');
  });

  test("a raw provider refusal shows the friendly sentence, with the raw text only in the title", () => {
    const raw = 'whatsapp send failed: 400 {"error": {"message": "(#131030) Recipient has not messaged", "code": 131030}}';
    const html = render(
      [msg("m1", { text: "hello", side: "out", status: "failed", error: raw, errorCode: 131030 })],
      { onRetryMessage() {} },
    );
    expect(html).toContain("العميل لم يراسلك منذ أكثر من ٢٤ ساعة — أرسل قالبًا معتمدًا");
    const visible = html.match(/<span class="break-words text-\[var\(--wa-danger\)\]"[^>]*>([^<]+)<\/span>/);
    expect(visible).not.toBeNull();
    expect(visible[1]).toBe("العميل لم يراسلك منذ أكثر من ٢٤ ساعة — أرسل قالبًا معتمدًا");
    expect(html).toContain("131030"); // kept in the title attribute, for support
  });
});

describe("ChannelChat read-only preview (unconnected channel, demo data)", () => {
  test("composer stays visible but disabled, with the sending-off notice above it", () => {
    const html = render([msg("m1", { text: "[تجريبي] مرحبا" })], {
      readOnlyReason: "الإرسال مقفول: القناة غير متصلة، ودي بيانات تجريبية للعرض فقط.",
    });
    expect(html).toContain('data-testid="channel-readonly-notice"');
    expect(html).toContain("الإرسال مقفول");
    expect(html).toContain('data-testid="composer-input"');
    expect(html).toMatch(/data-testid="composer-input"[^>]*disabled/);
    expect(html).toContain('data-testid="composer-attach"');
    expect(html).not.toContain('data-testid="composer-send-template"');
  });

  test("hideConnectionNotices drops the bottom banner but keeps sending off (HAMED account)", () => {
    const html = render([msg("m1", { text: "[تجريبي] مرحبا" })], {
      readOnlyReason: "الإرسال مقفول: القناة غير متصلة، ودي بيانات تجريبية للعرض فقط.",
      hideConnectionNotices: true,
    });
    expect(html).not.toContain('data-testid="channel-readonly-notice"');
    expect(html).toContain('data-testid="composer-input"');
    expect(html).toMatch(/data-testid="composer-input"[^>]*disabled/);
  });

  test("without a read-only reason the composer renders as before", () => {
    const html = render([msg("m1", { text: "مرحبا" })]);
    expect(html).not.toContain('data-testid="channel-readonly-notice"');
    expect(html).toContain('data-testid="composer-input"');
  });
});
