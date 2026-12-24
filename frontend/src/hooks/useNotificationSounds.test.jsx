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
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: apiMock }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: { id: "u-1" } }), useOptionalAuth: () => ({ user: { id: "u-1" } }) }));

let settingsState;
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => settingsState,
}));

const { playSynthToneMock, previewSynthToneMock } = vi.hoisted(() => ({
  playSynthToneMock: vi.fn(() => true),
  previewSynthToneMock: vi.fn(() => true),
}));
vi.mock("@/lib/notificationToneSynth", () => ({
  playSynthTone: playSynthToneMock,
  previewSynthTone: previewSynthToneMock,
}));

import { useNotificationSounds } from "@/hooks/useNotificationSounds";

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
  playSynthToneMock.mockClear();
  previewSynthToneMock.mockClear();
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
    expect(playSynthToneMock).toHaveBeenCalledTimes(1);
    expect(playSynthToneMock).toHaveBeenCalledWith("whatsapp-bubble");
  });

  test("a channel-less event plays the shared quiet chime", async () => {
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    act(() => { result.current.playFor(order); });
    expect(playSynthToneMock).toHaveBeenCalledWith("shared-quiet-chime");
  });

  test("a turned-off master switch plays nothing", async () => {
    settingsState = baseSettings({ "notifications.sound.enabled": false });
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    let played;
    act(() => { played = result.current.playFor(waMessage); });
    expect(played).toBe(false);
    expect(playSynthToneMock).not.toHaveBeenCalled();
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
    expect(playSynthToneMock).not.toHaveBeenCalled();
  });

  test("preview plays the tone even when the master switch is off", async () => {
    settingsState = baseSettings({ "notifications.sound.enabled": false });
    const { result } = renderHook(() => useNotificationSounds());
    await waitFor(() => expect(result.current.loading).toBe(false));
    act(() => { result.current.preview("messenger-ding"); });
    expect(previewSynthToneMock).toHaveBeenCalledTimes(1);
    expect(previewSynthToneMock).toHaveBeenCalledWith("messenger-ding");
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
    expect(playSynthToneMock).toHaveBeenCalledTimes(1);
    act(() => { result.current.repeatFor(order); });
    for (let i = 0; i < 5; i += 1) {
      act(() => { vi.advanceTimersByTime(60_000); });
    }
    expect(playSynthToneMock).toHaveBeenCalledTimes(6); // the arrival + 5 repeats
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(playSynthToneMock).toHaveBeenCalledTimes(6); // the bound holds: no sixth repeat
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
    expect(playSynthToneMock).toHaveBeenCalledTimes(1);
    act(() => { result.current.stopRepeat(order.id); });
    act(() => { vi.advanceTimersByTime(120_000); });
    expect(playSynthToneMock).toHaveBeenCalledTimes(1);
  });
});
