// @vitest-environment jsdom
/**
 * The sound hook: the bell and the picker share one source of truth for
 * which tone a notification plays, whether sound is on, and whether it is
 * quiet hours. The settings read and the single-key save are mocked here;
 * the gating (quiet suppresses sound, the right channel tone, bounded
 * repeats) is the behaviour pinned here.
 */
import React from "react";
import { describe, expect, test, vi, beforeEach, afterEach } from "vitest";
import { renderHook, waitFor, act } from "@testing-library/react";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: { id: "u-1" } }) }));

let settingsState;
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => settingsState,
}));

const FAKE_TONES = [
  { id: "whatsapp-bubble", channel: "whatsapp", name_ar: "فقاعة", name_en: "Bubble", default: true, file: "whatsapp-bubble.mp3", duration_s: 0.5, licence: "", source: "" },
  { id: "whatsapp-note", channel: "whatsapp", name_ar: "نغمة", name_en: "Note", default: false, file: "whatsapp-note.mp3", duration_s: 0.7, licence: "", source: "" },
  { id: "messenger-ding", channel: "messenger", name_ar: "رنة", name_en: "Ding", default: true, file: "messenger-ding.mp3", duration_s: 0.6, licence: "", source: "" },
  { id: "instagram-ping", channel: "instagram", name_ar: "رنين", name_en: "Ping", default: true, file: "instagram-ping.mp3", duration_s: 0.5, licence: "", source: "" },
  { id: "shared-quiet-chime", channel: "shared", name_ar: "رنين هادئ", name_en: "Quiet chime", default: false, file: "shared-quiet-chime.mp3", duration_s: 0.8, licence: "", source: "" },
];
vi.mock("@/lib/soundAssets", () => ({
  loadSoundLibrary: () => ({
    tones: FAKE_TONES,
    urlForTone: (tone) => `https://cdn.test/${tone.id}.mp3`,
  }),
}));

import { useNotificationSounds } from "@/hooks/useNotificationSounds";

let audioMade;
class FakeAudio {
  constructor(src) { this.src = src; audioMade.push(this); }
  play() { this.played = true; return Promise.resolve(); }
}

const QUIET_OFF = { channels: [], quiet_hours: { start: "22:00", end: "07:00", active_now: false }, timezone: "Africa/Cairo", workspace: {} };
const QUIET_ON = { ...QUIET_OFF, quiet_hours: { start: "22:00", end: "07:00", active_now: true } };

function baseSettings(values) {
  return {
    defs: [],
    values,
    sources: {},
    setValue: vi.fn(),
    save: vi.fn(),
    reload: vi.fn(),
    saving: false,
    loading: false,
    error: "",
    notice: "",
  };
}

beforeEach(() => {
  audioMade = [];
  globalThis.Audio = FakeAudio;
  apiMock.mockReset();
  apiMock.mockImplementation(async (path) => {
    if (path === "/users/me/notification-preferences") return QUIET_OFF;
    return null;
  });
  settingsState = baseSettings({
    "notifications.sound.whatsapp": "whatsapp-bubble",
    "notifications.sound.messenger": "messenger-ding",
    "notifications.sound.instagram": "instagram-ping",
    "notifications.sound.enabled": true,
    "notifications.sound.repeat_urgent": false,
  });
});

afterEach(() => {
  delete globalThis.Audio;
  vi.useRealTimers();
});

const waMessage = { id: "n-1", kind: "message_received", payload: { channel: "whatsapp" }, read_at: null };
const order = { id: "n-2", kind: "order_received", payload: { order_id: "o-1" }, read_at: null };

describe("useNotificationSounds", () => {
  test("plays the channel's tone when a notification arrives", async () => {
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    let played;
    act(() => { played = result.current.playFor(waMessage); });
    expect(played).toBe(true);
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/whatsapp-bubble.mp3");
    expect(audioMade[0].played).toBe(true);
  });

  test("a channel-less event plays the shared quiet chime", async () => {
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    act(() => { result.current.playFor(order); });
    expect(audioMade[0].src).toBe("https://cdn.test/shared-quiet-chime.mp3");
  });

  test("a turned-off master switch plays nothing", async () => {
    settingsState = baseSettings({ "notifications.sound.enabled": false });
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    let played;
    act(() => { played = result.current.playFor(waMessage); });
    expect(played).toBe(false);
    expect(audioMade).toHaveLength(0);
  });

  test("quiet hours suppress the sound even when the row arrives", async () => {
    apiMock.mockImplementation(async (path) => {
      if (path === "/users/me/notification-preferences") return QUIET_ON;
      return null;
    });
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.quietNow).toBe(true));
    let played;
    act(() => { played = result.current.playFor(waMessage); });
    expect(played).toBe(false);
    expect(audioMade).toHaveLength(0);
  });

  test("preview plays the tone even when the master switch is off", async () => {
    settingsState = baseSettings({ "notifications.sound.enabled": false });
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    act(() => { result.current.preview("messenger-ding"); });
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/messenger-ding.mp3");
  });

  test("saving a sound writes the single registry key at user scope", async () => {
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    let ok;
    await act(async () => { ok = await result.current.saveSound("notifications.sound.whatsapp", "whatsapp-note"); });
    expect(ok).toBe(true);
    expect(apiMock).toHaveBeenCalledWith("/settings/notifications.sound.whatsapp", {
      method: "PUT",
      body: { value: "whatsapp-note", scope: "user", scope_id: "u-1" },
    });
    expect(settingsState.setValue).toHaveBeenCalledWith("notifications.sound.whatsapp", "whatsapp-note");
  });

  test("an urgent notification re-plays its sound until it is read, at most five times", async () => {
    settingsState = baseSettings({
      "notifications.sound.enabled": true,
      "notifications.sound.repeat_urgent": true,
    });
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    vi.useFakeTimers();
    act(() => { result.current.playFor(order); });
    expect(audioMade).toHaveLength(1);
    act(() => { result.current.repeatFor(order); });
    for (let i = 0; i < 5; i += 1) {
      act(() => { vi.advanceTimersByTime(60_000); });
    }
    expect(audioMade).toHaveLength(6); // the arrival + 5 repeats
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(audioMade).toHaveLength(6); // the bound holds: no sixth repeat
    act(() => { result.current.stopRepeat(order.id); });
    expect(result.current.repeatPendingCount()).toBe(0);
  });

  test("reading the notification stops its repeats", async () => {
    settingsState = baseSettings({
      "notifications.sound.enabled": true,
      "notifications.sound.repeat_urgent": true,
    });
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    vi.useFakeTimers();
    act(() => { result.current.repeatFor(order); });
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(audioMade).toHaveLength(1);
    act(() => { result.current.stopRepeat(order.id); });
    act(() => { vi.advanceTimersByTime(120_000); });
    expect(audioMade).toHaveLength(1);
  });
});
