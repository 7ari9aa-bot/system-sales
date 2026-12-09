import React from 'react'
import { Clock, ArrowRight,
  LayoutGrid, ChefHat, QrCode, Bike, Calculator
} from 'lucide-react'
import { c, tx, Reveal, SectionIntro } from '@/components/fihrist/Shared'
import { WaitlistLanding } from '@/components/fihrist/WaitlistLanding'

export default function RestaurantsAppPage({ locale }) {
  const isAr = locale === 'ar'

  const features = [
    {
      icon: ChefHat,
      title: c('شاشات المطبخ الذكية (KDS)', 'Smart Kitchen Display System (KDS)'),
      desc: c(
        'وداعاً للتذاكر الورقية الضائعة. تظهر الطلبات لحظياً في المطبخ حسب محطات التحضير (المشاوي، البارد، المشروبات) مع حساب زمن التحضير.',
        'Eliminate paper tickets. Orders route dynamically to kitchen stations with real-time preparation timers and visual bump bars.'
      ),
    },
    {
      icon: LayoutGrid,
      title: c('مخطط الطاولات والجلسات التفاعلي', 'Interactive Table & Floor Management'),
      desc: c(
        'تصميم مخطط صالة المطعم بلمسات مرئية: طاولات محجوزة، طاولات شاغرة، فتح الحساب ونقل الضيوف، وتقسيم الشيك بكل سلاسة.',
        'Visual floor plan designer: occupied, reserved, and open tables. Seamless bill splitting, guest transfers, and table status updates.'
      ),
    },
    {
      icon: Calculator,
      title: c('حساب تكلفة الوجبات وتتبع الهدر (Recipe Costing)', 'Recipe Costing & Ingredients BOM'),
      desc: c(
        'ربط كل وجبة بمكوناتها الخام في المستودع. يتم خصم جرامات اللحم والجبن والصلصة آلياً مع كل طلب، مع كشف فوري للهدر والتفاوت.',
        'Link menu items to raw ingredients. Automatic inventory deduction per recipe gram, with real-time food cost and waste tracking.'
      ),
    },
    {
      icon: QrCode,
      title: c('المنيو الإلكتروني التفاعلي برمز QR', 'Contactless QR Digital Menu'),
      desc: c(
        'منيو سريع وأنيق يُفتح عبر كاميرا هاتف العميل بدون تحميل أي تطبيق. يدعم الطلب الذاتي من الطاولة والدفع الإلكتروني المباشر.',
        'Sleek mobile menu accessible via QR code without downloading apps. Supports direct self-ordering and digital contactless payment.'
      ),
    },
    {
      icon: Bike,
      title: c('إدارة وتوزيع طلبات الدليفري والتوصيل', 'Delivery Dispatcher & Integrations'),
      desc: c(
        'استقبال طلبات التوصيل الداخلي والربط المباشر مع تطبيقات وشركات التوصيل السريع في شاشة كاشير مركزية موحدة.',
        'Unified delivery dashboard routing internal couriers and aggregating orders from third-party delivery aggregators.'
      ),
    },
  ]

  return (
    <div className="restaurants-app-page" dir={isAr ? 'rtl' : 'ltr'}>
      {/* Hero Section */}
      <section className="section section-hero pt-16 pb-16 bg-gradient-to-b from-amber-500/5 via-background to-background">
        <div className="container max-w-4xl mx-auto px-4 text-center">
          <Reveal>
            <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-amber-500/10 text-amber-600 text-xs font-bold mb-6">
              <Clock className="w-4 h-4" />
              <span>{tx(c('قريباً • قيد التطوير المتقدم', 'Coming Soon • Under Active Development'), locale)}</span>
            </div>

            <h1 className="text-3xl sm:text-5xl font-extrabold tracking-tight text-foreground mb-6 leading-tight">
              {tx(
                c('تطبيق قطاع المطاعم والكافيهات.', 'The Dedicated Restaurant & Cafe Platform.'),
                locale
              )}
            </h1>

            <p className="text-base sm:text-lg text-muted-foreground max-w-2xl mx-auto leading-relaxed mb-8">
              {tx(
                c(
                  'حل برمجي متكامل لإدارة الصالات، شاشات المطابخ، تكلفة الخامات والهدر، وقنوات الطلب والتوصيل في تجربة كاشير سلسة وسريعة.',
                  'An all-in-one platform for dining room management, kitchen display systems, recipe costing, and delivery operations.'
                ),
                locale
              )}
            </p>

            <div className="flex flex-wrap items-center justify-center gap-4">
              <a
                href="#waitlist"
                className="inline-flex items-center justify-center gap-2 px-8 py-3.5 rounded-xl bg-amber-600 text-white font-bold text-base hover:bg-amber-700 transition shadow-md"
              >
                <span>{tx(c('التسجيل المبكر والانضمام لقائمة الانتظار', 'Join Early Access Waitlist'), locale)}</span>
                <ArrowRight className="w-5 h-5 rtl:rotate-180" />
              </a>

              <a
                href="/apps"
                className="inline-flex items-center justify-center gap-2 px-6 py-3.5 rounded-xl border border-border bg-card text-foreground font-medium text-sm hover:bg-accent transition"
              >
                <span>{tx(c('العودة لكافة التطبيقات', 'View All Applications'), locale)}</span>
              </a>
            </div>
          </Reveal>
        </div>
      </section>

      {/* Planned Features */}
      <section className="section py-16">
        <div className="container max-w-5xl mx-auto px-4">
          <SectionIntro
            kicker={tx(c('ما نعمل عليه حالياً', 'What We Are Building'), locale)}
            title={tx(c('مميزات مصممة لضغط تشغيل المطاعم', 'Built for High-Paced Restaurant Demands'), locale)}
            body={tx(
              c(
                'نعمل حالياً بالتعاون مع نخبة من أصحاب المطابخ والكافيهات لاختبار أدق تفاصيل منظومة المطاعم قبل إطلاقها.',
                'Currently in advanced testing with selected restaurateurs and cafe owners to ensure flawless floor execution.'
              ),
              locale
            )}
          />

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-12">
            {features.map((feat, i) => {
              const Icon = feat.icon
              return (
                <Reveal key={i} className="p-6 rounded-2xl border border-border bg-card shadow-sm">
                  <div className="w-12 h-12 rounded-xl bg-amber-500/10 text-amber-600 flex items-center justify-center mb-4">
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
      <WaitlistLanding sector="restaurant" embedded />
    </div>
  )
}
