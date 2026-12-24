import { describe, expect, it } from "vitest";
import { friendlyMetaError } from "./channels/channelHelpers.js";

describe("friendlyMetaError", () => {
  it("tells the owner a Meta outage is not a setup problem", () => {
    const ar = friendlyMetaError("meta_unavailable:Meta is temporarily unavailable (code exchange).", true);
    const en = friendlyMetaError("meta_unavailable:Meta is temporarily unavailable (code exchange).", false);
    expect(ar).toContain("ليست مشكلة في الإعدادات");
    expect(en).toContain("not a setup problem");
    expect(ar).not.toContain("تحقق من إعدادات التطبيق");
    expect(en).not.toContain("Check the app settings");
  });

  it("still sends a genuinely rejected code to the app settings", () => {
    expect(friendlyMetaError("meta_exchange_failed:ValueError", false)).toContain("Check the app settings");
  });
});

describe("linking journey errors", () => {
  it("maps Invalid platform app to plain Arabic with a next step", async () => {
    const { friendlyChannelError } = await import("./channels/channelHelpers");
    const ar = friendlyMetaError("Invalid Request: Invalid platform app", true);
    expect(ar).toContain("ليست هذه مشكلة في حسابك");
    expect(ar).not.toContain("Invalid");
    expect(friendlyChannelError("Invalid platform app", true)).toContain("الدعم");
  });

  it("plan refusal is honest: no fake upgrade, upgrade path named", async () => {
    const { friendlyChannelError } = await import("./channels/channelHelpers");
    const ar = friendlyChannelError("plan does not include this channel", true);
    expect(ar).toContain("لا تشمل هذه القناة");
    expect(ar).toContain("الخطة والفوترة");
    expect(ar).not.toContain("تم ترقية");
    expect(friendlyMetaError("plan does not include this channel", true)).toBe(ar);
  });

  it("never leaks raw English in the Arabic UI", () => {
    expect(friendlyMetaError("Some totally new Meta failure 42", true)).not.toContain("Meta failure");
  });
});
