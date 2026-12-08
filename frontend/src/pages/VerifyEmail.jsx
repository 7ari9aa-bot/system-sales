import React, { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Loader2, MailCheck, MailWarning } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import Turnstile, { turnstileEnabled } from "@/components/Turnstile";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authErrorText } from "@/lib/errorMessages";
import { resolveReturnTo } from "@/lib/authReturnTo";
import {
  VERIFICATION_CODE_LENGTH,
  classifyVerificationError,
  cooldownRemainingSeconds,
  isCompleteCode,
  resendVerificationCode,
  sanitiseCode,
  verifyEmailCode,
} from "@/lib/emailVerification";
import { useI18n } from "@/lib/marketing-i18n";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * Email verification by CODE (design §11, HAMED 2026-12-07): the magic LINK
 * is cancelled entirely. A 6-digit code is sent to the email; the user
 * types it here. No fragment, no auto-confirm, no token anywhere.
 *
 * Entry points: signup (Register sends the code and lands here with
 * ?sent=1), and the profile/security "verify your email" links
 * (?email=… — no code sent yet, so one is requested on arrival).
 * On success the owner goes to sign in; the returnTo they came with
 * survives (usually /setup, the post-signup checklist).
 */
export default function VerifyEmail() {
  const { locale } = useI18n();
  const [searchParams] = useSearchParams();
  const emailParam = searchParams.get("email") || "";
  const alreadySent = searchParams.get("sent") === "1";
  const returnTo = resolveReturnTo(searchParams.get("returnTo"));

  const [email, setEmail] = useState(emailParam);
  const [code, setCode] = useState("");
  const [state, setState] = useState("enter"); // enter | complete | expired | locked
  const [error, setError] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [lastSentAt, setLastSentAt] = useState(null);
  const [cooldown, setCooldown] = useState(0);
  const [resending, setResending] = useState(false);
  const [resendError, setResendError] = useState("");
  const [resendNotice, setResendNotice] = useState("");
  const [captchaToken, setCaptchaToken] = useState(null);
  const [captchaReset, setCaptchaReset] = useState(0);
  const sentOnce = useRef(false);

  // The cooldown countdown, ticking once a second while it runs.
  useEffect(() => {
    if (lastSentAt == null) return undefined;
    const tick = () => setCooldown(cooldownRemainingSeconds(lastSentAt));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [lastSentAt]);

  const sendCode = async (address) => {
    setResendError("");
    setResending(true);
    try {
      await resendVerificationCode({ email: address, captchaToken });
      setLastSentAt(Date.now());
      setResendNotice(tx(c("أرسلنا كوداً جديداً إلى بريدك.", "We sent a fresh code to your email."), locale));
      return true;
    } catch {
      setCaptchaToken(null); // a token is spent by the attempt that used it
      setCaptchaReset((n) => n + 1);
      setResendError(tx(c("تعذّر الإرسال الآن. حاول بعد قليل.", "Couldn't send right now. Try again shortly."), locale));
      return false;
    } finally {
      setResending(false);
    }
  };

  // First arrival: a code is already on its way from signup (?sent=1) or
  // nothing was sent yet (profile/security link) — request one, once.
  // Deliberately NOT a resend loop: a code already sent stays valid.
  useEffect(() => {
    if (sentOnce.current) return;
    sentOnce.current = true;
    if (alreadySent) {
      // The code left with the signup request; the cooldown starts now so
      // the button cannot be hammered while the first code is still fresh.
      setLastSentAt(Date.now());
      return;
    }
    if (emailParam) void sendCode(emailParam);
  }, []);

  const handleVerify = async (event) => {
    event.preventDefault();
    setError("");
    setVerifying(true);
    try {
      await verifyEmailCode({ email, code });
      setState("complete");
    } catch (err) {
      const kind = classifyVerificationError(err);
      if (kind === "expired") {
        setState("expired");
      } else if (kind === "locked") {
        setState("locked");
      } else if (kind === "wrong") {
        setError(tx(c("كود التأكيد غير صحيح. تأكد من الأرقام وحاول مرة أخرى.", "That code isn't right. Check the digits and try again."), locale));
      } else {
        setError(authErrorText(err, c("تعذّر التحقق الآن. حاول مرة أخرى.", "We couldn't verify right now. Please try again."), locale));
      }
    } finally {
      setVerifying(false);
    }
  };

  const handleResend = async (event) => {
    event.preventDefault();
    if (cooldown > 0 || resending) return;
    setState("enter");
    setError("");
    await sendCode(email);
  };

  const loginHref = returnTo === "/dashboard" ? "/login" : `/login?returnTo=${encodeURIComponent(returnTo)}`;

  return (
    <AuthLayout
      icon={state === "complete" ? MailCheck : MailWarning}
      title={tx(c("تأكيد البريد الإلكتروني", "Confirm your email"), locale)}
      subtitle={tx(
        c("أدخل الكود المكوّن من 6 أرقام الذي أرسلناه إلى بريدك. لو مش لاقيه، بص في الرسائل غير المرغوبة (Spam).", "Enter the 6-digit code we sent to your email. If you cannot find it, check Spam."),
        locale,
      )}
    >
      {state === "complete" ? (
        <div className="auth-note" role="status" aria-live="polite">
          <p className="text-[13.5px] leading-[1.8]">
            {tx(c("تم تأكيد بريدك. سجّل دخولك عشان تدخل تطبيقك وتكمّل تجهيز محلك.", "Your email is confirmed. Sign in to enter your app and finish setting up your shop."), locale)}
          </p>
          <Link to={loginHref} className="auth-link inline-flex mt-3">
            {tx(c("الانتقال لتسجيل الدخول", "Continue to sign in"), locale)}
          </Link>
        </div>
      ) : (
        <>
          {state === "expired" && (
            <div className="auth-error mb-4" role="alert" dir="auto">
              {tx(c("انتهت صلاحية كود التأكيد. اطلب كوداً جديداً.", "That code expired. Ask for a fresh one."), locale)}
            </div>
          )}
          {state === "locked" && (
            <div className="auth-error mb-4" role="alert" dir="auto">
              {tx(c("محاولات كثيرة بكود خاطئ. اطلب كوداً جديداً بعد قليل.", "Too many wrong attempts. Ask for a fresh code in a little while."), locale)}
            </div>
          )}
          <form onSubmit={handleVerify} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="verify-email" dir="auto">{tx(c("البريد الإلكتروني", "Email address"), locale)}</Label>
              <Input
                id="verify-email"
                type="email"
                name="verify-email"
                autoComplete="email"
                required
                maxLength={254}
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                className="auth-input"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="verification-code" dir="auto">{tx(c("كود التأكيد", "Verification code"), locale)}</Label>
              <Input
                id="verification-code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]{6}"
                maxLength={VERIFICATION_CODE_LENGTH}
                required
                autoFocus
                value={code}
                onChange={(event) => setCode(sanitiseCode(event.target.value))}
                className="auth-input tracking-[0.5em] text-center"
                dir="ltr"
                placeholder="••••••"
              />
              <p className="text-[11.5px] text-muted-foreground" dir="auto">
                {tx(c("الكود صالح 10 دقائق ويُستخدم مرة واحدة. لو غيّرت البريد فوق، اطلب كوداً جديداً للبريد الصحيح.", "The code is valid for 10 minutes and works once. If you changed the email above, request a fresh code for the right address."), locale)}
              </p>
            </div>
            {error && <div className="auth-error" role="alert" dir="auto">{error}</div>}
            <Button type="submit" className="auth-btn-primary w-full" disabled={verifying || !isCompleteCode(code)}>
              {verifying ? (
                <><Loader2 className="mr-2 h-4 w-4 animate-spin" />{tx(c("جارٍ التحقق...", "Verifying..."), locale)}</>
              ) : tx(c("تأكيد الكود", "Confirm code"), locale)}
            </Button>
          </form>

          <div className="mt-4 space-y-3">
            {resendNotice && <p className="text-[12.5px] text-muted-foreground" role="status" dir="auto">{resendNotice}</p>}
            {resendError && <div className="auth-error" role="alert" dir="auto">{resendError}</div>}
            <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="resend-verification" />
            <Button
              type="button"
              variant="outline"
              className="w-full"
              onClick={handleResend}
              disabled={resending || cooldown > 0 || (turnstileEnabled() && !captchaToken)}
            >
              {resending
                ? tx(c("جارٍ الإرسال...", "Sending..."), locale)
                : cooldown > 0
                  ? tx(c(`أرسل كوداً جديداً بعد ${cooldown} ثانية`, `Resend a new code in ${cooldown} seconds`), locale)
                  : tx(c("أرسل كوداً جديداً", "Resend a new code"), locale)}
            </Button>
          </div>
          <Link to="/login" className="auth-link inline-flex mt-4">
            {tx(c("رجوع لتسجيل الدخول", "Back to sign in"), locale)}
          </Link>
        </>
      )}
    </AuthLayout>
  );
}
