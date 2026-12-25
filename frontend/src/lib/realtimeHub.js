/**
 * One shared realtime connection for the whole dashboard.
 *
 * Before this hub, only the notification bell and the Facebook comment
 * screen consumed the SSE gateway — each on its own EventSource — while
 * the inbox polled every 15s, the sidebar badges every 60s, and the
 * dashboard numbers never refreshed until navigation. A customer message
 * therefore waited on average half a poll interval (7.5s, up to 15s)
 * before an open inbox showed it, and a sale rung on another till never
 * moved an open dashboard at all.
 *
 * The hub opens ONE EventSource subscribed to every client stream the
 * gateway allows, reference-counted by its subscribers: the first
 * subscriber connects, the last unsubscribe closes. Frames are triggers,
 * never truth — subscribers re-read through the authenticated API, the
 * same contract the bell already used. A burst is coalesced per
 * subscriber over a short settle window so ten messages landing together
 * cost one refetch, not ten.
 *
 * Reconnect is ours, not EventSource's: the stream token in the URL
 * lives five minutes, so the browser's built-in retry would present an
 * expired credential forever. Every (re)connect mints a fresh token,
 * resumes from the last frame id (`?cursor=`), backs off 1s→30s, and
 * tells subscribers to catch up — events older than the gateway's
 * cursor clamp are gone from the stream, so a reconnect must re-read.
 */
import { api, apiUrl } from "@/lib/api";

export const REALTIME_STREAMS = [
  "message.events",
  "conversation.events",
  "order.events",
  "notification.events",
  "pos_session.events",
  "social_comment.events",
];

/** A burst lands together; wait this long so it costs one refetch. */
export const SETTLE_MS = 120;
const BASE_MS = 1000;
const MAX_MS = 30000;

export function hubUrl(base, token, cursor) {
  const streams = REALTIME_STREAMS.map((s) => `streams=${encodeURIComponent(s)}`).join("&");
  const resume = cursor ? `&cursor=${encodeURIComponent(cursor)}` : "";
  return `${base}/realtime/events?${streams}&token=${encodeURIComponent(token)}${resume}`;
}

/** 1s, 2s, 4s ... capped at 30s, so a server that is down is not hammered. */
export function backoffMs(attempt) {
  return Math.min(MAX_MS, BASE_MS * 2 ** Math.max(0, attempt));
}

/**
 * @param mint   () => Promise<{stream_token}>  fresh credential per connect
 * @param Source EventSource constructor (injected so tests need no browser)
 * @param base   API base path, no trailing slash
 * Returns { subscribe(streams, onEvent, {onReconnect}) => unsubscribe }.
 * onEvent(frame) receives the parsed {stream, id, payload} frame.
 */
export function createRealtimeHub({ mint, Source, base, setTimer, clearTimer, now = () => Date.now() }) {
  const subscribers = new Set();
  let source = null;
  let connecting = false;
  let attempt = 0;
  let retry = null;
  let cursor = null;
  let everConnected = false;

  function scheduleReconnect() {
    if (retry || subscribers.size === 0) return;
    retry = setTimer(() => {
      retry = null;
      connect();
    }, backoffMs(attempt));
    attempt += 1;
  }

  function deliver(frame) {
    // Priority order matters: cache invalidation (-1) must run before
    // the re-reads it enables, or a generation bump discards their
    // fresh answers and the numbers stay stale.
    const ordered = [...subscribers].sort((a, b) => a.priority - b.priority);
    for (const sub of ordered) {
      if (!sub.streams.has(frame.stream)) continue;
      sub.latest = frame;
      if (sub.pending) continue; // this arrival rides the queued refetch
      // PERF-03: a settle window alone lets a busy shop refetch as fast
      // as the API answers (120ms + response time, forever). Subscribers
      // whose refresh is expensive declare a floor between deliveries;
      // the first frame still lands after the settle window, later ones
      // coalesce into ONE trailing delivery at the floor.
      const wait = Math.max(
        SETTLE_MS,
        sub.minIntervalMs - (now() - (sub.lastDeliveredAt ?? -Infinity)),
      );
      sub.pending = setTimer(() => {
        sub.pending = null;
        const latest = sub.latest;
        sub.latest = null;
        sub.lastDeliveredAt = now();
        if (subscribers.has(sub)) {
          try { sub.onEvent(latest); } catch { /* one broken subscriber must not break the hub */ }
        }
      }, wait);
    }
  }

  async function connect() {
    if (source || connecting || subscribers.size === 0) return;
    connecting = true;
    let token;
    try {
      ({ stream_token: token } = await mint());
    } catch {
      connecting = false;
      scheduleReconnect();
      return;
    }
    connecting = false;
    if (!token) { scheduleReconnect(); return; } // a mint with no token is a failed mint
    if (subscribers.size === 0) return; // everyone left while minting
    const mine = new Source(hubUrl(base, token, cursor));
    source = mine;
    mine.onopen = () => {
      if (source !== mine) return;
      attempt = 0;
      if (everConnected) {
        // Anything that landed while we were down may be past the
        // gateway's cursor clamp: subscribers re-read once to catch up.
        for (const sub of subscribers) {
          try { sub.onReconnect?.(); } catch { /* see deliver() */ }
        }
      }
      everConnected = true;
    };
    mine.onmessage = (event) => {
      if (source !== mine) return; // stale stream
      let frame;
      try {
        frame = JSON.parse(event?.data);
      } catch {
        return;
      }
      if (!frame || typeof frame !== "object") return;
      if (frame.error) {
        // The gateway ends the stream with a reason (e.g. the workspace
        // was suspended): reconnecting would meet the same refusal in a
        // storm, so stay down. Polling fallbacks keep screens honest.
        mine.close();
        if (source === mine) source = null;
        return;
      }
      if (frame.id) cursor = String(frame.id);
      if (frame.stream) deliver(frame);
    };
    mine.onerror = () => {
      if (source !== mine) return;
      mine.close();
      source = null;
      scheduleReconnect();
    };
  }

  function subscribe(streams, onEvent, { onReconnect, priority = 0, minIntervalMs = 0 } = {}) {
    const sub = {
      streams: new Set(streams),
      onEvent,
      onReconnect,
      priority,
      minIntervalMs: Math.max(0, minIntervalMs || 0),
      lastDeliveredAt: null,
      pending: null,
      latest: null,
    };
    subscribers.add(sub);
    connect();
    return function unsubscribe() {
      subscribers.delete(sub);
      if (sub.pending) clearTimer(sub.pending);
      sub.pending = null;
      if (subscribers.size === 0) {
        if (retry) clearTimer(retry);
        retry = null;
        if (source) source.close();
        source = null;
        attempt = 0;
        everConnected = false;
        cursor = null;
      }
    };
  }

  return { subscribe };
}

let sharedHub = null;

/**
 * Subscribe to realtime streams on the shared dashboard connection.
 * No EventSource (old browser, test env): returns a no-op unsubscribe and
 * the caller's polling fallback keeps the screen fresh, just slower.
 */
export function subscribeRealtime(streams, onEvent, options) {
  if (typeof EventSource === "undefined") return () => {};
  if (!sharedHub) {
    sharedHub = createRealtimeHub({
      mint: () => api("/realtime/stream-token", { method: "POST" }),
      Source: EventSource,
      base: apiUrl("/").replace(/\/$/, ""),
      setTimer: (fn, ms) => window.setTimeout(fn, ms),
      now: () => Date.now(),
      clearTimer: (id) => window.clearTimeout(id),
    });
  }
  return sharedHub.subscribe(streams, onEvent, options);
}
