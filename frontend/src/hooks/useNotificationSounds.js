/**
 * Notification sounds — the one source of truth the bell and the picker share.
 *
 * Reads the person's sound preferences (registry keys `notifications.sound.*`,
 * user scope — the choice is the person's, not the store's), the manifest
 * library (`soundAssets.js`), and the person's quiet hours; plays a
 * notification's channel tone on arrival; previews a tone in place; saves a
 * choice immediately, one registry key at a time, like the page's other
 * personal switches.
 *
 * The sound files may not be bundled yet (the sound worker lands them): the
 * library falls back to the built-in tone table, and a tone with no bundled
 * file simply has no URL — preview and playback stay silent rather than
 * throwing, so the picker works before the files exist.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { useSettings } from "@/components/settings/useSettings";
import { loadSoundLibrary } from "@/lib/soundAssets";
import {
  SOUND_CHANNELS,
  SOUND_KEYS,
  URGENT_KINDS,
  createUrgentRepeater,
  inQuietHours,
  playAudio,
  prefsFromValues,
  resolveTone,
  shouldPlaySound,
} from "@/lib/notificationSounds";

export function useNotificationSounds({ AudioCtor } = {}) {
  const { user } = useAuth();
  // User scope, the caller's own id: a user setting can only be changed by its user.
  const settings = useSettings({ domain: "notifications", scope: "user", scopeId: user?.id ?? null });
  const { setValue, reload } = settings;
  const [quiet, setQuiet] = useState({ start: null, end: null, active_now: false });
  const [soundError, setSoundError] = useState("");
  const [soundSaving, setSoundSaving] = useState(false);

  // Quiet hours come from the person's own preferences; the server already
  // answers whether the window is active now, in the person's own zone.
  useEffect(() => {
    let alive = true;
    api("/users/me/notification-preferences")
      .then((data) => {
        if (alive && data?.quiet_hours) setQuiet(data.quiet_hours);
      })
      .catch(() => {
        // Quiet hours unknown: the local fallback below reads the window
        // instead, and a missing window means "not quiet".
      });
    return () => {
      alive = false;
    };
  }, []);

  const library = useMemo(() => loadSoundLibrary(), []);
  const prefs = useMemo(() => prefsFromValues(settings.values), [settings.values]);
  const quietNow = useMemo(() => {
    if (typeof quiet.active_now === "boolean") return quiet.active_now;
    return inQuietHours(quiet.start, quiet.end);
  }, [quiet]);

  const tonesByChannel = useMemo(() => {
    const map = {};
    for (const channel of [...SOUND_CHANNELS, "shared"]) map[channel] = [];
    for (const tone of library.tones) {
      if (!map[tone.channel]) map[tone.channel] = [];
      map[tone.channel].push(tone);
    }
    return map;
  }, [library]);

  function preview(toneId) {
    const tone = library.tones.find((t) => t.id === toneId);
    if (!tone) return false;
    // A preview is an explicit tap: it always plays, even when the master
    // switch is off — otherwise the choice could never be heard.
    return playAudio(library.urlForTone(tone), { AudioCtor });
  }

  function playFor(notification) {
    const tone = resolveTone(notification, prefs, library.tones);
    if (!tone) return false;
    if (!shouldPlaySound({ enabled: prefs.enabled, quietNow })) return false;
    return playAudio(library.urlForTone(tone), { AudioCtor });
  }

  // The repeater replays the stored row's tone; it is created once, and reads
  // the latest play through a ref so a repeat never plays a stale choice.
  const playForRef = useRef(playFor);
  playForRef.current = playFor;
  const byIdRef = useRef(new Map());
  const repeaterRef = useRef(null);
  if (!repeaterRef.current) {
    repeaterRef.current = createUrgentRepeater({
      play: (id) => {
        const notification = byIdRef.current.get(id);
        if (notification) playForRef.current(notification);
      },
      setTimer: (fn, ms) => setTimeout(fn, ms),
      clearTimer: (t) => clearTimeout(t),
    });
  }

  function repeatFor(notification) {
    if (!notification?.id || !URGENT_KINDS.includes(notification.kind)) return;
    if (!prefs.repeatUrgent) return;
    byIdRef.current.set(notification.id, notification);
    repeaterRef.current.start(notification.id);
  }

  function stopRepeat(id) {
    byIdRef.current.delete(id);
    repeaterRef.current.stop(id);
  }

  function stopAllRepeats() {
    byIdRef.current.clear();
    repeaterRef.current.stopAll();
  }

  /**
   * Save one sound key at once, like the page's personal switches: the store
   * Save button is for the store's keys, not for a person's tone. A single-key
   * PUT (not setValue + save) so the write never waits on a later tick and
   * never drags unrelated dirty keys with it.
   */
  async function saveSound(key, value) {
    if (!user?.id) {
      setSoundError("sound settings need a signed-in user");
      return false;
    }
    setSoundError("");
    setSoundSaving(true);
    setValue(key, value); // optimistic: the picker shows the choice at once
    try {
      await api(`/settings/${encodeURIComponent(key)}`, {
        method: "PUT",
        body: { value, scope: "user", scope_id: user.id },
      });
      return true;
    } catch (error) {
      setSoundError(error?.message || "could not save the sound choice");
      reload(); // show what the server holds, not what we hoped
      return false;
    } finally {
      setSoundSaving(false);
    }
  }

  return {
    tones: library.tones,
    tonesByChannel,
    urlForTone: library.urlForTone,
    prefs,
    loading: settings.loading,
    saving: soundSaving,
    error: soundError || settings.error,
    quietNow,
    quietHours: quiet,
    preview,
    playFor,
    saveSound,
    repeatFor,
    stopRepeat,
    stopAllRepeats,
    repeatPendingCount: () => repeaterRef.current.pendingCount(),
  };
}
