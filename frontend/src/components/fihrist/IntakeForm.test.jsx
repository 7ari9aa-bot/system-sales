// @vitest-environment node
// Audit F7/F8: the contact-sales form used to discard every submission —
// onSubmit only did setSent(true) and the success screen admitted it was a
// preview. These tests pin the replacement: a real form that posts to the
// public intake endpoint, and a success state that only appears after the
// server confirms the lead.
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import IntakeForm from './IntakeForm'
import ContactSales from '@/pages/fhrist/ContactSales'
import Support from '@/pages/fhrist/Support'

const TOPICS = [
  { value: 'workflow', label: { ar: 'محادثات العملاء', en: 'Customer conversations' } },
]

const PROPS = {
  locale: 'ar',
  kind: 'contact_sales',
  topics: TOPICS,
  emailLabel: { ar: 'البريد المهني', en: 'Work email' },
  topicLabel: { ar: 'المسار', en: 'Path' },
  messageLabel: { ar: 'ملاحظة', en: 'Note' },
  messagePlaceholder: { ar: 'اكتب…', en: 'Write…' },
  submitLabel: { ar: 'أرسل الرسالة', en: 'Send message' },
  successTitle: { ar: 'وصلت رسالتك.', en: 'Your message is in.' },
  successBody: { ar: 'سيتواصل معك الفريق.', en: 'The team will reach out.' },
  againLabel: { ar: 'إرسال رسالة أخرى', en: 'Send another message' },
}

describe('IntakeForm', () => {
  it('renders a real form: email field, topic select, submit button', () => {
    const html = renderToStaticMarkup(<IntakeForm {...PROPS} />)
    expect(html).toContain('<form')
    expect(html).toContain('type="email"')
    expect(html).toContain('<select')
    expect(html).toContain('أرسل الرسالة')
  })

  it('posts to the public intake endpoint and shows success only after it confirms', () => {
    const src = readFileSync(new URL('./IntakeForm.jsx', import.meta.url), 'utf8')
    expect(src).toContain("publicApi('/public/contact-leads'")
    expect(src).toContain('setSent(true)')
    // The success state is set after the await, not in the submit handler's first line.
    const submit = src.slice(src.indexOf('handleSubmit'))
    expect(submit.indexOf('await publicApi')).toBeLessThan(submit.indexOf('setSent(true)'))
  })

  it('never presents the form as a preview', () => {
    const html = renderToStaticMarkup(<IntakeForm {...PROPS} />)
    expect(html).not.toMatch(/توضيحي|معاينة|preview/i)
  })
})

describe('contact pages', () => {
  it('ContactSales renders the intake form', () => {
    const html = renderToStaticMarkup(<ContactSales locale="ar" />)
    expect(html).toContain('<form')
    expect(html).toContain('type="email"')
    expect(html).not.toMatch(/معاينة النموذج|المحتوى المعروض توضيحي/)
  })

  it('the form asks for an optional name and requires the message', () => {
    const html = renderToStaticMarkup(<ContactSales locale="ar" />)
    // LOW-2: optional "الاسم" field (placeholder "اختياري") and a required
    // message textarea — the server already accepts name in the body.
    expect(html).toContain('الاسم')
    expect(html).toContain('اختياري')
    expect(html).toMatch(/<textarea[^>]*required/)
    // The waitlist topic exists (HIGH-1): the register page's not-live-sector
    // hint links here with ?topic=waitlist.
    expect(html).toContain('قائمة الانتظار')
  })

  it('Support renders the intake form and the support email', () => {
    const html = renderToStaticMarkup(<Support locale="ar" />)
    expect(html).toContain('<form')
    expect(html).toContain('mailto:support@fihrist.world')
    expect(html).toContain('support@fihrist.world')
  })
})
