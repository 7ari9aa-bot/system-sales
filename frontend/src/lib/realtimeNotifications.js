/**
 * Tells an open dashboard that a notification was stored, the moment the server stores it.
 *
 * The server announces on the `notification.events` stream after a notification row is
 * written. The frame's payload is only ever a trigger — the bell re-reads its own rows
 * through the ordinary authenticated API, so the bell never trusts a frame's content
 * and never depends on one event type's payload shape. The timer, the stream and the
 * reload are passed in, so it is tested with no browser. It only ever ADDS speed: the
 * quiet look every 60 seconds stays, so a dropped stream costs a little delay and never
 * a missing notification.
 *
 * Mirrors `realtimeComments.js` (same settle window, same backoff) so the two live
 * subscriptions behave the same way.
 */

import { NOTIFICATION_STREAM } from "@/lib/notificationStream";

// A burst of rows often lands together; wait this long so they cost one reload.
export const SETTLE_MS = 150;
const BASE_MS = 1000;
const MAX_MS = 30000;

/** True when the frame is on the notification stream. Never throws. */
export function isNotificationFrame(data) {
  try {
    const frame = JSON.parse(data);
    return Boolean(frame && frame.stream === NOTIFICATION_STREAM);
  } catch {
    return false;
  }
}

/** 1s, 2s, 4s ... capped at 30s, so a server that is down is not hammered. */
export function backoffMs(attempt) {
  return Math.min(MAX_MS, BASE_MS * 2 ** Math.max(0, attempt));
}

/**
 * @param onEvent () => Promise  reloads the bell from our own copy
 * @param open   () => stream    opens the stream; `.close()`, `.onmessage`, `.onerror`, `.onopen`
 * Returns stop().
 */
export function startNotificationPush({ onEvent, open, setTimer, clearTimer }) {
  let stopped = false;
  let source = null;
  let attempt = 0;
  let retry = null;
  let pending = null;

  function wake() {
    if (stopped || pending) return; // already queued: this arrival rides along
    pending = setTimer(async () => {
      pending = null;
      if (stopped) return;
      try { await onEvent(); } catch { /* the next look picks it up */ }
    }, SETTLE_MS);
  }

  function connect() {
    if (stopped) return;
    const mine = open();
    source = mine;
    mine.onopen = () => { if (source === mine) attempt = 0; };
    mine.onmessage = (event) => {
      if (source !== mine) return; // stale stream
      if (isNotificationFrame(event?.data)) wake();
    };
    mine.onerror = () => {
      // A duplicate error, or one from a stream already replaced, must not
      // close the live stream or schedule a second reconnect.
      if (stopped || source !== mine) return;
      mine.close();
      source = null;
      retry = setTimer(() => { retry = null; connect(); }, backoffMs(attempt));
      attempt += 1;
    };
  }

  connect();

  return function stop() {
    stopped = true;
    if (retry) clearTimer(retry);
    if (pending) clearTimer(pending);
    pending = null;
    if (source) source.close();
  };
}
