// بنية التنقل: صفحات الكاشير كبنود رئيسية مباشرة في السايدبار الرئيسي (بدون مجموعات متداخلة).
// الإعدادات ليست هنا: قسم الإعدادات واحد فقط في النظام الرئيسي.

import {
  BarChart3,
  Boxes,
  ClipboardList,
  List,
  Plus,
  Printer,
  Receipt,
  ReceiptText,
  RefreshCw,
  RotateCcw,
  ScanBarcode,
  Shirt,
  ShoppingBag,
  Truck,
  Undo2,
  Wallet,
} from "lucide-react";

export const navGroups = [
  {
    title: "البيع",
    titleKey: "nav.salesAndPos",
    items: [
      { to: "/pos", label: "الكاشير", icon: ScanBarcode },
      { to: "/returns", label: "المرتجع", icon: RotateCcw },
      { to: "/exchanges", label: "الاستبدال", icon: RefreshCw },
      { to: "/sales", label: "سجل المبيعات", icon: Receipt },
      { to: "/shifts", label: "الورديات والخزنة", icon: Wallet },
    ],
  },
  {
    title: "المنتجات",
    titleKey: "nav.products",
    items: [
      { to: "/products", label: "المنتجات", icon: Shirt },
      { to: "/products/new", label: "إضافة منتج", icon: Plus },
      { to: "/labels", label: "طباعة باركود", icon: Printer },
    ],
  },
  {
    title: "المخزون",
    titleKey: "nav.stock",
    items: [
      {
        to: "/inventory",
        label: "المخزون",
        icon: Boxes,
        // كل واحدة صفحة مستقلة بمسارها بدل تبويبات في صفحة واحدة.
        children: [
          { to: "/inventory/movements", label: "حركة الأصناف", icon: ClipboardList },
          { to: "/inventory/stocktake", label: "الجرد الفعلي", icon: List },
          { to: "/inventory/import", label: "استيراد الأصناف", icon: RefreshCw },
        ],
      },
    ],
  },
  {
    title: "الموردون والمشتريات",
    titleKey: "nav.suppliersAndPurchases",
    items: [
      { to: "/suppliers", label: "الموردون", icon: Truck },
      { to: "/purchases", label: "المشتريات", icon: ShoppingBag },
      { to: "/supplier-returns", label: "مرتجعات الموردين", icon: Undo2 },
      { to: "/expenses", label: "المصروفات", icon: ReceiptText },
    ],
  },
  {
    title: "التقارير وسجل العمليات",
    titleKey: "nav.reportsAndLogs",
    items: [
      { to: "/reports", label: "التقارير", icon: BarChart3 },
      { to: "/activity-log", label: "سجل العمليات", icon: ClipboardList },
    ],
  },
];


/**
 * يحوّل بنود الكاشير لبنود السايدبار تحت /cashier مع أبنائها.
 *
 * كان السايدبار بيعيد بناء البنود يدويًا (to/label/icon/badge) فيضيّع children، فبند المخزون
 * وسلاسل الإمداد كانوا بيوصلوا للشاشة من غير تفريع. الدالة دي مسؤولة عن التحويل لوحدها
 * ومغطاة باختبار.
 */
export function toCashierNav(groups = navGroups, { badge } = {}) {
  return groups.map((group) => ({
    titleKey: group.titleKey,
    title: group.title,
    items: group.items.map((item) => ({
      to: `/cashier${item.to}`,
      label: item.label,
      icon: item.icon,
      badge: badge ? badge(item) : undefined,
      children: (item.children || []).map((child) => ({
        to: `/cashier${child.to}`,
        label: child.label,
        icon: child.icon,
      })),
    })),
  }));
}

/**
 * يحدد بدقة إذا كان بند القائمة نشطًا في المسار الحالي.
 * يمنع التضارب بين البنود الرئيسية (مثال: فتح /cashier/products/new ينشّط «إضافة منتج» فقط ولا ينشّط «المنتجات»).
 */
export function isNavItemActive(item, pathname, allTopLevelItems = []) {
  if (!item || !pathname) return false;
  const itemBases = [item.to, ...(item.also || [])];
  const isExact = itemBases.some((b) => b === pathname);
  if (isExact) return true;

  const isChildMatch = (item.children || []).some(
    (c) => c.to === pathname || pathname.startsWith(`${c.to}/`)
  );
  if (isChildMatch) return true;

  const isPrefixMatch = !item.end && itemBases.some((b) => pathname.startsWith(`${b}/`));
  if (!isPrefixMatch) return false;

  const hasBetterTopLevelMatch = allTopLevelItems.some((other) => {
    if (other === item) return false;
    const otherBases = [other.to, ...(other.also || [])];
    if (otherBases.some((b) => b === pathname)) return true;
    return otherBases.some((b) => pathname.startsWith(`${b}/`) && b.length > item.to.length);
  });

  return !hasBetterTopLevelMatch;
}

export const flatNav = navGroups.flatMap((g) => g.items);

export function pageTitle(pathname) {
  if (pathname === "/pos") return "الكاشير";
  if (pathname === "/products") return "المنتجات";
  if (pathname === "/products/new") return "إضافة منتج";
  if (pathname.startsWith("/products/") && pathname.endsWith("/edit")) return "تعديل منتج";
  if (pathname === "/inventory/movements") return "حركة الأصناف";
  if (pathname === "/inventory/stocktake") return "الجرد الفعلي";
  if (pathname === "/returns/log") return "سجل المرتجعات";
  if (pathname === "/exchanges/log") return "سجل الاستبدال";
  const match = flatNav
    .filter((item) => pathname === item.to || pathname.startsWith(`${item.to}/`))
    .sort((a, b) => b.to.length - a.to.length)[0];
  return match?.label ?? "الكاشير";
}
// اسم صريح للاستخدام من سايدبار النظام الرئيسي.
export const cashierNavGroups = navGroups;
/** الـ14 بند الرئيسية للكاشير بترتيبها، مباشرة في السايدبار. */
export const cashierNavItems = flatNav;
