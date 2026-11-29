import React from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowLeft, Lock } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { gateFor, screenGate } from "@/lib/appGate";
import { useAppShell } from "@/lib/appShell";
import { loadSettingsAccess } from "@/lib/settingsAccess";

/**
 * The wall between a shop and screens its application cannot open.
 *
 * The menu already hides what was not bought, so this is the other half: someone who types
 * `/cashier` on a plan without the till, or opens a link to a sector this release does not
 * ship, gets one sentence and one way forward instead of a page of empty tables. It renders
 * nothing at all when the server has no objection — including before the shell answers.
 */
export default function AppGate({ children }) {
  const { lang } = useI18n();
  const { shell } = useAppShell();
  const { pathname } = useLocation();
  // صلاحيات المستخدم نفسه: شاشة جوه وحدة مملوكة بس دوره مش بيدخلها بتقول السبب في جملة،
  // بدل جدول فاضي كل طلباته بترجع 403.
  const [codes, setCodes] = React.useState(null);
  React.useEffect(() => {
    let alive = true;
    loadSettingsAccess()
      .then((access) => { if (alive) setCodes(access?.permissions || null); })
      .catch(() => { if (alive) setCodes(null); });
    return () => { alive = false; };
  }, []);
  const gate = gateFor(shell, lang) || screenGate(shell, pathname, codes, lang);

  // /install is the way out of a "not installed" refusal. Walling it off would leave the
  // owner with the same dead end the gate used to be.
  if (!gate || pathname.startsWith("/install")) return children;

  const cta = gate.cta;
  const ctaLabel = cta?.label;

  return (
    <div className="mx-auto flex min-h-[70vh] w-full max-w-xl flex-col items-center justify-center px-6 text-center">
      <span className="grid h-14 w-14 place-items-center rounded-2xl border border-border bg-surface text-muted-foreground">
        <Lock className="h-6 w-6" />
      </span>
      <h1 className="mt-5 text-xl font-semibold text-foreground">{gate.title}</h1>
      <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{gate.body}</p>
      {gate.application && (
        <p className="mt-3 text-xs text-muted-foreground/80">{gate.application}</p>
      )}
      {cta && (
        <Link
          to={cta.to}
          className="mt-6 inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90"
        >
          {ctaLabel}
          <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
        </Link>
      )}
    </div>
  );
}
