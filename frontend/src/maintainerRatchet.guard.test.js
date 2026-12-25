import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Maintainer ratchet for the four main surfaces (homepage / customers /
// orders / inbox), MNT-01 + MNT-02: the giant page files and their inline
// `isAr ? "…" : "…"` copy may only shrink. Baselines are ceilings, not
// targets — when an extraction lowers a number, lower the baseline in
// the same commit (this test fails on improvement too, on purpose, like
// the backend module-boundary ratchet). New copy goes through
// lib/i18n (see frontend/AGENTS.md "Translation"), never new inline pairs.
const BASELINE = {
  // file: [maxLines, maxUseState, maxInlineIsAr]
  "src/pages/Orders.jsx": [3806, 63, 179],
  "src/pages/Customers.jsx": [1141, 27, 92],
  "src/components/customers/CustomerDrawer.jsx": [1293, 19, 117],
  "src/components/inbox/ChannelChat.jsx": [2425, 46, 0],
  "src/apparel/dashboard/homepage/Homepage.jsx": [1208, 7, 0],
  "src/pages/inbox/InboxProvider.jsx": [1451, 37, 0],
};

const count = (text, needle) => text.split(needle).length - 1;

describe("maintainer ratchet: giant files and inline copy only shrink", () => {
  it("scoped page files stay at or below their size/state/inline-copy ceilings", () => {
    for (const [file, [maxLines, maxUseState, maxIsAr]] of Object.entries(BASELINE)) {
      const text = readFileSync(path.join(process.cwd(), file), "utf8");
      const lines = text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
      const useState = count(text, "useState");
      const isAr = count(text, "isAr ?");
      expect(lines, `${file} lines ${lines} > ${maxLines}: extract, do not grow`).toBeLessThanOrEqual(maxLines);
      expect(useState, `${file} useState ${useState} > ${maxUseState}`).toBeLessThanOrEqual(maxUseState);
      expect(isAr, `${file} inline isAr copy ${isAr} > ${maxIsAr}: new copy goes in lib/i18n`).toBeLessThanOrEqual(maxIsAr);
      // Tighten-on-improvement: a stale ceiling is decoration.
      expect(lines, `${file} shrank to ${lines}: lower its baseline`).toBeGreaterThan(maxLines - 40);
    }
  });
});
