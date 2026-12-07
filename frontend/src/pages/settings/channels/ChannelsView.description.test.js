// N10: the Arabic channel-setup note dropped bare English technical
// names mid-sentence ("إعداد رابط Callback وApp Secret وVerify Token
// في Meta Developer Console") — the product names stay, but the Arabic
// reader must get Arabic words first, with the technical name in
// parentheses.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../../../lib/i18n/ar.js", import.meta.url), "utf8");

describe("channel setup note glosses the English terms in Arabic", () => {
  it("does not drop bare English terms into the Arabic sentence", () => {
    expect(src).not.toContain("إعداد رابط Callback وApp Secret وVerify Token");
  });

  it("gives each technical name an Arabic gloss", () => {
    expect(src).toContain("رابط الاستدعاء (Callback)");
    expect(src).toContain("سرّ التطبيق (App Secret)");
    expect(src).toContain("رمز التحقق (Verify Token)");
  });
});
