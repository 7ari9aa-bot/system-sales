import React, { useState, useEffect } from 'react';
import { Target, Check, ShieldCheck, CreditCard } from 'lucide-react';
import { c, tx, DetailHero, Button } from '@/components/fihrist/Shared';
import { useCountry } from '@/lib/CountryContext';
import { WaitlistLanding } from '@/components/fihrist/WaitlistLanding';
import { resolveFaq, resolveContent } from '@/content/resolver';
import { publicApi } from '@/lib/api';
import { TRIAL_DAYS } from '@/lib/planCatalogue';

// The backend owns the catalogue (F1): this page renders only what
// GET /public/markets/{country} returns. There is no hardcoded plan list
// and no price fallback — a stale fallback is how the page once showed
// three plans while the API sold five. While loading it shows a skeleton;
// when the API is unreachable it says so and offers a retry, instead of
// silently selling the wrong prices.
const CHANNEL_LABELS = {
  whatsapp: { ar: 'واتساب', en: 'WhatsApp' },
  messenger: { ar: 'ماسنجر', en: 'Messenger' },
  instagram: { ar: 'إنستجرام', en: 'Instagram' },
  facebook: { ar: 'فيسبوك', en: 'Facebook' },
  telegram: { ar: 'تيليجرام', en: 'Telegram' },
  webchat: { ar: 'شات الموقع', en: 'Web chat' },
};

// Arabic count grammar (B4): 1 takes the singular + "واحد", 2 the dual,
// 3-10 the plural, 11+ the singular accusative. English: 1 singular,
// anything else plural. The old bullets wrote "3 مستخدم" and "1 AI Agents".
// ar: { one: full "noun + واحد" phrase, two: dual, few: 3-10 plural,
// many: 11+ singular accusative }; en: { one: singular, other: plural }.
// Exported for tests: the grammar rules are the B4 contract.
export function formatCount(n, ar, en, locale) {
  if (locale !== 'ar') return `${n} ${n === 1 ? en.one : en.other}`
  if (n === 1) return ar.one
  if (n === 2) return ar.two
  if (n >= 3 && n <= 10) return `${n} ${ar.few}`
  return `${n} ${ar.many}`
}

const USERS_COUNT = {
  ar: { one: 'مستخدم واحد', two: 'مستخدمان', few: 'مستخدمين', many: 'مستخدمًا' },
  en: { one: 'Team Member', other: 'Team Members' },
}
const AI_AGENTS_COUNT = {
  ar: { one: 'مساعد ذكاء اصطناعي واحد', two: 'مساعدا ذكاء اصطناعي', few: 'مساعدي ذكاء اصطناعي', many: 'مساعد ذكاء اصطناعي' },
  en: { one: 'AI Agent', other: 'AI Agents' },
}

// The catalogue API carries one (English) plan name; the Arabic page shows
// the Arabic name for the known plan codes (same wording as the signup
// wizard's lib/planCatalogue — one Arabic name per plan on both surfaces;
// pinned by marketing-ux-pass.test.jsx) and falls back to the catalogue
// name for any future code, so a new plan never renders blank.
const PLAN_NAMES_AR = {
  starter: 'البداية',
  basic: 'الأساسية',
  pro: 'الاحترافية',
  business: 'الأعمال',
  enterprise: 'الشركات الكبيرة',
}
export function planDisplayName(plan, locale) {
  if (locale === 'ar' && PLAN_NAMES_AR[plan?.code]) return PLAN_NAMES_AR[plan.code]
  return plan?.name || ''
}

// Plan.features is a dict of limits (F2): render each limit as a real
// bullet. `null` means unlimited; `channels: "*"` means every channel.
// Unknown keys are entitlement internals, not marketing copy, so they are
// skipped rather than rendered.
// Exported for tests: the bullet rules are the F2 contract (dict features
// -> per-plan bullets; null = unlimited, '*' = all channels, unknown keys
// skipped, no invented limits).
export function featureBullets(features, locale) {
  if (!features || typeof features !== 'object' || Array.isArray(features)) return [];
  const isAr = locale === 'ar';
  const bullets = [];
  if ('max_users' in features) {
    bullets.push(
      features.max_users == null
        ? isAr ? 'مستخدمون بلا حد' : 'Unlimited users'
        : formatCount(features.max_users, USERS_COUNT.ar, USERS_COUNT.en, locale)
    );
  }
  if ('ai_agents' in features) {
    bullets.push(
      features.ai_agents == null
        ? isAr ? 'مساعدو ذكاء اصطناعي بلا حد' : 'Unlimited AI Agents'
        : formatCount(features.ai_agents, AI_AGENTS_COUNT.ar, AI_AGENTS_COUNT.en, locale)
    );
  }
  if ('channels' in features) {
    const channels = features.channels;
    if (channels === '*') {
      bullets.push(isAr ? 'جميع قنوات التواصل' : 'All channels');
    } else if (Array.isArray(channels) && channels.length > 0) {
      const names = channels.map((ch) => CHANNEL_LABELS[ch]?.[locale] || ch);
      bullets.push(isAr ? `قنوات التواصل: ${names.join('، ')}` : `Channels: ${names.join(', ')}`);
    }
  }
  return bullets;
}

