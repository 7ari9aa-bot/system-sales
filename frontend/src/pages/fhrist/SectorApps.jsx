import React from 'react'
import {
  ArrowRight, BadgeCheck, Boxes, Building2, Check, Clock3, Pill, Receipt, Shirt, Store, UtensilsCrossed,
} from 'lucide-react'
import { c, DetailHero, SectionIntro, FeatureGrid } from '@/components/fihrist/Shared'
import { SECTOR_APPS, SECTOR_ORDER } from '@/lib/sector-apps'
import { fetchSectorPlans, planNote, planTiersFromCatalog } from '@/lib/sectorPlans'
import { APPS } from '@/lib/apps-content'
import { localizePath } from '@/lib/locale-paths'
import { useCountry } from '@/lib/CountryContext'

/** SectionIntro and the card headings render strings as-is, so resolve them here. */
const L = (value, locale) => (value && typeof value === 'object' ? value[locale] || value.ar : value)

const ICONS = { apparel: Shirt, restaurants: UtensilsCrossed, pharmacies: Pill }

const SIGNUP_HREF = (slug) => `/register?app=${encodeURIComponent(slug)}`

/**
 * The plans come from the server, not from this file: `null` until it answers, and nothing
 * drawn while it has not. A page that guessed the tiers is the bug this hook removes.
 */
function useSectorPlans(slug, live) {
  const [catalog, setCatalog] = React.useState(null)
  React.useEffect(() => {
    if (!live) return undefined
    const controller = new AbortController()
    fetchSectorPlans(slug, { signal: controller.signal })
      .then((data) => setCatalog(data))
      .catch(() => setCatalog(null))
    return () => controller.abort()
  }, [slug, live])
  return catalog
}

function StatusBadge({ app, locale }) {
  return app.status === 'live'
    ? <span className="sector-badge sector-badge-live"><BadgeCheck size={13} /> {L(c('متاح الآن', 'Available now'), locale)}</span>
    : <span className="sector-badge"><Clock3 size={13} /> {L(c('قريباً', 'Coming soon'), locale)}</span>
}

/** /apps : the sector applications — one application per kind of business. */
export function SectorAppsIndex({ locale }) {
  const { country } = useCountry()
  return (
    <>
      <DetailHero
        locale={locale}
        icon={Boxes}
        kicker={c('التطبيقات', 'Applications')}
        title={c('تطبيق واحد لكل نشاط', 'One application per business')}
        body={c(
          'كل نشاط له تطبيقه: محل الملابس له تطبيق، والمطعم له تطبيق، والصيدلية لها تطبيق. تختار تطبيقك، تسجّل، والحساب بيفتح بالمزايا والإعدادات اللي تخص شغلك من أول يوم.',
          'Every business has its own application: a clothing store has one, a restaurant has one, a pharmacy has one. Pick yours, sign up, and the account opens with the features and settings your work needs from day one.'
        )}
      />
      <section className="section">
        <div className="container">
          <SectionIntro
            kicker={L(c('ثلاثة تطبيقات', 'Three applications'), locale)}
            title={L(c('اختار اللي يشبه شغلك', 'Pick the one that fits your work'), locale)}
          />
          <div className="feature-grid">
            {SECTOR_ORDER.map((slug) => {
              const app = SECTOR_APPS[slug]
              const Icon = ICONS[slug] || Store
              return (
                <a
                  key={slug}
                  className={`feature-card sector-card${app.status === 'live' ? '' : ' sector-card-soon'}`}
                  href={localizePath(`/apps/${slug}`, locale, country)}
                >
                  <div className="sector-card-top">
                    <span className="icon-tile"><Icon size={19} /></span>
                    <StatusBadge app={app} locale={locale} />
                  </div>
                  <h3>{L(app.name, locale)}</h3>
                  <p>{L(app.tagline, locale)}</p>
                  <span className="sector-card-link">
                    {app.status === 'live'
                      ? L(c('تفاصيل التطبيق والتسجيل', 'Details and sign-up'), locale)
                      : L(c('شوف اللي جاي', 'See what is coming'), locale)}
                    <ArrowRight size={14} />
                  </span>
                </a>
              )
            })}
          </div>
        </div>
      </section>
      <section className="section section-alt">
        <div className="container">
          <SectionIntro
            kicker={L(c('التطبيق هو اللي بيفتح الحساب', 'The application opens the account'), locale)}
            title={L(c('نفس المنصة، مزايا على قد شغلك', 'One platform, features that fit your work'), locale)}
            body={L(c(
              'التطبيق اللي بتختاره وقت التسجيل هو اللي بيحدد الداشبورد والإعدادات والمزايا اللي الحساب بيفتح بيها. مفيش شاشات زيادة ملهاش لازمة، ومفيش ميزة بتظهرلك وانت مش مشترك فيها.',
              'The application you choose at sign-up is what decides the dashboard, the settings and the features the account opens with. No screens you do not need, and nothing shown that your account does not include.'
            ), locale)}
          />
        </div>
      </section>
    </>
  )
}

