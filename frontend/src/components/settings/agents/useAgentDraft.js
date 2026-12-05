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
 *  drafts never leak between agents.
 */
import React from "react";

export function createDraftStore() {
  const drafts = new Map();
  return {
    get(agentId, init) {
      if (!drafts.has(agentId)) {
        drafts.set(agentId, typeof init === "function" ? init() : init);
      }
      return drafts.get(agentId);
    },
    set(agentId, value) {
      drafts.set(agentId, value);
    },
    has(agentId) {
      return drafts.has(agentId);
    },
  };
}

export function useAgentDraft(agentId, init) {
  const storeRef = React.useRef(null);
  if (!storeRef.current) storeRef.current = createDraftStore();
  const store = storeRef.current;
  const [value, setValueState] = React.useState(() => store.get(agentId, init));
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
  return [value, setValue];
}
