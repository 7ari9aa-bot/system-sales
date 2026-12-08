import React from 'react'
import {
  Shirt, CheckCircle2, ArrowRight, Barcode, Boxes,
  Store, Truck, MessageCircle, Layers, HelpCircle
} from 'lucide-react'
import { c, tx, Reveal, SectionIntro } from '@/components/fihrist/Shared'

export default function ApparelAppPage({ locale }) {
  const isAr = locale === 'ar'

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

  const plans = [
    {
      name: c('المتجر والبراند الناشئ', 'Starter Store'),
      target: c('لمحل ملابس فردي أو براند أزياء ناشئ', 'For single apparel boutique or emerging fashion brand'),
      price: c('٤٩٩ ج.م / شهرياً', '499 EGP / mo'),
      features: [
        c('نقطة بيع كاشير ملابس (POS) واحدة', '1 Fashion POS cashier terminal'),
        c('مصفوفة المقاسات والألوان حتى 5,000 قطعة', 'Size & Color matrix up to 5,000 variants'),
        c('توليد وطباعة باركود المقاسات', 'Barcode label generator & printing'),
        c('إدارة الورديات وتقفيل الخزنة اليومي', 'Cashier shift & drawer reconciliation'),
        c('جرد المخزون وتنبيهات الأرصدة', 'Stocktake & low-stock alerts'),
      ],
      ctaText: c('ابدأ مع خطة المتجر', 'Start with Starter'),
      badge: null,
    },
    {
      name: c('النمو والفروع المتعددة', 'Growth Multi-Branch'),
      target: c('لسلاسل المحلات وبراندات الفاشن النشطة', 'For active fashion brands & multi-branch retailers'),
      price: c('٩٩٩ ج.م / شهرياً', '999 EGP / mo'),
      features: [
        c('كاشير غير محدود لعدة فروع ومخازن', 'Unlimited POS terminals across branches'),
        c('مصفوفة مقاسات وألوان غير محدودة', 'Unlimited styles, sizes & color variants'),
        c('تحويلات المخزون بين الفروع والمستودعات', 'Inter-branch stock transfers & balancing'),
        c('ربط قنوات البيع (واتساب، إنستجرام، فيسبوك)', 'Full social commerce (WhatsApp & Instagram)'),
        c('مساعد الذكاء الاصطناعي للرد على المقاسات والطلبات', 'AI sales agent for automated size availability'),
        c('أوامر الشراء ومتابعة حسابات الموردين', 'Purchase orders & supplier ledger tracking'),
      ],
      ctaText: c('اختيار خطة النمو (الأكثر طلباً)', 'Choose Growth (Popular)'),
      badge: c('الأكثر اختياراً', 'Most Popular'),
      featured: true,
    },
    {
      name: c('المؤسسات والمصانع', 'Enterprise & Chains'),
      target: c('لسلاسل متاجر الملابس الكبرى والمصانع', 'For large retail chains and garment manufacturers'),
      price: c('تواصل معنا للتعاقد', 'Custom Pricing'),
      features: [
        c('جميع مزايا خطة النمو لعدد لا نهائي من الفروع', 'All Growth features for unlimited locations'),
        c('إدارة طلبيات التصنيع وتوريدات الخامات', 'Manufacturing orders & raw fabric tracking'),
        c('تكامل مخصص مع أنظمة ERP والشحن والمستودعات', 'Custom API integration with 3PL & ERP'),
        c('لوحة تحكم إدارية مركزية ورقابة الصلاحيات', 'Centralized governance & granular permissions'),
        c('مدير حساب مخصص وتدريب شامل للفريق', 'Dedicated account manager & staff training'),
      ],
      ctaText: c('طلب عرض للمؤسسات', 'Contact Enterprise Sales'),
      badge: null,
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
            kicker={tx(c('الخطط المقترحة', 'Tailored Plans'), locale)}
            title={tx(c('خطط مرنة تناسب حجم متجر ملابسك', 'Plans Built for Your Store Stage'), locale)}
            body={tx(
              c(
                'اختر الخطة المناسبة الآن مع إمكانية الترقية أو التخصيص في أي وقت مع نمو فروعك ومبيعاتك.',
                'Choose the right plan today and upgrade seamlessly as your store and branch network expands.'
              ),
              locale
            )}
          />

          <div className="grid grid-cols-1 md:grid-cols-3 gap-8 mt-12">
            {plans.map((plan, i) => (
              <Reveal key={i}>
                <div className={`rounded-2xl border p-8 flex flex-col h-full bg-card relative ${
                  plan.featured ? 'border-primary shadow-xl ring-2 ring-primary/20' : 'border-border'
                }`}>
                  {plan.badge && (
                    <span className="absolute -top-3.5 right-6 px-3 py-1 rounded-full bg-primary text-primary-foreground text-xs font-bold shadow-sm">
                      {tx(plan.badge, locale)}
                    </span>
                  )}
                  <h3 className="text-xl font-bold text-foreground mb-1">
                    {tx(plan.name, locale)}
                  </h3>
                  <p className="text-xs text-muted-foreground mb-4">
                    {tx(plan.target, locale)}
                  </p>
                  <div className="text-2xl font-black text-foreground mb-6">
                    <bdi>{tx(plan.price, locale)}</bdi>
                  </div>

                  <ul className="space-y-3 mb-8 flex-1">
                    {plan.features.map((feat, j) => (
                      <li key={j} className="flex items-start gap-2.5 text-xs text-foreground/90">
                        <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
                        <span>{tx(feat, locale)}</span>
                      </li>
                    ))}
                  </ul>

                  <a
                    href="/register?sector=apparel"
                    className={`inline-flex items-center justify-center gap-2 w-full py-3 rounded-xl font-bold text-sm transition ${
                      plan.featured
                        ? 'bg-primary text-primary-foreground hover:opacity-90 shadow-sm'
                        : 'border border-border bg-background text-foreground hover:bg-accent'
                    }`}
                  >
                    <span>{tx(plan.ctaText, locale)}</span>
                    <ArrowRight className="w-4 h-4 rtl:rotate-180" />
                  </a>
                </div>
              </Reveal>
            ))}
          </div>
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
