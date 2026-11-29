// Single source of truth for every public, indexable URL.
//
// Structured by Country and Language: `/{country}/{lang}/...`
// Supports multiple markets (EG, SA, AE, QA).
// `LIVE_COUNTRY_SLUGS` receive full localized pages.
// `WAITLIST_COUNTRY_SLUGS` receive dedicated waitlist landing pages.
// Root `/` is the country and language selector.

export const SITE_ORIGIN = 'https://fihrist.world';

// Core public pages
const CORE_KEYS = [
  ['/', 'home'],
  ['/product', 'product'],
  ['/conversations', 'conversations'],
  ['/context', 'context'],
  ['/assistant', 'assistant'],
  ['/automation', 'automation'],
  ['/pricing', 'pricing'],
  ['/apps', 'apps'],
  ['/security', 'security'],
  ['/privacy', 'privacy'],
  ['/terms', 'terms'],
  ['/data-deletion', 'data-deletion'],
  ['/contact-sales', 'contact-sales'],
  ['/support', 'support'],
  ['/download', 'download'],
];

// Sector applications: the business picks one, and it opens the account. `/apps` is their
// index and `/apps/<sector>` one page each.
export const SECTOR_APP_SLUGS = ['apparel', 'restaurants', 'pharmacies'];

// Modules: the capabilities a sector application is built from. They used to live under
// `/apps/<slug>`, which is why the old paths are still routed — a link in the wild must not
// 404 just because the applications page now means something else.
export const MODULE_SLUGS = [
  'retail-core',
  'retail-purchasing',
  'retail-warehouse',
  'inventory-advanced',
  'customer-engagement',
  'ai-support',
  'business-intelligence',
];

// Keyword landing pages
export const SOLUTION_SLUGS = [
  'whatsapp-sales-system',
  'inventory-management-system',
  'ai-sales-assistant',
  'unified-inbox',
  'pos-cashier-system',
  'sales-crm-for-stores',
  'order-management-system',
];

// Blog articles
export const BLOG_SLUGS = [
  'how-to-sell-on-whatsapp-organized',
  'inventory-tracking-for-small-stores',
  'crm-vs-order-log-difference',
  'reply-to-customers-faster-unified-inbox',
  'follow-up-customers-who-went-quiet',
  'prevent-overselling-and-stockouts',
  'whatsapp-order-taking-checklist',
  'ai-assistant-for-store-customer-replies',
  'pos-for-small-shops-what-to-look-for',
  'sales-report-basics-for-store-owners',
];

export const LOCALES = ['ar', 'en'];
export const DEFAULT_LOCALE = 'ar';

export const COUNTRY_SLUGS = ['eg', 'sa', 'ae', 'qa'];
export const LIVE_COUNTRY_SLUGS = ['eg', 'sa'];
export const WAITLIST_COUNTRY_SLUGS = ['ae', 'qa'];
export const DEFAULT_COUNTRY = 'eg';

export const HREFLANG_CODES = {
  'eg:ar': 'ar-EG',
  'eg:en': 'en-EG',
  'sa:ar': 'ar-SA',
  'sa:en': 'en-SA',
  'ae:ar': 'ar-AE',
  'ae:en': 'en-AE',
  'qa:ar': 'ar-QA',
  'qa:en': 'en-QA',
};

/** Base Arabic route catalog: [{ path, key }]. */
export const PUBLIC_SEO_ROUTES = [
  ...CORE_KEYS.map(([path, key]) => ({ path, key })),
  ...SOLUTION_SLUGS.map((slug) => ({ path: `/solutions/${slug}`, key: `solution:${slug}` })),
  ...MODULE_SLUGS.map((slug) => ({ path: `/modules/${slug}`, key: `module:${slug}` })),
  ...SECTOR_APP_SLUGS.map((slug) => ({ path: `/apps/${slug}`, key: `sector:${slug}` })),
  { path: '/modules', key: 'modules' },
  { path: '/solutions', key: 'solutions' },
  { path: '/blog', key: 'blog' },
  ...BLOG_SLUGS.map((slug) => ({ path: `/blog/${slug}`, key: `post:${slug}` })),
];

