import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { APP_PATH_PREFIXES } from './public-seo-routes.mjs';
import { DASHBOARD_ROUTE_PREFIXES, isMarketingPath, legacyMarketingTarget } from './routeKind';

describe('isMarketingPath', () => {
  it.each(['/', '/eg/ar', '/eg/ar/pricing', '/en', '/pricing', '/ai', '/apps', '/apps/apparel', '/blog/x', '/solutions/y'])(
    '%s is marketing (no dashboard dictionary/providers needed)',
    (p) => expect(isMarketingPath(p)).toBe(true),
  );
  it.each(['/dashboard', '/settings/shop', '/cashier/pos', '/apps/new', '/orders', '/login', '/register', '/confirm-email-change', '/brand-marketing', '/brand-marketing/library', '/marketing', '/marketing/accounts', '/checkout/abc123'])(
    '%s is app/auth',
    (p) => expect(isMarketingPath(p)).toBe(false),
  );
  it('covers every top-level route DashboardRoutes declares in App.jsx', () => {
    // Live 2026-12-21: a route added to DashboardRoutes without joining
    // DASHBOARD_ROUTE_PREFIXES was sent to MarketingRoutes and rendered
    // the marketing 404 signed in. Deriving the samples from App.jsx
    // catches the next forgotten prefix the same way.
    const app = readFileSync(new URL('../App.jsx', import.meta.url), 'utf8');
    const block = app.slice(
      app.indexOf('const DashboardRoutes'),
      app.indexOf('function LegacyMarketingRedirect'),
    );
    const samples = [...block.matchAll(/<Route path="(\/[^"]*)"/g)].map((m) =>
      m[1].replace(/\/\*$/, '/child').replace(/:[^/?]+/g, 'x').replace(/\?/g, ''),
    );
    expect(samples.length).toBeGreaterThan(20);
    for (const sample of samples) {
      expect(isMarketingPath(sample), sample).toBe(false);
    }
  });
  it('does not swallow lookalike marketing prefixes', () => {
    expect(isMarketingPath('/apps')).toBe(true);
    expect(isMarketingPath('/setup-guide')).toBe(true);
    expect(isMarketingPath('/login-help')).toBe(true);
  });
});

describe('dashboard prefix parity across the hardcoded copies', () => {
  // Live 2026-12-23: /design-system joined DASHBOARD_ROUTE_PREFIXES and
  // App.jsx, but not the copies that decide whether a cold visit ever
  // reaches the SPA — Vercel's rewrites (APP_PATH_PREFIXES) host-404'd
  // it, and the boot shell / service worker / BootFallback painted the
  // marketing shell. Same trap as /brand-marketing, /plans, /value.
  // Every dashboard prefix must be covered by every copy. The regex
  // copies match a first segment, so '/apps/new' is covered by 'apps'
  // there; APP_PATH_PREFIXES needs the exact 'apps/new' (bare /apps is
  // a prerendered marketing page). VoiceProvider's
  // DASHBOARD_VOICE_PATHS is deliberately a curated subset (where the
  // idle voice circle lives), not a routing copy, so it is excluded.
  const regexAlternatives = (source) => {
    const match = source.match(/\/\^\\\/\(([^)]+)\)\(\\\/\|\$\)\//);
    expect(match, 'app-route regex not found').toBeTruthy();
    return match[1].split('|');
  };
  const copies = {
    // APP_PATH_PREFIXES is matched as whole prefixes by Vercel, so it
    // must hold 'apps/new' itself; the regex copies match first segment.
    'APP_PATH_PREFIXES (public-seo-routes.mjs)': [APP_PATH_PREFIXES, true],
    'boot shell (index.html)': [
      regexAlternatives(readFileSync(new URL('../../index.html', import.meta.url), 'utf8')),
      false,
    ],
    'service worker APP_ROUTE (public/sw.js)': [
      regexAlternatives(readFileSync(new URL('../../public/sw.js', import.meta.url), 'utf8')),
      false,
    ],
    'BootFallback (App.jsx)': [
      regexAlternatives(readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')),
      false,
    ],
  };

  it.each(Object.entries(copies))('%s covers every dashboard prefix', (_name, [covered, exact]) => {
    for (const prefix of DASHBOARD_ROUTE_PREFIXES) {
      const segment = prefix.slice(1);
      const ok = exact
        ? covered.includes(segment)
        : covered.includes(segment) || covered.includes(segment.split('/')[0]);
      expect(ok, `${prefix} missing`).toBe(true);
    }
  });
});

describe('legacyMarketingTarget', () => {
  it('keeps subpath, query and hash', () => {
    expect(legacyMarketingTarget('/marketing/library')).toBe('/brand-marketing/library');
    expect(legacyMarketingTarget('/marketing/accounts', '?tab=accounts', '#x'))
      .toBe('/brand-marketing/accounts?tab=accounts#x');
    expect(legacyMarketingTarget('/marketing')).toBe('/brand-marketing');
    expect(legacyMarketingTarget('/marketing/')).toBe('/brand-marketing');
  });
});
