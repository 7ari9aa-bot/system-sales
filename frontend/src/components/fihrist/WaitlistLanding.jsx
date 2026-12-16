import React, { useState } from 'react';
import { CheckCircle2, Sparkles, Send } from 'lucide-react';
import { useCountry } from '@/lib/CountryContext';
import { publicApi } from '@/lib/api';
import Turnstile, { turnstileEnabled } from '@/components/Turnstile';

const SECTORS = {
  restaurant: {
    topic: 'waitlist_restaurant',
    nameAr: 'تطبيق المطاعم والكافيهات',
    nameEn: 'the Restaurants & Cafes app',
  },
  pharmacy: {
    topic: 'waitlist_pharmacy',
    nameAr: 'تطبيق الصيدليات',
    nameEn: 'the Pharmacies app',
  },
};

/**
 * Waitlist capture (deep-audit A43/A44). This form used to flip local
 * state and claim success while discarding the lead. It now POSTs to the
 * real durable intake (`POST /public/contact-leads`, kind=waitlist) and
 * only shows success after the server confirms the row exists; a failed
 * submit keeps the typed values with a plain error.
 *
 * Two flavours: a not-yet-live MARKET (AE/QA landing, no sector prop)
 * and a not-yet-live SECTOR app embedded on its detail page.
 */
