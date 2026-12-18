// بنية التنقل: صفحات الكاشير كبنود رئيسية مباشرة في السايدبار الرئيسي (بدون مجموعات متداخلة).
// الإعدادات ليست هنا: قسم الإعدادات واحد فقط في النظام الرئيسي.

import {
  ArrowLeftRight,
  BarChart3,
  Boxes,
  Building2,
  ClipboardList,
  HardDriveDownload,
  List,
  Printer,
  Receipt,
  ReceiptText,
  RefreshCw,
  RotateCcw,
  PackagePlus,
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
      { to: "/pos", label: "الكاشير", labelKey: "nav.pos", icon: ScanBarcode },
      { to: "/returns", label: "المرتجع", labelKey: "nav.returns", icon: RotateCcw },
      { to: "/exchanges", label: "الاستبدال", labelKey: "nav.exchanges", icon: RefreshCw },
      { to: "/sales", label: "سجل المبيعات", labelKey: "nav.salesLog", icon: Receipt },
      { to: "/shifts", label: "الورديات والخزنة", labelKey: "nav.shiftsSafe", icon: Wallet },
    ],
  },
  {
    title: "المنتجات",
    titleKey: "nav.products",
    items: [
      { to: "/products", label: "المنتجات", labelKey: "nav.products", icon: Shirt },
      { to: "/labels", label: "طباعة باركود", labelKey: "nav.printBarcode", icon: Printer },
    ],
  },
  {
    title: "المخزون",
    titleKey: "nav.stock",
    items: [
      {
        to: "/inventory",
        label: "المخزون",
        labelKey: "nav.stock",
        icon: Boxes,
        // كل واحدة صفحة مستقلة بمسارها بدل تبويبات في صفحة واحدة.
        children: [
          { to: "/inventory/movements", label: "حركة الأصناف", labelKey: "nav.stockMovements", icon: ClipboardList },
          { to: "/inventory/stocktake", label: "الجرد الفعلي", labelKey: "nav.stocktake", icon: List },
          { to: "/inventory/import", label: "استيراد الأصناف", labelKey: "nav.importItems", icon: RefreshCw },
          { to: "/inventory/warehouses", label: "الفروع والمخازن", labelKey: "nav.warehouses", icon: Building2 },
          { to: "/inventory/transfers", label: "تحويلات الفروع", labelKey: "nav.branchTransfers", icon: ArrowLeftRight },
          { to: "/inventory/replenishment", label: "إعادة التموين", labelKey: "nav.replenishment", icon: PackagePlus },
        ],
      },
    ],
  },
  {
    title: "الموردون والمشتريات",
    titleKey: "nav.suppliersAndPurchases",
    items: [
      { to: "/suppliers", label: "الموردون", labelKey: "nav.suppliers", icon: Truck },
      { to: "/purchases", label: "المشتريات", labelKey: "nav.purchases", icon: ShoppingBag },
      { to: "/supplier-returns", label: "مرتجعات الموردين", labelKey: "nav.supplierReturns", icon: Undo2 },
      { to: "/expenses", label: "المصروفات", labelKey: "nav.expenses", icon: ReceiptText },
    ],
  },
  {
    title: "التقارير وسجل العمليات",
    titleKey: "nav.reportsAndLogs",
    items: [
      { to: "/reports", label: "التقارير", labelKey: "nav.reports", icon: BarChart3 },
      { to: "/activity-log", label: "سجل العمليات", labelKey: "nav.activityLog", icon: ClipboardList },
      // تصدير بيانات المحل (النسخ الاحتياطي للقراءة): كان له مسار بلا أي مدخل في الواجهة.
      { to: "/tools/backup", label: "تصدير بيانات المحل", labelKey: "nav.dataExport", icon: HardDriveDownload },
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
      labelKey: item.labelKey,
      icon: item.icon,
      badge: badge ? badge(item) : undefined,
      children: (item.children || []).map((child) => ({
        to: `/cashier${child.to}`,
        label: child.label,
        labelKey: child.labelKey,
        icon: child.icon,
      })),
    })),
  }));
}

/**
 * يحدد بدقة إذا كان بند القائمة نشطًا في المسار الحالي.
 * يمنع التضارب بين البنود الرئيسية (مثال: بند أطول مسارًا يفوز على بند يشاركه البادئة). «إضافة منتج» ليست بندًا: زر داخل صفحة المنتجات (P1 2026-12-16).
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
  if (pathname === "/inventory/warehouses") return "الفروع والمخازن";
  if (pathname === "/inventory/transfers") return "تحويلات الفروع";
  if (pathname === "/inventory/replenishment") return "إعادة التموين";
  if (pathname === "/returns/log") return "سجل المرتجعات";
  if (pathname === "/exchanges/log") return "سجل الاستبدال";
  const match = flatNav
    .filter((item) => pathname === item.to || pathname.startsWith(`${item.to}/`))
    .sort((a, b) => b.to.length - a.to.length)[0];
  return match?.label ?? "الكاشير";
}
// اسم صريح للاستخدام من سايدبار النظام الرئيسي.
export const cashierNavGroups = navGroups;
/** بنود الكاشير الرئيسية بترتيبها، مباشرة في السايدبار. */
export const cashierNavItems = flatNav;
