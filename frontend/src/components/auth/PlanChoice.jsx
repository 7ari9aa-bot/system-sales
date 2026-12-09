import React, { useRef } from "react";
import { CheckCircle2 } from "lucide-react";
import {
  PLAN_CODES,
  TRIAL_DAYS,
  planDisplayName,
  planEnglishName,
  planLimitBullets,
  planPriceLabel,
  pricingUrl,
} from "@/lib/planCatalogue";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * Signup plan step (UX-pass Part 1, finding 4). Big-platform pattern
 * (Shopify/Square/Salla/Zid): every card answers "what do I pay, what do
 * I get, how long is the trial" before the owner commits — price per
 * month, key limits, who it fits, trial length, one highlighted
 * recommended plan, custom-priced top tier routed to sales.
 *
 * Data comes only from the public catalogue (lib/planCatalogue). While it
 * loads or if it fails, cards stay selectable with names only — signup is
 * never blocked on pricing, and no price is ever invented.
 */
export default function PlanChoice({ plans, status, selected, onSelect, locale = "ar", country = "EG", onRetry }) {
  const isAr = locale !== "en";
  const groupRef = useRef(null);
  // Radio-group keyboard pattern: one tab stop, arrows move + select.
  const onKeyDown = (event) => {
    if (!["ArrowDown", "ArrowRight", "ArrowUp", "ArrowLeft", "Home", "End"].includes(event.key)) return;
    const radios = [...(groupRef.current?.querySelectorAll('[role="radio"]') || [])];
    if (!radios.length) return;
    event.preventDefault();
    const current = radios.indexOf(document.activeElement);
    const next =
      event.key === "Home" ? 0
      : event.key === "End" ? radios.length - 1
      : (current + (event.key === "ArrowDown" || event.key === "ArrowRight" ? 1 : -1) + radios.length) % radios.length;
    radios[next].focus();
    radios[next].click();
  };
  const ready = status === "ready" && Array.isArray(plans) && plans.length > 0;
  const cards = ready ? plans : PLAN_CODES.map((code) => ({ code }));

  return (
    <div className="space-y-2">
      <div ref={groupRef} onKeyDown={onKeyDown} className="grid grid-cols-1 gap-2" role="radiogroup" aria-label={tx(c("اختر الباقة", "Choose your plan"), locale)}>
        {cards.map((plan) => {
          const code = plan.code;
          const isSelected = selected === code;
          const bullets = ready ? planLimitBullets(plan.features, locale) : [];
          const description = ready ? (isAr ? plan.description_ar : plan.description_en) : "";
          return (
            <button
              key={code}
              type="button"
              role="radio"
              tabIndex={isSelected ? 0 : -1}
              aria-checked={isSelected}
              aria-label={isAr ? `${planDisplayName(code, locale)} (${planEnglishName(code)})` : planDisplayName(code, locale)}
              onClick={() => onSelect(code)}
              className={
                "rounded-xl border-2 px-3.5 py-3 text-start transition-colors " +
                (isSelected ? "border-primary bg-primary/5" : "border-border bg-background hover:border-muted-foreground/50")
              }
            >
              <span className="flex items-start justify-between gap-2">
                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span className="text-sm font-bold" dir="auto">{planDisplayName(code, locale)}</span>
                    {isAr && <span className="text-[11px] text-muted-foreground" dir="ltr">{planEnglishName(code)}</span>}
                    {code === "pro" && (
                      <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10.5px] font-bold text-primary">
                        {tx(c("موصى بها للفرق المتنامية", "Recommended for growing teams"), locale)}
                      </span>
                    )}
                  </span>
                  {description && (
                    <span className="mt-0.5 block text-[11.5px] leading-relaxed text-muted-foreground" dir="auto">{description}</span>
                  )}
                </span>
                <span className="flex shrink-0 items-center gap-1.5">
                  {ready && (
                    <span className="text-sm font-bold" dir="auto">
                      {planPriceLabel(plan, { locale, country })}
                    </span>
                  )}
                  {isSelected && <CheckCircle2 className="h-4 w-4 text-primary" aria-hidden="true" />}
                </span>
              </span>
              {bullets.length > 0 && (
                <span className="mt-1.5 block text-[11.5px] leading-relaxed text-muted-foreground" dir="auto">
                  {bullets.join(isAr ? " • " : " · ")}
                </span>
              )}
              {ready && code === "enterprise" && (
                <span className="mt-1 block text-[11.5px] leading-relaxed text-muted-foreground" dir="auto">
                  {tx(
                    c("تتم عبر المبيعات — ستبدأ الآن على باقة البداية ونتواصل معك.", "Handled through Sales — you'll start on the Starter plan now and we'll contact you."),
                    locale,
                  )}
                </span>
              )}
              {ready && code !== "enterprise" && (
                <span className="mt-1 block text-[11.5px] font-semibold text-primary" dir="auto">
                  {tx(c(`تجربة مجانية ${TRIAL_DAYS} يوماً — بدون دفع الآن`, `${TRIAL_DAYS}-day free trial — no payment now`), locale)}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {status === "loading" && (
        <p className="text-[11.5px] text-muted-foreground" role="status" dir="auto">
          {tx(c("جارٍ تحميل الأسعار والمميزات…", "Loading prices and features…"), locale)}
        </p>
      )}
      {status === "error" && (
        <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-muted-foreground" role="alert" dir="auto">
          <span>{tx(c("تعذّر تحميل الأسعار الآن — يمكنك إكمال التسجيل ومراجعة الأسعار لاحقاً.", "Prices couldn't load right now — you can finish signing up and review prices later."), locale)}</span>
          {onRetry && (
            <button type="button" onClick={onRetry} className="auth-link font-semibold">
              {tx(c("حاول مرة أخرى", "Retry"), locale)}
            </button>
          )}
          <a href={pricingUrl(country, locale)} target="_blank" rel="noopener noreferrer" className="auth-link font-semibold">
            {tx(c("صفحة الأسعار", "Pricing page"), locale)}
          </a>
        </div>
      )}
      <p className="text-[11.5px] leading-relaxed text-muted-foreground" dir="auto">
        {tx(
          c(
            selected === "enterprise"
              ? `ستبدأ بتجربة مجانية ${TRIAL_DAYS} يوماً على باقة البداية، ونتواصل معك لترتيب باقة الشركات — ويمكنك التغيير أو الإلغاء لاحقاً من الإعدادات.`
              : `ستبدأ بتجربة مجانية ${TRIAL_DAYS} يوماً على الباقة المختارة — ويمكنك تغييرها أو إلغاؤها لاحقاً من الإعدادات.`,
            selected === "enterprise"
              ? `You'll start with a ${TRIAL_DAYS}-day free trial on Starter while we arrange the Enterprise plan — change or cancel later from Settings.`
              : `You'll start with a ${TRIAL_DAYS}-day free trial on the chosen plan — you can change or cancel it later from Settings.`,
          ),
          locale,
        )}
      </p>
    </div>
  );
}
