/** Per-agent drafts for the Agent Settings page.
 *
 *  Switching tabs (store assistant ⇄ reply agent) used to wipe unsaved edits:
 *  every section reset its local state in `useEffect(..., [agent?.id])`, so an
 *  edit in one tab was gone the moment the owner switched to compare. Each
 *  section now keeps one draft per agent id in a ref map: switching tabs loads
 *  that agent's draft (or a fresh one from the server row the first time)
 *  instead of resetting to the server row, and saving keeps the draft — it is
 *  already what was saved.
 *
 *  The store itself is pure (no React) so the rule is testable on its own:
 *  drafts survive per agent id, a new agent starts from its server row, and
 *  drafts never leak between agents. It also tracks dirtiness: a draft that
 *  differs from the server row it was seeded from is unsaved work, and a
 *  successful save marks it clean again — the page shows that state (a dot
 *  on the dirty tab/section) and guards the tab from closing while any
 *  section is dirty.
 */
import React from "react";

/** Deep equality for draft values (strings, plain objects, arrays): a draft
 *  set back to exactly what the server row holds is not dirty, even when the
 *  value is a fresh object. */
function deepEqual(a, b) {
  if (Object.is(a, b)) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const aKeys = Object.keys(a);
  const bKeys = Object.keys(b);
  if (aKeys.length !== bKeys.length) return false;
  return aKeys.every(
    (key) => Object.prototype.hasOwnProperty.call(b, key) && deepEqual(a[key], b[key]),
  );
}

export function createDraftStore() {
  const drafts = new Map();
  // The server row each draft was seeded from (or last saved as): dirtiness
  // is draft !== seed, compared by value.
  const seeds = new Map();
  return {
    get(agentId, init) {
      if (!drafts.has(agentId)) {
        const seed = typeof init === "function" ? init() : init;
        drafts.set(agentId, seed);
        seeds.set(agentId, seed);
      }
      return drafts.get(agentId);
    },
    set(agentId, value) {
      drafts.set(agentId, value);
    },
    has(agentId) {
      return drafts.has(agentId);
    },
    /** True when the draft differs from the last-saved server row it was
     *  seeded from — the "unsaved work" signal the page shows and guards. */
    isDirty(agentId) {
      if (!drafts.has(agentId)) return false;
      return !deepEqual(drafts.get(agentId), seeds.get(agentId));
    },
    /** A save succeeded: the SENT value is the saved row now. Edits made
     *  while the save was in flight stay dirty (instant save makes that
     *  race real), instead of being marked clean without ever being sent. */
    markSaved(agentId, sentValue) {
      if (drafts.has(agentId)) {
        seeds.set(agentId, sentValue === undefined ? drafts.get(agentId) : sentValue);
      }
    },
  };
}

export function useAgentDraft(agentId, init) {
  const storeRef = React.useRef(null);
  if (!storeRef.current) storeRef.current = createDraftStore();
  const store = storeRef.current;
  const [value, setValueState] = React.useState(() => store.get(agentId, init));
  // Dirtiness is derived from the store, not from state: a save marks the
  // seed without changing the value, so it needs its own re-render tick.
  const [, setDirtyTick] = React.useState(0);
  React.useEffect(() => {
    setValueState(store.get(agentId, init));
    // The draft for an agent is seeded from that agent's own server row, so
    // only the agent id drives the reload — not the init closure.
  }, [agentId]);
  const setValue = React.useCallback(
    (next) => {
      setValueState((cur) => {
        const resolved = typeof next === "function" ? next(cur) : next;
        store.set(agentId, resolved);
        return resolved;
      });
    },
    [agentId],
  );
  const markSaved = React.useCallback((sentValue) => {
    store.markSaved(agentId, sentValue);
    setDirtyTick((tick) => tick + 1);
  }, [agentId]);
  return [value, setValue, store.isDirty(agentId), markSaved];
}
