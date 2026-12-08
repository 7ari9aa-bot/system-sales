import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

// Icon-only close buttons must carry an accessible name (WCAG 4.1.2);
// a bare <X/> announces as just "button" to a screen reader.
describe("inbox icon-only close buttons are labelled", () => {
  for (const file of ["./ChannelContactDrawer.jsx", "./ChannelEmojiStickerPicker.jsx"]) {
    it(file, () => {
      const src = readFileSync(new URL(file, import.meta.url), "utf8");
      const buttons = [...src.matchAll(/<button\b([^>]*)>\s*<X\b[^>]*\/>\s*<\/button>/g)];
      expect(buttons.length).toBeGreaterThan(0);
      for (const [, attrs] of buttons) expect(attrs).toContain("aria-label");
    });
  }
});
