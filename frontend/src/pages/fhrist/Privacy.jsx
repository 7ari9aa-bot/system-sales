import React from 'react'
import { LockKeyhole, BarChart3, Server, ShieldCheck } from 'lucide-react'
import { c, DetailHero, SectionIntro, DetailPoints, FeatureGrid } from '@/components/fihrist/Shared'

const dataPoints = [
  { title: c('بيانات الحساب والأمان', 'Account & security data'), body: c('الاسم، البريد المهني، الدور، الإعدادات، سجل الدخول والأحداث الأمنية، وأسرار التحقق بخطوتين مشفّرة.', 'Name, work email, role, settings, login and security events, and encrypted two-factor secrets.') },
  { title: c('بيانات عملاء المحل وطلباتهم', 'Shop customer & order data'), body: c('أسماء العملاء وأرقامهم وبريدهم وعناوين الشحن وطلباتهم ومدفوعاتهم وملاحظات الفريق عنهم.', 'Customer names, phone numbers, emails, shipping addresses, orders, payments, and team notes about them.') },
  { title: c('المحادثات والوسائط والصوت', 'Conversations, media & voice'), body: c('الرسائل والمرفقات والصور التي يرسلها العملاء والتسجيلات الصوتية ونصوصها المفرّغة وحالة التسليم.', 'Messages, attachments, customer-sent images, voice recordings and their transcripts, and delivery status.') },
  { title: c('زوار محادثة الموقع', 'Website-chat visitors'), body: c('رمز جلسة يُحفظ في متصفح الزائر، وبيانات التعريف التي يكتبها (الاسم/الهاتف/البريد)، ورسائله، وعنوان IP لمنع الإساءة.', 'A session token stored in the visitor browser, the intro details they type (name/phone/email), their messages, and IP address for abuse prevention.') },
  { title: c('بيانات الاستخدام', 'Usage data'), body: c('العمليات المنفذة داخل النظام وسجل التدقيق ومؤشرات الأداء.', 'Operations performed in the system, the audit log, and performance metrics.') },
  { title: c('تتبّع الزوار', 'Visitor tracking'), body: c('معرّف زائر عشوائي يُحفظ في متصفحك (localStorage) ومعرّف جلسة، ومسارات الصفحات التي تزورها على موقعنا ولوحة التحكم دون سلسلة الاستعلام، ونقراتك وأخطاء الصفحات ومؤشرات الأداء، ونوع المتصفح، وبصمة مملّحة لعنوان IP لا العنوان نفسه. تُحذف أرقام الهواتف والبريد من نصوص النقرات قبل الحفظ، وإذا أنشأت حسابًا يُربط معرّف الزائر بحساب محلك لقياس التسجيل. لا نستخدمه للإعلانات ولا نبيعه.', 'A random visitor ID stored in your browser (localStorage) and a session ID, the page paths you visit on our site and dashboard without the query string, your clicks, page errors and performance metrics, your browser type, and a salted hash of your IP address — never the address itself. Phone numbers and emails are scrubbed from click text before storage, and if you create an account the visitor ID is linked to your shop account to measure signup. We never use it for advertising and never sell it.') },
]

const processorPoints = [
  { title: c('قنوات المراسلة', 'Messaging channels'), body: c('Meta (واتساب/فيسبوك/إنستجرام) وTelegram لاستقبال وإرسال رسائل القنوات التي يربطها المحل.', 'Meta (WhatsApp/Facebook/Instagram) and Telegram to receive and send messages on channels the shop connects.') },
  { title: c('مزودو الذكاء الاصطناعي', 'AI providers'), body: c('مزودو نماذج اللغة والرؤية والصوت الذين يختارهم المحل أو المنصة لتشغيل المساعد والرد الآلي وتفريغ الصوت. تُحجب البيانات الحساسة قبل الإرسال وفق سياسة المحل.', 'Language, vision, and voice model providers chosen by the shop or platform to run the assistant, auto-replies, and transcription. Sensitive data is redacted before sending under the shop policy.') },
  { title: c('الاستضافة والتخزين والبريد', 'Hosting, storage & email'), body: c('مزودو الاستضافة وقاعدة البيانات وتخزين الملفات، وخدمة إرسال البريد لرسائل الحساب والتنبيهات.', 'Hosting, database, and file-storage providers, and an email delivery service for account and notification mail.') },
  { title: c('الدفع', 'Payments'), body: c('عند تفعيل اشتراكات مدفوعة، يعالج مزود دفع خارجي بيانات البطاقة؛ لا نحفظ أرقام البطاقات عندنا.', 'When paid subscriptions are enabled, an external payment provider processes card data; we do not store card numbers.') },
]

