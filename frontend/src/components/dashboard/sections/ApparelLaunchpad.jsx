import React from "react";
import { Link } from "react-router-dom";
import {
  Store,
  Shirt,
  Package,
  ShoppingBag,
  Truck,
  ArrowLeft,
  Sparkles,
  CheckCircle2,
  Barcode,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";

export default function ApparelLaunchpad() {
  const { lang } = useI18n();
  const isRtl = lang !== "en";

  const APPAREL_MODULES = [
    {
      to: "/apparel/pos",
      title: isRtl ? "نقطة بيع الملابس (POS)" : "Apparel POS",
      desc: isRtl
        ? "واجهة كاشير سريعة تدعم اختيار المقاس واللون ومسح الباركود"
        : "Fast cashier supporting sizes, colors and barcode scanning",
      icon: Store,
      badge: isRtl ? "بيع فوري" : "Instant POS",
      color: "text-blue-600 bg-blue-500/10 border-blue-500/20",
    },
    {
      to: "/apparel/catalog",
      title: isRtl ? "كتالوج الموديلات والمقاسات" : "Apparel Catalog",
      desc: isRtl
        ? "إدارة مصفوفة المقاس واللون وتوليد ملصقات الباركود EAN-13"
        : "Manage variant matrices and generate EAN-13 barcode labels",
      icon: Shirt,
      badge: isRtl ? "مصفوفة المتغيرات" : "Variant Matrix",
      color: "text-violet-600 bg-violet-500/10 border-violet-500/20",
    },
    {
      to: "/apparel/inventory",
      title: isRtl ? "مخزون المقاسات والألوان" : "Size Inventory",
      desc: isRtl
        ? "جرد لحظي وتتبع نواقص كل مقاس وموديل عبر الفروع"
        : "Real-time stock tracking per size, color, and branch",
      icon: Package,
      badge: isRtl ? "جرد حي" : "Live Audit",
      color: "text-emerald-600 bg-emerald-500/10 border-emerald-500/20",
    },
    {
      to: "/apparel/orders",
      title: isRtl ? "طلبات وتوصيل الملابس" : "Apparel Orders",
      desc: isRtl
        ? "متابعة الشحنات وتنسيق التوصيل والاستبدال لزبائن الملابس"
        : "Track shipments, delivery and size exchanges for fashion clients",
      icon: ShoppingBag,
      badge: isRtl ? "شحن واستبدال" : "Dispatch & Return",
      color: "text-amber-600 bg-amber-500/10 border-amber-500/20",
    },
    {
      to: "/apparel/purchasing",
      title: isRtl ? "مشتريات وتوريدات الأزياء" : "Apparel Purchasing",
      desc: isRtl
        ? "أوامر الشراء من الورش والمصانع وحساب تكلفة القطعة بدقة"
        : "Purchase orders from workshops and factories with piece costing",
      icon: Truck,
      badge: isRtl ? "توريد وخامات" : "Suppliers & Raw",
      color: "text-indigo-600 bg-indigo-500/10 border-indigo-500/20",
    },
  ];

  return (
    <div className="rounded-2xl border border-blue-500/20 bg-gradient-to-b from-blue-500/5 via-background to-background p-4 sm:p-5 shadow-xs space-y-4">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border/50 pb-3.5">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-blue-600/10 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0 border border-blue-500/20 shadow-xs">
            <Shirt className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-foreground">
                {isRtl ? "لوحة تشغيل تطبيق الملابس والأزياء" : "Apparel & Fashion Launchpad"}
              </h2>
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-500/25">
                <Sparkles className="w-3 h-3 text-blue-600 dark:text-blue-400" />
                {isRtl ? "التطبيق المفعّل لحسابك" : "Active Industry App"}
              </span>
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">
              {isRtl
                ? "منظومتك المتكاملة لتشغيل متجر الملابس: كاشير ذكي، مصفوفات مقاس ولون، باركودات، وجرد حي"
                : "Your integrated fashion operations system: smart POS, size/color matrix, barcodes, and live inventory"}
            </p>
          </div>
        </div>

        {/* Status badges */}
        <div className="flex items-center gap-2 text-xs flex-wrap">
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-500/20 font-medium">
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
            <span>{isRtl ? "مصفوفة المقاس واللون نشطة" : "Size Matrix Active"}</span>
          </div>
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-blue-500/10 text-blue-700 dark:text-blue-400 border border-blue-500/20 font-medium">
            <Barcode className="w-3.5 h-3.5 text-blue-600" />
            <span>{isRtl ? "طباعة الباركود جاهزة" : "Barcode Printing Ready"}</span>
          </div>
        </div>
      </div>

      {/* Grid of Quick Action Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-3">
        {APPAREL_MODULES.map((mod) => {
          const Icon = mod.icon;
          return (
            <Link
              key={mod.to}
              to={mod.to}
              className="group relative flex flex-col justify-between p-3.5 rounded-xl border border-border/70 bg-card hover:bg-accent/40 hover:border-blue-500/40 transition-all duration-200 shadow-2xs hover:shadow-sm"
            >
              <div>
                <div className="flex items-center justify-between mb-2.5">
                  <div className={`w-8 h-8 rounded-lg flex items-center justify-center border ${mod.color}`}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <span className="text-[10px] font-medium px-2 py-0.5 rounded-md bg-muted text-muted-foreground">
                    {mod.badge}
                  </span>
                </div>
                <h3 className="text-xs font-bold text-foreground group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors">
                  {mod.title}
                </h3>
                <p className="text-[11px] text-muted-foreground line-clamp-2 mt-1 leading-relaxed">
                  {mod.desc}
                </p>
              </div>

              <div className="mt-3 pt-2 border-t border-border/40 flex items-center justify-between text-[11px] font-semibold text-blue-600 dark:text-blue-400 group-hover:translate-x-[-2px] transition-transform">
                <span>{isRtl ? "فتح الشاشة" : "Launch"}</span>
                <ArrowLeft className="w-3.5 h-3.5" />
              </div>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
