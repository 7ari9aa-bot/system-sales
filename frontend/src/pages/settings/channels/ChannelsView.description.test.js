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

// HAMED (2026-12-16): uncluttered channels page — one simple WhatsApp
// connect button opens FIHRIST's own dialog with both options explained in
// formal Arabic; the choice routes to the correct Meta path. No small
// inline radios on the page.
describe("whatsapp connect offers both journeys via dialog", () => {
  const view = readFileSync(new URL("./ChannelsView.jsx", import.meta.url), "utf8");
  const redesign = readFileSync(new URL("../redesign/ChannelsSettings.jsx", import.meta.url), "utf8");
  const dialog = readFileSync(new URL("./WhatsAppMethodDialog.jsx", import.meta.url), "utf8");
  const hook = readFileSync(new URL("./useChannelConnect.js", import.meta.url), "utf8");
  it("both screens open the dialog instead of inline radios", () => {
    for (const src of [view, redesign]) {
      expect(src).toContain("WhatsAppMethodDialog");
      expect(src).toContain("setWhatsappChoice(channel)");
      expect(src).not.toContain('name="whatsapp-method"');
    }
  });
  it("dialog explains both options and routes each choice", () => {
    expect(dialog).toContain("channels.whatsapp.methodCoexistence");
    expect(dialog).toContain("channels.whatsapp.methodCloudApi");
    expect(dialog).toContain("channels.whatsapp.coexistence");
    expect(dialog).toContain("channels.whatsapp.cloudApi");
    expect(dialog).toContain('onChoose("coexistence")');
    expect(dialog).toContain('onChoose("cloud_api")');
  });
  it("chosen method reaches Meta extras and server onboarding_mode", () => {
    expect(hook).toContain('useState("coexistence")');
    expect(hook).toContain("whatsappSignupExtras(method)");
    expect(hook).toContain("onboarding_mode: method");
  });
});

// HAMED live (2026-12-16): WhatsApp connect hung silently on "connecting"
// with no reply when Meta's window parked. The connect must always offer a
// way out: cancel/retry in both screens, and a bounded server confirmation.
describe("whatsapp connect never hangs without a way out", () => {
  const view = readFileSync(new URL("./ChannelsView.jsx", import.meta.url), "utf8");
  const redesign = readFileSync(new URL("../redesign/ChannelsSettings.jsx", import.meta.url), "utf8");
  const hook = readFileSync(new URL("./useChannelConnect.js", import.meta.url), "utf8");
  it("both screens show cancel/retry while WhatsApp connects", () => {
    for (const src of [view, redesign]) {
      expect(src).toContain('data-testid="cancel-whatsapp-connect"');
      // Beside the WhatsApp row itself, not only in the top notice:
      // HAMED's live screenshot showed "connecting" with no way out in view.
      expect(src).toContain('data-testid="cancel-whatsapp-connect-row"');
      expect(src).toContain("cancelWhatsAppConnect");
      expect(src).toContain("إلغاء الربط وإعادة المحاولة");
    }
  });
  it("cancel rejects the wait and server confirmation is time-bounded", () => {
    expect(hook).toContain("whatsappAbortRef");
    expect(hook).toContain("أُلغي الربط. يمكنك إعادة المحاولة من زر الربط.");
    expect(hook).toContain('withTimeout(\n        api("/integrations/whatsapp/embedded-signup/complete"');
    // Cancel stays live during server confirmation via AbortController.
    expect(hook).toContain("confirmController.abort");
    expect(hook).toContain("signal: confirmController.signal");
  });
});
