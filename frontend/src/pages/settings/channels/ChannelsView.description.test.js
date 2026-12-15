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

// HAMED (2026-12-16): TWO WhatsApp options side by side — the existing
// WhatsApp Business app number (coexistence) and the standard Cloud API path
// for a new/API-only number (cloud_api). Both screens offer the choice, with
// the note for the chosen path; coexistence stays the default.
describe("whatsapp connect offers both journeys", () => {
  const view = readFileSync(new URL("./ChannelsView.jsx", import.meta.url), "utf8");
  const redesign = readFileSync(new URL("../redesign/ChannelsSettings.jsx", import.meta.url), "utf8");
  const hook = readFileSync(new URL("./useChannelConnect.js", import.meta.url), "utf8");
  it("renders both whatsapp method radios with both notes on both screens", () => {
    for (const src of [view, redesign]) {
      expect(src).toContain('name="whatsapp-method"');
      expect(src).toContain('value="coexistence"');
      expect(src).toContain('value="cloud_api"');
      expect(src).toContain("channels.whatsapp.methodCoexistence");
      expect(src).toContain("channels.whatsapp.methodCloudApi");
      expect(src).toContain("channels.whatsapp.coexistence");
      expect(src).toContain("channels.whatsapp.cloudApi");
      expect(src).toContain("setWhatsappMethod");
    }
  });
  it("names both paths clearly in Arabic, with the standard path's warning", () => {
    expect(src).toContain("رقمي الحالي على تطبيق WhatsApp Business (يشتغل هنا وفي التطبيق معًا)");
    expect(src).toContain("رقم جديد أو رقم مش مسجّل على واتساب (يشتغل من فهرست بس)");
    expect(src).toContain("الرقم المسجّل على تطبيق واتساب (العادي أو Business) لا يعمل في هذا المسار");
  });
  it("keeps the chosen method in state, defaulting to coexistence", () => {
    expect(hook).toContain('useState("coexistence")');
    expect(hook).toContain("setWhatsappMethod");
    // The choice reaches Meta (extras) and the server (onboarding_mode).
    expect(hook).toContain("whatsappSignupExtras(whatsappMethod)");
    expect(hook).toContain("onboarding_mode: whatsappMethod");
  });
});
