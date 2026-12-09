import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { KeyRound, Loader2, Lock, Eye, EyeOff } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { publicApi } from "@/lib/api";
import { useI18n } from "@/lib/marketing-i18n";
import { authErrorText } from "@/lib/errorMessages";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

export default function ResetPassword() {
  const { locale } = useI18n();
  const [token, setToken] = useState("");
  const [tokenRead, setTokenRead] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [complete, setComplete] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    // The API sends the credential in the URL fragment so it never reaches
    // server access logs or referrer headers. Remove it from browser history
    // as soon as the page reads it.
    const fragment = new URLSearchParams(window.location.hash.slice(1));
    setToken(fragment.get("token") || "");
    setTokenRead(true);
    if (window.location.hash) {
      window.history.replaceState(
        window.history.state,
        "",
        `${window.location.pathname}${window.location.search}`,
      );
    }
  }, []);

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");
    if (password.length < 12) {
      setError(tx(c("كلمة المرور لازم تكون 12 حرفاً على الأقل.", "Password must be at least 12 characters."), locale));
      return;
    }
    if (password !== confirmPassword) {
      setError(tx(c("كلمتا المرور غير متطابقتين.", "Passwords do not match."), locale));
      return;
    }
    setLoading(true);
    try {
      await publicApi("/auth/password-reset/confirm", {
        body: { token, password },
      });
      setComplete(true);
      setPassword("");
      setConfirmPassword("");
      setToken("");
    } catch (err) {
      // A weak-password refusal is NOT a dead link (A16): only token-shaped
      // failures say the link expired.
      const weak = err?.code === "weak_password" || /password/i.test(err?.message || "");
      const invalidLink = !weak && (err?.code === "validation_error" || err?.status === 400);
      const fallback = weak
        ? c("كلمة المرور ضعيفة — اختر كلمة أطول (12 حرفاً على الأقل) وحاول مرة أخرى.", "That password is too weak — choose a longer one (at least 12 characters) and try again.")
        : invalidLink
          ? c("الرابط غير صالح أو انتهت صلاحيته. اطلب رابطًا جديدًا.", "This reset link is invalid or expired. Request a new one.")
          : c("تعذّر تحديث كلمة المرور الآن. حاول مرة أخرى.", "We couldn't update your password. Please try again.");
      setError(
        authErrorText(err, { ar: tx(fallback, locale), en: fallback.en }, locale, {
          validation_error: tx(fallback, locale),
          weak_password: tx(fallback, locale),
        }),
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      icon={KeyRound}
      title={tx(c("كلمة مرور جديدة", "Choose a new password"), locale)}
      subtitle={tx(c("أنشئ كلمة مرور جديدة لحماية حسابك.", "Create a new password to secure your account."), locale)}
    >
      {error && <div className="auth-error" role="alert" dir="auto">{error}</div>}
      {complete ? (
        <div className="auth-note" role="status" aria-live="polite">
          <p className="text-[13.5px] leading-[1.8]">
            {tx(c("تم تحديث كلمة المرور. سجّل الدخول بكلمة المرور الجديدة.", "Your password has been updated. Sign in with your new password."), locale)}
          </p>
          <Link to="/login" className="auth-link inline-flex mt-3">
            {tx(c("الانتقال لتسجيل الدخول", "Continue to sign in"), locale)}
          </Link>
        </div>
      ) : !tokenRead ? (
        <div className="auth-note" role="status" aria-busy="true">
          <p className="text-[13.5px] leading-[1.8]">{tx(c("جارٍ قراءة رابط إعادة التعيين…", "Reading your reset link…"), locale)}</p>
        </div>
      ) : !token ? (
        <div className="auth-note">
          <p className="text-[13.5px] leading-[1.8]">
            {tx(c("رابط إعادة التعيين غير موجود أو انتهت صلاحيته.", "The reset link is missing or has expired."), locale)}
          </p>
          <Link to="/forgot-password" className="auth-link inline-flex mt-3">
            {tx(c("اطلب رابطًا جديدًا", "Request a new link"), locale)}
          </Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="new-password" dir="auto">{tx(c("كلمة المرور الجديدة", "New password"), locale)}</Label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input
                id="new-password"
                type={showPassword ? "text" : "password"}
                name="new-password"
                autoComplete="new-password"
                autoFocus
                required
                minLength={12}
                maxLength={128}
                aria-describedby="new-password-hint"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="auth-input pr-10"
              />
              <button type="button" onClick={() => setShowPassword((v) => !v)} aria-label={tx(showPassword ? c("إخفاء كلمة المرور", "Hide password") : c("إظهار كلمة المرور", "Show password"), locale)} aria-pressed={showPassword} className="absolute right-2 top-1/2 -translate-y-1/2 grid h-8 w-8 place-items-center rounded-md text-muted-foreground hover:text-foreground">
                {showPassword ? <EyeOff className="w-4 h-4" aria-hidden="true" /> : <Eye className="w-4 h-4" aria-hidden="true" />}
              </button>
            </div>
            <p id="new-password-hint" className="text-[11px] text-muted-foreground" dir="auto">{tx(c("12 حرفاً على الأقل", "At least 12 characters"), locale)}</p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="confirm-password" dir="auto">{tx(c("تأكيد كلمة المرور", "Confirm password"), locale)}</Label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input
                id="confirm-password"
                type="password"
                name="confirm-password"
                autoComplete="new-password"
                required
                minLength={12}
                maxLength={128}
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                className="auth-input"
              />
            </div>
          </div>
          <Button type="submit" className="auth-btn-primary w-full" disabled={loading}>
            {loading ? (
              <><Loader2 className="mr-2 h-4 w-4 animate-spin" />{tx(c("جارٍ الحفظ...", "Saving..."), locale)}</>
            ) : tx(c("حفظ كلمة المرور", "Save new password"), locale)}
          </Button>
        </form>
      )}
      {!complete && (
        <Link to="/login" className="auth-link inline-flex mt-4">
          {tx(c("رجوع لتسجيل الدخول", "Back to sign in"), locale)}
        </Link>
      )}
    </AuthLayout>
  );
}
