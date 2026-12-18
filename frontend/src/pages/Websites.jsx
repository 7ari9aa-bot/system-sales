import React from "react";
import { ExternalLink, Globe, LayoutDashboard, Link2, Palette } from "lucide-react";
import { Link } from "react-router-dom";
import { PageHeader, SectionCard } from "@/components/dashboard/ui";
import { useI18n } from "@/lib/i18n";

/**
 * «My Website» — a kept, first-class page (HAMED, 2026-12-16: important,
 * improve it, never delete it or its nav entry). Fihrist no longer hosts
 * or builds websites: they are sold and run by the standalone Fihrist
 * Sites platform, so this page explains the path in one glance — pick a
 * design, buy it there, connect the Fihrist products, then run the site
 * from its own dashboard — and links to the platform's real public pages.
 * Nothing here talks to the Fihrist backend, so nothing here claims a
 * site status it cannot know.
 */
const SITES = "https://sites.fihrist.world";

export default function Websites() {
  const { lang } = useI18n();
  const L = (ar, en) => (lang === "ar" ? ar : en);

  const steps = [
    {
      title: L("اختر تصميمًا", "Pick a design"),
      body: L("استعرض التصاميم المتاحة وعاين أي تصميم قبل الشراء.", "Browse the available designs and preview any of them before you buy."),
    },
    {
      title: L("اشترِ موقعك", "Buy your site"),
      body: L("يتم الشراء والتفعيل على منصة Fihrist Sites مباشرة.", "Purchase and activation happen on the Fihrist Sites platform."),
    },
    {
      title: L("اربط منتجاتك", "Connect your products"),
      body: L("بعد الشراء، اربط منتجات متجرك من فهرست لتعرض في موقعك.", "After buying, connect your Fihrist products so they show on your site."),
    },
    {
      title: L("أدر موقعك", "Run your site"),
      body: L("المنتجات والطلبات والمحتوى تُدار من لوحة تحكم موقعك.", "Products, orders and content are managed from your site dashboard."),
    },
  ];

  const links = [
    {
      href: `${SITES}/dashboard`,
      icon: LayoutDashboard,
      primary: true,
      title: L("لوحة تحكم موقعي", "My site dashboard"),
      body: L(
        "إن كان لديك موقع بالفعل، فمن هنا تدير المنتجات والطلبات والمحتوى.",
        "If you already have a site, manage its products, orders and content here."
      ),
      action: L("فتح لوحة التحكم", "Open the dashboard"),
    },
    {
      href: `${SITES}/designs`,
      icon: Palette,
      primary: false,
      title: L("تصفح التصاميم", "Browse designs"),
      body: L(
        "إن لم يكن لديك موقع بعد، ابدأ باستعراض التصاميم ومعاينتها.",
        "If you do not have a site yet, start by browsing and previewing the designs."
      ),
      action: L("استعراض التصاميم", "Browse designs"),
    },
  ];

  return (
    <div className="flex w-full flex-col gap-3">
      <PageHeader
        title={L("موقعي", "My Website")}
        subtitle={L(
          "موقع متجرك على الإنترنت: تُباع المواقع وتُدار من منصة Fihrist Sites، ويمكنك ربط منتجاتك من فهرست بعد الشراء.",
          "Your store's website: sites are sold and run on the Fihrist Sites platform, and you can connect your Fihrist products after you buy."
        )}
      />

      <SectionCard title={L("كيف يعمل؟", "How it works")}>
        <ol className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {steps.map((step, i) => (
            <li key={step.title} className="rounded-xl border border-border p-4">
              <span className="grid h-7 w-7 place-items-center rounded-full bg-primary/10 text-[13px] font-bold text-primary">
                {i + 1}
              </span>
              <p className="mt-2.5 text-[13.5px] font-semibold">{step.title}</p>
              <p className="mt-1 text-[12.5px] leading-5 text-muted-foreground">{step.body}</p>
            </li>
          ))}
        </ol>
      </SectionCard>

      <SectionCard title={L("سلال مسودة برابط إتمام", "Draft carts with a checkout link")}>
        <Link
          to="/website/draft-carts"
          className="group block rounded-xl border border-border p-4 transition-colors hover:bg-surface"
        >
          <div className="flex items-center gap-3 font-medium">
            <Link2 className="h-4 w-4 text-primary" />
            {L("إنشاء سلة وإرسال رابطها إلى العميل", "Build a basket and send its link to the customer")}
          </div>
          <p className="mt-1.5 text-[12.5px] leading-5 text-muted-foreground">
            {L(
              "اختر المنتجات، ثم أرسل رابط الإتمام إلى العميل ليؤكد الطلب ويختار الاستلام من الفرع أو التوصيل. تُحسب الأسعار ويُحجز المخزون من الخادم عند الإتمام.",
              "Pick the products, then send the checkout link so the customer confirms the order and chooses in-store pickup or delivery. Prices are computed and stock is reserved by the server at checkout."
            )}
          </p>
        </Link>
      </SectionCard>

      <SectionCard title={L("منصة Fihrist Sites", "Fihrist Sites")}>
        <div className="grid gap-3 sm:grid-cols-2">
          {links.map((link) => (
            <a
              key={link.href}
              href={link.href}
              target="_blank"
              rel="noreferrer noopener"
              className={
                link.primary
                  ? "group rounded-xl border border-primary/40 bg-primary/5 p-4 transition-colors hover:bg-primary/10"
                  : "group rounded-xl border border-border p-4 transition-colors hover:bg-surface"
              }
            >
              <div className="flex items-center gap-3 font-medium">
                <link.icon className="h-4 w-4 text-primary" />
                {link.title}
                <ExternalLink className="ms-auto h-3.5 w-3.5 text-muted-foreground group-hover:text-foreground" />
              </div>
              <p className="mt-1.5 text-[12.5px] leading-5 text-muted-foreground">{link.body}</p>
              <span className="mt-3 inline-flex items-center gap-1.5 text-[12.5px] font-semibold text-primary">
                <Globe className="h-3.5 w-3.5" />
                {link.action}
              </span>
            </a>
          ))}
        </div>
        <p className="mt-3 text-[12px] leading-5 text-muted-foreground">
          {L(
            "تفتح الروابط في نافذة جديدة على منصة Fihrist Sites، وتبقى جلسة فهرست كما هي.",
            "Links open in a new window on the Fihrist Sites platform; your Fihrist session stays as it is."
          )}
        </p>
      </SectionCard>
    </div>
  );
}