export default function Pricing({ locale: propLocale }) {
  const { country, market, locale: ctxLocale, isWaitlist, formatPrice } = useCountry();
  const locale = propLocale || ctxLocale || 'ar';
  const isAr = locale === 'ar';

  // Billing state uses the API intervals ('month' | 'year') directly. The
  // old toggle kept 'monthly'/'annual' state, so its lookup never matched a
  // price row and it always showed the monthly price — times ten, labelled
  // as a 15% saving (F5).
  const [billing, setBilling] = useState('month');
  const [marketData, setMarketData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    // Waitlist markets render the waitlist, never pricing: do not fetch a
    // catalogue we will not show (deep-audit A58).
    if (isWaitlist) return undefined;
    let active = true;
    async function fetchMarket() {
      setLoading(true);
      setLoadError(false);
      try {
        const data = await publicApi(`/public/markets/${country}`, { method: 'GET' });
        if (active) setMarketData(data);
      } catch {
        if (active) setLoadError(true);
      } finally {
        if (active) setLoading(false);
      }
    }
    fetchMarket();
    return () => {
      active = false;
    };
  }, [country, isWaitlist, reloadKey]);

  // If this country is waitlisted, render the early access waitlist landing page
  if (isWaitlist) {
    return <WaitlistLanding />;
  }

  const plans = marketData?.plans || [];
  // The annual toggle exists only when the catalogue actually has yearly
  // prices (F5, Stripe pattern: show the monthly equivalent plus the billed
  // total, and hide the toggle when there is no yearly price to show).
  const hasYearlyPrices = plans.some((p) => p.prices?.some((pr) => pr.interval === 'year'));
  // Saving is computed from the catalogue, never hard-coded (A58): the
  // smallest real saving across plans that carry both rows.
  const annualSaving = (() => {
    const savings = plans.flatMap((p) => {
      const m = p.prices?.find((pr) => pr.interval === 'month')?.price;
      const y = p.prices?.find((pr) => pr.interval === 'year')?.price;
      return m > 0 && y > 0 && y < m * 12 ? [Math.round((1 - y / (m * 12)) * 100)] : [];
    });
    return savings.length ? Math.min(...savings) : null;
  })();

  const faqs = resolveFaq(country, locale);
  const legalNotice = resolveContent(country, locale, 'legal')?.consumerNotice;

  return (
    <>
      <DetailHero
        locale={locale}
        kicker={c(`باقات وأسعار ${market.nameAr} ${market.flag}`, `${market.nameEn} Plans & Pricing ${market.flag}`)}
        title={c(`اختر الباقة المناسبة لمتجرك في ${market.nameAr}`, `Choose the right plan for your store in ${market.nameEn}`)}
        body={c(
          `تسعير بعملة ${market.currency} (${market.symbolAr})، والأسعار غير شاملة الضريبة حيث تنطبق. جرّب ${TRIAL_DAYS} يوم قبل ما تدفع.`,
          `Pricing in ${market.currency}, excluding tax where it applies. Try free for ${TRIAL_DAYS} days before you pay.`
        )}
        icon={Target}
        steps={[
          c('جرّب مجاناً', 'Start the free trial'),
          c('اختر باقتك', 'Pick your plan'),
          c('ادفع بعملة سوقك', 'Pay in your market currency'),
          c('طوّر مع نمو مبيعاتك', 'Scale as your sales grow'),
        ]}
      />

      <section className="section pricing-section">
        <div className="container">
          <div className="pricing-toolbar">
            <div>
              <span className="kicker">{tx(c('خيارات الخطط', 'Plan options'), locale)}</span>
              <strong>{tx(c(`التسعير في ${market.nameAr}`, `Pricing in ${market.nameEn}`), locale)}</strong>
            </div>
            {hasYearlyPrices && (
              <div className="billing-toggle" role="group" aria-label={tx(c('دورة الفوترة', 'Billing cycle'), locale)}>
                <button
                  type="button"
                  className={billing === 'month' ? 'active' : ''} aria-pressed={billing === 'month'}
                  onClick={() => setBilling('month')}
                >
                  {tx(c('شهري', 'Monthly'), locale)}
                </button>
                <button
                  type="button"
                  className={billing === 'year' ? 'active' : ''} aria-pressed={billing === 'year'}
                  onClick={() => setBilling('year')}
                >
                  {annualSaving ? (isAr ? <>سنوي (وفّر <bdi dir="ltr">{annualSaving}%</bdi> أو أكثر)</> : `Annual (save ${annualSaving}% or more)`) : (isAr ? 'سنوي' : 'Annual')}
                </button>
              </div>
            )}
          </div>

          {/* Tax Disclosure Banner: Only rendered if standard VAT applies */}
          {market.taxRegime === 'standard' && !loading && !loadError && plans.length > 0 && (
            <div className="pricing-note">
              <span className="demo-badge">
                <ShieldCheck size={13} /> {tx(c('الشفافية الضريبية', 'Tax Policy'), locale)}
              </span>
              <span>
                {tx(
                  c(
                    `الأسعار المعروضة غير شاملة ضريبة القيمة المضافة (${(market.taxRate * 100).toFixed(0)}%) وفقاً للوائح ${market.taxAuthorityAr}.`,
                    `Displayed prices exclude VAT (${(market.taxRate * 100).toFixed(0)}%) per ${market.taxAuthorityEn} regulations.`
                  ),
                  locale
                )}
              </span>
            </div>
          )}

          {loading && (
            <div className="pricing-grid" aria-busy="true">
              {[0, 1, 2, 3, 4].map((i) => (
                <article className="price-card" key={i} aria-label={tx(c('جارٍ تحميل الأسعار…', 'Loading prices…'), locale)}>
                  <span className="plan-kicker">0{i + 1} / {tx(c('خطة', 'PLAN'), locale)}</span>
                  <h3>…</h3>
                  <div className="price"><small>{tx(c('جارٍ التحميل…', 'Loading…'), locale)}</small></div>
                </article>
              ))}
            </div>
          )}

          {loadError && !loading && (
            <div className="pricing-note" role="alert">
              <span className="demo-badge">
                <ShieldCheck size={13} /> {tx(c('تعذّر تحميل الأسعار', 'Prices unavailable'), locale)}
              </span>
              <span>
                {tx(
                  c('تعذّر الوصول إلى الأسعار الآن. حاول مرة أخرى، أو تواصل مع المبيعات.',
                    'Prices could not be loaded right now. Try again, or contact sales.'),
                  locale
                )}
              </span>
              <button className="btn btn-secondary" type="button" onClick={() => setReloadKey((n) => n + 1)}>
                {tx(c('إعادة المحاولة', 'Retry'), locale)}
              </button>
              <a className="btn btn-secondary" href="/contact-sales">
                {tx(c('تواصل مع المبيعات', 'Contact sales'), locale)}
              </a>
            </div>
          )}

          {!loading && !loadError && plans.length === 0 && (
            <div className="pricing-note" role="status">
              <span>
                {tx(
                  c('لا توجد باقات متاحة للعرض في هذا السوق حالياً. تواصل مع المبيعات وسنساعدك.',
                    'No plans are available to show for this market right now. Contact sales and we will help.'),
                  locale
                )}
              </span>
              <button className="btn btn-secondary" type="button" onClick={() => setReloadKey((n) => n + 1)}>
                {tx(c('إعادة المحاولة', 'Retry'), locale)}
              </button>
              <a className="btn btn-secondary" href="/contact-sales">
                {tx(c('تواصل مع المبيعات', 'Contact sales'), locale)}
              </a>
            </div>
          )}

          {!loading && !loadError && plans.length > 0 && (
            <div className="pricing-grid">
              {plans.map((plan, i) => {
                const monthPrice = plan.prices?.find((p) => p.interval === 'month');
                const yearPrice = plan.prices?.find((p) => p.interval === 'year');
                // Annual shows the monthly equivalent plus the billed total
                // (Stripe pattern); a plan with no yearly row stays monthly.
                const annual = billing === 'year' && yearPrice;
                // A57: a missing price row is UNAVAILABLE, never 0/Free.
                // Annual-only in monthly mode shows the annual price
                // labelled as such instead of inventing a monthly one.
                const annualOnly = !monthPrice && Boolean(yearPrice);
                const priceValue = annual || annualOnly ? yearPrice.price : monthPrice?.price ?? null;
                const priceMissing = !plan.custom_price && priceValue == null;
                const isFree = !plan.custom_price && priceValue === 0;
                const description = isAr ? plan.description_ar : plan.description_en;
                const bullets = featureBullets(plan.features, locale);
                const featured = plan.code === 'pro';

                return (
                  <article className={`price-card ${featured ? 'featured' : ''}`} key={plan.code || plan.name}>
                    <span className="plan-kicker">0{i + 1} / {tx(c('خطة', 'PLAN'), locale)}</span>
                    <h3>{planDisplayName(plan, locale)}</h3>

                    <div className="price">
                      <bdi className="price-value">
                        {plan.custom_price || priceMissing
                          ? tx(c('تواصل مع المبيعات', 'Contact sales'), locale)
                          : isFree
                            ? tx(c('مجاناً', 'Free'), locale)
                            : formatPrice(annual || annualOnly ? priceValue / 12 : priceValue)}
                      </bdi>
                      <small>
                        {plan.custom_price
                          ? tx(c('تسعير مخصص', 'Custom pricing'), locale)
                          : priceMissing
                          ? tx(c('السعر غير متاح حالياً', 'Price unavailable right now'), locale)
                          : isFree
                          ? tx(c('بدون بطاقة بنكية', 'No credit card needed'), locale)
                          : annual || annualOnly
                          ? <>{tx(c('شهرياً، تُدفع سنوياً', 'per month, billed annually'), locale)} <bdi>{formatPrice(priceValue)}</bdi></>
                          : tx(c('شهرياً', 'per month'), locale)}
                      </small>
                    </div>

                    {description && <p>{description}</p>}

                    <ul>
                      {bullets.map((f, idx) => (
                        <li key={idx}>
                          <Check size={15} /> {f}
                        </li>
                      ))}
                    </ul>

                    {plan.custom_price || priceMissing ? (
                      <Button href="/contact-sales" kind={featured ? 'primary' : 'secondary'}>
                        {tx(c('تواصل مع المبيعات', 'Contact sales'), locale)}
                      </Button>
                    ) : (
                      <Button
                        href={`/register?country=${country}&plan=${plan.code}&billing=${annual || annualOnly ? 'year' : 'month'}`}
                        kind={featured ? 'primary' : 'secondary'}
                      >
                        {isFree
                          ? tx(c('ابدأ مجاناً الآن', 'Start Free Now'), locale)
                          : tx(c('اختر هذه الباقة', 'Select Plan'), locale)}
                      </Button>
                    )}
                  </article>
                );
              })}
            </div>
          )}

          {/* Verified Payment Methods Available in this Market */}
          {marketData?.payment_methods?.length > 0 && (
            <div className="mt-16 p-6 rounded-2xl border border-border bg-card/60 text-center">
              <div className="inline-flex items-center gap-2 text-xs font-semibold text-muted-foreground mb-3">
                <CreditCard size={15} className="text-primary" />
                <span>{isAr ? `طرق الدفع المدعومة في ${market.nameAr}` : `Supported Payment Methods in ${market.nameEn}`}</span>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-3">
                {marketData.payment_methods.map((pm) => (
                  <span
                    key={pm.key}
                    className="inline-flex items-center px-3 py-1.5 rounded-lg border border-border bg-background text-xs font-medium text-foreground shadow-sm"
                  >
                    {isAr ? pm.name_ar : pm.name_en}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Country-Aware FAQ Section */}
          {faqs.length > 0 && (
            <div className="mt-20">
              <div className="text-center mb-10">
                <h3 className="text-2xl font-bold text-foreground">
                  {isAr ? `الأسئلة الشائعة حول باقات ${market.nameAr}` : `Frequently Asked Questions in ${market.nameEn}`}
                </h3>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6 max-w-4xl mx-auto">
                {faqs.map((faq) => (
                  <div key={faq.id} className="p-6 rounded-2xl border border-border bg-card/60">
                    <h4 className="font-semibold text-foreground mb-2">{faq.q}</h4>
                    <p className="text-sm text-muted-foreground leading-relaxed">{faq.a}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Statutory Legal & Consumer Notice for Market */}
          {legalNotice && (
            <div className="mt-12 text-center text-xs text-muted-foreground max-w-2xl mx-auto">
              <p>{legalNotice}</p>
            </div>
          )}
        </div>
      </section>
    </>
  );
}