const retentionPoints = [
  { title: c('بيانات عابرة', 'Transient data'), body: c('حمولات الويبهوك الخام تُحذف بعد 30 يومًا افتراضيًا، والأحداث الأمنية وأحداث تتبّع الزوار بعد 90 يومًا، ورموز الجلسات المنتهية بعد 30 يومًا من انتهائها.', 'Raw webhook payloads are deleted after 30 days by default, security events and visitor-tracking events after 90 days, and expired session tokens 30 days after expiry.') },
  { title: c('بيانات المحل', 'Shop business data'), body: c('الرسائل والمرفقات والعملاء والطلبات تبقى ما دام حساب المحل قائمًا، أو حتى يضبط المحل مدة احتفاظ أقصر في إعدادات الخصوصية.', 'Messages, attachments, customers, and orders stay while the shop account exists, or until the shop sets a shorter retention period in privacy settings.') },
  { title: c('السجلات المالية', 'Financial records'), body: c('عند حذف عميل تُمحى هويته وبيانات تواصله، وتبقى مجاميع الطلبات والقيود المالية مجهّلة للمدة التي يفرضها القانون الضريبي.', 'When a customer is deleted their identity and contact data are erased; order totals and financial entries remain anonymised for the period tax law requires.') },
  { title: c('نسخ التصدير', 'Export copies'), body: c('ملفات تصدير بيانات المحل تُحذف بعد 30 يومًا من إنشائها، وروابط تحميل الوسائط تنتهي خلال 7 أيام.', 'Shop data export files are deleted 30 days after creation, and media download links expire within 7 days.') },
]

const usageFeatures = [
  { icon: Server, title: c('لتقديم الخدمة', 'To provide the service'), body: c('تشغيل الصندوق والمتابعة والسياق وكل ما يراه فريقك.', 'Running the inbox, follow-up, context, and everything your team sees.') },
  { icon: BarChart3, title: c('للتحسين', 'To improve'), body: c('فهم ما يعمل وما لا يعمل في المنتج من بيانات الاستخدام ومؤشرات الأداء.', 'Understanding what works and what doesn\'t, from usage and performance data.') },
  { icon: ShieldCheck, title: c('لا للبيع', 'Never for sale'), body: c('لا نبيع بياناتك لأي طرف خارجي. ليست جزءًا من نموذجنا.', 'We never sell your data to any third party. It\'s not part of our model.') },
]

const rightsPoints = [
  { title: c('الوصول والتصدير', 'Access & export'), body: c('اطلب نسخة من بياناتك بصيغة قابلة للنقل (JSON / CSV)؛ قد تُحجب أسرار الأمان وبيانات أطراف أخرى.', 'Request a copy of your data in a portable format (JSON / CSV); security secrets and other people\'s data may be withheld.') },
  { title: c('التصحيح', 'Rectification'), body: c('اطلب تصحيح بيانات غير دقيقة تخصك.', 'Ask for inaccurate data about you to be corrected.') },
  { title: c('الحذف', 'Deletion'), body: c('احذف بياناتك الشخصية عند الطلب؛ تبقى السجلات المالية مجهّلة للمدة القانونية كما في قسم الاحتفاظ.', 'Delete your personal data on request; financial records remain anonymised for the legal period, as in the retention section.') },
]

const metaPoints = [
  { title: c('ما نقرؤه', 'What we read'), body: c('رسائل صفحتك وتعليقات منشوراتها وبيانات الملف العام للمرسل (الاسم ومعرّف التطبيق) بعد أن يربط التاجر صفحته بإذنه.', 'Your Page\'s messages, the comments on its posts and the sender\'s public profile data (name and app-scoped ID), after the merchant connects the Page with their consent.') },
  { title: c('ما نفعله به', 'What we do with it'), body: c('نعرضه لفريق التاجر في صندوق الوارد، ونتيح الرد والنشر والإعجاب من الصفحة نفسها. لا نبيعه ولا نستخدمه للإعلانات.', 'We show it to the merchant\'s team in the inbox and let them reply, post and like as the Page. We never sell it or use it for advertising.') },
  { title: c('الصلاحيات المطلوبة', 'Permissions we request'), body: c('pages_manage_metadata وpages_read_user_content وpages_manage_posts وpages_manage_engagement، وكلها على صفحة اختارها التاجر فقط.', 'pages_manage_metadata, pages_read_user_content, pages_manage_posts and pages_manage_engagement, all limited to a Page the merchant chose.') },
  { title: c('حذف بياناتك من فيسبوك', 'Deleting your Facebook data'), body: c('أزل التطبيق من إعدادات فيسبوك أو اتبع التعليمات في صفحة حذف البيانات.', 'Remove the app in your Facebook settings or follow the instructions on the data deletion page.'), href: '/data-deletion' },
]

