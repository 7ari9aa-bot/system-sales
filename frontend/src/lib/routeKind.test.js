import { describe, expect, it } from 'vitest';
import { isMarketingPath, legacyMarketingTarget } from './routeKind';

describe('isMarketingPath', () => {
  it.each(['/', '/eg/ar', '/eg/ar/pricing', '/en', '/pricing', '/ai', '/apps', '/apps/apparel', '/blog/x', '/solutions/y'])(
    '%s is marketing (no dashboard dictionary/providers needed)',
    (p) => expect(isMarketingPath(p)).toBe(true),
  );
  it.each(['/dashboard', '/settings/shop', '/cashier/pos', '/apps/new', '/orders', '/login', '/register', '/confirm-email-change', '/brand-marketing', '/brand-marketing/library', '/marketing', '/marketing/accounts', '/checkout/abc123'])(
    '%s is app/auth',
    (p) => expect(isMarketingPath(p)).toBe(false),
  );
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
