// Single source of truth for which top-level surface a pathname belongs to.
// App.jsx routes by it, main.jsx decides whether first render must wait for
// the dashboard dictionary, and vite.config.js builds the dict-preload
// app-path test from the same lists — three copies of this list is how the
// marketing landing ended up downloading (and awaiting) the dashboard
// dictionary it never renders with.
export const DASHBOARD_ROUTE_PREFIXES = [
  '/dashboard', '/inbox', '/instagram', '/facebook', '/customers', '/notifications', '/products',
  '/inventory', '/pos', '/cashier', '/sales-assistant', '/marketing', '/brand-marketing',
  '/analytics', '/owner', '/usage', '/website', '/settings', '/choose-app',
  '/apps/new', '/setup', '/orders', '/plans', '/design-system', '/value',
];
// The customer's draft-cart checkout link: public (no account), but it is
// an app surface — it needs the dashboard dictionary/providers, not the
// marketing shell.
export const CHECKOUT_ROUTE_PREFIXES = ['/checkout'];
export const AUTH_ROUTE_PREFIXES = [
  '/login', '/register', '/forgot-password', '/reset-password',
  '/verify-email', '/accept-invitation', '/confirm-email-change',
];

const under = (path, base) => path === base || path.startsWith(`${base}/`);

/** Marketing = everything that is not a dashboard or auth screen. */
export function isMarketingPath(pathname) {
  const path = pathname || '/';
  return ![...DASHBOARD_ROUTE_PREFIXES, ...AUTH_ROUTE_PREFIXES, ...CHECKOUT_ROUTE_PREFIXES].some((base) => under(path, base));
}

/**
 * Old /marketing/* deep links land on the same Brand Marketing screen,
 * keeping the subpath (tab), query and hash — dropping them sent owners
 * to the approval tab (or, before /brand-marketing was a dashboard
 * prefix, to a marketing 404) instead of the screen they linked to.
 */
export function legacyMarketingTarget(pathname, search = '', hash = '') {
  const rest = (pathname || '').replace(/^\/marketing\/?/, '');
  return `/brand-marketing${rest ? `/${rest}` : ''}${search || ''}${hash || ''}`;
}
