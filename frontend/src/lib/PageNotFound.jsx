/** صفحة 404 — بدون أي استدعاء مصادقة؛ المسارات المحمية بيتوجهوا
 *  لصفحة الدخول من الراوتر نفسه. تظهر بهوية الموقع العام (خلفية داكنة
 *  وروابط شائعة) لأن معظم من يصل إليها زائر من رابط عام قديم، لكنها لا
 *  تعتمد على أي سياق (Provider) حتى تعمل في مسارات الداشبورد والمصادقة
 *  أيضًا. اللغة تُستنتج من المسار نفسه عبر resolveLocalizedPath: العناوين
 *  الحية هي ‎/{country}/{lang}/...‎ (مثل ‎/eg/en/pricing‎)، ففحص
 *  startsWith("/en") كان يخطئ في الإنجليزية، و useT() يقرأ localStorage
 *  لا العنوان — وكلاهما لا يعكس لغة الصفحة المطلوبة. */

import { Link } from "react-router-dom";
import { resolveLocalizedPath } from "@/lib/public-seo-routes.mjs";

const POPULAR_LINKS = [
  { href: "/product", ar: "المنصة", en: "Platform" },
  { href: "/features", ar: "الميزات", en: "Features" },
  { href: "/pricing", ar: "الأسعار", en: "Pricing" },
  { href: "/download", ar: "تحميل التطبيق", en: "Download the app" },
  { href: "/support", ar: "الدعم", en: "Support" },
  { href: "/contact-sales", ar: "تواصل مع المبيعات", en: "Contact sales" },
];

export default function PageNotFound() {
  const resolved = resolveLocalizedPath(window.location.pathname);
  const isEn = resolved.locale === "en";
  // Popular links (and home) must keep the visitor's market: a bare
  // /product drops an /sa/en/ visitor onto the Arabic page. Country is
  // null only on '/' (the selector, never a 404) — fall back to eg.
  // An unknown country (e.g. /fr/en/...) resolves with country='fr' and
  // isUnknown — linking there 404s again, so it falls back to eg too.
  const prefix = `/${resolved.isUnknown ? "eg" : resolved.country || "eg"}/${resolved.locale}`;
  const homeHref = prefix;
  // The two strings come from the URL locale too, not from useT(): the
  // dashboard i18n reads localStorage, so an English URL with an Arabic
  // stored preference would otherwise render an Arabic title under
  // English links. (Same literals as i18n "notfound.title"/"notfound.back".)
  const title = isEn ? "Page not found" : "هذه الصفحة غير موجودة";
  const back = isEn ? "Back home" : "ارجع للرئيسية";
  const pick = (link) => (isEn ? link.en : link.ar);
  return (
    <div className="min-h-screen bg-[#0A0B0C] text-white">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <Link to={homeHref} className="text-lg font-bold tracking-tight">
          FIHRIST <span className="text-[#A8D8C0]">فهرست</span>
        </Link>
        <a href="mailto:support@fihrist.world" className="text-sm text-[#C6D9D4] hover:underline">
          support@fihrist.world
        </a>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-16 text-center">
        <div className="font-display text-[64px] font-bold leading-none tracking-tight">404</div>
        <p className="mt-3 text-[16px] text-[#C6D9D4]">{title}</p>
        <Link to={homeHref} className="mt-6 inline-flex rounded-full bg-[#4F6B5E] px-6 py-3 text-sm font-medium text-white hover:bg-[#3B5347]">
          {back}
        </Link>
        <div className="mx-auto mt-14 max-w-2xl">
          <p className="text-sm text-[#A8D8C0]">{isEn ? "Popular pages" : "صفحات شائعة"}</p>
          <nav className="mt-4 flex flex-wrap justify-center gap-3" aria-label={isEn ? "Popular pages" : "صفحات شائعة"}>
            {POPULAR_LINKS.map((link) => (
              <Link
                key={link.href}
                to={`${prefix}${link.href}`}
                className="rounded-full border border-white/20 px-4 py-2 text-sm text-white hover:border-white/50"
              >
                {pick(link)}
              </Link>
            ))}
          </nav>
        </div>
      </main>
    </div>
  );
}
