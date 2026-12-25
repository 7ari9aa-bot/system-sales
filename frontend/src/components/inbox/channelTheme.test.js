import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Elevation phase 1: channel replicas read isolated variables, so inbox
// dark mode is the platforms' own dark themes — not literal light colours
// stranded on a dark canvas. Every channel var the inbox references must
// be defined, and surfaces/text must have a dark value.
const read = (rel) => readFileSync(path.join(process.cwd(), rel), "utf8");
const theme = read("src/components/inbox/channel-theme.css");
const waTheme = read("src/components/inbox/whatsapp/whatsapp-theme.css");
const defined = new Set([...`${theme}\n${waTheme}`.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
const darkBlock = theme.match(/:root\.dark\{([\s\S]*?)\n\}/)[1];
const darkDefined = new Set([...darkBlock.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));

describe("channel variables", () => {
  it("every var referenced by inbox surfaces is defined", () => {
    const sources = [
      "src/components/inbox/ChannelChat.jsx",
      "src/pages/inbox/InboxWorkspace.jsx",
      "src/lib/channels.js",
      "src/components/inbox/messengerChat.js",
    ];
    for (const src of sources) {
      const refs = new Set([...read(src).matchAll(/var\((--(?:fb|ig|ms|tg|wa|ch)-[\w-]+)\)/g)].map((m) => m[1]));
      for (const ref of refs) expect(defined.has(ref), `${src} references undefined ${ref}`).toBe(true);
    }
  });
  it("surfaces and text have designed dark values per channel", () => {
    for (const v of ["--fb-bg", "--fb-text", "--ig-bg", "--ig-ink", "--ms-bg", "--ms-text",
      "--ms-hover", "--tg-panel", "--tg-ink", "--wa-search", "--ch-pill", "--ch-generic-surface"]) {
      expect(darkDefined.has(v), `${v} missing dark value`).toBe(true);
    }
  });
  it("inbox core holds no literal colours", () => {
    // A colour literal lives in a string (class/style); a bare #559 in a
    // comment is a PR number, not a colour — the old regex failed on those.
    for (const src of ["src/components/inbox/ChannelChat.jsx", "src/pages/inbox/InboxWorkspace.jsx", "src/lib/channels.js"]) {
      expect(read(src), src).not.toMatch(/["'`][^"'`\n]*#[0-9a-fA-F]{3,8}\b/);
    }
  });
});
