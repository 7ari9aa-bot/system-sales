import { useEffect, useState } from "react";

// True while the viewport matches the query (default: below Tailwind's
// `sm`, 640px). Extracted from Customers.jsx (maintainer ratchet), where
// it exists so the page renders ONE list DOM — the surface the viewport
// actually shows — instead of mobile cards + a CSS-hidden desktop table
// (at 360px the hidden 1180px table still cost layout/DOM per row, and
// the reverse on desktop). Initial value is read synchronously so the
// first paint is already the right surface; no matchMedia (old/SSR
// environments) reads as not narrow, exactly as the inline version did.
export function useIsNarrow(query = "(max-width: 639px)") {
  const [isNarrow, setIsNarrow] = useState(
    () => typeof window !== "undefined" && Boolean(window.matchMedia?.(query)?.matches),
  );
  useEffect(() => {
    const mql = window.matchMedia?.(query);
    if (!mql) return undefined;
    const onChange = (event) => setIsNarrow(event.matches);
    setIsNarrow(mql.matches);
    mql.addEventListener?.("change", onChange);
    return () => mql.removeEventListener?.("change", onChange);
  }, [query]);
  return isNarrow;
}