export const absoluteUrl = (path) => `${SITE_ORIGIN}${path === '/' ? '/' : path}`;

export function buildLocalizedRoute(country, locale, basePath) {
  const cleanBase = basePath === '/' ? '' : basePath;
  return `/${country}/${locale}${cleanBase}`;
}

/**
 * Generate every indexable route across all live countries and locales,
 * plus waitlist landing pages and the root selector.
 */
function generateAllLocalizedRoutes() {
  const routes = [];

  // Root country/language selector
  routes.push({
    key: 'selector',
    country: null,
    locale: 'ar',
    path: '/',
    basePath: '/',
    arPath: '/',
    enPath: '/',
    isSelector: true,
  });

  // Live countries: full catalog of pages
  for (const country of LIVE_COUNTRY_SLUGS) {
    for (const locale of LOCALES) {
      for (const r of PUBLIC_SEO_ROUTES) {
        const path = buildLocalizedRoute(country, locale, r.path);
        routes.push({
          key: r.key,
          country,
          locale,
          basePath: r.path,
          path,
          arPath: buildLocalizedRoute(country, 'ar', r.path),
          enPath: buildLocalizedRoute(country, 'en', r.path),
          isLive: true,
          isWaitlist: false,
        });
      }
    }
  }

  // Waitlist countries: dedicated waitlist landing page
  for (const country of WAITLIST_COUNTRY_SLUGS) {
    for (const locale of LOCALES) {
      const path = `/${country}/${locale}`;
      routes.push({
        key: `waitlist:${country}`,
        country,
        locale,
        basePath: '/',
        path,
        arPath: `/${country}/ar`,
        enPath: `/${country}/en`,
        isLive: false,
        isWaitlist: true,
      });
    }
  }

  return routes;
}

export const ALL_LOCALIZED_ROUTES = generateAllLocalizedRoutes();

/**
 * Normalise a pathname and extract its country, locale, and base route.
 */
export function resolveLocalizedPath(pathname) {
  const clean = pathname.replace(/\/+$/, '') || '/';
  if (clean === '/') {
    return {
      country: null,
      locale: 'ar',
      basePath: '/',
      isSelector: true,
      isLive: false,
      isWaitlist: false,
      isUnknown: false,
    };
  }

  const segments = clean.split('/').filter(Boolean); // ['eg', 'ar', 'pricing']
  const first = segments[0]?.toLowerCase();
  const second = segments[1]?.toLowerCase();

  // Pattern: /{country}/{locale}/...
  if (COUNTRY_SLUGS.includes(first)) {
    const country = first;
    const isWaitlist = WAITLIST_COUNTRY_SLUGS.includes(country);
    const locale = LOCALES.includes(second) ? second : 'ar';
    const rest = segments.slice(2).join('/');
    const basePath = rest ? `/${rest}` : '/';

    return {
      country,
      locale,
      basePath,
      isSelector: false,
      isLive: !isWaitlist,
      isWaitlist,
      isUnknown: false,
    };
  }

  // Unknown country prefix (e.g. /fr/ar/pricing) -> 404
  if (segments.length >= 2 && LOCALES.includes(second)) {
    return {
      country: first,
      locale: second,
      basePath: `/${segments.slice(2).join('/')}`,
      isSelector: false,
      isLive: false,
      isWaitlist: false,
      isUnknown: true,
    };
  }

  // Legacy route backwards compatibility (/pricing or /en/pricing)
  if (clean === '/en' || clean.startsWith('/en/')) {
    const basePath = clean === '/en' ? '/' : clean.slice(3);
    return {
      country: DEFAULT_COUNTRY,
      locale: 'en',
      basePath,
      isSelector: false,
      isLive: true,
      isWaitlist: false,
      isUnknown: false,
      isLegacy: true,
    };
  }

  return {
    country: DEFAULT_COUNTRY,
    locale: 'ar',
    basePath: clean,
    isSelector: false,
    isLive: true,
    isWaitlist: false,
    isUnknown: false,
    isLegacy: true,
  };
}

