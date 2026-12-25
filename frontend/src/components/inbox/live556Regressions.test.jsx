import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ChatList from "./whatsapp/ChatList";
import ChannelAttachmentMenu from "./ChannelAttachmentMenu";
import fs from "node:fs";

const rows = [{ id: "1", customer: "ملك", preview: "hi", time: "1", unread: 2, status: "open" }];

describe("live556 regressions", () => {
  it("WhatsApp filters: All/Unread capsules + dropdown, one row", () => {
    const html = renderToStaticMarkup(<ChatList rows={rows} lang="ar" onOpen={() => {}} onChange={() => {}} onStartChat={async () => {}} />);
    expect(html).toContain('data-testid="tab-all"');
    expect(html).toContain('data-testid="tab-unread"');
    expect(html).toContain('data-testid="tab-more"');
    expect(html).not.toContain('data-testid="tab-waiting"');
    expect(html).toContain("flex-nowrap");
    expect(html).not.toContain("flex-wrap");
  });
  it("new-chat + only when wired (no dead button)", () => {
    const wired = renderToStaticMarkup(<ChatList rows={rows} lang="ar" onOpen={() => {}} onChange={() => {}} onStartChat={async () => {}} />);
    const unwired = renderToStaticMarkup(<ChatList rows={rows} lang="ar" onOpen={() => {}} onChange={() => {}} />);
    expect(wired).toContain('data-testid="new-chat"');
    expect(unwired).not.toContain('data-testid="new-chat"');
  });
  it("Messenger attachment menu anchors to button side in Arabic", () => {
    const html = renderToStaticMarkup(<ChannelAttachmentMenu isOpen lang="ar" channelId="messenger" onClose={() => {}} onFileSelected={() => {}} />);
    expect(html).toContain("right-3");
    expect(html).not.toContain("left-3");
  });
  it("Instagram Direct empty search keeps open thread", () => {
    const src = fs.readFileSync(new URL("../../pages/instagram/InstagramDirectPage.jsx", import.meta.url), "utf8");
    expect(src).not.toContain("!(query.trim() && rows.length === 0)");
  });
});
