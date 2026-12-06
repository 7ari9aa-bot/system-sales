import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import PersonalitySection from "./PersonalitySection";

const agent = {
  id: "a1",
  kind: "sales_intelligence",
  name: "مساعد المتجر",
  version: 3,
  personality: { tone_preset: "friendly", answer_length: "standard" },
};

const marin = { id: "marin", label: "Marin", language: "English", region: "Neutral", presentation: "feminine" };
const ripple = { id: "ripple", label: "Ripple", language: "English", region: "Australian", presentation: "masculine" };
const alloy = { id: "alloy", label: "Alloy", language: "English", region: "Neutral", presentation: "neutral" };
const mystery = { id: "mystery", label: "Mystery", language: "English", region: "Neutral", presentation: null };

const html = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <PersonalitySection agent={agent} voice={marin} onSave={vi.fn()} {...props} />
    </I18nProvider>,
  );

describe("personality reflects the chosen voice's gender", () => {
  it("says a female voice speaks in the feminine form, with examples", () => {
    const out = html();
    expect(out).toContain('data-testid="personality-voice-gender"');
    expect(out).toContain("Marin");
    expect(out).toContain("صوت نسائي");
    expect(out).toContain("بصيغة المؤنث");
    expect(out).toContain("جاهزة");
  });

  it("says a male voice speaks in the masculine form, with examples", () => {
    const out = html({ voice: ripple });
    expect(out).toContain("Ripple");
    expect(out).toContain("صوت رجالي");
    expect(out).toContain("بصيغة المذكر");
    expect(out).toContain("جاهز");
  });

  it("says a neutral voice speaks in the default form, without guessing a gender", () => {
    const out = html({ voice: alloy });
    expect(out).toContain("صوت محايد");
    expect(out).toContain("بالصيغة الافتراضية");
    expect(out).not.toContain("بصيغة المؤنث");
    expect(out).not.toContain("بصيغة المذكر");
  });

  it("does not invent a form for a voice with no presentation at all", () => {
    const out = html({ voice: mystery });
    expect(out).toContain("صيغته غير معروفة في الكتالوج");
    expect(out).not.toContain("بصيغة المؤنث");
    expect(out).not.toContain("بصيغة المذكر");
  });

  it("says the voice is unknown when the id is set but the catalog has no such voice (L7)", () => {
    const out = html({
      voice: null,
      agent: { ...agent, voice_id: "gone" },
    });
    expect(out).toContain('data-testid="personality-voice-gender"');
    expect(out).toContain("gone");
    expect(out).toContain("صيغته غير معروفة في الكتالوج");
  });

  it("says nothing about gender while the voice list is still loading (L7)", () => {
    const out = html({ voicesLoaded: false });
    expect(out).not.toContain('data-testid="personality-voice-gender"');
  });

  it("shows nothing about gender when no voice is passed", () => {
    expect(html({ voice: null })).not.toContain('data-testid="personality-voice-gender"');
  });

  it("offers the backend validator's tone list, not the old one", () => {
    const out = html();
    expect(out).toContain("متوازن");
    expect(out).toContain("صريح");
    expect(out).toContain("ساخر خفيف");
    expect(out).not.toContain("محايد");
    expect(out).not.toContain("مباشر");
  });
});
