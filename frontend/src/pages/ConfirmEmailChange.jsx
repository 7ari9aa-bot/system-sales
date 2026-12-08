import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Loader2, MailCheck, ShieldAlert } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authErrorText } from "@/lib/errorMessages";
import {
  VERIFICATION_CODE_LENGTH,
  classifyVerificationError,
  cooldownRemainingSeconds,
  isCompleteCode,
  confirmEmailChangeCode,
  resendEmailChangeCode,
  sanitiseCode,
} from "@/lib/emailVerification";
import { useI18n } from "@/lib/marketing-i18n";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * Confirming an email change by CODE (design §11): the change request
 * (from /settings/security) sends a 6-digit code to the NEW address; the
 * owner types it here. No link, no fragment, no token. The swap applies
 * when the server says so; the codes for the two sides of the change are
 * the backend's job, this screen confirms the new address.
 */
export default function ConfirmEmailChange() {
  const { locale } = useI18n();
  const [searchParams] = useSearchParams();
  const newEmail = searchParams.get("email") || "";

  const [code, setCode] = useState("");
  const [email, setEmail] = useState(newEmail);
  const [state, setState] = useState("enter"); // enter | done | expired | locked
  const [applied, setApplied] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [lastSentAt, setLastSentAt] = useState(null);
  const [cooldown, setCooldown] = useState(0);
  const [resending, setResending] = useState(false);
  const [resendError, setResendError] = useState("");
  const [resendNotice, setResendNotice] = useState("");

  useEffect(() => {
    if (lastSentAt == null) return undefined;
    const tick = () => setCooldown(cooldownRemainingSeconds(lastSentAt));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [lastSentAt]);

  const handleConfirm = async (event) => {
    event.preventDefault();
    setError("");
    setConfirming(true);
    try {
      const data = await confirmEmailChangeCode({ code, email });
      setApplied(data?.status === "applied");
      setState("done");
    } catch (err) {
      const kind = classifyVerificationError(err);
      if (kind === "expired") {
        setState("expired");
      } else if (kind === "locked") {
        setState("locked");
      } else if (kind === "wrong") {
        setError(tx(c("كود التأكيد غير صحيح. تأكد من الأرقام وحاول مرة أخرى.", "That code isn't right. Check the digits and try again."), locale));
      } else {
        setError(authErrorText(err, c("تعذّر التأكيد الآن. حاول مرة أخرى.", "We couldn't confirm right now. Please try again."), locale));
      }
    } finally {
      setConfirming(false);
    }
  };

  const handleResend = async (event) => {
    event.preventDefault();
    if (cooldown > 0 || resending || !newEmail) return;
    setResendError("");
    setResending(true);
    try {
      await resendEmailChangeCode({ email: newEmail });
      setLastSentAt(Date.now());
      setState("enter");
      setError("");
      setResendNotice(tx(c("أرسلنا كوداً جديداً إلى بريدك الجديد.", "We sent a fresh code to your new email."), locale));
    } catch {
      setResendError(tx(c("تعذّر الإرسال الآن. حاول بعد قليل.", "Couldn't send right now. Try again shortly."), locale));
    } finally {
      setResending(false);
    }
  };

  return (
    <AuthLayout>
      <div className="mx-auto w-full max-w-md text-center">
        {state === "done" && (
          <>
            <MailCheck className="mx-auto mb-4 h-8 w-8 text-emerald-600" />
            <h1 className="mb-2 text-xl font-semibold">
              {applied
                ? tx(c("تم تغيير بريد الحساب", "Your account email changed"), locale)
                : tx(c("تم تأكيد هذا العنوان", "This address is confirmed"), locale)}
            </h1>
            <p className="mb-6 text-sm leading-7 text-muted-foreground">
              {applied
                ? tx(
                    c(
                      "بريد الحساب أصبح العنوان الجديد، وسُجّل خروجك من كل الأجهزة. سجّل الدخول من جديد.",
                      "The account now uses the new address and every device was signed out. Please sign in again.",
                    ),
                    locale,
                  )
                : tx(
                    c(
                      "تم تأكيد العنوان الجديد. أكّد العنوان القديم أيضاً بالكود المرسل إليه ليُطبَّق التغيير.",
                      "The new address is confirmed. Confirm the old address too, with the code sent to it, to apply the change.",
                    ),
                    locale,
                  )}
            </p>
            <Button asChild className="w-full">
              <Link to="/login">{tx(c("الانتقال إلى تسجيل الدخول", "Go to sign in"), locale)}</Link>
            </Button>
          </>
        )}

        {state !== "done" && (
          <>
            <ShieldAlert className="mx-auto mb-4 h-8 w-8 text-muted-foreground" />
            <h1 className="mb-2 text-xl font-semibold">{tx(c("تأكيد البريد الجديد", "Confirm the new email"), locale)}</h1>
            <p className="mb-6 text-sm leading-7 text-muted-foreground" dir="auto">
              {newEmail ? (
                tx(c(`أرسلنا كوداً من 6 أرقام إلى ${newEmail} — أدخله أدناه.`, `We sent a 6-digit code to ${newEmail} — enter it below.`), locale)
              ) : (
                tx(c("أدخل الكود المكوّن من 6 أرقام الذي أرسلناه إلى بريدك الجديد.", "Enter the 6-digit code we sent to your new email."), locale)
              )}
            </p>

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

            <form onSubmit={handleConfirm} className="space-y-4 text-start">
              {!newEmail && (
                <div className="space-y-2">
                  <Label htmlFor="email-change-email" dir="auto">{tx(c("البريد الذي وصله الكود", "Email the code was sent to"), locale)}</Label>
                  <Input
                    id="email-change-email"
                    type="email"
                    autoComplete="email"
                    required
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    className="auth-input"
                    dir="ltr"
                  />
                </div>
              )}
              <div className="space-y-2">
                <Label htmlFor="email-change-code" dir="auto">{tx(c("كود التأكيد", "Verification code"), locale)}</Label>
                <Input
                  id="email-change-code"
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
              </div>
              {error && <div className="auth-error" role="alert" dir="auto">{error}</div>}
              <Button type="submit" className="auth-btn-primary w-full" disabled={confirming || !isCompleteCode(code) || !email.trim()}>
                {confirming ? (
                  <><Loader2 className="mr-2 h-4 w-4 animate-spin" />{tx(c("جارٍ التأكيد...", "Confirming..."), locale)}</>
                ) : tx(c("تأكيد الكود", "Confirm code"), locale)}
              </Button>
            </form>

            <div className="mt-4 space-y-3">
              {resendNotice && <p className="text-[12.5px] text-muted-foreground" role="status" dir="auto">{resendNotice}</p>}
              {resendError && <div className="auth-error" role="alert" dir="auto">{resendError}</div>}
              {newEmail && (
                <Button
                  type="button"
                  variant="outline"
                  className="w-full"
                  onClick={handleResend}
                  disabled={resending || cooldown > 0}
                >
                  {resending
                    ? tx(c("جارٍ الإرسال...", "Sending..."), locale)
                    : cooldown > 0
                      ? tx(c(`أرسل كوداً جديداً بعد ${cooldown} ثانية`, `Resend a new code in ${cooldown} seconds`), locale)
                      : tx(c("أرسل كوداً جديداً", "Resend a new code"), locale)}
                </Button>
              )}
              <Button asChild variant="outline" className="w-full">
                <Link to="/login">{tx(c("العودة لتسجيل الدخول", "Back to sign in"), locale)}</Link>
              </Button>
            </div>
          </>
        )}
      </div>
    </AuthLayout>
  );
}
