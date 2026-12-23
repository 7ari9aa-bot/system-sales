import React from "react";

/**
 * Behaviour for a modal drawer (role="dialog" aria-modal="true"), shared
 * by the assistant/marketing mobile drawers so each one stops inventing
 * its own half of it:
 *
 * - focus moves INTO the drawer when it opens (first focusable element,
 *   or the drawer itself when it has none);
 * - Tab / Shift+Tab cycle inside it — focus can never walk out behind
 *   the backdrop while the drawer claims to be modal;
 * - Escape closes it, wherever focus currently is (not only when the
 *   keydown happens to bubble through the drawer element);
 * - focus RETURNS to whatever opened it when it closes, so a keyboard
 *   user lands back on the button they pressed instead of <body>.
 *
 * Returns a ref to put on the drawer element. `open` is the drawer's
 * own state; the element may stay mounted while closed.
 */
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
  'textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

export function drawerFocusables(root) {
  if (!root) return [];
  return [...root.querySelectorAll(FOCUSABLE)].filter(
    (el) => !el.hasAttribute("disabled") && el.getAttribute("aria-hidden") !== "true",
  );
}

export default function useDrawerFocus({ open, onClose, initialFocusRef }) {
  const ref = React.useRef(null);
  const onCloseRef = React.useRef(onClose);
  onCloseRef.current = onClose;

  React.useEffect(() => {
    if (!open) return undefined;
    const root = ref.current;
    const previouslyFocused =
      typeof document !== "undefined" ? document.activeElement : null;
    const items = drawerFocusables(root);
    if (initialFocusRef?.current) initialFocusRef.current.focus();
    else if (items.length > 0) items[0].focus();
    else if (root) {
      if (!root.hasAttribute("tabindex")) root.setAttribute("tabindex", "-1");
      root.focus();
    }

    const onKey = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current?.();
        return;
      }
      if (event.key !== "Tab") return;
      const focusables = drawerFocusables(ref.current);
      if (focusables.length === 0) {
        event.preventDefault();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      const inside = ref.current?.contains(active);
      if (event.shiftKey && (!inside || active === first)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (!inside || active === last)) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      // Only steal focus back if it is still inside the closing drawer
      // (or lost to body): if the user already clicked somewhere else,
      // yanking them back would be its own bug.
      const active = document.activeElement;
      const focusLost =
        !active || active === document.body || root?.contains(active);
      if (
        focusLost &&
        previouslyFocused instanceof HTMLElement &&
        previouslyFocused.isConnected
      ) {
        previouslyFocused.focus();
      }
    };
  }, [open, initialFocusRef]);

  return ref;
}