export function routeForPath(pathname) {
  const resolved = resolveLocalizedPath(pathname);
  if (resolved.isSelector) {
    return { key: 'selector', ...resolved };
  }
  if (resolved.isWaitlist) {
    return { key: `waitlist:${resolved.country}`, ...resolved };
  }
  if (resolved.isUnknown) {
    return null;
  }
  const route = PUBLIC_SEO_ROUTES.find((r) => r.path === resolved.basePath);
  return route ? { ...route, ...resolved } : null;
}

export const PUBLIC_PATHS = ALL_LOCALIZED_ROUTES.map((r) => r.path);

/**
 * The site used to live at `/pricing` (Arabic) and `/en/pricing` (English). Since the country layer
 * every public page lives at `/{country}/{lang}/...`, and no file exists at the old address, so a
 * bookmark, a crawler or a refresh on an old link would answer 404 and the pages Google indexed
 * would drop out. One permanent redirect per old address, derived from the route table itself so
 * a page added later is covered without a second list to forget.
 *
 * `/` is the market selector now, and `/en` is the English home of the default market.
 */
export function legacyPublicRedirects() {
  const redirects = [];
  for (const route of PUBLIC_SEO_ROUTES) {
    if (route.path === '/') continue;
    redirects.push({
      source: route.path,
      destination: buildLocalizedRoute(DEFAULT_COUNTRY, 'ar', route.path),
    });
  }
  redirects.push({ source: '/en', destination: buildLocalizedRoute(DEFAULT_COUNTRY, 'en', '/') });
  for (const route of PUBLIC_SEO_ROUTES) {
    if (route.path === '/') continue;
    redirects.push({
      source: `/en${route.path}`,
      destination: buildLocalizedRoute(DEFAULT_COUNTRY, 'en', route.path),
    });
  }
  return redirects;
}

/**
 * The first segments that belong to the DASHBOARD tree (the shop, the till, settings,
 * installing an application) rather than to the public marketing site.
 *
 * This is the one list. Two consumers read it and they used to disagree with the code
 * around them: `vercel.mjs` sends these paths to index.html, and `PathRouter` in App.jsx
 * decides whether a URL is a dashboard screen or a marketing page. PathRouter kept its own
 * hardcoded copy and `/apparel` was not in it, so every canonical shop address
 * (/apparel/expenses, /apparel/suppliers, ...) was answered by the marketing router's
 * not-found page — the app and the routes were fine, the front door was pointing at the
 * wrong building.
 */
export const APP_SHELL_PREFIXES = [
  // Every first segment the application itself answers on. This list IS the host's
  // SPA fallback: a path whose head is not here never reaches index.html, so the
  // browser gets the static 404 page instead of the screen — which is how the till's
  // pages came to answer 404 at the host while the routes inside the app were fine.
  // `appPathPrefixes.test.js` reads App.jsx and refuses a route the list forgot.
  //
  // The apparel application's canonical prefix. It was missing while /cashier was
  // present, so https://fihrist.world/apparel answered 404 at the host while the
  // legacy path served the app: a canonical URL that never reached the shell.
  'apparel',
  'dashboard', 'inbox', 'instagram', 'facebook', 'customers', 'products', 'inventory', 'pos', 'cashier', 'sales',
  'sales-assistant', 'marketing', 'ai', 'analytics', 'owner', 'usage', 'website', 'settings',
  'orders', 
  // The till's screens, reachable by their own names as well as under /cashier.
  'returns', 'exchanges', 'shifts', 'expenses', 'reports', 'activity-log', 'labels',
  'suppliers', 'purchases', 'supplier-returns',
  // Screens that are not a sector module: installing the application, and the old
  // supply-chain address that now lands on inventory.
  'install', 'supply-chain'
];

/** Every first segment the host sends to the app: the dashboard tree plus the auth screens. */
export const APP_PATH_PREFIXES = [
  ...APP_SHELL_PREFIXES,
  'login', 'register', 'forgot-password', 'reset-password', 'verify-email',
  'accept-invitation',
];
