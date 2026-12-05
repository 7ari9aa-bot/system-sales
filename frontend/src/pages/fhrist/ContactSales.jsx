import React, { useState } from 'react'
import { MessageCircle, Check, ArrowRight } from 'lucide-react'
import { c, tx, DetailHero } from '@/components/fihrist/Shared'
import { useCountry } from '@/lib/CountryContext'

// The form posts to POST /api/v1/public/leads and shows a real confirmation
// only after the 201 comes back. It used to preventDefault() and show a
// fake "preview" success screen while discarding every lead (audit F7).
export default function ContactSales({ locale }) {
  const { country } = useCountry()
  const [email, setEmail] = useState('')
  const [focus, setFocus] = useState('workflow')
  const [note, setNote] = useState('')
  const [status, setStatus] = useState('idle')
  const [error, setError] = useState('')

  async function onSubmit(event) {
    event.preventDefault()
    if (status === 'sending') return
    setStatus('sending')
    setError('')
    try {
      const res = await fetch('/api/v1/public/leads', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, topic: focus, message: note || null, country_code: country }),
      })
      if (!res.ok) throw new Error(`leads ${res.status}`)
      setStatus('sent')
    } catch {
      setStatus('error')
      setError(tx(c('تعذّر إرسال رسالتك. حاول مرة أخرى.', 'Your message could not be sent. Please try again.'), locale))
    }
  }

  if (status === 'sent') {
    return (
      <>
        <DetailHero
          locale={locale}
          kicker={c('تواصل مع المبيعات', 'Contact sales')}
          title={c('وصلتنا رسالتك.', 'We received your message.')}
          body={c('سنرد عليك على بريدك المهني لمناقشة ما تحتاجه.', 'We will reply to your work email to discuss what you need.')}
          icon={MessageCircle}
          steps={[
            c('وصلتنا رسالتك', 'We received your message'),
            c('نراجع احتياجك', 'We review what you need'),
            c('نرد على بريدك', 'We reply to your email'),
          ]}
        />
        <section className="section contact-section" id="form">
          <div className="container form-success">
            <span className="success-mark"><Check size={22}/></span>
            <span className="kicker">{tx(c('تم الاستلام', 'Received'), locale)}</span>
            <h2>{tx(c('سنرد عليك على بريدك.', 'We will reply to your email.'), locale)}</h2>
            <p>{tx(c(`وصلتنا رسالتك وسنرد على ${email}.`, `We received your message and will reply to ${email}.`), locale)}</p>
            <button className="btn btn-secondary" onClick={() => { setStatus('idle'); setNote('') }}>{tx(c('إرسال رسالة أخرى', 'Send another message'), locale)}</button>
          </div>
        </section>

      </>
    )
  }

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
        steps={[
          c('اختر المسار', 'Pick a path'),
          c('اكتب بريدك وملاحظتك', 'Write your email and note'),
          c('أرسل الرسالة', 'Send the message'),
          c('نرد عليك', 'We reply to you'),
        ]}
      />
      <section className="section contact-section" id="form">
        <div className="container contact-grid">
          <div>
            <span className="kicker">{tx(c('جلسة تعريفية', 'Introductory session'), locale)}</span>
            <h2>{tx(c('أخبرنا أين تتعطل الخطوة التالية.', 'Tell us where the next action gets stuck.'), locale)}</h2>
            <p>{tx(c('اختر المسار الأقرب لاحتياجك وسنرد عليك على بريدك.', 'Choose the path closest to your needs and we will reply to your email.'), locale)}</p>
            <p>
              {tx(c('أو راسلنا مباشرة: ', 'Or write to us directly: '), locale)}
              <a href="mailto:support@fihrist.world">support@fihrist.world</a>
            </p>
          </div>
          <form className="contact-form" onSubmit={onSubmit}>
            <label>{tx(c('البريد المهني', 'Work email'), locale)}
              <input type="email" required placeholder="you@company.com" value={email} onChange={(event) => setEmail(event.target.value)} />
            </label>
            <label>{tx(c('المسار الأقرب', 'Closest path'), locale)}
              <select value={focus} onChange={(event) => setFocus(event.target.value)}>
                <option value="workflow">{tx(c('محادثات العملاء والمنتجات', 'Customer conversations and products'), locale)}</option>
                <option value="context">{tx(c('الطلبات والمخزون', 'Orders and inventory'), locale)}</option>
                <option value="governance">{tx(c('رؤية الأداء والمتابعة', 'Performance insight and follow-up'), locale)}</option>
              </select>
            </label>
            <label>{tx(c('ملاحظة قصيرة', 'A short note'), locale)}
              <textarea rows={3} placeholder={tx(c('ما الذي تريد أن تراه في الجلسة؟', 'What should we cover?'), locale)} value={note} onChange={(event) => setNote(event.target.value)} />
            </label>
            {status === 'error' && <p role="alert">{error}</p>}
            <button className="btn btn-primary" type="submit" disabled={status === 'sending'}>
              {status === 'sending'
                ? tx(c('جارٍ الإرسال…', 'Sending…'), locale)
                : tx(c('إرسال الرسالة', 'Send message'), locale)}
              <ArrowRight size={16}/>
            </button>
            <small>{tx(c('نرد على بريدك المهني.', 'We reply to your work email.'), locale)}</small>
          </form>
        </div>
      </section>

    </>
  )
}
