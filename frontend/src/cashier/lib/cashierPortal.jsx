import { createContext, useContext } from "react";

/**
 * Radix portals render under <body> by default — outside `.cashier-root` — so
 * cashier dialogs/menus resolved dashboard tokens (warm charcoal + teal in
 * dark) instead of the cashier palette, and `dark:` classes inside them fired
 * while the page behind stayed light. CashierLayout provides its root element
 * here and the ui primitives pass it as the portal container, keeping every
 * overlay inside the island (tokens + colour-scheme + the dark: exclusion).
 * Outside the cashier (settings panels reusing a primitive) there is no
 * provider and the portal falls back to <body> as before.
 */
const CashierPortalContext = createContext(null);

export function CashierPortalProvider({ container, children }) {
  return (
    <CashierPortalContext.Provider value={container}>
      {children}
    </CashierPortalContext.Provider>
  );
}

export function useCashierPortalContainer() {
  return useContext(CashierPortalContext) ?? undefined;
}
