/**
 * The screens the apparel application draws on its own path.
 *
 * One list, two readers: `App.jsx` mounts these routes, and the menu decides from it whether a
 * server route can be opened on the application's canonical `/apparel` address. A route whose
 * screen this application does not own (the assistant, the message inbox, campaigns) keeps its
 * legacy address instead of being promised at a path that would fall to the wildcard.
 *
 * A guard test reads `App.jsx` and fails on drift in either direction, so this can never become
 * the hand-written table that answered "404" to real store screens.
 */
export const APPAREL_SCREENS = [
  "dashboard",
  "pos",
  "products",
  "products/new",
  "products/:productId/edit",
  "sales",
  "sales/:invoiceId",
  "returns",
  "returns/log",
  "exchanges",
  "exchanges/log",
  "shifts",
  "expenses",
  "inventory",
  "inventory/movements",
  "inventory/stocktake",
  "inventory/import",
  "inventory/locations",
  "inventory/transfers",
  "purchases",
  "purchases/receiving",
  "suppliers",
  "suppliers/payments",
  "supplier-returns",
  "labels",
  "reports",
  "activity-log",
  "customers",
  "customers/:customerId",
  "marketing",
  "settings",
];

/**
 * The canonical address for a server route, or null when this application does not draw it.
 *
 * `/apparel/products/new` is answered here; `/apparel/marketing` is not, and the caller keeps
 * the legacy path the screen really lives on.
 */
export function canonicalApparelPath(path) {
  if (typeof path !== "string") return null;
  const match = /^\/apparel\/(.+)$/.exec(path);
  if (!match) return null;
  return APPAREL_SCREENS.includes(match[1]) ? path : null;
}
