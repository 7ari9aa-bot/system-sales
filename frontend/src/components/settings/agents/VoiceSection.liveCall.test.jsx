/** L6: changing the voice during a live call says the live call is unaffected. */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import { VOICE_CATALOG } from "@/voice/voiceCatalog";

vi.mock("@/voice/VoiceProvider", () => ({
  useOptionalVoice: () => ({ calling: true }),
}));

import VoiceSection from "./VoiceSection";

const agent = {
  id: "a1",
  kind: "sales_intelligence",
  name: "مساعد المتجر",
  version: 3,
  voice_id: "marin",
  voice_settings: { speed: "normal", auto_play: true, background: true, allow_interruptions: true },
};

describe("voice change during a live call (L6)", () => {
  it("says the change applies to the next call, not the one that is live", () => {
    const out = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <VoiceSection agent={agent} voices={VOICE_CATALOG} voicesFromServer onSave={vi.fn()} />
      </I18nProvider>,
    );
    expect(out).toContain('data-testid="voice-live-call-note"');
    expect(out).toContain("مكالمة جارية الآن");
    expect(out).toContain("لن يغيّر صوت المكالمة الحالية");
  });
});
