import React from 'react'
import { MessageCircle } from 'lucide-react'
import { c, tx, DetailHero } from '@/components/fihrist/Shared'
import IntakeForm from '@/components/fihrist/IntakeForm'

const TOPICS = [
  { value: 'workflow', label: c('محادثات العملاء والمنتجات', 'Customer conversations and products') },
  { value: 'context', label: c('الطلبات والمخزون', 'Orders and inventory') },
  { value: 'governance', label: c('رؤية الأداء والمتابعة', 'Performance insight and follow-up') },
  { value: 'waitlist', label: c('قائمة الانتظار — قطاع قادم', 'Waitlist — upcoming sector') },
]

// The topic the visitor was sent here for (?topic=waitlist from the register
// page's not-live-sector hint). Read off window.location, not the router:
// this page is also rendered without a Router in tests.
function topicFromUrl() {
  try {
    return new URLSearchParams(typeof window !== 'undefined' ? window.location.search : '').get('topic') || undefined
  } catch {
    return undefined
  }
}

export default function ContactSales({ locale }) {
  return (
    <>
      <DetailHero
        locale={locale}
        kicker={c('تواصل مع المبيعات', 'Contact sales')}
        title={c('اجعل الجلسة الأولى مفيدة.', 'Make the first conversation useful.')}
        body={c('اختر ما تريد مناقشته: محادثات العملاء والمنتجات، الطلبات والمخزون، أو متابعة الأداء.', 'Choose what you want to discuss: customer conversations and products, orders and inventory, or performance follow-up.')}
        icon={MessageCircle}
        ctaLabel={c('عرض خيارات التواصل', 'View contact options')}
        ctaHref="#form"
      />
      <section className="section contact-section" id="form">
        <div className="container contact-grid">
          <div>
            <span className="kicker">{tx(c('جلسة تعريفية', 'Introductory session'), locale)}</span>
            <h2>{tx(c('أخبرنا أين تتعطل الخطوة التالية.', 'Tell us where the next action gets stuck.'), locale)}</h2>
            <p>{tx(c('اختر المسار الأقرب لاحتياجك وأرسل رسالتك — تصل إلى فريق المبيعات مباشرة.', 'Choose the path closest to your needs and send your message — it reaches the sales team directly.'), locale)}</p>
          </div>
          <IntakeForm
            locale={locale}
            kind="contact_sales"
            topics={TOPICS}
            initialTopic={topicFromUrl()}
            emailLabel={c('البريد المهني', 'Work email')}
            topicLabel={c('المسار الأقرب', 'Closest path')}
            messageLabel={c('ملاحظة قصيرة', 'A short note')}
            messagePlaceholder={c('ما الذي تريد أن تراه في الجلسة؟', 'What should we cover?')}
            submitLabel={c('أرسل الرسالة', 'Send message')}
            successTitle={c('وصلت رسالتك.', 'Your message is in.')}
            successBody={c('سجلنا طلبك وسيتواصل معك فريق المبيعات على بريدك.', 'We recorded your request and the sales team will reach out to you by email.')}
            againLabel={c('إرسال رسالة أخرى', 'Send another message')}
          />
        </div>
      </section>

    </>
  )
}
