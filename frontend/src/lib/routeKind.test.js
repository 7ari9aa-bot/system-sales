import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { isMarketingPath, legacyMarketingTarget } from './routeKind';

describe('isMarketingPath', () => {
  it.each(['/', '/eg/ar', '/eg/ar/pricing', '/en', '/pricing', '/ai', '/apps', '/apps/apparel', '/blog/x', '/solutions/y'])(
    '%s is marketing (no dashboard dictionary/providers needed)',
    (p) => expect(isMarketingPath(p)).toBe(true),
  );
  it.each(['/dashboard', '/settings/shop', '/cashier/pos', '/apps/new', '/orders', '/login', '/register', '/confirm-email-change', '/brand-marketing', '/brand-marketing/library', '/marketing', '/marketing/accounts', '/checkout/abc123', '/value/credit', '/value/gift', '/value/loyalty'])(
    '%s is app/auth',
    (p) => expect(isMarketingPath(p)).toBe(false),
  );
  it('covers every top-level route DashboardRoutes declares in App.jsx', () => {
    // Live 2026-12-21: PR #434 added /value/* to DashboardRoutes and a
    // sidebar link to /value/credit, but '/value' never joined
    // DASHBOARD_ROUTE_PREFIXES, so PathRouter sent it to MarketingRoutes
    // and production rendered the marketing 404 signed in. Deriving the
    // samples from App.jsx catches the next forgotten prefix the same way.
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

describe('legacyMarketingTarget', () => {
  it('keeps subpath, query and hash', () => {
    expect(legacyMarketingTarget('/marketing/library')).toBe('/brand-marketing/library');
    expect(legacyMarketingTarget('/marketing/accounts', '?tab=accounts', '#x'))
      .toBe('/brand-marketing/accounts?tab=accounts#x');
    expect(legacyMarketingTarget('/marketing')).toBe('/brand-marketing');
    expect(legacyMarketingTarget('/marketing/')).toBe('/brand-marketing');
  });
});
