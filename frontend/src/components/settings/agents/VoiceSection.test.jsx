import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import VoiceSection, { previewButtonState } from "./VoiceSection";
import { VOICE_CATALOG } from "@/voice/voiceCatalog";

const agent = {
  id: "a1",
  kind: "sales_intelligence",
  name: "مساعد المتجر",
  version: 3,
  voice_id: "marin",
  voice_settings: { speed: "normal", auto_play: true, background: true, allow_interruptions: true },
};

const html = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <VoiceSection agent={agent} voices={VOICE_CATALOG} voicesFromServer onSave={vi.fn()} {...props} />
    </I18nProvider>,
  );

describe("voice picker", () => {
  it("shows the curated shortlist first, with the current voice selected", () => {
    const out = html();
    expect(out).toContain('data-testid="voice-picker"');
    expect(out).toContain('data-testid="voice-option-marin"');
    expect(out).toContain('data-testid="voice-option-pearl"');
    // The full list stays behind "show all".
    expect(out).not.toContain('data-testid="voice-option-alloy"');
    expect(out).toContain("عرض كل الأصوات (30 أخرى)");
    expect(out).toMatch(/data-testid="voice-option-marin"[^>]*data-selected="true"/);
  });

  it("shows each voice's gender in the picker, in the owner's words", () => {
    const out = html();
    // marin (feminine) and ripple/vesper (masculine) are all in the shortlist.
    expect(out).toContain("صوت نسائي");
    expect(out).toContain("صوت رجالي");
  });

  it("says the assistant speaks in the feminine form for a female voice", () => {
    expect(html()).toContain("بصيغة المؤنث");
    expect(html()).toContain("جاهزة");
  });

  it("says the assistant speaks in the masculine form for a male voice", () => {
    const out = html({ agent: { ...agent, voice_id: "ripple" } });
    expect(out).toContain("بصيغة المذكر");
    expect(out).toContain("جاهز");
  });

  it("says a neutral voice speaks in the default form, and never guesses a gender", () => {
    const out = html({ agent: { ...agent, voice_id: "alloy" } });
    expect(out).toContain("بالصيغة الافتراضية");
    expect(out).not.toContain("بصيغة المؤنث");
    expect(out).not.toContain("بصيغة المذكر");
  });

  it("does not invent a form for a voice with no presentation at all", () => {
    const mystery = { id: "mystery", label: "Mystery", language: "English", region: "Neutral", presentation: null };
    const out = html({ agent: { ...agent, voice_id: "mystery" }, voices: [...VOICE_CATALOG, mystery] });
    expect(out).toContain("غير معروفة في الكتالوج");
    expect(out).not.toContain("بصيغة المؤنث");
    expect(out).not.toContain("بصيغة المذكر");
  });

  it("says the list is a fallback when the server voice list is unavailable", () => {
    const out = html({ voicesFromServer: false });
    expect(out).toContain("قائمة الأصوات من الخادم غير متاحة حالياً");
  });

  it("offers speed in words and the three plain toggles, never a number", () => {
    const out = html();
    expect(out).toContain("بطيء");
    expect(out).toContain("عادي");
    expect(out).toContain("سريع");
    expect(out).toContain("تشغيل الردود صوتياً تلقائياً");
    expect(out).toContain("مكالمات في الخلفية");
    expect(out).toContain("السماح بالمقاطعة أثناء الكلام");
    // No numeric speed control anywhere: speed is Slow/Normal/Fast words.
    expect(out).not.toContain("1.0");
    expect(out).not.toContain("0.75");
  });

  it("says out loud that no voice is Arabic-native", () => {
    expect(html()).toContain("لا يوجد صوت عربي أصلي");
  });

  it("shows language and region in Arabic, never raw English inside the Arabic UI (H3)", () => {
    const out = html();
    // marin is English/Neutral (region skipped); gleam is English/North American.
    expect(out).toContain("الإنجليزية");
    expect(out).toContain("أمريكا الشمالية");
    expect(out).not.toContain("English");
    expect(out).not.toContain("North American");
  });

  it("shows a loading line instead of an empty list while voices load (L8)", () => {
    const out = html({ voices: [] });
    expect(out).toContain('data-testid="voice-loading"');
    expect(out).toContain("جارٍ تحميل الأصوات…");
    expect(out).not.toContain('data-testid="voice-picker"');
  });

  it("warns when the agent's current voice is gone from the list, with a fallback (M11)", () => {
    const out = html({ agent: { ...agent, voice_id: "gone" } });
    expect(out).toContain('data-testid="voice-unknown"');
    expect(out).toContain("غير متاح في القائمة");
    expect(out).toContain("استخدام مارين بدلاً منه");
    // Nothing is selected: the list must not pretend a voice is picked.
    expect(out).not.toContain('data-selected="true"');
  });

  it("does not warn about an unknown voice while the list is still loading (M11)", () => {
    const out = html({ agent: { ...agent, voice_id: "gone" }, voices: [] });
    expect(out).not.toContain('data-testid="voice-unknown"');
  });
});

describe("preview button state (M3)", () => {
  it("disables the button and shows loading while its sample is being made", () => {
    expect(previewButtonState({ voiceId: "marin", playingId: null, loadingId: "marin" })).toEqual({
      disabled: true,
      icon: "loading",
    });
    // Another voice's button stays usable while one sample loads.
    expect(previewButtonState({ voiceId: "pearl", playingId: null, loadingId: "marin" })).toEqual({
      disabled: false,
      icon: "play",
    });
  });

  it("shows pause for the voice that is playing, play for the rest", () => {
    expect(previewButtonState({ voiceId: "marin", playingId: "marin", loadingId: null })).toEqual({
      disabled: false,
      icon: "pause",
    });
    expect(previewButtonState({ voiceId: "pearl", playingId: "marin", loadingId: null })).toEqual({
      disabled: false,
      icon: "play",
    });
  });
});
