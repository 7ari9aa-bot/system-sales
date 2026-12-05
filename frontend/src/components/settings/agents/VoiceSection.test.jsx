import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import VoiceSection from "./VoiceSection";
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
    expect(out).toContain("مش معروفة من الكتالوج");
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
});
