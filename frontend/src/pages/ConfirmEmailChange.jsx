import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Loader2, MailCheck, ShieldAlert } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import { Button } from "@/components/ui/button";
import { publicApi } from "@/lib/api";
import { useI18n } from "@/lib/marketing-i18n";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

function tokenFromHash() {
  const raw = window.location.hash || "";
  const match = raw.match(/(?:^#|&)token=([^&]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

export default function ConfirmEmailChange() {
  const { locale } = useI18n();
  const [state, setState] = useState("working");
  const [applied, setApplied] = useState(false);

  useEffect(() => {
    const token = tokenFromHash();
    if (!token) {
      setState("invalid");
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const data = await publicApi("/auth/email-change/confirm", { body: { token } });
        if (cancelled) return;
        setApplied(data?.status === "applied");
        setState("done");
      } catch {
        if (!cancelled) setState("invalid");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <AuthLayout>
      <div className="mx-auto w-full max-w-md text-center">
        {state === "working" && (
          <>
            <Loader2 className="mx-auto mb-4 h-8 w-8 animate-spin text-muted-foreground" />
            <p className="text-sm text-muted-foreground">
              {tx(c("جارٍ تأكيد العنوان…", "Confirming the address…"), locale)}
            </p>
          </>
        )}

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
                      "بقي تأكيد العنوان الآخر. افتح الرسالة المرسلة إليه واضغط الرابط ليُطبَّق التغيير.",
                      "One address is still unconfirmed. Open the message sent to the other address and follow its link to apply the change.",
                    ),
                    locale,
                  )}
            </p>
            <Button asChild className="w-full">
              <Link to="/login">{tx(c("الانتقال إلى تسجيل الدخول", "Go to sign in"), locale)}</Link>
            </Button>
          </>
        )}

        {state === "invalid" && (
          <>
            <ShieldAlert className="mx-auto mb-4 h-8 w-8 text-destructive" />
            <h1 className="mb-2 text-xl font-semibold">
              {tx(c("الرابط غير صالح", "This link is not valid"), locale)}
            </h1>
            <p className="mb-6 text-sm leading-7 text-muted-foreground">
              {tx(
                c(
                  "انتهت صلاحية الرابط أو استُخدم من قبل. اطلب تغييرًا جديدًا من إعدادات الحساب.",
                  "The link expired or was already used. Start a new change from account settings.",
                ),
                locale,
              )}
            </p>
            <Button asChild variant="outline" className="w-full">
              <Link to="/login">{tx(c("العودة لتسجيل الدخول", "Back to sign in"), locale)}</Link>
            </Button>
          </>
        )}
      </div>
    </AuthLayout>
  );
}
