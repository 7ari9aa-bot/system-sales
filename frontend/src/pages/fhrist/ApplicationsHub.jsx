import React from 'react'
import {
  Shirt, UtensilsCrossed, Stethoscope, CheckCircle2, ArrowRight,
  Sparkles, Layers, Clock, Zap, Store
} from 'lucide-react'
import { c, tx, Reveal, SectionIntro } from '@/components/fihrist/Shared'

export default function ApplicationsHub({ locale }) {
  const isAr = locale === 'ar'

  const applications = [
    {
      id: 'apparel',
      sector: 'apparel',
      name: c('تطبيق قطاع الملابس والأزياء', 'Apparel & Fashion Retail System'),
      tagline: c('مصمم خصيصاً لمتاجر وبراندات الملابس، الأحذية، والأقمشة', 'Engineered specifically for apparel stores, fashion brands, and footwear'),
      badge: c('متاح الآن • الإصدار الأول', 'Live Now • Release v1.0'),
      badgeType: 'live',
      icon: Shirt,
      accent: '#2563EB',
      summary: c(
        'نظام تشغيل متكامل يحل أعقد مشاكل تجارة الملابس: مصفوفة المقاسات والألوان، كاشير سريع مع منتقي الموديل بلمسة واحدة، باركود فريد لكل مقاس، وإدارة المخزون متعدد الفروع مع ربط مباشر بواتساب وإنستجرام.',
        'An all-in-one operating platform solving the hardest apparel retail challenges: Size-Color matrix, rapid variant POS picker, unique barcode per size, multi-branch inventory, and native WhatsApp & Instagram integration.'
      ),
      highlights: [
        c('مصفوفة ذكية لجميع المقاسات والألوان للموديل الواحد', 'Smart Size & Color matrix per style with bulk generation'),
        c('كاشير ونقاط بيع تدعم الشاشات اللمسية والعمل دون اتصال', 'Touchscreen POS cashier with full offline support'),
        c('مولد وطباعة ملصقات الباركود بمقاسات الفاشن القياسية', 'Apparel tag & thermal barcode label generator'),
        c('جرد فوري للأرصدة وتنبيهات نفاد المقاسات الأكثر طلباً', 'Real-time stock balance tracking & size stockout alerts'),
        c('أوامر شراء وتوريد مجدولة بدلالة المقاسات والألوان', 'Purchasing orders split by size & color with auto receiving'),
        c('مساعد ذكاء اصطناعي يرد على استفسارات المقاسات وتأكيد الطلب', 'AI sales agent answering size availability on chat'),
      ],
      detailLink: '/apps/apparel',
      registerLink: '/register?sector=apparel',
      ctaText: c('اختيار تطبيق الملابس والبدء الآن', 'Select Apparel App & Start Free'),
    },
    {
      id: 'restaurants',
      sector: 'restaurants',
      name: c('تطبيق قطاع المطاعم والكافيهات', 'Restaurants & Cafes System'),
      tagline: c('حلول ذكية للمطابخ، صالات الطعام، والطلبات الخارجية والتوصيل', 'Intelligent solutions for dining rooms, kitchens (KDS), and delivery'),
      badge: c('قريباً • قيد التطوير المتقدم', 'Coming Soon • In Development'),
      badgeType: 'soon',
      icon: UtensilsCrossed,
      accent: '#D97706',
      summary: c(
        'منظومة كاشير وإدارة مطاعم متقدمة تدعم شاشات المطابخ KDS، إدارة الجلسات والطاولات، حساب تكلفة الوجبات الدقيقة وتتبع الهدر، وقائمة طعام إلكترونية تفاعلية مع ربط مباشر لمنصات التوصيل.',
        'Advanced restaurant POS and operational platform featuring Kitchen Display System (KDS), table management, recipe costing, waste tracking, dynamic QR menus, and aggregator integrations.'
      ),
      highlights: [
        c('شاشات المطبخ الذكية (KDS) لتنظيم خطوط الطهي والتحضير', 'Smart Kitchen Display System (KDS) for preparation stations'),
        c('إدارة المخطط التفاعلي للطاولات والصالات والجلسات', 'Interactive table layout & dining hall management'),
        c('تحديد مكونات الوجبات وحساب تكلفة الساندوتش/الطبق آلياً', 'Recipe BOM costing and raw ingredient auto deduction'),
        c('منيو رقمي برمز QR للطلب الذاتي من الطاولة', 'Contactless QR digital menu for self-ordering'),
        c('إدارة وتجميع طلبات التوصيل الداخلي والشركات الخارجية', 'Delivery order dispatcher & third-party aggregator routing'),
      ],
      detailLink: '/apps/restaurants',
      registerLink: '/register?sector=restaurants',
      ctaText: c('استعراض تفاصيل تطبيق المطاعم', 'Explore Restaurant Features'),
    },
    {
      id: 'pharmacies',
      sector: 'pharmacies',
      name: c('تطبيق قطاع الصيدليات والمستلزمات الطبية', 'Pharmacies & Healthcare System'),
      tagline: c('إدارة الأدوية، تواريخ الصلاحية، التشغيلات، ومطابقة الأنظمة الصحية', 'Pharmaceutical stock, batch/expiry controls, and health regulations'),
      badge: c('قريباً • قيد التطوير المتقدم', 'Coming Soon • In Development'),
      badgeType: 'soon',
      icon: Stethoscope,
      accent: '#059669',
      summary: c(
        'نظام صيدلي متكامل يراعي الدقة والامتثال: تتبع تاريخ الصلاحية ورقم التشغيلة (Batch Number)، تحذيرات انتهاء الصلاحية والتداخلات الدوائية، بدائل الأدوية، والفوترة الإلكترونية المتوافقة مع هيئات الدواء.',
        'Precision pharmaceutical ERP and POS: Lot and expiry date tracking, near-expiry automated alerts, drug alternatives database, insurance claim compliance, and electronic invoicing.'
      ),
      highlights: [
        c('تتبع تواريخ الصلاحية ورقم التشغيلة (Batch/Lot) آلياً', 'Strict Batch/Lot & expiration date lifecycle control'),
        c('قاعدة بيانات الأدوية مع اقتراح البدائل الدوائية الفعالة', 'Active ingredient drug database with generic substitutes'),
        c('تنبيهات فورية قبل انتهاء صلاحية الأدوية والمستحضرات', 'Proactive early-expiry alerts to prevent stock write-offs'),
        c('كاشير صيدلي سريع يدعم الباركود ثنائي الأبعاد (DataMatrix)', 'Fast POS supporting 2D DataMatrix and GS1 drug barcodes'),
        c('مطابقة كاملة لمتطلبات التأمين الصحي والفوترة الضريبية', 'Health insurance claims processing & tax compliance'),
      ],
      detailLink: '/apps/pharmacies',
      registerLink: '/register?sector=pharmacies',
      ctaText: c('استعراض تفاصيل تطبيق الصيدليات', 'Explore Pharmacy Features'),
    },
  ]

  return (
    <div className="apps-hub-page" dir={isAr ? 'rtl' : 'ltr'}>
      {/* Hero Section */}
      <section className="section section-hero pt-16 pb-12">
        <div className="container text-center max-w-4xl mx-auto px-4">
          <Reveal>
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-primary/10 text-primary text-xs font-semibold mb-6">
              <Sparkles className="w-3.5 h-3.5" />
              <span>{tx(c('تطبيقات القطاعات المتخصصة', 'Specialized Industry Applications'), locale)}</span>
            </div>
            <h1 className="text-3xl sm:text-5xl font-extrabold tracking-tight text-foreground mb-5 leading-tight">
              {tx(
                c('نظام تشغيل متخصص لكل نشاط تجاري.', 'An operating system crafted for each industry.'),
                locale
              )}
            </h1>
            <p className="text-base sm:text-lg text-muted-foreground max-w-2xl mx-auto leading-relaxed mb-8">
              {tx(
                c(
                  'لا داعي لاستخدام برامج عامة تجبرك على حلول ترقيعية. اختَر تطبيق قطاعك لتحصل على واجهات مخصصة، كاشير يفهم طبيعة منتجاتك، ومخزون يطابق تفاصيل مجالك.',
                  'No more one-size-fits-all generic software. Choose your specialized industry app with tailored workflows, industry-aware POS, and variant inventory designed for your exact trade.'
                ),
                locale
              )}
            </p>
          </Reveal>
        </div>
      </section>

      {/* Applications Cards Grid */}
      <section className="section pb-20">
        <div className="container max-w-6xl mx-auto px-4">
          <div className="grid grid-cols-1 gap-8">
            {applications.map((app) => {
              const Icon = app.icon
              const isLive = app.badgeType === 'live'
              return (
                <Reveal key={app.id}>
                  <div className={`rounded-2xl border transition-all duration-200 overflow-hidden ${
                    isLive ? 'border-primary/40 bg-card shadow-lg ring-1 ring-primary/20' : 'border-border/60 bg-card/60'
                  }`}>
                    <div className="p-6 sm:p-10">
                      <div className="flex flex-wrap items-center justify-between gap-4 mb-5">
                        <div className="flex items-center gap-3.5">
                          <div
                            className="w-12 h-12 rounded-xl flex items-center justify-center text-white shrink-0 shadow-sm"
                            style={{ backgroundColor: app.accent }}
                          >
                            <Icon className="w-6 h-6" />
                          </div>
                          <div>
                            <h2 className="text-xl sm:text-2xl font-bold text-foreground">
                              {tx(app.name, locale)}
                            </h2>
                            <p className="text-xs sm:text-sm text-muted-foreground mt-0.5">
                              {tx(app.tagline, locale)}
                            </p>
                          </div>
                        </div>

                        <span className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold ${
                          isLive ? 'bg-emerald-500/10 text-emerald-600 border border-emerald-500/20' : 'bg-amber-500/10 text-amber-600 border border-amber-500/20'
                        }`}>
                          <span className={`w-2 h-2 rounded-full ${isLive ? 'bg-emerald-500 animate-pulse' : 'bg-amber-500'}`} />
                          {tx(app.badge, locale)}
                        </span>
                      </div>

                      <p className="text-sm sm:text-base text-foreground/80 leading-relaxed mb-6">
                        {tx(app.summary, locale)}
                      </p>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-8">
                        {app.highlights.map((h, i) => (
                          <div key={i} className="flex items-start gap-2.5 text-xs sm:text-sm text-foreground/90">
                            <CheckCircle2 className="w-4 h-4 text-primary shrink-0 mt-0.5" />
                            <span>{tx(h, locale)}</span>
                          </div>
                        ))}
                      </div>

                      <div className="flex flex-wrap items-center gap-3 pt-4 border-t border-border/50">
                        {isLive ? (
                          <>
                            <a
                              href={app.registerLink}
                              className="inline-flex items-center justify-center gap-2 px-6 py-2.5 rounded-lg bg-primary text-primary-foreground font-semibold text-sm hover:opacity-90 transition shadow-sm"
                            >
                              <span>{tx(app.ctaText, locale)}</span>
                              <ArrowRight className="w-4 h-4 rtl:rotate-180" />
                            </a>
                            <a
                              href={app.detailLink}
                              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg border border-border bg-background text-foreground font-medium text-sm hover:bg-accent transition"
                            >
                              <span>{tx(c('استكشف جميع المزايا والخطط', 'Explore All Features & Plans'), locale)}</span>
                            </a>
                          </>
                        ) : (
                          <>
                            <a
                              href={app.detailLink}
                              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-muted text-foreground font-semibold text-sm hover:bg-muted/80 transition"
                            >
                              <span>{tx(app.ctaText, locale)}</span>
                              <ArrowRight className="w-4 h-4 rtl:rotate-180" />
                            </a>
                            <a
                              href={`/contact-sales?topic=${app.id}`}
                              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg border border-border text-muted-foreground font-medium text-sm hover:text-foreground transition"
                            >
                              <Clock className="w-4 h-4" />
                              <span>{tx(c('طلب إشعار فور الإطلاق', 'Get Notified on Launch'), locale)}</span>
                            </a>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                </Reveal>
              )
            })}
          </div>
        </div>
      </section>

      {/* Why Specialized Apps Section */}
      <section className="section bg-muted/30 py-16 border-t border-border">
        <div className="container max-w-5xl mx-auto px-4">
          <SectionIntro
            kicker={tx(c('الميزة التنافسية', 'Competitive Advantage'), locale)}
            title={tx(c('لماذا صُمم لكل قطاع تطبيقه الخاص؟', 'Why Dedicated Applications Per Industry?'), locale)}
            body={tx(
              c(
                'الأنظمة العامة تفترض أن بيع الملابس مثل بيع السندوتشات أو بيع الدواء. في فهرست، بنينا واجهات متخصصة ومصطلحات تحاكي نشاطك بدقة.',
                'Generic POS systems treat apparel like burgers or medicine. FIHRIST provides deep vertical specialization with zero friction.'
              ),
              locale
            )}
          />

          <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mt-10">
            <Reveal className="p-6 rounded-xl border border-border bg-card">
              <div className="w-10 h-10 rounded-lg bg-blue-500/10 text-blue-600 flex items-center justify-center mb-4">
                <Layers className="w-5 h-5" />
              </div>
              <h3 className="font-bold text-base mb-2">{tx(c('منطق أعمال متخصص', 'Tailored Business Logic'), locale)}</h3>
              <p className="text-xs text-muted-foreground leading-relaxed">
                {tx(c('مصفوفة مقاسات حقيقية، أو دورات KDS للمطاعم، أو أرقام تشغيلات للصيدليات، دون الحاجة لحقول إضافية غير مهيأة.', 'True variant matrices, kitchen display workflows, or batch traceability out of the box without clumsy workarounds.'), locale)}
              </p>
            </Reveal>

            <Reveal className="p-6 rounded-xl border border-border bg-card">
              <div className="w-10 h-10 rounded-lg bg-emerald-500/10 text-emerald-600 flex items-center justify-center mb-4">
                <Zap className="w-5 h-5" />
              </div>
              <h3 className="font-bold text-base mb-2">{tx(c('سرعة كاشير فائقة', 'Blazing-Fast Checkout'), locale)}</h3>
              <p className="text-xs text-muted-foreground leading-relaxed">
                {tx(c('الكاشير مصمم حسب طريقة اختيار المنتج، سواء بالباركود أو لمس الموديل أو منتقي المقاس، مع العمل دون اتصال بالإنترنت.', 'Checkouts tuned for rapid selection: barcode scanning, size picker modal, and guaranteed offline-first operation.'), locale)}
              </p>
            </Reveal>

            <Reveal className="p-6 rounded-xl border border-border bg-card">
              <div className="w-10 h-10 rounded-lg bg-amber-500/10 text-amber-600 flex items-center justify-center mb-4">
                <Store className="w-5 h-5" />
              </div>
              <h3 className="font-bold text-base mb-2">{tx(c('داشبورد مخصص لنشاطك', 'Industry-Aware Dashboard'), locale)}</h3>
              <p className="text-xs text-muted-foreground leading-relaxed">
                {tx(c('بمجرد التسجيل واختيار قطاعك، تتهيأ لوحة التحكم بالإعدادات والمقاييس والتقارير التي تهم مجالك بالتحديد.', 'Your account automatically activates the dashboards, settings, and metrics relevant to your chosen industry.'), locale)}
              </p>
            </Reveal>
          </div>
        </div>
      </section>
    </div>
  )
}
