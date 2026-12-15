/**
 * Keeps one Idempotency-Key per user INTENTION.
 *
 * Same request content, sent again  -> the SAME key, so the server replays instead of doing it twice
 *                                      (a double tap, or a retry after the response was lost).
 * Different content under that slot -> a NEW key. The user fixed something after a refusal, so this is a new
 *                                      intention; re-using the old key with a new body is a guaranteed 409
 *                                      ("key reused with a different body") that the user could never get out of.
 * A call that SUCCEEDS forgets its key, so the next deliberate action starts fresh.
 *
 * The store used to live only in a React ref: a page RELOAD between "the
 * server saved it" and "the screen saw the answer" minted a brand-new key,
 * so resubmitting the same purchase order / supplier payment / return after
 * the reload executed it a second time. With a `namespace`, slots persist in
 * sessionStorage (same tab, survives reload, gone when the tab closes — an
 * intention is not a document) and a resubmit after reload replays instead.
 */

/** Order-independent, stable text for a JSON-able value. */
export function fingerprint(value) {
  if (value === null || typeof value !== "object") return JSON.stringify(value) ?? "undefined";
  if (Array.isArray(value)) return `[${value.map(fingerprint).join(",")}]`;
  return `{${Object.keys(value)
    .sort()
    .map((k) => `${JSON.stringify(k)}:${fingerprint(value[k])}`)
    .join(",")}}`;
}

const MAX_SLOTS = 50;

function defaultStorage() {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null; // private mode / blocked storage: in-memory still works
  }
}

export function newIntentKey() {
  const rand =
    globalThis.crypto?.randomUUID?.() ??
    `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
  return { key: `pos-${rand}` };
}

export function createIntentStore(make = newIntentKey, { namespace = null, storage = undefined } = {}) {
  const slots = new Map(); // slot -> { print, intent }
  const store = namespace ? (storage === undefined ? defaultStorage() : storage) : null;
  const storageKey = namespace ? `fihrist-intents:${namespace}` : null;

  const persist = () => {
    if (!store || !storageKey) return;
    try {
      const entries = [...slots.entries()].slice(-MAX_SLOTS);
      store.setItem(
        storageKey,
        JSON.stringify(Object.fromEntries(entries.map(([slot, v]) => [slot, { print: v.print, key: v.intent.key }]))),
      );
    } catch {
      // Quota/blocked: the in-memory map still guards this page's lifetime.
    }
  };

  if (store && storageKey) {
    try {
      const raw = store.getItem(storageKey);
      const parsed = raw ? JSON.parse(raw) : null;
      if (parsed && typeof parsed === "object") {
        for (const [slot, v] of Object.entries(parsed)) {
          if (v && typeof v.print === "string" && typeof v.key === "string" && v.key) {
            slots.set(slot, { print: v.print, intent: { key: v.key } });
          }
        }
      }
    } catch {
      // Corrupt persisted state must never block a save: start fresh.
    }
  }

  return {
    /** The intent to send for this slot and content. */
    take(slot, content) {
      const print = fingerprint(content);
      const held = slots.get(slot);
      if (held && held.print === print) return held.intent;
      const intent = make();
      slots.delete(slot); // re-insert so eviction order is by recency
      slots.set(slot, { print, intent });
      while (slots.size > MAX_SLOTS) slots.delete(slots.keys().next().value);
      persist();
      return intent;
    },
    /** Call after a call SUCCEEDED. */
    done(slot) {
      if (slots.delete(slot)) persist();
    },
    size: () => slots.size,
  };
}
