import { describe, expect, it } from "vitest";
import { audioDebugNote, socketDebugNote, voiceDebugEnabled } from "./debugNotes";

describe("voice debug notes", () => {
  it("stays off unless the flag is set", () => {
    // المالك مش محتاج «صوت المساعد: 412 حزمة» في وشّه.
    expect(voiceDebugEnabled({})).toBe(false);
    expect(voiceDebugEnabled({ VITE_VOICE_DEBUG: "0" })).toBe(false);
    expect(audioDebugNote(412, false)).toBe("");
    expect(socketDebugNote("open", null, false)).toBe("");
    expect(socketDebugNote("close", 1006, false)).toBe("");
  });

  it("speaks when the flag is on", () => {
    expect(voiceDebugEnabled({ VITE_VOICE_DEBUG: "1" })).toBe(true);
    expect(audioDebugNote(412, true)).toBe("صوت المساعد: 412 حزمة");
    expect(socketDebugNote("open", null, true)).toBe("قناة الصوت: متصلة");
    expect(socketDebugNote("close", 1006, true)).toBe("قناة الصوت: مغلقة (1006)");
  });

  it("does not fall over when there is no env at all", () => {
    expect(voiceDebugEnabled(null)).toBe(false);
    expect(voiceDebugEnabled({ VITE_VOICE_DEBUG: true })).toBe(true);
  });
});
