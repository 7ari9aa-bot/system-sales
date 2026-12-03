import React, { useState } from "react";
import { Loader2, Mail } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";
import { authErrorText } from "@/lib/errorMessages";
import { useI18n } from "@/lib/marketing-i18n";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/** Changing the sign-in address: two links, one to each inbox, both required. */
export default function ChangeEmail() {
  const { locale } = useI18n();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [sentTo, setSentTo] = useState("");
  const [error, setError] = useState("");

  const submit = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await api("/auth/email-change/request", {
        method: "POST",
        body: { email: email.trim(), password },
      });
      setSentTo(email.trim());
      setPassword("");
    } catch (err) {
      setError(
        authErrorText(
          err,
          c("تعذّر بدء تغيير البريد الآن. حاول مرة أخرى بعد قليل.", "We couldn't start the change now."),
          locale,
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-xl">
      <h1 className="mb-1 text-xl font-semibold">
        {tx(c("تغيير بريد الحساب", "Change the account email"), locale)}
      </h1>
      <p className="mb-6 text-sm leading-7 text-muted-foreground">
        {tx(
          c(
            "نرسل رابطين: واحد إلى بريدك الحالي وواحد إلى البريد الجديد. لا يتغيّر شيء قبل تأكيد الاثنين، وبعد التغيير نُسجّل خروجك من كل الأجهزة.",
            "We send two links: one to the current address and one to the new one. Nothing changes until both are confirmed, and the change signs every device out.",
          ),
          locale,
        )}
      </p>

      {sentTo ? (
        <div className="rounded-lg border bg-muted/40 p-4 text-sm leading-7">
          {tx(
            c(
              `أرسلنا رابطين: إلى بريدك الحالي وإلى ${sentTo}. افتح الرسالتين وأكّد العنوانين ليُطبَّق التغيير.`,
              `We sent two links: to your current address and to ${sentTo}. Confirm both to apply the change.`,
            ),
            locale,
          )}
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="new-email">{tx(c("البريد الإلكتروني الجديد", "New email address"), locale)}</Label>
            <Input
              id="new-email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@example.com"
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="current-password">
              {tx(c("كلمة المرور الحالية", "Current password"), locale)}
            </Label>
            <Input
              id="current-password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              {tx(
                c(
                  "نطلب كلمة المرور لأن تغيير البريد يغيّر هوية الحساب.",
                  "We ask for the password because the address is the account's identity.",
                ),
                locale,
              )}
            </p>
          </div>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" disabled={loading} className="w-full">
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
            <span className="ms-2">{tx(c("أرسل رابطي التأكيد", "Send both links"), locale)}</span>
          </Button>
        </form>
      )}
    </div>
  );
}
