import React, { useEffect, useState } from 'react'
import {
  Shirt, CheckCircle2, ArrowRight, Barcode, Boxes,
  Store, Truck, MessageCircle, Layers, HelpCircle
} from 'lucide-react'
import { c, tx, Reveal, SectionIntro } from '@/components/fihrist/Shared'
import { useCountry } from '@/lib/CountryContext'
import {
  fetchPlanCatalogue, monthlyPrice, planLimitBullets, planNameFor,
  planPriceLabel, pricingUrl,
} from '@/lib/planCatalogue'

// Trust-prices (design elevation P1): the plans section renders ONLY the
// backend catalogue (GET /public/markets/{country} via fetchPlanCatalogue —
// the same source as the pricing page and the signup wizard). This page
// used to hardcode three invented apparel tiers with invented prices and
// limits that matched no sellable plan. There is no price fallback: while
// loading it shows a skeleton, on failure it says so with a retry, and in a
// waitlist market it shows no prices at all.
export default function ApparelAppPage({ locale }) {
  const isAr = locale === 'ar'
  const { country, isWaitlist } = useCountry()
  const [plans, setPlans] = useState(null)
  const [loadError, setLoadError] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    if (isWaitlist) return undefined
    let active = true
    setPlans(null)
    setLoadError(false)
    fetchPlanCatalogue(country)
      .then((catalogue) => { if (active) setPlans(catalogue) })
      .catch(() => { if (active) setLoadError(true) })
    return () => { active = false }
  }, [country, isWaitlist, reloadKey])

  const features = [
    {
      icon: Layers,
      title: c('مصفوفة المقاسات والألوان المتكاملة', 'Comprehensive Size & Color Matrix'),
      desc: c(
        'أنشئ الموديل مرة واحدة وحدد الألوان (أبيض، أسود، كحلي...) والمقاسات (S, M, L, XL, 38, 40...) ليقوم النظام بتوليد المقاسات والباركود والـ SKU لجميع التوليفات بضغطة زر واحدة.',
        'Create a style once, pick colors and sizes, and the system automatically generates all SKUs, unique barcodes, and variant rows instantaneously.'
      ),
    },
    {
      icon: Store,
      title: c('كاشير فاشن سريع مع منتقي المقاس', 'Rapid Fashion POS with Variant Picker'),
      desc: c(
        'واجهة كاشير لمسية مصممة للسرعة: اضغط على الموديل ليظهر منتقي المقاس واللون المتوفر، أو امسح الباركود مباشرة. يعمل دون اتصال بالإنترنت مع دعم طابعات الإيصالات وأدراج النقدية.',
        'Touch-optimized cashier: tap any garment style to open the intuitive Size-Color picker modal, or scan directly with USB/wireless barcode scanners. Runs fully offline.'
      ),
    },
    {
      icon: Barcode,
      title: c('مولد وطباعة ملصقات الباركود والتاج', 'Garment Hangtag & Barcode Printing'),
      desc: c(
        'طباعة ملصقات الباركود الحرارية وبطاقات الملابس (Tags) القياسية موضحة اسم الموديل، المقاس، اللون، السعر، وكود الـ EAN/Code128 المعتمد لقراءة فورية عند البيع.',
        'Generate and print thermal barcode labels and apparel hangtags displaying style name, size, color, price, and scannable barcode for seamless checkout.'
      ),
    },
    {
      icon: Boxes,
      title: c('أرصدة المخزون على مستوى كل مقاس ولون', 'Inventory Balances by Variant & Warehouse'),
      desc: c(
        'لن تتفاجأ بنفاد المقاسات الأكثر طلباً (مثل L أو XL). تتبع دقيق لأرصدة كل مقاس في كل فرع ومستودع، مع تنبيهات ذكية للمقاسات الناقصة وتقارير دورة المخزون.',
        'Never get caught off-guard by stockouts of fast-moving sizes (like L or XL). Precise stock tracking per variant per store, with automated restocking alerts.'
      ),
    },
    {
      icon: Truck,
      title: c('أوامر شراء وتوريدات بدلالة المقاسات', 'Apparel Purchase Orders & Receiving'),
      desc: c(
        'أوامر شراء للمصانع والموردين محددة بعدد الدست أو القطع لكل مقاس ولون. استلام الشحنة بضغطة زر وتحديث أرصدة المخزون وحساب تكلفة القطعة وهوامش الربح.',
        'Issue POs split by size/color ratios and dozens. One-click inbound goods receipt automatically updates stock balances and recalculates landed unit cost.'
      ),
    },
    {
      icon: MessageCircle,
      title: c('مبيعات المحادثات والذكاء الاصطناعي', 'Omnichannel Chat Commerce & AI'),
      desc: c(
        'اربط متجرك بواتساب وإنستجرام وفيسبوك. يستطيع مساعد المبيعات الذكي الرد على استفسار العميل: «هل لديكم هذا المقاس باللون الأسود في فرع المهندسين؟» وحجز القطعة وتأكيد الطلب فوراً.',
        'Connect WhatsApp and Instagram. The AI agent answers real-time stock questions ("Do you have black size L in our Downtown branch?") and confirms sales directly.'
      ),
    },
  ]

  const faqs = [
    {
      q: c('هل يدعم النظام بيع منتج واحد بعدة مقاسات وألوان مختلفة؟', 'Does the system support one product with multiple sizes and colors?'),
      a: c('نعم بالتأكيد! هذا هو صلب نظام قطاع الملابس في فهرست. يمكنك إنشاء موديل مثل «قميص كاجوال»، وتحديد الألوان والمقاسات، وسيتتبّع النظام رصيد وسعر وباركود كل مقاس ولون بشكل مستقل تماماً.', 'Yes, absolutely! This is the core foundation of our apparel solution. You can create a style and generate all size/color combinations with individual barcodes and stock quantities.'),
    },
    {
      q: c('هل يمكن استخدام طابعات الباركود الحرارية الحالية لدي؟', 'Can I use my existing thermal barcode printer?'),
      a: c('نعم، يدعم النظام جميع طابعات الباركود وطابعات الإيصالات الحرارية القياسية عبر USB أو الشبكة المحلية (LAN) أو البلوتوث، ويوفر قوالب جاهزة لمقاسات ملصقات الملابس الشائعة.', 'Yes, all standard thermal barcode and receipt printers (ESC/POS, TSPL, USB, LAN, Bluetooth) are supported out of the box with standard fashion tag presets.'),
    },
    {
      q: c('ماذا يحدث إذا انقطع الإنترنت في محل الملابس أثناء البيع؟', 'What happens if the internet disconnects during a sale?'),
      a: c('يعمل كاشير الملابس دون انقطاع بفضل معمارية Offline-First. تستمر عمليات البيع والمسح وطباعة الفواتير بشكل طبيعي، ويتم حفظها محلياً ومزامنتها تلقائياً بمجرد عودة الاتصال.', 'Sales continue seamlessly offline. The cashier scans, adds variants, and prints receipts offline, syncing securely once connection is restored.'),
    },
  ]

  return (
    <div className="apparel-app-page" dir={isAr ? 'rtl' : 'ltr'}>
      {/* Hero Section */}
      <section className="section section-hero pt-16 pb-16 bg-gradient-to-b from-blue-500/5 via-background to-background">
        <div className="container max-w-5xl mx-auto px-4 text-center">
          <Reveal>
            <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-blue-500/10 text-blue-600 text-xs font-bold mb-6">
              <Shirt className="w-4 h-4" />
              <span>{tx(c('تطبيق قطاع الملابس والأزياء والأحذية', 'Apparel, Fashion & Footwear Sector Solution'), locale)}</span>
            </div>

            <h1 className="text-3xl sm:text-5xl font-extrabold tracking-tight text-foreground mb-6 leading-tight">
              {tx(
                c('نظام التشغيل المتكامل لمتاجر وبراندات الملابس.', 'The Complete Operating System for Fashion Retail & Brands.'),
                locale
              )}
            </h1>

            <p className="text-base sm:text-lg text-muted-foreground max-w-3xl mx-auto leading-relaxed mb-8">
              {tx(
                c(
                  'ودّع تعقيدات المقاسات والألوان وأخطاء الجرد. نظام مصمم خصيصاً ليمنحك كاشير فاشن فائق السرعة، مصفوفة مقاسات ذكية، باركود فريد لكل قطعة، ومزامنة حية مع محادثات واتساب وإنستجرام.',
                  'Eliminate size/color chaos and stock discrepancies. Built specifically to deliver a lightning-fast fashion POS, intelligent variant matrix, unique barcode per size, and live chat commerce.'
                ),
                locale
              )}
            </p>

            <div className="flex flex-wrap items-center justify-center gap-4">
              <a
                href="/register?sector=apparel"
                className="inline-flex items-center justify-center gap-2.5 px-8 py-3.5 rounded-xl bg-primary text-primary-foreground font-bold text-base hover:opacity-90 transition shadow-md"
              >
                <span>{tx(c('اختيار تطبيق الملابس والبدء الآن', 'Select Apparel App & Start Free'), locale)}</span>
                <ArrowRight className="w-5 h-5 rtl:rotate-180" />
              </a>

              <a
                href="#features"
                className="inline-flex items-center justify-center gap-2 px-6 py-3.5 rounded-xl border border-border bg-card text-foreground font-medium text-sm hover:bg-accent transition"
              >
                <span>{tx(c('استعراض مميزات التطبيق', 'Explore Features'), locale)}</span>
              </a>
            </div>

            <p className="text-xs text-muted-foreground mt-4">
              {tx(c('تجربة فورية مجانية • لا تتطلب بطاقة بنكية • إعداد في دقائق', 'Instant Free Trial • No Credit Card Required • Setup in Minutes'), locale)}
            </p>
          </Reveal>
        </div>
      </section>

      {/* Main Features Grid */}
      <section id="features" className="section py-16">
        <div className="container max-w-6xl mx-auto px-4">
          <SectionIntro
            kicker={tx(c('المميزات المتخصصة', 'Specialized Capabilities'), locale)}
            title={tx(c('حلول حقيقية صُممت لطبيعة تجارة الملابس', 'Engineered for Real-World Apparel Retail'), locale)}
            body={tx(
              c(
                'كل شاشة وأداة تم ضبطها لتجعل البيع وإدارة المخزون والتوريد أسرع وأبسط لفريقك داخل المحل.',
                'Every screen and tool is fine-tuned to accelerate sales, inventory accuracy, and replenishment across your stores.'
              ),
              locale
            )}
          />

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 mt-12">
            {features.map((feat, i) => {
              const Icon = feat.icon
              return (
                <Reveal key={i} className="p-6 rounded-2xl border border-border bg-card shadow-sm hover:border-primary/40 transition">
                  <div className="w-12 h-12 rounded-xl bg-primary/10 text-primary flex items-center justify-center mb-4">
                    <Icon className="w-6 h-6" />
                  </div>
                  <h3 className="text-lg font-bold text-foreground mb-2">
                    {tx(feat.title, locale)}
                  </h3>
                  <p className="text-xs sm:text-sm text-muted-foreground leading-relaxed">
                    {tx(feat.desc, locale)}
                  </p>
                </Reveal>
              )
            })}
          </div>
        </div>
      </section>

      {/* Plans Section */}
      <section className="section py-16 bg-muted/30 border-y border-border">
        <div className="container max-w-6xl mx-auto px-4">
          <SectionIntro
            kicker={tx(c('الخطط والأسعار', 'Plans & Pricing'), locale)}
            title={tx(c('خطط مرنة تناسب حجم متجر ملابسك', 'Plans Built for Your Store Stage'), locale)}
            body={tx(
              c(
                'نفس خطط وأسعار صفحة الأسعار لسوقك، بلا أسعار خاصة مخترعة لتطبيق الملابس. اختر خطتك وطوّرها مع نمو فروعك ومبيعاتك.',
                'The same plans and prices as the pricing page for your market — no invented apparel-only prices. Choose your plan and upgrade as your store expands.'
              ),
              locale
            )}
          />

          {isWaitlist && (
            <div className="mt-12 rounded-2xl border border-border bg-card p-8 text-center" role="status">
              <p className="text-sm text-muted-foreground mb-6">
                {tx(c('الأسعار غير معروضة في سوقك بعد — انضم لقائمة الانتظار وسنعلمك عند الإطلاق.', 'Pricing is not shown in your market yet — join the waitlist and we will tell you at launch.'), locale)}
              </p>
              <a href={pricingUrl(country, locale)} className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-primary text-primary-foreground font-bold text-sm hover:opacity-90 transition">
                <span>{tx(c('انضم لقائمة الانتظار', 'Join the waitlist'), locale)}</span>
                <ArrowRight className="w-4 h-4 rtl:rotate-180" />
              </a>
            </div>
          )}

          {!isWaitlist && loadError && (
            <div className="mt-12 rounded-2xl border border-border bg-card p-8 text-center" role="alert">
              <p className="text-sm text-muted-foreground mb-6">
                {tx(c('تعذّر تحميل الأسعار الآن. حاول مرة أخرى، أو شوف صفحة الأسعار.', 'Prices could not be loaded right now. Try again, or see the pricing page.'), locale)}
              </p>
              <div className="flex flex-wrap items-center justify-center gap-3">
                <button type="button" onClick={() => setReloadKey((n) => n + 1)} className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl bg-primary text-primary-foreground font-bold text-sm hover:opacity-90 transition">
                  {tx(c('إعادة المحاولة', 'Retry'), locale)}
                </button>
                <a href={pricingUrl(country, locale)} className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl border border-border bg-background text-foreground font-bold text-sm hover:bg-accent transition">
                  {tx(c('صفحة الأسعار', 'Pricing page'), locale)}
                </a>
              </div>
            </div>
          )}

          {!isWaitlist && !loadError && !plans && (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8 mt-12" aria-busy="true">
              {[0, 1, 2].map((i) => (
                <div key={i} className="rounded-2xl border border-border bg-card p-8" aria-label={tx(c('جارٍ تحميل الأسعار…', 'Loading prices…'), locale)}>
                  <div className="text-xl font-bold text-foreground mb-1">…</div>
                  <div className="text-sm text-muted-foreground">{tx(c('جارٍ تحميل الأسعار…', 'Loading prices…'), locale)}</div>
                </div>
              ))}
            </div>
          )}

          {!isWaitlist && !loadError && plans && (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8 mt-12">
              {plans.map((plan) => {
                const featured = plan.code === 'pro'
                const description = isAr ? plan.description_ar : plan.description_en
                const bullets = planLimitBullets(plan.features, locale)
                const priceKnown = !plan.custom_price && monthlyPrice(plan) != null
                const href = plan.custom_price
                  ? '/contact-sales'
                  : priceKnown
                    ? `/register?country=${country}&plan=${plan.code}&billing=month&sector=apparel`
                    : pricingUrl(country, locale)
                return (
                  <Reveal key={plan.code}>
                    <div className={`rounded-2xl border p-8 flex flex-col h-full bg-card relative ${
                      featured ? 'border-primary shadow-xl ring-2 ring-primary/20' : 'border-border'
                    }`}>
                      <h3 className="text-xl font-bold text-foreground mb-1">
                        {planNameFor(plan, locale)}
                      </h3>
                      {description && (
                        <p className="text-xs text-muted-foreground mb-4">{description}</p>
                      )}
                      <div className="text-2xl font-black text-foreground mb-6">
                        <bdi>{planPriceLabel(plan, { locale, country })}</bdi>
                      </div>

                      {bullets.length > 0 && (
                        <ul className="space-y-3 mb-8 flex-1">
                          {bullets.map((feat, j) => (
                            <li key={j} className="flex items-start gap-2.5 text-xs text-foreground/90">
                              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
                              <span>{feat}</span>
                            </li>
                          ))}
                        </ul>
                      )}

                      <a
                        href={href}
                        className={`inline-flex items-center justify-center gap-2 w-full py-3 rounded-xl font-bold text-sm transition mt-auto ${
                          featured
                            ? 'bg-primary text-primary-foreground hover:opacity-90 shadow-sm'
                            : 'border border-border bg-background text-foreground hover:bg-accent'
                        }`}
                      >
                        <span>{tx(plan.custom_price ? c('تواصل مع المبيعات', 'Contact sales') : c('اختر هذه الخطة', 'Choose this plan'), locale)}</span>
                        <ArrowRight className="w-4 h-4 rtl:rotate-180" />
                      </a>
                    </div>
                  </Reveal>
                )
              })}
            </div>
          )}
        </div>
      </section>

      {/* FAQ Section */}
      <section className="section py-16">
        <div className="container max-w-4xl mx-auto px-4">
          <SectionIntro
            kicker={tx(c('الأسئلة الشائعة', 'FAQ'), locale)}
            title={tx(c('إجابات عن أسئلة تجار الملابس', 'Answers for Apparel Retailers'), locale)}
          />

          <div className="space-y-4 mt-10">
            {faqs.map((faq, i) => (
              <Reveal key={i} className="p-6 rounded-xl border border-border bg-card">
                <h4 className="font-bold text-base text-foreground mb-2 flex items-center gap-2">
                  <HelpCircle className="w-4 h-4 text-primary shrink-0" />
                  <span>{tx(faq.q, locale)}</span>
                </h4>
                <p className="text-xs sm:text-sm text-muted-foreground leading-relaxed pr-6">
                  {tx(faq.a, locale)}
                </p>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* Bottom CTA Banner */}
      <section className="section pb-20 pt-8">
        <div className="container max-w-4xl mx-auto px-4">
          <Reveal className="rounded-3xl bg-primary text-primary-foreground p-8 sm:p-12 text-center shadow-xl">
            <h2 className="text-2xl sm:text-4xl font-extrabold mb-4 leading-tight">
              {tx(c('جاهز لتنظيم وإطلاق مبيعات ملابسك اليوم؟', 'Ready to supercharge your fashion store today?'), locale)}
            </h2>
            <p className="text-sm sm:text-base text-primary-foreground/80 max-w-2xl mx-auto mb-8 leading-relaxed">
              {tx(
                c(
                  'انضم لمتاجر وبراندات الأزياء التي تريد نظامًا واحدًا للكاشير والمقاسات وإدارة الفروع.',
                  'Join fashion retailers and apparel brands looking for one system for rapid checkout, size matrices, and multi-branch inventory.'
                ),
                locale
              )}
            </p>
            <a
              href="/register?sector=apparel"
              className="inline-flex items-center justify-center gap-2 px-8 py-3.5 rounded-xl bg-white text-primary font-bold text-base hover:bg-white/90 transition shadow-lg"
            >
              <span>{tx(c('اختيار تطبيق الملابس وإنشاء الحساب', 'Select Apparel App & Register Now'), locale)}</span>
              <ArrowRight className="w-5 h-5 rtl:rotate-180" />
            </a>
          </Reveal>
        </div>
      </section>
    </div>
  )
}
