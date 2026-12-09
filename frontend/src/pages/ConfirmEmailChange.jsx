import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Loader2, MailCheck, ShieldAlert } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import CodeBoxes from "@/components/auth/CodeBoxes";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authErrorText } from "@/lib/errorMessages";
import {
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
 * Confirming an email change by CODE (design §11): BOTH inboxes prove the
 * move — a code to the new address and a code to the old one — and the swap
 * applies only when both are confirmed. This screen walks both sides: after
 * one side confirms it asks for the other side's address + code in place,
 * instead of dead-ending at "go to sign in" (deep-audit A24). The confirm
 * endpoint takes the inbox the code was sent to, which is also whose guess
 * budget the attempt counts against.
 */
export default function ConfirmEmailChange() {
  const { locale } = useI18n();
  const [searchParams] = useSearchParams();
  const initialEmail = searchParams.get("email") || "";
  // Which inbox this step confirms. Settings links here with the NEW address;
  // ?side=old serves someone starting from the old inbox's code.
  const [side, setSide] = useState(searchParams.get("side") === "old" ? "old" : "new");
  const [email, setEmail] = useState(initialEmail);
  const [confirmedSide, setConfirmedSide] = useState(null);

  const [code, setCode] = useState("");
  const [state, setState] = useState("enter"); // enter | done | expired | locked
  const [applied, setApplied] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  // Arriving from settings means a code was JUST sent: the resend cooldown
  // starts on arrival, not after the first spam click (A25).
  const [lastSentAt, setLastSentAt] = useState(() => (initialEmail ? Date.now() : null));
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
    if (state === "expired" || state === "locked") return;
    setError("");
    setConfirming(true);
    try {
      const data = await confirmEmailChangeCode({ code, email: email.trim() });
      if (data?.status === "applied") {
        setApplied(true);
        setState("done");
        return;
      }
      // One side confirmed (status "old" | "new"): walk to the other inbox
      // right here — the change cannot finish from a sign-in link.
      const doneSide = data?.status === "old" || data?.status === "new" ? data.status : side;
      setConfirmedSide(doneSide);
      setSide(doneSide === "new" ? "old" : "new");
      setEmail("");
      setCode("");
      setState("enter");
      setResendNotice("");
      setResendError("");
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
    if (cooldown > 0 || resending || !email.trim()) return;
    setResendError("");
    setResending(true);
    try {
      await resendEmailChangeCode({ email: email.trim() });
      setLastSentAt(Date.now());
      setState("enter");
      setError("");
      setCode("");
      setResendNotice(tx(c("أرسلنا أكواداً جديدة إلى العنوانين.", "We sent fresh codes to both addresses."), locale));
    } catch {
      setResendError(tx(c("تعذّر الإرسال الآن. حاول بعد قليل.", "Couldn't send right now. Try again shortly."), locale));
    } finally {
      setResending(false);
    }
  };

  const sideLabel =
    side === "new"
      ? c("البريد الجديد", "New email")
      : c("البريد الحالي (القديم)", "Current (old) email");

  return (
    <AuthLayout
      icon={state === "done" ? MailCheck : ShieldAlert}
      title={tx(
        state === "done"
          ? c("تأكيد تغيير البريد", "Email change confirmation")
          : side === "new"
            ? c("تأكيد البريد الجديد", "Confirm the new email")
            : c("تأكيد البريد الحالي", "Confirm your current email"),
        locale,
      )}
      subtitle={tx(
        c(
          "التغيير بيحتاج تأكيد العنوانين: كود للبريد الجديد وكود للبريد الحالي.",
          "The change needs both addresses confirmed: a code to the new email and a code to the current one.",
        ),
        locale,
      )}
    >
      <div className="w-full">
        {state === "done" ? (
          <div className="auth-note" role="status" aria-live="polite">
            <p className="text-[13.5px] leading-[1.8]" dir="auto">
              {applied
                ? tx(
                    c(
                      "تم تغيير بريد الحساب إلى العنوان الجديد، وسُجّل خروجك من كل الأجهزة. سجّل الدخول من جديد.",
                      "Your account email changed to the new address and every device was signed out. Please sign in again.",
                    ),
                    locale,
                  )
                : tx(c("تم تأكيد هذا العنوان.", "This address is confirmed."), locale)}
            </p>
            <Link to="/login" className="auth-link inline-flex mt-3">
              {tx(c("الانتقال إلى تسجيل الدخول", "Go to sign in"), locale)}
            </Link>
          </div>
        ) : (
          <>
            {confirmedSide && (
              <div className="auth-note mb-4" role="status" dir="auto">
                <p className="text-[13px] leading-[1.8]">
                  {confirmedSide === "new"
                    ? tx(
                        c("تم تأكيد البريد الجديد. دلوقتي أكّد بريدك الحالي بالكود اللي وصله عشان التغيير يتطبّق.", "The new email is confirmed. Now confirm your current email with the code sent to it to apply the change."),
                        locale,
                      )
                    : tx(
                        c("تم تأكيد بريدك الحالي. دلوقتي أكّد البريد الجديد بالكود اللي وصله عشان التغيير يتطبّق.", "Your current email is confirmed. Now confirm the new email with the code sent to it to apply the change."),
                        locale,
                      )}
                </p>
              </div>
            )}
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

            <form onSubmit={handleConfirm} className="space-y-[3px]">
              <div className="space-y-[3px]">
                <Label htmlFor="email-change-address" dir="auto">{tx(sideLabel, locale)}</Label>
                <Input
                  id="email-change-address"
                  type="email"
                  autoComplete="email"
                  required
                  maxLength={254}
                  value={email}
                  onChange={(event) => {
                    setEmail(event.target.value);
                    setCode("");
                    setState("enter");
                    setError("");
                  }}
                  className="auth-input auth-input--plain"
                  dir="ltr"
                  placeholder="name@example.com"
                />
              </div>
              <div className="space-y-[3px]">
                <Label dir="auto">{tx(c("كود التأكيد", "Verification code"), locale)}</Label>
                <CodeBoxes
                  value={code}
                  onChange={(next) => {
                    const clean = sanitiseCode(next);
                    setCode(clean);
                    if (isCompleteCode(clean) && state === "enter" && !confirming && email.trim()) {
                      setTimeout(() => document.getElementById("email-change-submit")?.click(), 0);
                    }
                  }}
                  locale={locale}
                  autoFocus
                  disabled={state === "expired" || state === "locked"}
                />
              </div>
              {error && <div className="auth-error" role="alert" dir="auto">{error}</div>}
              <Button
                id="email-change-submit"
                type="submit"
                className="auth-btn-primary w-full"
                disabled={confirming || !isCompleteCode(code) || !email.trim() || state === "expired" || state === "locked"}
              >
                {confirming ? (
                  <><Loader2 className="mr-2 h-4 w-4 animate-spin" />{tx(c("جارٍ التأكيد...", "Confirming..."), locale)}</>
                ) : tx(c("تأكيد الكود", "Confirm code"), locale)}
              </Button>
            </form>

            <div className="mt-4 space-y-[3px]">
              {resendNotice && <p className="text-[12.5px] text-muted-foreground" role="status" dir="auto">{resendNotice}</p>}
              {resendError && <div className="auth-error" role="alert" dir="auto">{resendError}</div>}
              <Button
                type="button"
                variant="outline"
                className="w-full"
                onClick={handleResend}
                disabled={resending || cooldown > 0 || !email.trim()}
              >
                {resending
                  ? tx(c("جارٍ الإرسال...", "Sending..."), locale)
                  : cooldown > 0
                    ? tx(c(`أرسل كوداً جديداً بعد ${cooldown} ثانية`, `Resend a new code in ${cooldown} seconds`), locale)
                    : !email.trim()
                      ? tx(c("اكتب البريد عشان نرسل كوداً جديداً", "Enter the email to resend a code"), locale)
                      : tx(c("أرسل كوداً جديداً", "Resend a new code"), locale)}
              </Button>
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
