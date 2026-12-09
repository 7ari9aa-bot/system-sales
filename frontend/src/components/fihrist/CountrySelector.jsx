import { useEffect, useState } from 'react';
import { LIVE_COUNTRIES, DEFAULT_COUNTRY_SLUG, isCountryLive } from '@/lib/markets';
import { detectCountrySlug, rememberCountry } from '@/lib/country-detection';
import { useCountry } from '@/lib/CountryContext';
import { buildLocalizedRoute } from '@/lib/public-seo-routes.mjs';

/**
 * Root `/` — no country question, just the right market.
 *
 * The old landing asked every visitor to choose a country before they could see
 * anything. The country is a property of the request, so `/` now resolves it
 * from the edge (see country-detection) and replaces the URL with that market's
 * home. The market follows the URL (/{country}/{lang}/) and the edge detection.
 *
 * Deep-audit A51: if detection stalls, the fallback market links are already
 * on screen — the visitor is never trapped on a spinner.
 */
export function RootRedirect() {
  const { locale } = useCountry();
  const activeLocale = locale || 'ar';

  // ``window.location.replace``, not the router: this component is also
  // rendered by the prerender step, which has no <Router> above it and threw
  // ``useNavigate() may be used only in the context of a <Router>`` — the
  // production build failed on exactly that. A market landing deserves a real
  // navigation anyway, and the effect never runs while prerendering.
  useEffect(() => {
    let alive = true;
    const go = (slug) => {
      if (!alive) return;
      rememberCountry(slug);
      window.location.replace(`/${slug}/${activeLocale}`);
    };
    detectCountrySlug()
      .then(go)
      .catch(() => go(DEFAULT_COUNTRY_SLUG));
    return () => {
      alive = false;
    };
  }, [activeLocale]);

  // The heading is not decoration — the prerender step requires one <h1> on
  // every public page, and this page is still a real page for a crawler.
  return (
    <div className="min-h-[60vh] flex flex-col items-center justify-center px-4 text-center">
      <h1 className="text-2xl md:text-3xl font-bold text-foreground">
        {locale === 'en' ? 'Taking you to your market' : 'بنوديك على سوقك'}
      </h1>
      <p className="mt-3 text-sm text-muted-foreground" aria-busy="true">
        {locale === 'en'
          ? 'FIHRIST opens the pricing and features for the country you are in.'
          : 'FIHRIST يعرض الأسعار والميزات الخاصة بالبلد الذي أنت فيه.'}
      </p>
      <nav className="mt-8 flex flex-wrap justify-center gap-3" aria-label={locale === 'en' ? 'Choose your market' : 'اختر سوقك'}>
        {LIVE_COUNTRIES.map((m) => (
          <a
            key={m.slug}
            href={buildLocalizedRoute(m.slug, activeLocale, '/')}
            className="inline-flex items-center gap-2 rounded-full border border-border px-5 py-2.5 text-sm font-medium hover:border-primary"
          >
            <span aria-hidden="true">{m.flag}</span>
            <span>{locale === 'en' ? m.nameEn : m.nameAr}</span>
          </a>
        ))}
      </nav>
    </div>
  );
}

/**
 * Offers the visitor their detected market — never silently redirects.
 *
 * Deep-audit A51: the old version replaced the URL under the visitor,
 * overriding an explicitly shared market link (and dropping query/hash).
 * Now, when the detected live market differs from the URL's market, a
 * dismissible banner offers the switch, preserving path, query and hash.
 */
export function MarketAutoSwitch() {
  const { country, locale, basePath, isWaitlist } = useCountry();
  const [detected, setDetected] = useState(null);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    let alive = true;
    try {
      if (window.sessionStorage.getItem('fihrist:market-banner-dismissed') === '1') return undefined;
    } catch {
      /* private mode: banner may reappear, still never redirects */
    }
    detectCountrySlug()
      .then((slug) => {
        if (!alive || !slug || slug === country || !isCountryLive(slug)) return;
        setDetected(slug);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [country]);

  if (!detected || dismissed || isWaitlist) return null;
  const market = LIVE_COUNTRIES.find((m) => m.slug === detected);
  if (!market) return null;
  const isAr = locale !== 'en';
  const target = `/${detected}/${locale}${basePath === '/' ? '' : basePath}${window.location.search}${window.location.hash}`;
  const dismiss = () => {
    setDismissed(true);
    try {
      window.sessionStorage.setItem('fihrist:market-banner-dismissed', '1');
    } catch {
      /* ignore */
    }
  };

  return (
    <div role="region" aria-label={isAr ? 'اقتراح السوق' : 'Market suggestion'} className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2 bg-[#3B5347] px-4 py-2.5 text-center text-[13px] text-white">
      <span>
        {isAr
          ? `يبدو أنك في ${market.nameAr}. تعرض الأسعار والميزات الخاصة بسوقك؟`
          : `Looks like you are in ${market.nameEn}. See pricing and features for your market?`}
      </span>
      <a href={target} className="font-bold underline underline-offset-4 hover:opacity-90">
        {isAr ? `التبديل إلى ${market.nameAr}` : `Switch to ${market.nameEn}`}
      </a>
      <button type="button" onClick={dismiss} className="underline underline-offset-4 opacity-80 hover:opacity-100">
        {isAr ? 'البقاء هنا' : 'Stay here'}
      </button>
    </div>
  );
}