export function WaitlistLanding({ sector = null, embedded = false }) {
  const { market, locale, country } = useCountry();
  const isAr = locale === 'ar';
  const sectorInfo = sector ? SECTORS[sector] : null;
  const [submitted, setSubmitted] = useState(false);
  const [reference, setReference] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [email, setEmail] = useState('');
  const [storeName, setStoreName] = useState('');
  const [phone, setPhone] = useState('');
  const [captchaToken, setCaptchaToken] = useState(null);
  const [captchaReset, setCaptchaReset] = useState(0);

  const heading = sectorInfo
    ? (isAr ? `سجّل اهتمامك بـ${sectorInfo.nameAr}` : `Register your interest in ${sectorInfo.nameEn}`)
    : (isAr ? `نحن نجهّز FIHRIST لسوق ${market.nameAr}` : `We are preparing FIHRIST for ${market.nameEn}`);
  const body = sectorInfo
    ? (isAr
        ? 'التطبيق ما يزال قيد التطوير وغير متاح للتسجيل. اترك بياناتك وسنرسل إليك دعوة فور افتتاحه.'
        : 'This app is still in development and not open for signup yet. Leave your details and we will invite you when it opens.')
    : (isAr
        ? `نعمل حالياً على إتاحة بوابات الدفع والتكاملات المحلية المخصصة لـ ${market.nameAr}. سجّل اهتمامك لتكون أول من يحصل على وصول مبكر وعرض إطلاق خاص.`
        : `We are currently integrating local payment gateways and carriers for ${market.nameEn}. Join our waitlist to be first in line with an exclusive launch offer.`);

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    const cleanEmail = email.trim();
    const cleanName = storeName.trim();
    const cleanPhone = phone.trim();
    if (!cleanName) {
      setError(isAr ? 'اكتب اسم المتجر أو العلامة التجارية.' : 'Enter your store or brand name.');
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setError(isAr ? 'أدخل بريدًا صحيحًا نقدر نرد عليه.' : 'Enter a valid email we can reply to.');
      return;
    }
    if (turnstileEnabled() && !captchaToken) {
      setError(isAr ? 'أكمل التحقق الأمني أولاً.' : 'Complete the security check first.');
      return;
    }
    setSending(true);
    try {
      const created = await publicApi('/public/contact-leads', {
        method: 'POST',
        body: {
          kind: 'waitlist',
          email: cleanEmail,
          name: cleanName,
          topic: sectorInfo ? sectorInfo.topic : 'waitlist_market',
          message: [
            sectorInfo ? `Waitlist: ${sector}` : `Waitlist market: ${String(country || '').toUpperCase()}`,
            cleanPhone ? `WhatsApp: ${market.phoneCode || ''} ${cleanPhone}`.trim() : null,
          ].filter(Boolean).join('\n'),
          locale,
          country: String(country || '').toUpperCase() || undefined,
          source_url: typeof window !== 'undefined' ? window.location.href : undefined,
          captcha_token: captchaToken || undefined,
        },
      });
      setReference(created?.id ? String(created.id).slice(0, 8) : '');
      setSubmitted(true);
    } catch (err) {
      setError(err?.code === 'rate_limit_exceeded'
        ? (isAr ? 'طلبات كثيرة جداً — حاول مرة أخرى بعد قليل.' : 'Too many requests — try again shortly.')
        : (isAr ? 'تعذر تسجيل اهتمامك. حاول مرة أخرى.' : 'Could not register your interest. Please try again.'));
      setCaptchaToken(null);
      setCaptchaReset((n) => n + 1);
    } finally {
      setSending(false);
    }
  }

  const Heading = embedded ? 'h2' : 'h1';
  const inputClass = 'w-full px-3 py-2 rounded-lg border border-border bg-background text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary/50';

  return (
    <div id="waitlist" className={embedded
      ? 'flex flex-col items-center justify-center px-4 py-16 text-center'
      : 'min-h-[70vh] flex flex-col items-center justify-center px-4 py-20 text-center'}>
      <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 text-xs text-amber-600 font-medium mb-6">
        <Sparkles size={14} />
        <span>
          {sectorInfo
            ? (isAr ? `قريباً • ${sectorInfo.nameAr}` : `Coming soon • ${sectorInfo.nameEn}`)
            : (isAr ? `قريباً في ${market.nameAr} ${market.flag}` : `Coming Soon to ${market.nameEn} ${market.flag}`)}
        </span>
      </div>

      <Heading className="text-3xl md:text-5xl font-bold tracking-tight mb-4 text-foreground">{heading}</Heading>
      <p className="max-w-xl text-muted-foreground text-sm md:text-base mb-10">{body}</p>

      {submitted ? (
        <div className="max-w-md w-full p-8 rounded-2xl border border-emerald-500/30 bg-emerald-500/5 text-center animate-in fade-in zoom-in-95">
          <CheckCircle2 size={40} className="text-emerald-500 mx-auto mb-3" />
          <h3 className="text-lg font-semibold text-foreground mb-1">
            {isAr ? 'تم تسجيلك بنجاح!' : 'You are on the waitlist!'}
          </h3>
          <p className="text-xs text-muted-foreground">
            {sectorInfo
              ? (isAr ? 'شكراً لاهتمامك. هنبعتلك دعوة على بريدك أول ما التطبيق يفتح.' : 'Thank you. We will email your invite as soon as the app opens.')
              : (isAr
                  ? `شكراً لاهتمامك. سنرسل لك إشعاراً ودعوة فور فتح التسجيل في ${market.nameAr}.`
                  : `Thank you for your interest. We will notify you as soon as early access opens in ${market.nameEn}.`)}
          </p>
          {reference && (
            <p className="text-xs text-muted-foreground mt-2">
              {isAr ? `رقم المرجع: ${reference}` : `Reference: ${reference}`}
            </p>
          )}
        </div>
      ) : (
        <form
          onSubmit={handleSubmit}
          className="max-w-md w-full p-6 sm:p-8 rounded-2xl border border-border bg-card shadow-lg text-start"
        >
          <div className="space-y-4">
            <div>
              <label htmlFor="waitlist-store" className="block text-xs font-medium text-foreground mb-1.5">
                {isAr ? 'اسم المتجر أو العلامة التجارية' : 'Store or Brand Name'}
              </label>
              <input
                id="waitlist-store"
                type="text"
                required
                autoComplete="organization"
                maxLength={255}
                value={storeName}
                onChange={(e) => setStoreName(e.target.value)}
                placeholder={isAr ? 'مثال: متجر الرياض' : 'e.g. Dubai Boutique'}
                className={inputClass}
              />
            </div>

            <div>
              <label htmlFor="waitlist-email" className="block text-xs font-medium text-foreground mb-1.5">
                {isAr ? 'البريد الإلكتروني' : 'Email Address'}
              </label>
              <input
                id="waitlist-email"
                type="email"
                required
                autoComplete="email"
                maxLength={254}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@store.com"
                className={inputClass}
              />
            </div>

            <div>
              <label htmlFor="waitlist-phone" className="block text-xs font-medium text-foreground mb-1.5">
                {isAr ? 'رقم الواتساب (اختياري)' : 'WhatsApp Number (optional)'}
              </label>
              <div className="flex gap-2">
                <span className="inline-flex items-center px-3 rounded-lg border border-border bg-muted text-xs text-muted-foreground font-mono">
                  {market.phoneCode}
                </span>
                <input
                  id="waitlist-phone"
                  type="tel"
                  autoComplete="tel-national"
                  maxLength={20}
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="50 123 4567"
                  className={`flex-1 ${inputClass}`}
                />
              </div>
            </div>

            <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="waitlist" />
            {turnstileEnabled() && !captchaToken && !sending && (
              <p className="text-xs text-muted-foreground">
                {isAr ? 'أكمل التحقق الأمني ليتفعّل زر التسجيل.' : 'Complete the security check to enable joining.'}
              </p>
            )}
            {error && <p role="alert" className="text-xs text-destructive">{error}</p>}

            <button
              type="submit"
              disabled={sending || (turnstileEnabled() && !captchaToken)}
              className="w-full py-2.5 px-4 rounded-lg font-medium text-sm hover:opacity-90 transition-opacity flex items-center justify-center gap-2 mt-4 disabled:opacity-60" style={{ background: "var(--teal, #4f6b5e)", color: "#fff" }}
            >
              <Send size={15} />
              <span>{sending ? (isAr ? 'جارٍ التسجيل…' : 'Joining…') : (isAr ? 'انضم لقائمة الانتظار' : 'Join Waitlist')}</span>
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
