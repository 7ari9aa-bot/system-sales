import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("visual comparison fixes (2026-12-25)", () => {
  test("filter dropdown is portalled out of the overflow-hidden row", () => {
    const src = read("./whatsapp/ChatList.jsx");
    expect(src).toContain("createPortal(");
    expect(src).toContain('data-testid="tab-more-menu"');
    expect(src).toContain("document.body");
  });
  test("context menu measures untransformed size so low bubbles are not clipped", () => {
    const src = read("./ContextMenuPortal.jsx");
    expect(src).toContain("offsetWidth");
    expect(src).toContain("offsetHeight");
  });
  test("Instagram business tools off main surface behind a toggle, still wired", () => {
    const src = read("./ChannelChat.jsx");
    expect(src).toContain('data-testid="ig-biz-tools-toggle"');
    expect(src).toContain('channel?.id !== "instagram"');
    expect(src).toContain('data-testid="biz-tools-strip"');
  });
  test("Instagram assignment filters behind a toggle in the list", () => {
    const src = read("../../pages/inbox/InboxWorkspace.jsx");
    expect(src).toContain('data-testid="ig-assignment-toggle"');
    expect(src).toContain("igFiltersOpen &&");
  });
  test("reduced-motion really disables inbox animation", () => {
    const css = read("./channel-theme.css");
    const block = css.slice(css.indexOf("prefers-reduced-motion"));
    expect(block).toContain("animation:none");
    expect(block).toContain(".inbox-channel-in");
  });
});
