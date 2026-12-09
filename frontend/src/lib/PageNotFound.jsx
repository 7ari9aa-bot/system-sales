/** صفحة 404 — بدون أي استدعاء مصادقة؛ المسارات المحمية بيتوجهوا
 *  لصفحة الدخول من الراوتر نفسه. تظهر بهوية الموقع العام (خلفية داكنة
 *  وروابط شائعة) لأن معظم من يصل إليها زائر من رابط عام قديم، لكنها لا
 *  تعتمد على أي سياق (Provider) حتى تعمل في مسارات الداشبورد والمصادقة
 *  أيضًا. اللغة تُستنتج من المسار نفسه عبر resolveLocalizedPath: العناوين
 *  الحية هي ‎/{country}/{lang}/...‎ (مثل ‎/eg/en/pricing‎)، ففحص
 *  startsWith("/en") كان يخطئ في الإنجليزية، و useT() يقرأ localStorage
 *  لا العنوان — وكلاهما لا يعكس لغة الصفحة المطلوبة.
 *
 * F20: the old page was a bare "404" with one link home. It now carries the
 * site's own header and footer, a search box that filters the popular links
 * (client-side — there is no site search backend to call), and the pages
 * people actually look for, so a mistyped address is a detour, not a wall.
 */

import { useState } from "react";
import { Link } from "react-router-dom";
import { resolveLocalizedPath } from "@/lib/public-seo-routes.mjs";

const POPULAR_LINKS = [
  { href: "/product", ar: "المنصة", en: "Platform", kw: "product pos cashier كاشير" },
  { href: "/features", ar: "الميزات", en: "Features", kw: "features inventory مخزون" },
  { href: "/apps", ar: "التطبيقات", en: "Applications", kw: "apps apparel restaurant pharmacy ملابس مطاعم صيدليات" },
  { href: "/conversations", ar: "المحادثات", en: "Conversations", kw: "whatsapp messenger instagram inbox واتساب محادثات" },
  { href: "/assistant", ar: "المساعد", en: "Assistant", kw: "ai assistant ذكاء مساعد" },
  { href: "/automation", ar: "الأتمتة والمتابعة", en: "Automation", kw: "automation follow-up متابعة تذكير" },
  { href: "/pricing", ar: "الأسعار", en: "Pricing", kw: "pricing plans price أسعار باقات" },
  { href: "/solutions", ar: "الحلول", en: "Solutions", kw: "solutions returns orders مرتجعات طلبات" },
  { href: "/security", ar: "الأمان", en: "Security", kw: "security permissions أمان صلاحيات" },
  { href: "/support", ar: "الدعم", en: "Support", kw: "support help دعم مساعدة" },
  { href: "/contact-sales", ar: "تواصل مع المبيعات", en: "Contact sales", kw: "contact sales مبيعات تواصل" },
  { href: "/download", ar: "تحميل التطبيق", en: "Download the app", kw: "download app android desktop تحميل تطبيق" },
  { href: "/blog", ar: "المدونة", en: "Blog", kw: "blog articles مدونة مقالات" },
  { href: "/privacy", ar: "الخصوصية", en: "Privacy", kw: "privacy data خصوصية بيانات" },
  { href: "/terms", ar: "الشروط", en: "Terms", kw: "terms شروط" },
  // Auth routes are NOT market-prefixed (deep-audit A47): prefixing them
  // produced /eg/ar/login, which 404s again.
  { href: "/login", ar: "تسجيل الدخول", en: "Log in", kw: "login sign in دخول", bare: true },
  { href: "/register", ar: "أنشئ حسابًا", en: "Create an account", kw: "register signup حساب تسجيل", bare: true },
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
  // A signed-in owner who mistyped a dashboard address should land back in
  // their shop, not on the marketing home. The session cookie's presence is
  // the signal (its value is never read).
  const signedIn = typeof document !== "undefined" && /(?:^|;\s*)csrf_token=/.test(document.cookie);
  const pick = (link) => (isEn ? link.en : link.ar);
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const links = q
    ? POPULAR_LINKS.filter(
        (l) => l.ar.includes(q) || l.en.toLowerCase().includes(q) || l.href.includes(q) || (l.kw || "").includes(q)
      )
    : POPULAR_LINKS;
  return (
    <div className="min-h-screen bg-[#0A0B0C] text-white" lang={resolved.locale} dir={isEn ? "ltr" : "rtl"}>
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
        <h1 className="mt-3 text-[16px] font-medium text-[#C6D9D4]">{title}</h1>
        <div className="mx-auto mt-6 max-w-md">
          <label htmlFor="notfound-search" className="sr-only">
            {isEn ? "Search the site" : "ابحث في الموقع"}
          </label>
          <input
            id="notfound-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={isEn ? "Search for a page…" : "ابحث عن صفحة…"}
            className="w-full rounded-full border border-white/20 bg-white/5 px-4 py-2.5 text-sm text-white placeholder:text-white/50"
          />
        </div>
        <div className="mt-6 flex flex-wrap justify-center gap-[3px]">
          {signedIn && (
            <Link to="/dashboard" className="inline-flex rounded-full bg-[#4F6B5E] px-6 py-3 text-sm font-medium text-white hover:bg-[#3B5347]">
              {isEn ? "Back to my shop" : "ارجع لمحلك"}
            </Link>
          )}
          <Link to={homeHref} className="inline-flex rounded-full border border-white/20 px-6 py-3 text-sm font-medium text-white hover:border-white/50">
            {back}
          </Link>
        </div>
        <div className="mx-auto mt-14 max-w-2xl">
          <p className="text-sm text-[#A8D8C0]">{isEn ? "Popular pages" : "صفحات شائعة"}</p>
          {links.length === 0 ? (
            <p className="mt-4 text-sm text-[#C6D9D4]">{isEn ? "No page matches that search." : "لا توجد صفحة تطابق هذا البحث."}</p>
          ) : (
            <nav className="mt-4 flex flex-wrap justify-center gap-[3px]" aria-label={isEn ? "Popular pages" : "صفحات شائعة"}>
              {links.map((link) => (
                <Link
                  key={link.href}
                  to={link.bare ? link.href : `${prefix}${link.href}`}
                  className="rounded-full border border-white/20 px-4 py-2 text-sm text-white hover:border-white/50"
                >
                  {pick(link)}
                </Link>
              ))}
            </nav>
          )}
        </div>
      </main>
      <footer className="border-t border-white/10">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-[3px] px-6 py-4 text-[12px] text-[#C6D9D4]">
          <span>© 2026 FIHRIST</span>
          <a href="mailto:support@fihrist.world" className="hover:text-white">support@fihrist.world</a>
          <span className="flex gap-[3px]">
            <Link to={`${prefix}/privacy`} className="hover:text-white">{isEn ? "Privacy" : "الخصوصية"}</Link>
            <Link to={`${prefix}/terms`} className="hover:text-white">{isEn ? "Terms" : "الشروط"}</Link>
          </span>
        </div>
      </footer>
    </div>
  );
}
