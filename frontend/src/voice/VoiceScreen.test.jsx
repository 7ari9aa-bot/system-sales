/** شاشة المكالمة: النص من الحالة، والدايرة والمؤقّت موجودين، والقاطع مسموح بس وقت الكلام. */
import { readFileSync } from "node:fs";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import VoiceScreen, {
  TRANSCRIPT_LINES,
  appendTranscript,
  formatElapsed,
  screenView,
  transcriptView,
} from "./VoiceScreen";

describe("screenView", () => {
  it("بيوري إنه بيفتح قبل ما الصوت يبدأ", () => {
    expect(screenView({ state: "opening" })).toEqual({
      text: "جارٍ تهيئة الميكروفون…",
      failed: false,
      canInterrupt: false,
    });
  });

  it("وقت الكلام النص بيقول كده والقاطع مسموح", () => {
    const view = screenView({ state: "live" });
    expect(view.text).toBe("أنت تتحدث الآن");
    expect(view.canInterrupt).toBe(true);
    expect(view.failed).toBe(false);
  });

  it("رسالة السيرفر بتغلب النص الافتراضي وحالة الفشل بتتعرف", () => {
    const view = screenView({ state: "not_found", message: "الجلسة غير موجودة أو لا تخص حسابك." });
    expect(view.text).toBe("الجلسة غير موجودة أو لا تخص حسابك.");
    expect(view.failed).toBe(true);
    expect(view.canInterrupt).toBe(false);
  });

  it("كل حالات الفشل بتتحسب فشل", () => {
    for (const state of ["refused", "unavailable", "not_found", "failed", "closed"]) {
      expect(screenView({ state }).failed).toBe(true);
    }
  });

  it("اللغة بتتغيّر من غير ما الكود يتغيّر", () => {
    expect(screenView({ state: "live", labels: { live: "You are speaking" } }).text).toBe("You are speaking");
  });
});

describe("VoiceScreen — language and accessibility", () => {
  it("is a modal dialog with a live status and a live transcript", () => {
    const html = renderToStaticMarkup(
      <VoiceScreen open state="live" transcript={[{ role: "assistant", text: "أهلاً" }]} />,
    );

    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-modal="true"');
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain('role="status"');
    // الترانسكريبت بيعلن السطور الجديدة لوحده، مش بس الحالة.
    expect(html).toMatch(/data-testid="voice-screen-transcript"[^>]*aria-live="polite"/);
  });

  it("takes its words from the dictionary, not from hardcoded Arabic", async () => {
    const { en } = await import("@/lib/i18n/en.js").then((m) => ({ en: m.default }));
    const { ar } = await import("@/lib/i18n/ar.js").then((m) => ({ ar: m.default }));

    for (const key of [
      "voice.dialog",
      "voice.state.live",
      "voice.state.failed",
      "voice.state.opening",
      "voice.interrupt",
      "voice.interrupted",
      "voice.end",
    ]) {
      expect(ar[key], `${key} missing in ar`).toBeTruthy();
      expect(en[key], `${key} missing in en`).toBeTruthy();
      expect(en[key]).not.toBe(ar[key]);
    }
  });

  it("keeps the Arabic words as the fallback when no provider is mounted", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" />);

    expect(html).toContain("أنت تتحدث الآن");
    expect(html).toContain("مقاطعة");
    expect(html).toContain('dir="rtl"');
  });

  it("shows the inactivity prompt inside the expanded screen too, with the 30s deadline (H2)", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" inactivePrompt />);
    expect(html).toContain('data-testid="voice-screen-inactive"');
    expect(html).toContain("هل ما زلت هنا؟");
    expect(html).toContain("30 ثانية");
    expect(html).toContain('data-testid="voice-screen-still-here"');
    expect(html).toContain("أنا هنا");
  });

  it("shows no inactivity prompt when the call is active", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" />);
    expect(html).not.toContain('data-testid="voice-screen-inactive"');
  });
});

describe("VoiceScreen", () => {
  it("مش بيرسم حاجة والمكالمة مقفولة", () => {
    expect(renderToStaticMarkup(<VoiceScreen open={false} />)).toBe("");
  });

  it("بيرسم الدايرة والمؤقّت وزر الإقفال", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" />);
    expect(html).toContain('data-testid="voice-screen"');
    expect(html).toContain('data-testid="voice-screen-state"');
    expect(html).toContain("00:00");
    expect(html).toContain('data-testid="voice-screen-close"');
    expect(html).toContain('data-testid="voice-screen-interrupt"');
  });

  it("القاطع مقفول قبل ما الصوت يبدأ", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="opening" />);
    expect(html).toContain('disabled=""');
  });

  it("بيسيب أثر السوكت مكتوب لما يتطلب", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" note="قناة الصوت: مغلقة (1006)" />);
    expect(html).toContain('data-testid="voice-screen-note"');
    expect(html).toContain("قناة الصوت: مغلقة (1006)");
    const without = renderToStaticMarkup(<VoiceScreen open state="live" />);
    expect(without).not.toContain('data-testid="voice-screen-note"');
  });

  it("المؤقّت بيتنسّق دقايق وثواني", () => {
    expect(formatElapsed(0)).toBe("00:00");
    expect(formatElapsed(75)).toBe("01:15");
  });
  it("المشهد ثلاثي الأبعاد هو قلب الشاشة، وبياخد حالته من المكالمة", () => {
    const live = renderToStaticMarkup(<VoiceScreen open state="live" />);
    expect(live).toContain('data-testid="voice-stage"');
    expect(live).toContain('data-state="live"');
    // مكان الكرة نفسه بيتحسب في الشاشة، والمشهد بيرسم عليه.
    expect(live).toContain('data-testid="voice-stage-anchor"');

    const failed = renderToStaticMarkup(<VoiceScreen open state="failed" />);
    expect(failed).toContain('data-state="failed"');

    // العدّاد بيوصل للمشهد: صوت المساعد العالي معناها إنه هو اللي بيتكلم.
    const meter = { read: () => ({ mic: 0, assistant: 0.8 }) };
    const speaking = renderToStaticMarkup(<VoiceScreen open state="live" meter={meter} />);
    expect(speaking).toContain('data-testid="voice-stage"');
  });
});

