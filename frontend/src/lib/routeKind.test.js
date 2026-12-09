import { describe, expect, it } from 'vitest';
import { isMarketingPath } from './routeKind';

describe('isMarketingPath', () => {
  it.each(['/', '/eg/ar', '/eg/ar/pricing', '/en', '/pricing', '/ai', '/apps', '/apps/apparel', '/blog/x', '/solutions/y'])(
    '%s is marketing (no dashboard dictionary/providers needed)',
    (p) => expect(isMarketingPath(p)).toBe(true),
  );
  it.each(['/dashboard', '/settings/shop', '/cashier/pos', '/apps/new', '/orders', '/login', '/register', '/confirm-email-change'])(
    '%s is app/auth',
    (p) => expect(isMarketingPath(p)).toBe(false),
  );
  it('does not swallow lookalike marketing prefixes', () => {
    expect(isMarketingPath('/apps')).toBe(true);
    expect(isMarketingPath('/setup-guide')).toBe(true);
    expect(isMarketingPath('/login-help')).toBe(true);
  });
});
