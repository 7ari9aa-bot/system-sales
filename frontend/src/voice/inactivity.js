/** The inactivity safeguard for a background voice call (ChatGPT's "are you still
 *  there?" pattern): a call with no audio in either direction for 60s prompts the
 *  caller, and ends itself if there is still no response 30s after the prompt.
 *  Pure functions, so the rule is testable without a microphone. */

export const INACTIVITY_PROMPT_AFTER_MS = 60_000;
export const INACTIVITY_END_AFTER_MS = 30_000;

/** One tick of the safeguard. Returns "ok" | "prompt" | "end".
 *
 *  `lastActivityMs` is the last moment audio moved in either direction (or a
 *  transcript line arrived); `promptedAtMs` is when the prompt was shown, or null.
 *  Any activity after the prompt clears it (the caller answers by speaking), so
 *  the caller only has to talk — they never have to find a button in time. */
export function inactivityDecision({ nowMs, lastActivityMs, promptedAtMs = null }) {
  if (!Number.isFinite(nowMs) || !Number.isFinite(lastActivityMs)) return "ok";
  if (promptedAtMs != null) {
    if (lastActivityMs > promptedAtMs) return "ok";
    if (nowMs - promptedAtMs >= INACTIVITY_END_AFTER_MS) return "end";
    return "ok";
  }
  if (nowMs - lastActivityMs >= INACTIVITY_PROMPT_AFTER_MS) return "prompt";
  return "ok";
}

/** A transcript line, final or interim, appended to the call's live list.
 *
 *  Finals accumulate (bounded, so a long call cannot grow the list without limit);
 *  a partial never becomes a line — it only replaces the current interim caption.
 *  Nothing here writes to the thread: the server's transcript_sync is the only
 *  writer of saved turns, and the chat re-fetch after the call is the durability
 *  backstop. */
export const LIVE_TRANSCRIPT_MAX = 100;

export function appendLiveLine(lines, line, limit = LIVE_TRANSCRIPT_MAX) {
  if (!line || typeof line.text !== "string" || !line.text.trim()) return lines;
  const role = line.role === "assistant" ? "assistant" : "user";
  const entry = { role, text: line.text.trim(), ...(line.blocks?.length ? { blocks: line.blocks } : {}) };
  const next = [...(Array.isArray(lines) ? lines : []), entry];
  return next.slice(-Math.max(1, limit));
}

export function formatElapsed(totalSeconds) {
  const s = Math.max(0, Math.floor(totalSeconds ?? 0));
  const m = Math.floor(s / 60)
    .toString()
    .padStart(2, "0");
  const rest = (s % 60).toString().padStart(2, "0");
  return `${m}:${rest}`;
}
