/**
 * Failing-first: the notification sound picker.
 *
 * Per-channel sounds are the prototype's design (WhatsApp default = the
 * FIHRIST default for WhatsApp, etc.). The tones are RECREATIONS in the same
 * character/duration as the channels' own sounds — not copied from Meta
 * files — and the picker is its own component so the notifications team's
 * work can merge into it later (see the seam note in the component).
 *
 * There is no server field for sounds yet (NotificationPreferencesOut has no
 * sound), so the choice is device-local (localStorage) — a sound is heard on
 * this device — and the seam is marked for the server write.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import NotificationSoundPicker, {
  SOUND_GROUPS,
  SOUND_TONES,
  SOUND_DEFAULTS,
  SOUND_STORAGE_KEY,
  loadSoundChoices,
  saveSoundChoices,
  toneNotes,
  testNotificationContent,
} from "./NotificationSoundPicker";

function fakeStorage(initial = {}) {
  const store = { ...initial };
  return {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => {
      store[k] = String(v);
    },
    _store: store,
  };
}

describe("sound groups and tones", () => {
  test("four groups: WhatsApp, Messenger, Instagram, shop", () => {
    expect(SOUND_GROUPS.map((g) => g.id)).toEqual(["wa", "ms", "ig", "shop"]);
  });

  test("every tone id has notes, and every group's default is one of its tones", () => {
    for (const group of SOUND_GROUPS) {
      expect(group.tones.length).toBeGreaterThanOrEqual(2);
      for (const tone of group.tones) {
        const notes = toneNotes(tone.id);
        expect(notes.length).toBeGreaterThan(0);
        for (const [freq, , dur] of notes) {
          expect(freq).toBeGreaterThan(0);
          expect(dur).toBeGreaterThan(0);
        }
      }
      expect(group.tones.map((t) => t.id)).toContain(SOUND_DEFAULTS[group.id]);
    }
    expect(SOUND_TONES["wa-default"]).toBeTruthy();
    expect(SOUND_TONES["ms-default"]).toBeTruthy();
    expect(SOUND_TONES["ig-default"]).toBeTruthy();
    expect(SOUND_TONES["shop-bell"]).toBeTruthy();
  });

  test("an unknown tone falls back to the WhatsApp default notes, never silence", () => {
    expect(toneNotes("no-such-tone")).toEqual(toneNotes("wa-default"));
  });
});

describe("device-local persistence (the integration seam)", () => {
  test("loads the stored choices, falling back to each channel default", () => {
    const storage = fakeStorage({
      [SOUND_STORAGE_KEY]: JSON.stringify({ wa: "wa-chime" }),
    });
    expect(loadSoundChoices(storage)).toEqual({
      wa: "wa-chime",
      ms: "ms-default",
      ig: "ig-default",
      shop: "shop-bell",
    });
  });

  test("a corrupt or empty store yields defaults, not a crash", () => {
    expect(loadSoundChoices(fakeStorage({ [SOUND_STORAGE_KEY]: "{nope" }))).toEqual(
      SOUND_DEFAULTS
    );
    expect(loadSoundChoices(fakeStorage({}))).toEqual(SOUND_DEFAULTS);
    expect(loadSoundChoices(null)).toEqual(SOUND_DEFAULTS);
  });

  test("an unknown stored tone id falls back to that group's default", () => {
    const storage = fakeStorage({
      [SOUND_STORAGE_KEY]: JSON.stringify({ wa: "wa-stolen-meta-file" }),
    });
    expect(loadSoundChoices(storage).wa).toBe("wa-default");
  });

  test("saving writes the whole choice map as JSON", () => {
    const storage = fakeStorage({});
    saveSoundChoices(storage, { ...SOUND_DEFAULTS, ms: "ms-pop" });
    expect(JSON.parse(storage._store[SOUND_STORAGE_KEY]).ms).toBe("ms-pop");
  });
});

describe("test-notification content", () => {
  test("WhatsApp and Messenger test notifications name their channel", () => {
    expect(testNotificationContent("wa").title).toMatch(/واتساب|WhatsApp/);
    expect(testNotificationContent("ms").title).toMatch(/ماسنجر|Messenger/);
  });
});

describe("NotificationSoundPicker render", () => {
  test("renders every group's tones with a play button each, and the recreation warning", () => {
    const html = renderToStaticMarkup(
      <I18nProvider>
        <NotificationSoundPicker choices={SOUND_DEFAULTS} onChoiceChange={vi.fn()} />
      </I18nProvider>
    );
    for (const group of SOUND_GROUPS) {
      for (const tone of group.tones) {
        expect(html).toContain(`data-testid="sound-play-${tone.id}"`);
        expect(html).toContain(`data-testid="sound-choice-${group.id}-${tone.id}"`);
      }
    }
    // The honesty line: recreated tones, not Meta's files.
    expect(html).toMatch(/مش منسوخة|not copied/i);
  });

  test("the checked tone is the group's current choice", () => {
    const html = renderToStaticMarkup(
      <I18nProvider>
        <NotificationSoundPicker
          choices={{ ...SOUND_DEFAULTS, wa: "wa-chime" }}
          onChoiceChange={vi.fn()}
        />
      </I18nProvider>
    );
    expect(html).toContain('data-testid="sound-choice-wa-wa-chime"');
    // The wa-chime radio is the checked one in its group (the checked
    // attribute renders on the same input tag, after the testid).
    const idx = html.indexOf('data-testid="sound-choice-wa-wa-chime"');
    expect(html.slice(idx, idx + 200)).toMatch(/checked/);
    // …and the default wa-default radio in the same group is not checked.
    const defIdx = html.indexOf('data-testid="sound-choice-wa-wa-default"');
    expect(html.slice(defIdx, defIdx + 200)).not.toMatch(/checked/);
  });
});
