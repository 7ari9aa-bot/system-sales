import React, { useState } from 'react'
import { Check, ArrowRight } from 'lucide-react'
import { c, tx } from '@/components/fihrist/Shared'
import { publicApi } from '@/lib/api'
import Turnstile, { turnstileEnabled } from '@/components/Turnstile'

/**
 * The one public intake form, shared by ContactSales (kind=contact_sales)
 * and Support (kind=support).
 *
 * Before this, ContactSales' onSubmit only did `setSent(true)` and the
 * success screen admitted nothing was sent — every lead was discarded
 * (audit F7). Now the submit POSTs to `POST /public/contact-leads` and the
 * success screen only appears after the server confirms the row exists;
 * a failed submit keeps the form (and its text) on screen with the error.
 * Turnstile runs when the site key is configured, exactly like register.
 */
export default function IntakeForm({
  locale,
  kind,
  topics,
  emailLabel,
  topicLabel,
  messageLabel,
  messagePlaceholder,
  submitLabel,
  successTitle,
  successBody,
  againLabel,
  initialTopic,
}) {
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [topic, setTopic] = useState(
    topics.some((t) => t.value === initialTopic) ? initialTopic : topics[0]?.value || '',
  )
  const [message, setMessage] = useState('')
  const [sent, setSent] = useState(false)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [captchaToken, setCaptchaToken] = useState(null)
  const [captchaReset, setCaptchaReset] = useState(0)

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    // Round-2 BLOCK-2 (main): validate the work email client-side with an
    // Arabic message before posting — the browser's native message is not
    // the Arabic one, and a bad email must fail here, not after a round
    // trip. The shared form carries this now that ContactSales delegates
    // its form here; the message and pattern are main's, kept verbatim.
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError(tx(c('أدخل بريدًا مهنيًا صحيحًا، مثل name@company.com.', 'Enter a valid work email, e.g. name@company.com.'), locale))
      return
    }
    if (turnstileEnabled() && !captchaToken) {
      setError(tx(c('أكمل التحقق الأمني أولاً.', 'Complete the security check first.'), locale))
      return
    }
    setSending(true)
    try {
      // publicApi: the unauthenticated client (no bearer, timeout + a real
      // error object) — the same one login/register use.
      await publicApi('/public/contact-leads', {
        method: 'POST',
        body: {
          kind,
          email,
          name: name.trim() || undefined,
          topic,
          message,
          locale,
          source_url: typeof window !== 'undefined' ? window.location.href : undefined,
          captcha_token: captchaToken || undefined,
        },
      })
      setSent(true)
    } catch (e) {
      // LOW-1: the server answers in English (or with a raw code); the form
      // only ever shows a translated message from this known set, never a
      // raw server string. Anything unknown falls back to the generic one.
      const known = e?.code && KNOWN_ERRORS[e.code]
      setError(known ? tx(known, locale) : tx(c('تعذر إرسال الرسالة. حاول مرة أخرى.', 'Could not send your message. Please try again.'), locale))
      setCaptchaReset((n) => n + 1)
      setCaptchaToken(null)
    } finally {
      setSending(false)
    }
  }

  if (sent) {
    return (
      <div className="form-success">
        <span className="success-mark"><Check size={22} /></span>
        <span className="kicker">{tx(c('تم الاستلام', 'Received'), locale)}</span>
        <h2>{tx(successTitle, locale)}</h2>
        <p>{tx(successBody, locale)}</p>
        <button className="btn btn-secondary" type="button" onClick={() => { setSent(false); setEmail(''); setName(''); setMessage(''); }}>{tx(againLabel, locale)}</button>
      </div>
    )
  }

  return (
    <form className="contact-form" onSubmit={handleSubmit}>
      <label>{tx(emailLabel, locale)}
        <input type="email" required placeholder="you@company.com" value={email} onChange={(event) => setEmail(event.target.value)} />
      </label>
      <label>{tx(c('الاسم', 'Name'), locale)}
        <input type="text" placeholder={tx(c('اختياري', 'Optional'), locale)} value={name} onChange={(event) => setName(event.target.value)} />
      </label>
      <label>{tx(topicLabel, locale)}
        <select value={topic} onChange={(event) => setTopic(event.target.value)}>
          {topics.map((t) => <option key={t.value} value={t.value}>{tx(t.label, locale)}</option>)}
        </select>
      </label>
      <label>{tx(messageLabel, locale)}
        <textarea rows={3} required placeholder={tx(messagePlaceholder, locale)} value={message} onChange={(event) => setMessage(event.target.value)} />
      </label>
      <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="contact-intake" />
      {error && <p role="alert" className="form-error">{error}</p>}
      <button className="btn btn-primary" type="submit" disabled={sending}>
        {sending ? tx(c('جارٍ الإرسال…', 'Sending…'), locale) : (<>{tx(submitLabel, locale)}<ArrowRight size={16} /></>)}
      </button>
    </form>
  )
}

// Server error codes the form translates; anything else shows the generic
// send failure (see handleSubmit). The codes are the backend error
// envelope's (CaptchaRequiredError → captcha_required, rate limit →
// rate_limit_exceeded).
const KNOWN_ERRORS = {
  captcha_required: c('أكمل التحقق الأمني أولاً.', 'Complete the security check first.'),
  rate_limit_exceeded: c('طلبات كثيرة جداً — حاول مرة أخرى بعد قليل.', 'Too many requests — try again shortly.'),
}
