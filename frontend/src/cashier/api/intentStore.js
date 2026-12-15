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
 * The pending intention SURVIVES A PAGE RELOAD: it is mirrored into
 * sessionStorage (same tab, dies with it — exactly an intention's lifetime).
 * It used to live only in a React ref, so reloading after a lost response —
 * the most natural recovery a shopkeeper has — minted a fresh key and the
 * purchase order / supplier payment was booked a second time.
 */
import { newIntent } from "./posApi";

/** Order-independent, stable text for a JSON-able value. */
export function fingerprint(value) {
  if (value === null || typeof value !== "object") return JSON.stringify(value) ?? "undefined";
  if (Array.isArray(value)) return `[${value.map(fingerprint).join(",")}]`;
  return `{${Object.keys(value)
    .sort()
    .map((k) => `${JSON.stringify(k)}:${fingerprint(value[k])}`)
    .join(",")}}`;
}

const STORAGE_PREFIX = "fihrist:intent:";

function defaultStorage() {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null; // storage can throw (privacy mode); the in-memory store still works
  }
}

export function createIntentStore(make = newIntent, storage = defaultStorage()) {
  const slots = new Map(); // slot -> { print, intent }
  const storageKey = (slot, print) => `${STORAGE_PREFIX}${slot}:${print}`;

  const persist = (slot, print, intent) => {
    try {
      // A new intention under this slot replaces the old one: drop sibling
      // prints so resubmitting the ORIGINAL content later is a fresh intent,
      // never a replay of a superseded request.
      if (storage) {
        const prefix = `${STORAGE_PREFIX}${slot}:`;
        const mine = storageKey(slot, print);
        for (let i = storage.length - 1; i >= 0; i -= 1) {
          const key = storage.key(i);
          if (key && key.startsWith(prefix) && key !== mine) storage.removeItem(key);
        }
        storage.setItem(mine, intent.key);
      }
    } catch {
      /* persistence is best-effort; the in-memory key still guards this page */
    }
  };

  const recall = (slot, print) => {
    try {
      const key = storage?.getItem(storageKey(slot, print));
      return key ? { key } : null;
    } catch {
      return null;
    }
  };

  return {
    /** The intent to send for this slot and content. */
    take(slot, content) {
      const print = fingerprint(content);
      const held = slots.get(slot);
      if (held && held.print === print) return held.intent;
      const revived = recall(slot, print); // the same intention, from before a reload
      const intent = revived ?? make();
      slots.set(slot, { print, intent });
      persist(slot, print, intent);
      return intent;
    },
    /** Call after a call SUCCEEDED. */
    done(slot) {
      const held = slots.get(slot);
      slots.delete(slot);
      try {
        if (held) storage?.removeItem(storageKey(slot, held.print));
      } catch {
        /* ignore */
      }
    },
    size: () => slots.size,
  };
}
