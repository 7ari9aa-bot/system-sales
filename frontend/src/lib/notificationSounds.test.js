import { describe, expect, it, vi } from "vitest";
import {
  BUILTIN_TONES,
  REPEAT_INTERVAL_MS,
  REPEAT_MAX,
  SOUND_CHANNELS,
  SOUND_DEFAULTS,
  SOUND_KEYS,
  URGENT_KINDS,
  channelOfNotification,
  createUrgentRepeater,
  diffNewNotifications,
  inQuietHours,
  playAudio,
  prefsFromValues,
  resolveTone,
  shouldPlaySound,
} from "@/lib/notificationSounds";

describe("the registry keys (exact names the backend registers)", () => {
  it("uses the agreed key names and defaults", () => {
    expect(SOUND_KEYS).toEqual({
      whatsapp: "notifications.sound.whatsapp",
      messenger: "notifications.sound.messenger",
      instagram: "notifications.sound.instagram",
      enabled: "notifications.sound.enabled",
      repeatUrgent: "notifications.sound.repeat_urgent",
    });
    expect(SOUND_DEFAULTS).toEqual({
      whatsapp: "whatsapp-bubble",
      messenger: "messenger-ding",
      instagram: "instagram-ping",
      enabled: true,
      repeatUrgent: false,
    });
    expect(SOUND_CHANNELS).toEqual(["whatsapp", "messenger", "instagram"]);
  });
});

describe("the built-in tone table (the fallback until the sound files land)", () => {
  it("has the eleven tones from the research, one default per channel", () => {
    expect(BUILTIN_TONES.map((t) => t.id)).toEqual([
      "whatsapp-bubble",
      "whatsapp-note",
      "whatsapp-tritone-cousin",
      "whatsapp-rebound",
      "whatsapp-popcorn",
      "whatsapp-chord",
      "messenger-ding",
      "messenger-soft-ding",
      "instagram-ping",
      "instagram-soft-pop",
      "shared-quiet-chime",
    ]);
    for (const channel of SOUND_CHANNELS) {
      const defaults = BUILTIN_TONES.filter((t) => t.channel === channel && t.default);
      expect(defaults).toHaveLength(1);
      expect(defaults[0].id).toBe(SOUND_DEFAULTS[channel]);
    }
    expect(BUILTIN_TONES.filter((t) => t.channel === "shared")).toHaveLength(1);
    for (const tone of BUILTIN_TONES) {
      expect(tone.file).toMatch(/\.mp3$/);
      expect(typeof tone.duration_s).toBe("number");
    }
  });
});

describe("which channel a notification came from", () => {
  it("reads the source channel out of the row's payload", () => {
    expect(channelOfNotification({ payload: { channel: "whatsapp" } })).toBe("whatsapp");
    expect(channelOfNotification({ payload: { source_channel: "messenger" } })).toBe("messenger");
    expect(channelOfNotification({ payload: { platform: "instagram" } })).toBe("instagram");
    expect(channelOfNotification({ channel: "whatsapp" })).toBe("whatsapp");
  });
  it("says nothing for rows with no source channel — they get the shared chime", () => {
    expect(channelOfNotification({ kind: "order_received", payload: { order_id: "o1" } })).toBeNull();
    expect(channelOfNotification({ kind: "low_stock", payload: {} })).toBeNull();
    expect(channelOfNotification(null)).toBeNull();
    expect(channelOfNotification({ payload: { channel: "telegram" } })).toBeNull();
  });
});

describe("resolving the tone for a notification", () => {
  const prefs = { ...SOUND_DEFAULTS };
  it("uses the channel's chosen tone", () => {
    const tone = resolveTone(
      { payload: { channel: "whatsapp" } },
      { ...prefs, whatsapp: "whatsapp-popcorn" },
      BUILTIN_TONES,
    );
    expect(tone.id).toBe("whatsapp-popcorn");
  });
  it("falls back to the channel default when the saved id is unknown", () => {
    const tone = resolveTone(
      { payload: { channel: "messenger" } },
      { ...prefs, messenger: "no-such-tone" },
      BUILTIN_TONES,
    );
    expect(tone.id).toBe("messenger-ding");
  });
  it("uses the shared quiet chime for events with no channel", () => {
    const tone = resolveTone({ kind: "order_received", payload: {} }, prefs, BUILTIN_TONES);
    expect(tone.id).toBe("shared-quiet-chime");
  });
  it("returns null when the library has no tone at all", () => {
    expect(resolveTone({ payload: { channel: "whatsapp" } }, prefs, [])).toBeNull();
  });
});

describe("reading the saved preferences", () => {
  it("fills missing keys with the defaults", () => {
    expect(prefsFromValues({})).toEqual(SOUND_DEFAULTS);
    expect(prefsFromValues(undefined)).toEqual(SOUND_DEFAULTS);
  });
  it("keeps a saved choice, and reads booleans written as strings", () => {
    expect(prefsFromValues({
      "notifications.sound.whatsapp": "whatsapp-chord",
      "notifications.sound.enabled": "false",
      "notifications.sound.repeat_urgent": "true",
    })).toEqual({
      whatsapp: "whatsapp-chord",
      messenger: "messenger-ding",
      instagram: "instagram-ping",
      enabled: false,
      repeatUrgent: true,
    });
  });
});

