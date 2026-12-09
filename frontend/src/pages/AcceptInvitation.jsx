import React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuthLocale } from "@/lib/authLocale";
import { UserPlus, Lock, UserRound, Loader2 } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import { api } from "@/lib/api";
import { authErrorText } from "@/lib/errorMessages";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const copy = {
  ar: {
    title: "قبول دعوة مساحة العمل",
    subtitle: "أكمل بياناتك للانضمام إلى مساحة العمل.",
    name: "الاسم الكامل",
    nameHint: "يُستخدم الاسم عند إنشاء حساب جديد؛ بيانات الحساب الموجود لا تتغير.",
    password: "كلمة المرور",
    passwordHint: "تُستخدم كلمة المرور عند إنشاء حساب جديد؛ كلمة مرور الحساب الموجود لا تتغير.",
    submit: "قبول الدعوة",
    working: "جارٍ قبول الدعوة…",
    invalid: "رابط الدعوة غير مكتمل أو منتهي الصلاحية.",
    used: "تم استخدام هذه الدعوة بالفعل أو انتهت صلاحيتها. اطلب دعوة جديدة.",
    success: "تم قبول الدعوة. يمكنك تسجيل الدخول الآن.",
    login: "تسجيل الدخول",
  },
  en: {
    title: "Accept workspace invitation",
    subtitle: "Complete your details to join the workspace.",
    name: "Full name",
    nameHint: "Used when creating a new account; an existing account’s details are unchanged.",
    password: "Password",
    passwordHint: "Used when creating a new account; an existing account’s password is unchanged.",
    submit: "Accept invitation",
    working: "Accepting invitation…",
    invalid: "The invitation link is incomplete or expired.",
    used: "This invitation was already used or has expired. Ask for a new one.",
    success: "Invitation accepted. You can log in now.",
    login: "Log in",
  },
};

export default function AcceptInvitation() {
  const [params] = useSearchParams();
  // The emailed link carries the token in the FRAGMENT (#token=…) so it
  // never reaches server logs; copied links used ?token=. Accept both, then
  // strip it from the address bar/history either way (deep-audit A17).
  const [token] = React.useState(() => {
    const fromHash = new URLSearchParams(window.location.hash.slice(1)).get("token");
    return fromHash || params.get("token") || "";
  });
  React.useEffect(() => {
    if (window.location.hash || params.get("token")) {
      window.history.replaceState(window.history.state, "", window.location.pathname);
    }
  }, [params]);
  const locale = useAuthLocale();
  const [preview, setPreview] = React.useState(null);
  const [previewFailed, setPreviewFailed] = React.useState(false);
  React.useEffect(() => {
    if (!token) return undefined;
    let alive = true;
    api("/invitations/preview", { method: "POST", body: { token } })
      .then((data) => alive && setPreview(data))
      .catch(() => alive && setPreviewFailed(true));
    return () => { alive = false; };
  }, [token]);
  const [fullName, setFullName] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [error, setError] = React.useState("");
  const [accepted, setAccepted] = React.useState(false);
  const [loading, setLoading] = React.useState(false);
  const tx = copy[locale];

  async function submit(event) {
    event.preventDefault();
    if (!fullName.trim()) {
      setError(locale === "ar" ? "اكتب اسمك الكامل." : "Enter your full name.");
      return;
    }
    if (password.length < 12) {
      setError(locale === "ar" ? "كلمة المرور لازم تكون 12 حرفاً على الأقل." : "Password must be at least 12 characters.");
      return;
    }
    setError("");
    setLoading(true);
    try {
      await api("/invitations/accept", {
        method: "POST",
        body: { token, password, full_name: fullName.trim() },
      });
      setAccepted(true);
      setPassword("");
    } catch (err) {
      setError(
        authErrorText(
          err,
          { ar: tx.invalid, en: tx.invalid },
          locale,
          { not_found: tx.invalid, conflict: tx.used },
        ),
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      icon={UserPlus}
      title={tx.title}
      subtitle={tx.subtitle}
      footer={null}
    >
      {!token || previewFailed ? (
        <div className="auth-error" role="alert">{tx.invalid}</div>
      ) : accepted ? (
        <div className="space-y-[3px]">
          <div className="rounded-lg border border-success/30 bg-success/10 px-4 py-3 text-[13px] text-foreground" role="status">{tx.success}</div>
          <Link to="/login" className="auth-btn-primary flex items-center justify-center">{tx.login}</Link>
        </div>
      ) : (
        <>
          {preview ? (
            <div className="mb-4 rounded-lg border border-border bg-muted/50 px-4 py-3 text-[13px] leading-relaxed" role="status" dir="auto">
              {locale === "ar"
                ? `${preview.inviter_name ? `دعاك ${preview.inviter_name} ` : "وصلتك دعوة "}للانضمام إلى ${preview.workspace_name}${preview.role_code ? ` بدور ${preview.role_code}` : ""} — الدعوة موجهة إلى ${preview.email}.`
                : `${preview.inviter_name ? `${preview.inviter_name} invited you ` : "You were invited "}to join ${preview.workspace_name}${preview.role_code ? ` as ${preview.role_code}` : ""} — this invitation is for ${preview.email}.`}
            </div>
          ) : (
            <p className="mb-4 text-[12.5px] text-muted-foreground" role="status" dir="auto">
              {locale === "ar" ? "جارٍ تحميل تفاصيل الدعوة…" : "Loading invitation details…"}
            </p>
          )}
          {error && <div className="auth-error" role="alert">{error}</div>}
          <form onSubmit={submit} className="space-y-[3px]">
            <div className="space-y-[3px]">
              <Label htmlFor="invite-name">{tx.name}</Label>
              <div className="relative">
                <UserRound className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" aria-hidden="true" />
                <Input id="invite-name" autoComplete="name" required minLength={1} value={fullName} onChange={(event) => setFullName(event.target.value)} className="auth-input" />
              </div>
              <p className="text-[11px] text-muted-foreground">{tx.nameHint}</p>
            </div>
            <div className="space-y-[3px]">
              <Label htmlFor="invite-password">{tx.password}</Label>
              <div className="relative">
                <Lock className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" aria-hidden="true" />
                <Input id="invite-password" type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={password} onChange={(event) => setPassword(event.target.value)} className="auth-input" />
              </div>
              <p className="text-[11px] text-muted-foreground">{locale === "ar" ? "12 حرفاً على الأقل. " : "At least 12 characters. "}{tx.passwordHint}</p>
            </div>
            <Button type="submit" className="auth-btn-primary w-full" disabled={loading}>
              {loading ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" />{tx.working}</> : tx.submit}
            </Button>
          </form>
        </>
      )}
    </AuthLayout>
  );
}
