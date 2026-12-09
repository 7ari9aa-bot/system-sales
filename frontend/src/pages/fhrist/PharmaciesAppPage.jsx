import React from 'react'
import { Clock, ArrowRight,
  Barcode, Calendar, ShieldCheck, HeartHandshake, AlertTriangle
} from 'lucide-react'
import { c, tx, Reveal, SectionIntro } from '@/components/fihrist/Shared'
import { WaitlistLanding } from '@/components/fihrist/WaitlistLanding'

export default function PharmaciesAppPage({ locale }) {
  const isAr = locale === 'ar'

  const features = [
    {
      icon: Calendar,
      title: c('تتبع تواريخ الصلاحية والتشغيلات (Batch & Expiry)', 'Batch & Expiry Date Management'),
      desc: c(
        'رقابة صارمة على تاريخ انتهاء الصلاحية لكل دفعة واردة للصيدلية، مع تنبيهات مجدولة قبل شهور من الانتهاء لمنع الخسائر وتصريف الأدوية القريبة.',
        'Strict batch/lot tracking with proactive multi-tier expiry alerts (6, 3, 1 month) to eliminate medicine write-offs and ensure compliance.'
      ),
    },
    {
      icon: ShieldCheck,
      title: c('قاعدة بيانات الأدوية والبدائل الفعالة', 'Active Ingredient Drug Database'),
      desc: c(
        'البحث بالاسم التجاري أو المادة الفعالة لمعرفة البدائل الدوائية المتاحة في المخزون فورياً عند نقص أي دواء مطلوب من العميل.',
        'Instant search by commercial name or active pharmaceutical ingredient (API) to suggest available in-stock therapeutic equivalents.'
      ),
    },
    {
      icon: Barcode,
      title: c('كاشير صيدلي سريع يدعم باركود DataMatrix', 'Fast Pharmacy POS with 2D DataMatrix'),
      desc: c(
        'قراءة باركود الأدوية والـ 2D DataMatrix وتتبع العبوات والشرائط بكل سهولة ودقة، مع مطابقة فورية لأسعار الأدوية الرسمية.',
        'Instant scanning of 2D DataMatrix and GS1 serialized drug packages, with automated official price list synchronization.'
      ),
    },
    {
      icon: HeartHandshake,
      title: c('إدارة مطالبات التأمين الصحي', 'Health Insurance Claims Processing'),
      desc: c(
        'تسجيل نسب الخصم والتحمل لشركات التأمين المختلفة وإصدار فواتير المطالبات والتسويات بدقة وتوثيق كامل للأصناف المعتمدة.',
        'Automated co-payment calculations for multiple insurance providers with audit-ready batch claim reports.'
      ),
    },
    {
      icon: AlertTriangle,
      title: c('محرك ذكي لإدارة النواقص والطلبيات', 'Out-of-Stock Deficit Engine'),
      desc: c(
        'تسجيل طلبات العملاء غير المتوفرة وتوليد طلبيات توريد فورية لشركات التوزيع والمخازن فور وصول الصنف للحد الأدنى.',
        'Automated out-of-stock request logging and purchase recommendation generator based on customer demand.'
      ),
    },
  ]

  return (
    <div className="pharmacies-app-page" dir={isAr ? 'rtl' : 'ltr'}>
      {/* Hero Section */}
      <section className="section section-hero pt-16 pb-16 bg-gradient-to-b from-emerald-500/5 via-background to-background">
        <div className="container max-w-4xl mx-auto px-4 text-center">
          <Reveal>
            <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-emerald-500/10 text-emerald-600 text-xs font-bold mb-6">
              <Clock className="w-4 h-4" />
              <span>{tx(c('قريباً • قيد التطوير المتقدم', 'Coming Soon • Under Active Development'), locale)}</span>
            </div>

            <h1 className="text-3xl sm:text-5xl font-extrabold tracking-tight text-foreground mb-6 leading-tight">
              {tx(
                c('تطبيق قطاع الصيدليات والمستلزمات الطبية.', 'The Precision Healthcare & Pharmacy Platform.'),
                locale
              )}
            </h1>

            <p className="text-base sm:text-lg text-muted-foreground max-w-2xl mx-auto leading-relaxed mb-8">
              {tx(
                c(
                  'منظومة متكاملة تضمن دقة صرف الأدوية، تتبع الصلاحيات والتشغيلات، إدارة البدائل، وفوترة التأمين في تجربة عمل آمنة ومريحة.',
                  'A specialized ERP and POS ensuring dispensing accuracy, expiry/batch control, drug alternatives, and insurance claims.'
                ),
                locale
              )}
            </p>

            <div className="flex flex-wrap items-center justify-center gap-4">
              <a
                href="#waitlist"
                className="inline-flex items-center justify-center gap-2 px-8 py-3.5 rounded-xl bg-emerald-600 text-white font-bold text-base hover:bg-emerald-700 transition shadow-md"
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
            title={tx(c('حلول دقيقة تواكب متطلبات الصيدليات والرقابة الدوائية', 'Engineered for Healthcare Compliance & Precision'), locale)}
            body={tx(
              c(
                'نظام صيدلي مطوّر بالتعاون مع صيادلة ومراكز توزيع أدوية لضمان أعلى معايير الأمان وسرعة الخدمة.',
                'Developed in close consultation with pharmacists to meet the highest safety, regulatory, and dispensing standards.'
              ),
              locale
            )}
          />

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-12">
            {features.map((feat, i) => {
              const Icon = feat.icon
              return (
                <Reveal key={i} className="p-6 rounded-2xl border border-border bg-card shadow-sm">
                  <div className="w-12 h-12 rounded-xl bg-emerald-500/10 text-emerald-600 flex items-center justify-center mb-4">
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
      <WaitlistLanding sector="pharmacy" embedded />
    </div>
  )
}
