// N10: the Arabic channel-setup note dropped bare English technical
// names mid-sentence ("إعداد رابط Callback وApp Secret وVerify Token
// في Meta Developer Console") — the product names stay, but the Arabic
// reader must get Arabic words first, with the technical name in
// parentheses.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../../../lib/i18n/ar.js", import.meta.url), "utf8");

describe("channel setup note keeps technical terms away from owners", () => {
  it("does not drop bare English terms into the Arabic sentence", () => {
    expect(src).not.toContain("إعداد رابط Callback وApp Secret وVerify Token");
  });

  it("keeps technical names out of the owner-facing Arabic entirely", () => {
    // Stronger than a gloss: owners never see Callback/App Secret/Verify
    // Token at all (HAMED's rule — webhooks are not owner surface).
    expect(src).not.toContain("(Callback)");
    expect(src).not.toContain("(App Secret)");
    expect(src).not.toContain("(Verify Token)");
  });
});

// HAMED: ONE WhatsApp option only — the existing WhatsApp Business app number
// (coexistence). The new-number (cloud_api) choice must never come back.
describe("whatsapp connect has exactly one option", () => {
  const view = readFileSync(new URL("./ChannelsView.jsx", import.meta.url), "utf8");
  const redesign = readFileSync(new URL("../redesign/ChannelsSettings.jsx", import.meta.url), "utf8");
  const hook = readFileSync(new URL("./useChannelConnect.js", import.meta.url), "utf8");
  it("renders no whatsapp method radios and no new-number copy", () => {
    for (const src of [view, redesign]) {
      expect(src).not.toContain('name="whatsapp-method"');
      expect(src).not.toContain("methodCloudApi");
      expect(src).not.toContain("channels.whatsapp.cloudApi");
      expect(src).toContain("channels.whatsapp.methodCoexistence");
    }
  });
  it("launches coexistence directly, with no method state to switch", () => {
    expect(hook).toContain('const whatsappMethod = "coexistence"');
    expect(hook).not.toContain("setWhatsappMethod");
  });
});