describe("الكلام على شاشة المكالمة", () => {
  it("بيوري آخر سطور المكالمة، كلام المتصل والإجابة", () => {
    const html = renderToStaticMarkup(
      <VoiceScreen
        open
        state="live"
        transcript={[
          { role: "user", text: "كام قميص اتباع النهاردة؟" },
          { role: "assistant", text: "اتباع 12 قميص." },
        ]}
      />,
    );

    expect(html).toContain("كام قميص اتباع النهاردة؟");
    expect(html).toContain("اتباع 12 قميص.");
    expect(html).toContain('data-testid="voice-screen-line-user"');
    expect(html).toContain('data-testid="voice-screen-line-assistant"');
  });

  it("مفيش ترانسكريبت = مفيش بلوك نص، الشاشة زي ما هي", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" />);
    expect(html).not.toContain("voice-screen-transcript");
  });

  it("بيسيب آخر أربع سطور بس عشان الكرة تفضل ظاهرة", () => {
    const lines = Array.from({ length: 9 }, (_, i) => ({ role: "user", text: `سطر ${i}` }));

    const shown = transcriptView(lines);

    expect(shown).toHaveLength(TRANSCRIPT_LINES);
    expect(shown[shown.length - 1].text).toBe("سطر 8");
    expect(shown.map((line) => line.text)).not.toContain("سطر 0");
  });

  it("بيتجاهل السطور الفاضية بدل ما يرسم صناديق فاضية", () => {
    expect(transcriptView([{ role: "user", text: "  " }, { role: "assistant", text: "أيوه" }])).toEqual([
      { role: "assistant", text: "أيوه" },
    ]);
    expect(transcriptView(null)).toEqual([]);
  });
});

describe("appendTranscript", () => {
  it("بيضيف السطر ويحافظ على الحد", () => {
    let lines = [];
    for (let i = 0; i < 6; i += 1) lines = appendTranscript(lines, { role: "user", text: `س${i}` });

    expect(lines).toHaveLength(TRANSCRIPT_LINES);
    expect(lines.at(-1).text).toBe("س5");
  });

  it("بيتجاهل سطر فاضي أو مش سطر", () => {
    const lines = [{ role: "user", text: "أيوه" }];

    expect(appendTranscript(lines, { role: "user", text: " " })).toBe(lines);
    expect(appendTranscript(lines, null)).toBe(lines);
    expect(appendTranscript(lines, { role: "system", text: "x" })[0]).toEqual(lines[0]);
  });

  it("أي دور غير المساعد بيتحسب المتصل", () => {
    expect(appendTranscript([], { role: "weird", text: "كلام" })).toEqual([{ role: "user", text: "كلام" }]);
  });
});


describe("زرار المقاطعة", () => {
  const html = (props = {}) =>
    renderToStaticMarkup(
      <VoiceScreen open state="live" onClose={() => {}} onInterrupt={() => {}} {...props} />
    );

  it("قبل الضغط الزرار بيقول مقاطعة", () => {
    expect(html()).toContain("مقاطعة");
    expect(html()).not.toContain("تم إسكات المساعد");
  });

  it("بعد الضغط الشاشة بتأكد إن المساعد سكت", () => {
    expect(html({ interrupted: true })).toContain("تم إسكات المساعد");
  });
});

describe("الشاشة بتحتل الصفحة كلها", () => {
  // البيئة هنا node من غير DOM، فالمكالمة الحقيقية مش قابلة للرسم. اللي بنقيسه
  // الحاجة اللي كانت بتكسر الشاشة: إنها كانت `fixed` جوّه الكومبوزر، فأي أب فيه
  // transform أو backdrop-filter بيحوّل الـfixed لمربّع الأب — والمكالمة تطلع شريط
  // صغير في آخر المحادثة. الحل إنها تترسم في بورتال على body.
  const source = readFileSync(new URL("./VoiceScreen.jsx", import.meta.url), "utf8");

  it("بترسم في بورتال على document.body", () => {
    expect(source).toContain("createPortal(tree, document.body)");
    expect(source).toMatch(/import \{ createPortal \} from "react-dom"/);
  });

  it("بتاخد طول الشاشة الحقيقي مش طول الأب", () => {
    expect(source).toContain("h-[100dvh]");
    expect(source).toContain("w-screen");
    expect(source).toContain("fixed inset-0");
  });

  it("بتقفل سكرول الصفحة وهي مفتوحة وبترجّعه زي ما كان", () => {
    expect(source).toContain('root.style.overflow = "hidden"');
    expect(source).toContain("root.style.overflow = previous");
  });

  it("من غير DOM بترجّع الشجرة نفسها بدل ما تقع", () => {
    const markup = renderToStaticMarkup(<VoiceScreen open state="live" />);
    expect(markup).toContain('data-testid="voice-screen"');
  });
});