/** /apps/:slug : one sector application, its capabilities, its plans, and the way in. */
export default function SectorAppPage({ slug, locale }) {
  const app = SECTOR_APPS[slug]
  const { country } = useCountry()
  if (!app) return null
  const Icon = ICONS[slug] || Store
  const live = app.status === 'live'
  const catalog = useSectorPlans(slug, live)
  const tiers = planTiersFromCatalog(catalog, locale)
  const others = SECTOR_ORDER.filter((key) => key !== slug).map((key) => {
    const entry = SECTOR_APPS[key]
    return {
      icon: ICONS[key] || Store,
      title: entry.name,
      body: entry.tagline,
      href: localizePath(`/apps/${key}`, locale, country),
    }
  })

  return (
    <>
      <DetailHero
        locale={locale}
        icon={Icon}
        kicker={app.kicker}
        title={app.tagline}
        body={app.description}
        ctaLabel={live ? app.cta : c('كلمنا عن تطبيقك', 'Talk to us about your app')}
        ctaHref={live ? SIGNUP_HREF(slug) : '/contact-sales'}
      />

      <section className="section">
        <div className="container">
          <div className="sector-head">
            <StatusBadge app={app} locale={locale} />
            <h2>{L(app.name, locale)}</h2>
          </div>
          <ul className="sector-highlights">
            {(L(app.highlights, locale) || []).map((line) => (
              <li key={line}><Check size={15} /> {line}</li>
            ))}
          </ul>
        </div>
      </section>

      {live ? (
        <section className="section section-alt">
          <div className="container">
            <SectionIntro
              kicker={L(c('إيه اللي جواه', 'What is inside'), locale)}
              title={L(c('كل حاجة المحل محتاجها في تطبيق واحد', 'Everything the store needs in one application'), locale)}
            />
            <FeatureGrid
              locale={locale}
              items={app.capabilities.map((item) => ({ icon: Receipt, title: item.title, body: item.body }))}
            />
          </div>
        </section>
      ) : (
        <section className="section section-alt">
          <div className="container">
            <SectionIntro
              kicker={L(c('قريباً', 'Coming soon'), locale)}
              title={L(c('بنبنيه دلوقتي', 'Being built now'), locale)}
              body={L(c(
                'التطبيق مش متاح للتسجيل لسه. دي الحاجات اللي بيشتغل عليها، ولو نشاطك من النوع ده وعايز تبدأ بيه كلمنا.',
                'The application is not open for sign-up yet. These are the pieces being built; if this is your business, talk to us about starting with it.'
              ), locale)}
            />
            <ul className="sector-highlights">
              {(L(app.planned, locale) || []).map((line) => (
                <li key={line}><Clock3 size={15} /> {line}</li>
              ))}
            </ul>
          </div>
        </section>
      )}

      {live && tiers.length > 0 && (
        <section className="section">
          <div className="container">
            <SectionIntro
              kicker={L(c('الخطط', 'Plans'), locale)}
              title={L(c('تبدأ مجاناً وتكمّل لما تكبر', 'Start free, grow when you need to'), locale)}
              body={planNote(catalog, locale)}
            />
            <div className="plan-grid">
              {tiers.map((tier) => (
                <article className="plan-card" key={tier.code}>
                  <header>
                    <h3>{tier.name}</h3>
                    <strong>{tier.price}</strong>
                  </header>
                  <ul>
                    {tier.items.map((line) => (<li key={line}><Check size={14} /> {line}</li>))}
                  </ul>
                </article>
              ))}
            </div>
          </div>
        </section>
      )}

      {live && (
        <section className="section section-alt">
          <div className="container">
            <SectionIntro
              kicker={L(c('بيتبني من وحدات', 'Built from modules'), locale)}
              title={L(c('كل وحدة وظيفة واحدة واضحة', 'Each module is one clear capability'), locale)}
            />
            <div className="feature-grid">
              {(app.modules || []).filter((key) => APPS[key]).map((key) => (
                <a className="feature-card" key={key} href={localizePath(`/modules/${key}`, locale, country)}>
                  <h3>{L(APPS[key].kicker, locale)}</h3>
                  <p>{L(APPS[key].description, locale)}</p>
                  <span className="sector-card-link">{L(c('اقرأ الوحدة', 'Read the module'), locale)} <ArrowRight size={14} /></span>
                </a>
              ))}
            </div>
          </div>
        </section>
      )}

      {live && app.faq && (
        <section className="section">
          <div className="container">
            <SectionIntro
              kicker={L(c('أسئلة متكررة', 'Questions'), locale)}
              title={L(c('قبل ما تسجّل', 'Before you sign up'), locale)}
            />
            <div className="detail-points">
              {app.faq.map((entry) => (
                <article key={L(entry.q, locale)}>
                  <h3>{L(entry.q, locale)}</h3>
                  <p>{L(entry.a, locale)}</p>
                </article>
              ))}
            </div>
          </div>
        </section>
      )}

      <section className="section section-alt">
        <div className="container">
          <div className="sector-cta">
            <Building2 size={20} />
            <div>
              <h3>{live ? L(app.cta, locale) : L(c('عايز تطبيق لنشاطك؟', 'Want an application for your business?'), locale)}</h3>
              <p>
                {live
                  ? L(c('التسجيل بياخد دقيقة: اسمك ورقمك وبريدك ونوع نشاطك. الحساب بيفتح على تطبيق الملابس جاهز للبيع.', 'Sign-up takes a minute: your name, phone, email and the kind of business. The account opens on the apparel application, ready to sell.'), locale)
                  : L(c('قولنا نوع نشاطك وهنبلّغك أول ما التطبيق يفتح للتسجيل.', 'Tell us your kind of business and we will let you know as soon as it opens.'), locale)}
              </p>
            </div>
            <a className="btn btn-primary" href={live ? SIGNUP_HREF(slug) : '/contact-sales'}>
              {live ? L(app.cta, locale) : L(c('كلمنا', 'Talk to us'), locale)} <ArrowRight size={15} />
            </a>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="container">
          <SectionIntro
            kicker={L(c('تطبيقات تانية', 'Other applications'), locale)}
            title={L(c('لكل نشاط تطبيقه', 'Every business has its own'), locale)}
          />
          <FeatureGrid locale={locale} items={others} />
        </div>
      </section>
    </>
  )
}