export default function Privacy({ locale }) {
  return (
    <>
      <DetailHero
        locale={locale}
        kicker={c('الخصوصية', 'Privacy')}
        title={c('ما البيانات؟ لماذا؟ وكم تبقى؟', 'What data? Why? And for how long?')}
        body={c('ما نجمعه من بيانات، ولماذا، وحقوقك، بما فيها البيانات التي تصلنا عبر فيسبوك وإنستجرام.', 'What data we collect, why, and your rights, including the data that reaches us through Facebook and Instagram.')}
        icon={LockKeyhole}
        legal
      />
      <div className="container" style={{ paddingBottom: '8px' }}>
        <p style={{ fontSize: '12.5px', color: 'var(--ink-muted)' }}>
          {locale === 'ar' ? 'آخر تحديث: 25 ديسمبر 2026' : 'Last updated: 25 December 2026'}
        </p>
      </div>
      <section className="section">
        <div className="container">
          <SectionIntro
            kicker={tx(c('ما نجمعه', 'What we collect'), locale)}
            title={tx(c('أنواع البيانات التي نعالجها.', 'The data we process.'), locale)}
            body={tx(c('شفافية كاملة: ما نجمعه، ولماذا، وكم يبقى.', 'Full transparency: what we collect, why, and how long it stays.'), locale)}
          />
          <DetailPoints points={dataPoints} locale={locale} />
        </div>
      </section>
      <section className="section section-features">
        <div className="container">
          <SectionIntro
            kicker={tx(c('الاستخدام', 'How we use it'), locale)}
            title={tx(c('نستخدم بياناتك لخدمتك فقط.', 'We use your data only to serve you.'), locale)}
            body={tx(c('ثلاثة أغراض واضحة. لا غير.', 'Three clear purposes. Nothing else.'), locale)}
          />
          <FeatureGrid items={usageFeatures} locale={locale} />
        </div>
      </section>
      <section className="section">
        <div className="container">
          <SectionIntro
            kicker={tx(c('من يعالج البيانات معنا', 'Who processes data with us'), locale)}
            title={tx(c('مزودون نعتمد عليهم لتشغيل الخدمة.', 'Providers we rely on to run the service.'), locale)}
            body={tx(c('لا نبيع البيانات. هؤلاء المزودون يعالجونها فقط لتقديم الخدمة للمحل.', 'We never sell data. These providers process it only to deliver the service to the shop.'), locale)}
          />
          <DetailPoints points={processorPoints} locale={locale} />
        </div>
      </section>
      <section className="section section-features">
        <div className="container">
          <SectionIntro
            kicker={tx(c('الاحتفاظ', 'Retention'), locale)}
            title={tx(c('كم تبقى البيانات؟', 'How long data stays.'), locale)}
            body={tx(c('مدد افتراضية للبيانات العابرة، وضبط المحل لبياناته.', 'Default periods for transient data; the shop controls its own.'), locale)}
          />
          <DetailPoints points={retentionPoints} locale={locale} />
        </div>
      </section>
      <section className="section">
        <div className="container">
          <SectionIntro
            kicker={tx(c('حقوقك', 'Your rights'), locale)}
            title={tx(c('بياناتك تحت سيطرتك.', 'Your data, your control.'), locale)}
            body={tx(c('الوصول والتصدير والتصحيح والحذف.', 'Access, export, rectification, and deletion.'), locale)}
          />
          <DetailPoints points={rightsPoints} locale={locale} />
        </div>
      </section>
      <section className="section section-features">
        <div className="container">
          <SectionIntro
            kicker={tx(c('فيسبوك وإنستجرام', 'Facebook & Instagram'), locale)}
            title={tx(c('بيانات ميتا: ما نقرؤه ولماذا.', 'Meta data: what we read and why.'), locale)}
            body={tx(c('نصل إلى صفحتك فقط بعد موافقتك، وبأقل الصلاحيات اللازمة.', 'We reach your Page only after your consent, with the minimum permissions needed.'), locale)}
          />
          <DetailPoints points={metaPoints} locale={locale} />
          <p style={{ textAlign: 'center', marginTop: 24 }}><a href="/data-deletion">{tx(c('تعليمات حذف البيانات', 'Data deletion instructions'), locale)}</a></p>
        </div>
      </section>
    </>
  )
}

const tx = (copy, locale) => copy[locale]