describe("quiet hours", () => {
  it("holds overnight windows", () => {
    expect(inQuietHours("22:00", "07:00", new Date("2026-12-07T23:30:00"))).toBe(true);
    expect(inQuietHours("22:00", "07:00", new Date("2026-12-07T03:00:00"))).toBe(true);
    expect(inQuietHours("22:00", "07:00", new Date("2026-12-07T12:00:00"))).toBe(false);
    expect(inQuietHours("22:00", "07:00", new Date("2026-12-07T07:00:00"))).toBe(false);
  });
  it("holds daytime windows and needs both ends", () => {
    expect(inQuietHours("09:00", "17:00", new Date("2026-12-07T12:00:00"))).toBe(true);
    expect(inQuietHours("09:00", "17:00", new Date("2026-12-07T18:00:00"))).toBe(false);
    expect(inQuietHours(null, null, new Date("2026-12-07T23:30:00"))).toBe(false);
    expect(inQuietHours("22:00", null, new Date("2026-12-07T23:30:00"))).toBe(false);
  });
});

describe("whether a sound may play", () => {
  it("needs sound on and no quiet hours", () => {
    expect(shouldPlaySound({ enabled: true, quietNow: false })).toBe(true);
    expect(shouldPlaySound({ enabled: false, quietNow: false })).toBe(false);
    expect(shouldPlaySound({ enabled: true, quietNow: true })).toBe(false);
  });
});

describe("playing one tone", () => {
  function fakeAudio() {
    const made = [];
    class Audio {
      constructor(src) { this.src = src; made.push(this); }
      play() { this.played = true; return Promise.resolve(); }
    }
    return { Audio, made };
  }

  it("plays the file and reports that it did", () => {
    const { Audio, made } = fakeAudio();
    expect(playAudio("https://x/whatsapp-bubble.mp3", { AudioCtor: Audio })).toBe(true);
    expect(made).toHaveLength(1);
    expect(made[0].src).toBe("https://x/whatsapp-bubble.mp3");
    expect(made[0].played).toBe(true);
  });
  it("does nothing without a file or without an Audio constructor", () => {
    const { Audio } = fakeAudio();
    expect(playAudio(null, { AudioCtor: Audio })).toBe(false);
    expect(playAudio("https://x/a.mp3", { AudioCtor: undefined })).toBe(false);
  });
  it("survives a browser that refuses to play (no gesture yet)", async () => {
    class BlockedAudio {
      play() { return Promise.reject(new Error("NotAllowedError")); }
    }
    expect(playAudio("https://x/a.mp3", { AudioCtor: BlockedAudio })).toBe(true);
    await new Promise((r) => setTimeout(r, 0));
  });
});

describe("spotting the rows that just arrived", () => {
  const row = (id, read_at = null) => ({ id, kind: "order_received", read_at });
  it("returns only unread rows the bell had not seen", () => {
    expect(diffNewNotifications([row(1)], [row(1), row(2), row(3, "2026-12-07T00:00:00Z")])).toEqual([row(2)]);
  });
  it("re-announces an aggregated row whose message count grew", () => {
    const before = [{ id: 1, kind: "new_message", read_at: null, payload: { count: 1 } }];
    const bumped = [{ id: 1, kind: "new_message", read_at: null, payload: { count: 3 } }];
    expect(diffNewNotifications(before, bumped)).toEqual(bumped);
    expect(diffNewNotifications(bumped, bumped)).toEqual([]);
  });
  it("treats the first load as nothing new — old rows never toast", () => {
    expect(diffNewNotifications(null, [row(1), row(2)])).toEqual([]);
    expect(diffNewNotifications([], [row(1)])).toEqual([row(1)]);
  });
});

describe("urgent repeats", () => {
  it("covers the urgent kinds: new order, low stock, return requested", () => {
    expect(URGENT_KINDS).toContain("order_received");
    expect(URGENT_KINDS).toContain("low_stock");
    expect(URGENT_KINDS).toContain("return_requested");
  });
  it("replays every 60s, at most 5 times, then stops on its own", () => {
    expect(REPEAT_INTERVAL_MS).toBe(60_000);
    expect(REPEAT_MAX).toBe(5);
    const timers = [];
    const play = vi.fn();
    const repeater = createUrgentRepeater({
      play,
      setTimer: (fn, ms) => { const t = { fn, ms, live: true }; timers.push(t); return t; },
      clearTimer: (t) => { t.live = false; },
    });
    repeater.start("n-1");
    expect(play).not.toHaveBeenCalled();
    for (let i = 0; i < 6; i += 1) {
      const live = timers.filter((t) => t.live);
      expect(live.length).toBe(i < 5 ? 1 : 0);
      if (!live.length) break;
      live[0].live = false;
      live[0].fn();
    }
    expect(play).toHaveBeenCalledTimes(5);
  });
  it("starting the same notification twice schedules it once", () => {
    const timers = [];
    const repeater = createUrgentRepeater({
      play: vi.fn(),
      setTimer: (fn, ms) => { const t = { fn, ms, live: true }; timers.push(t); return t; },
      clearTimer: (t) => { t.live = false; },
    });
    repeater.start("n-1");
    repeater.start("n-1");
    expect(timers.filter((t) => t.live)).toHaveLength(1);
  });
  it("stops when the notification is read, and stopAll clears every one", () => {
    const timers = [];
    const play = vi.fn();
    const repeater = createUrgentRepeater({
      play,
      setTimer: (fn, ms) => { const t = { fn, ms, live: true }; timers.push(t); return t; },
      clearTimer: (t) => { t.live = false; },
    });
    repeater.start("n-1");
    repeater.start("n-2");
    repeater.stop("n-1");
    expect(timers.filter((t) => t.live)).toHaveLength(1);
    expect(repeater.pendingCount()).toBe(1);
    repeater.stopAll();
    expect(timers.filter((t) => t.live)).toHaveLength(0);
    expect(repeater.pendingCount()).toBe(0);
  });
});
