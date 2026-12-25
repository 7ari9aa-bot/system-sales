import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { contextMenuPosition } from "./whatsapp/contextMenuPosition";

/**
 * A right-click menu at the cursor, rendered in a portal on <body>.
 *
 * Why a portal (live defect after PR #552): the menus used to be
 * `position: fixed` inside the bubble/row they belonged to. Those rows carry
 * the inbox entrance animation (a transform), and a transformed ancestor is
 * the containing block for fixed descendants — so the menu opened offset by
 * the sidebar+list width, far from the click (or off-screen for Instagram),
 * and focusing it scrolled the thread so the bubbles vanished. On <body>
 * there is no transformed ancestor: fixed means the viewport, the menu lands
 * on the cursor, and nothing scrolls.
 *
 * Closes on Escape and on a mousedown outside, like the real apps.
 */
export default function ContextMenuPortal({ point, onClose, children, className, testId, role = "menu", ariaLabel, dir }) {
  const ref = useRef(null);
  const [pos, setPos] = useState(null);

  useLayoutEffect(() => {
    if (!point || !ref.current) { setPos(null); return; }
    // offset* is the untransformed size: the menu-in animation scales the
    // card to .94, so a bounding rect measured now under-reports height
    // and a menu opened on a low bubble grew past the viewport bottom.
    setPos(contextMenuPosition({
      x: point.x, y: point.y, width: ref.current.offsetWidth, height: ref.current.offsetHeight,
      viewportWidth: window.innerWidth, viewportHeight: window.innerHeight,
    }));
  }, [point]);

  useEffect(() => {
    if (!point || !onClose) return undefined;
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) onClose(); };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onDown, true);
    };
  }, [point, onClose]);

  if (!point || typeof document === "undefined") return null;
  return createPortal(
    <div
      ref={ref}
      role={role}
      aria-label={ariaLabel}
      data-testid={testId}
      dir={dir}
      className={className}
      style={pos
        ? { position: "fixed", left: pos.left, top: pos.top, zIndex: 90 }
        : { position: "fixed", left: point.x, top: point.y, zIndex: 90, visibility: "hidden" }}
    >
      {children}
    </div>,
    document.body,
  );
}
