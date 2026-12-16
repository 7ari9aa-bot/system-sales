// @vitest-environment jsdom
/**
 * Failing-first: the redesign notification sound picker, wired to the real
 * sounds + the server.
 *
 * The picker renders the eleven built-in tones: one group per channel —
 * WhatsApp, Messenger, Instagram — each with its tones and its ★ default
 * pre-selected (Bubble / Ding / Ping). The shared
 * quiet chime is preview-only: it is the fallback for channel-less events,
 * not a choice, so it has a play button and no radio.
 *
 * Storage is the server, not the device: `choices` come from the
 * `notifications.sound.*` registry keys (user scope) and a tap saves through
 * `onChoiceChange` — the parent writes the single key. There is NO
 * localStorage path any more: if the server read fails, the parent passes
 * nothing and the picker falls back to the channel defaults in memory.
 *
 * Preview synthesises the tone live with Web Audio
 * (`notificationToneSynth.js`): no audio files ship.
 */
import React from "react";
import { describe, expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import NotificationSoundPicker, { testNotificationContent } from "./NotificationSoundPicker";

const { previewSynthToneMock } = vi.hoisted(() => ({
  previewSynthToneMock: vi.fn(() => true),
}));
vi.mock("@/lib/notificationToneSynth", () => ({
  previewSynthTone: previewSynthToneMock,
}));

beforeEach(() => {
  previewSynthToneMock.mockClear();
});

afterEach(() => {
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
    for (const tone of [
      ["whatsapp", "whatsapp-bubble"], ["whatsapp", "whatsapp-note"],
      ["whatsapp", "whatsapp-tritone-cousin"], ["whatsapp", "whatsapp-rebound"],
      ["whatsapp", "whatsapp-popcorn"], ["whatsapp", "whatsapp-chord"],
      ["messenger", "messenger-ding"], ["messenger", "messenger-soft-ding"],
      ["instagram", "instagram-ping"], ["instagram", "instagram-soft-pop"],
    ].map(([channel, id]) => ({ channel, id }))) {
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

describe("preview synthesises the tone", () => {
  test("the play button previews the chosen tone by id", () => {
    renderPicker({ choices: { whatsapp: "whatsapp-note" } });
    fireEvent.click(screen.getByTestId("sound-play-whatsapp-note"));
    expect(previewSynthToneMock).toHaveBeenCalledTimes(1);
    expect(previewSynthToneMock).toHaveBeenCalledWith("whatsapp-note");
  });

  test("choosing a tone previews it and reports the choice to the parent (which saves it)", () => {
    const onChoiceChange = vi.fn();
    renderPicker({ onChoiceChange });
    fireEvent.change(screen.getByTestId("sound-choice-whatsapp"), { target: { value: "whatsapp-note" } });
    expect(previewSynthToneMock).toHaveBeenCalledTimes(1);
    expect(previewSynthToneMock).toHaveBeenCalledWith("whatsapp-note");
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
    expect(previewSynthToneMock).toHaveBeenCalledTimes(1);
    expect(previewSynthToneMock).toHaveBeenCalledWith("shared-quiet-chime");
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
