// @vitest-environment jsdom
/**
 * Failing-first: the redesign notification sound picker, wired to the real
 * sounds + the server.
 *
 * The picker renders the shipped tone library (sounds.json via soundAssets):
 * one group per channel — WhatsApp, Messenger, Instagram — each with its
 * tones and its ★ default pre-selected (Bubble / Ding / Ping). The shared
 * quiet chime is preview-only: it is the fallback for channel-less events,
 * not a choice, so it has a play button and no radio.
 *
 * Storage is the server, not the device: `choices` come from the
 * `notifications.sound.*` registry keys (user scope) and a tap saves through
 * `onChoiceChange` — the parent writes the single key. There is NO
 * localStorage path any more: if the server read fails, the parent passes
 * nothing and the picker falls back to the channel defaults in memory.
 *
 * Preview plays the real tone FILE (an <audio> element via playAudio), never
 * a WebAudio oscillator: the old oscillator table is gone with the seam.
 */
import React from "react";
import { describe, expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import NotificationSoundPicker, { testNotificationContent } from "./NotificationSoundPicker";

const FAKE_TONES = [
  { id: "whatsapp-bubble", channel: "whatsapp", name_ar: "فقاعة", name_en: "Bubble", default: true, file: "whatsapp-bubble.mp3", duration_s: 0.5, licence: "", source: "" },
  { id: "whatsapp-note", channel: "whatsapp", name_ar: "نغمة", name_en: "Note", default: false, file: "whatsapp-note.mp3", duration_s: 0.7, licence: "", source: "" },
  { id: "messenger-ding", channel: "messenger", name_ar: "رنة", name_en: "Ding", default: true, file: "messenger-ding.mp3", duration_s: 0.6, licence: "", source: "" },
  { id: "messenger-soft-ding", channel: "messenger", name_ar: "رنة هادئة", name_en: "Soft ding", default: false, file: "messenger-soft-ding.mp3", duration_s: 0.4, licence: "", source: "" },
  { id: "instagram-ping", channel: "instagram", name_ar: "رنين", name_en: "Ping", default: true, file: "instagram-ping.mp3", duration_s: 0.5, licence: "", source: "" },
  { id: "instagram-soft-pop", channel: "instagram", name_ar: "نقرة هادئة", name_en: "Soft pop", default: false, file: "instagram-soft-pop.mp3", duration_s: 0.4, licence: "", source: "" },
  { id: "shared-quiet-chime", channel: "shared", name_ar: "رنين هادئ", name_en: "Quiet chime", default: false, file: "shared-quiet-chime.mp3", duration_s: 0.8, licence: "", source: "" },
];
vi.mock("@/lib/soundAssets", () => ({
  loadSoundLibrary: () => ({
    tones: FAKE_TONES,
    urlForTone: (tone) => `https://cdn.test/${tone.id}.mp3`,
  }),
}));

let audioMade;
class FakeAudio {
  constructor(src) { this.src = src; audioMade.push(this); }
  play() { this.played = true; return Promise.resolve(); }
}

beforeEach(() => {
  audioMade = [];
  globalThis.Audio = FakeAudio;
});

afterEach(() => {
  delete globalThis.Audio;
  cleanup();
});

const renderPicker = (props = {}) =>
  render(
    <I18nProvider>
      <NotificationSoundPicker choices={{}} onChoiceChange={vi.fn()} {...props} />
    </I18nProvider>,
  );

describe("the real tone library, grouped by channel", () => {
  test("the three channel groups render with their shipped tones", () => {
    renderPicker();
    for (const tone of FAKE_TONES.filter((t) => t.channel !== "shared")) {
      expect(screen.getByTestId(`sound-choice-${tone.channel}-${tone.id}`)).toBeTruthy();
    }
    // One play button per channel row, for the currently chosen tone.
    expect(screen.getByTestId("sound-play-whatsapp-bubble")).toBeTruthy();
    expect(screen.getByTestId("sound-play-messenger-ding")).toBeTruthy();
    expect(screen.getByTestId("sound-play-instagram-ping")).toBeTruthy();
  });

  test("each channel's default is pre-selected when nothing is saved", () => {
    renderPicker({ choices: {} });
    for (const [channel, id] of [
      ["whatsapp", "whatsapp-bubble"],
      ["messenger", "messenger-ding"],
      ["instagram", "instagram-ping"],
    ]) {
      expect(screen.getByTestId(`sound-choice-${channel}`).value).toBe(id);
      expect(screen.getByTestId(`sound-choice-${channel}-${id}`).textContent).toContain("★");
    }
    expect(screen.getByTestId("sound-choice-whatsapp").value).not.toBe("whatsapp-note");
  });

  test("no choices at all (server read failed) still pre-selects the defaults", () => {
    renderPicker({ choices: undefined });
    expect(screen.getByTestId("sound-choice-whatsapp").value).toBe("whatsapp-bubble");
    expect(screen.getByTestId("sound-choice-messenger").value).toBe("messenger-ding");
    expect(screen.getByTestId("sound-choice-instagram").value).toBe("instagram-ping");
  });

  test("a saved server choice is shown, not the default", () => {
    renderPicker({ choices: { whatsapp: "whatsapp-note", messenger: "messenger-ding", instagram: "instagram-ping" } });
    expect(screen.getByTestId("sound-choice-whatsapp").value).toBe("whatsapp-note");
    expect(screen.getByTestId("sound-choice-whatsapp").value).not.toBe("whatsapp-bubble");
  });

  test("an unknown saved tone id falls back to that channel's default, never silence", () => {
    renderPicker({ choices: { whatsapp: "wa-stolen-meta-file" } });
    expect(screen.getByTestId("sound-choice-whatsapp").value).toBe("whatsapp-bubble");
  });
});

describe("preview plays the real tone file", () => {
  test("the play button plays the tone's file URL, not an oscillator", () => {
    renderPicker({ choices: { whatsapp: "whatsapp-note" } });
    fireEvent.click(screen.getByTestId("sound-play-whatsapp-note"));
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/whatsapp-note.mp3");
    expect(audioMade[0].played).toBe(true);
  });

  test("choosing a tone previews it and reports the choice to the parent (which saves it)", () => {
    const onChoiceChange = vi.fn();
    renderPicker({ onChoiceChange });
    fireEvent.change(screen.getByTestId("sound-choice-whatsapp"), { target: { value: "whatsapp-note" } });
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/whatsapp-note.mp3");
    expect(onChoiceChange).toHaveBeenCalledWith("whatsapp", "whatsapp-note");
    // The picker itself writes nothing anywhere: no localStorage, no fetch.
    expect(window.localStorage.getItem("fihrist:notif-sounds")).toBeNull();
  });

  test("the shared quiet chime is preview-only: it plays, and it is not a choice", () => {
    const onChoiceChange = vi.fn();
    renderPicker({ onChoiceChange });
    const play = screen.getByTestId("sound-play-shared-quiet-chime");
    expect(play).toBeTruthy();
    fireEvent.click(play);
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/shared-quiet-chime.mp3");
    expect(onChoiceChange).not.toHaveBeenCalled();
    expect(screen.queryByTestId("sound-choice-shared")).toBeNull();
  });
});

describe("test-notification content", () => {
  test("WhatsApp and Messenger test notifications name their channel", () => {
    expect(testNotificationContent("wa").title).toMatch(/واتساب|WhatsApp/);
    expect(testNotificationContent("ms").title).toMatch(/ماسنجر|Messenger/);
  });
});
