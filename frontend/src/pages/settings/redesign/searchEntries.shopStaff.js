/**
 * Shop search entries (worker 2) — the index W1's search consumes.
 *
 * Shape (exact): {id, label, helper, synonyms: [...], route, controlId}.
 * Labels are the plain-Arabic rewrites from the second research (§4.3);
 * synonyms cover Arabic + English + dialect + common misspellings (§4.5).
 *
 * Two entries are honest dead-ends, not controls: the shared-inventory
 * question (no backend key exists) and loyalty points (no loyalty backend
 * exists) — their helpers say so in plain words instead of landing on a
 * control that does nothing. Sizes/colours point at the product screen with
 * "المقاسات تُضاف مع المنتج" (they are product fields, never settings).
 * The low-stock alert lives on W3's notifications page; the entry points
 * there with W3's control id.
 */
export const shopStaffSearchEntries = [
  // ---- Shop (/settings/shop) ----
  {
    id: "shop-name",
    label: "اسم المحل",
    helper: "الاسم اللي العملاء يعرفوك بيه — بيظهر في الفاتورة والمحادثات.",
    synonyms: ["اسم المحل", "اسم المتجر", "اسم المحل التجاري", "shop name", "store name", "trade name"],
    route: "/settings/shop",
    controlId: "shop-name",
  },
  {
    id: "shop-phone",
    label: "رقم تليفون المحل",
    helper: "بيظهر للعملاء في الفاتورة وواتساب.",
    synonyms: ["تليفون المحل", "تلفون المحل", "جوال المحل", "رقم المحل", "هاتف المحل", "phone", "telephone"],
    route: "/settings/shop",
    controlId: "shop-phone",
  },
  {
    id: "shop-address",
    label: "عنوان المحل",
    helper: "عنوان المحل اللي بيظهر في الفاتورة.",
    synonyms: ["عنوان المحل", "عنوان المتجر", "address", "عنوان"],
    route: "/settings/shop",
    controlId: "shop-address",
  },
  {
    id: "shop-currency",
    label: "العملة: جنيه مصري / ريال سعودي",
    helper: "اتحددت من بلد المحل اللي اخترته في البداية، وتقدر تغيّرها.",
    synonyms: ["العملة", "عملة", "جنيه", "ريال", "جنيه مصري", "ريال سعودي", "currency", "EGP", "SAR"],
    route: "/settings/shop",
    controlId: "shop-currency",
  },
  {
    id: "shop-hours",
    label: "ساعات العمل",
    helper: "المحل بيفتح ويقفل إمتى؟ بتتستخدم في رسالة «خارج أوقات العمل».",
    synonyms: ["ساعات العمل", "مواعيد العمل", "اوقات العمل", "أوقات العمل", "الفتح", "الإغلاق", "opening hours", "hours"],
    route: "/settings/shop",
    controlId: "shop-hours",
  },
  {
    id: "shop-branches",
    label: "الفروع",
    helper: "فروع محلك — اضغط على فرع لتعديل بياناته وساعاته.",
    synonyms: ["فرع", "فروع", "محل ثاني", "branch", "branches"],
    route: "/settings/shop",
    controlId: "shop-branches",
  },
  {
    id: "shop-add-branch",
    label: "إضافة فرع",
    helper: "إضافة فرع = اسم وكود بس.",
    synonyms: ["إضافة فرع", "فرع جديد", "افتح فرع", "add branch", "new branch"],
    route: "/settings/shop",
    controlId: "shop-add-branch",
  },
  // ---- Branch detail (/settings/shop/branches/:branchId) ----
  {
    id: "branch-name",
    label: "اسم الفرع",
    helper: "اختر الفرع من القائمة عشان تعدّل اسمه.",
    synonyms: ["اسم الفرع", "branch name"],
    route: "/settings/shop",
    controlId: "shop-branches",
  },
  {
    id: "branch-hours",
    label: "ساعات عمل الفرع",
    helper: "اختر الفرع من القائمة عشان تعدّل مواعيده — أو يتبع ساعات المحل.",
    synonyms: ["ساعات الفرع", "مواعيد الفرع", "branch hours"],
    route: "/settings/shop",
    controlId: "shop-branches",
  },
  {
    id: "branch-active",
    label: "الفرع شغال وبيبيع دلوقتي",
    helper: "اختر الفرع من القائمة عشان توقّفه أو ترجّعه. الموقوف مش بيظهر للكاشير ولا للعملاء.",
    synonyms: ["إيقاف الفرع", "قفل الفرع", "حذف الفرع", "فرع شغال", "deactivate branch", "close branch", "delete branch"],
    route: "/settings/shop",
    controlId: "shop-branches",
  },
  // ---- Staff (/settings/staff) ----
  {
    id: "staff-list",
    label: "الموظفون",
    helper: "الموظفون اللي بيبيعوا في محلك (الكاشيرون).",
    synonyms: ["كاشير", "كاشيرون", "موظف", "موظفون", "موظفين", "cashier", "staff", "employee"],
    route: "/settings/staff",
    controlId: "staff-list",
  },
  {
    id: "staff-invite",
    label: "دعوة موظف جديد",
    helper: "الدعوة بتتبعت على البريد بالدور اللي تختاره، والموظف بيقبلها ويدخل.",
    synonyms: ["إضافة كاشير", "كاشير جديد", "دعوة كاشير", "add cashier", "invite cashier"],
    route: "/settings/staff",
    controlId: "staff-invite",
  },
  {
    id: "staff-pin",
    label: "الرقم السري للمالك",
    helper: "رقمك أنت (4–8 أرقام) — توافق بيه على الخصم الكبير أو المرتجع. لا تشاركه مع الكاشير.",
    synonyms: ["رقم سري", "الرقم السري", "PIN", "باسورد", "كلمة سر", "كلمة السر", "pin", "password", "رقم الكاشير"],
    route: "/settings/staff",
    controlId: "staff-pin",
  },
  {
    id: "staff-permissions",
    label: "ماذا يستطيع الكاشير أن يفعل؟",
    helper: "الكاشير يستطيع البيع وتحصيل الفلوس دائماً. اختر ما يستطيع فعله أيضاً.",
    synonyms: ["صلاحيات الكاشير", "صلاحيات", "إذن الكاشير", "ماذا يستطيع الكاشير", "permissions", "cashier permissions"],
    route: "/settings/staff",
    controlId: "staff-permissions",
  },
  {
    id: "staff-max-discount",
    label: "أقصى خصم يقدر الكاشير يعمله",
    helper: "الخصم الأكبر من الحد يحتاج الرقم السري للمالك.",
    synonyms: ["خصم الكاشير", "حد الخصم", "أقصى خصم", "max discount"],
    route: "/settings/staff",
    controlId: "staff-max-discount",
  },
  {
    id: "staff-variance",
    label: "فرق إغلاق الوردية",
    helper: "سبب الفرق مطلوب؟ وفرق أكبر من كام يحتاج موافقة؟",
    synonyms: ["وردية", "إغلاق الوردية", "فرق", "عجز", "shift", "variance", "close shift"],
    route: "/settings/staff",
    controlId: "staff-variance-threshold",
  },
  // ---- Receipt (/settings/receipt) ----
  {
    id: "receipt-content",
    label: "ماذا يظهر في الفاتورة؟",
    helper: "اسم المحل ورقم التليفون يظهران أعلى الفاتورة. جرّب التغيير وسترى الفاتورة فوراً.",
    synonyms: ["فاتورة", "فاتوره", "إيصال", "وصل", "receipt", "bill", "الفاتورة"],
    route: "/settings/receipt",
    controlId: "receipt-header",
  },
  {
    id: "receipt-footer",
    label: "رسالة أسفل الفاتورة",
    helper: "السطر اللي بيظهر آخر الفاتورة — مثلاً سياسة المرتجع.",
    synonyms: ["رسالة الفاتورة", "ذيل الفاتورة", "شكراً", "footer", "receipt footer"],
    route: "/settings/receipt",
    controlId: "receipt-footer",
  },
  {
    id: "receipt-tax-inclusive",
    label: "السعر المعروض شامل الضريبة؟",
    helper: "الأفضل «نعم» — السعر اللي العميل شايفه هو اللي هيدفعه.",
    synonyms: ["شامل الضريبة", "سعر شامل", "tax inclusive", "including tax"],
    route: "/settings/receipt",
    controlId: "receipt-tax-inclusive",
  },
  {
    id: "receipt-tax-rate",
    label: "الضريبة في الفاتورة",
    helper: "السعر المعروض شامل الضريبة؟ نعم — وسنظهر مبلغ الضريبة في الفاتورة تلقائياً. مصر 14% / السعودية 15%.",
    synonyms: ["ضريبة", "الضريبه", "قيمة مضافة", "القيمة المضافة", "VAT", "tax", "نسبة الضريبة"],
    route: "/settings/receipt",
    controlId: "receipt-tax-rate",
  },
  {
    id: "receipt-show-tax",
    label: "إظهار مبلغ الضريبة في الفاتورة",
    helper: "سطر الضريبة يظهر في الفاتورة المطبوعة.",
    synonyms: ["مبلغ الضريبة", "سطر الضريبة", "إظهار الضريبة", "show tax"],
    route: "/settings/receipt",
    controlId: "receipt-show-tax",
  },
  {
    id: "receipt-payments",
    label: "طرق الدفع اللي بتقبلها",
    helper: "كاش / كارت / محفظة إلكترونية.",
    synonyms: ["طرق الدفع", "الدفع", "كاش", "كارت", "محفظة", "فيزا", "payment", "cash", "card", "wallet"],
    route: "/settings/receipt",
    controlId: "receipt-payments",
  },
  // ---- Returns & discounts (/settings/returns) ----
  {
    id: "return-days",
    label: "المرتجع خلال كم يوم؟",
    helper: "بعد المدة دي المرتجع بيترفض في الكاشير.",
    synonyms: ["مرتجع", "إرجاع", "استرجاع", "المرتجع", "return", "refund", "فلوس راجعة"],
    route: "/settings/returns",
    controlId: "return-days",
  },
  {
    id: "return-mode",
    label: "فلوس أم تبديل؟",
    helper: "العميل يقدر يختار بين استرجاع الفلوس أو تبديل القطعة خلال مهلة المرتجع.",
    synonyms: ["فلوس أم تبديل", "تبديل", "استبدال", "فلوس", "exchange", "money back"],
    route: "/settings/returns",
    controlId: "return-days",
  },
  {
    id: "return-reasons",
    label: "أسباب المرتجع",
    helper: "الكاشير بيختار منها عند المرتجع.",
    synonyms: ["أسباب المرتجع", "سبب المرتجع", "return reasons"],
    route: "/settings/returns",
    controlId: "return-reasons",
  },
  {
    id: "discount-list",
    label: "الخصم",
    helper: "خصم 10% على …؟ اختر النسبة، ومتى ينتهي. يمكنك إيقافه في أي وقت.",
    synonyms: ["خصم", "تخفيض", "عرض", "تنزيلات", "discount", "offer", "الخصومات"],
    route: "/settings/returns",
    controlId: "discount-list",
  },
  {
    id: "discount-add",
    label: "إضافة خصم",
    helper: "الخصم بيشتغل فوراً عند الكاشير لما تضيفه.",
    synonyms: ["إضافة خصم", "خصم جديد", "اعمل خصم", "add discount", "new discount"],
    route: "/settings/returns",
    controlId: "discount-add",
  },
  {
    id: "loyalty-points",
    label: "كل كم جنيه/ريال يعطي نقطة؟",
    helper: "نقاط الولاء قريباً — الخصومات هي أداة العروض دلوقتي.",
    synonyms: ["نقاط", "ولاء", "نقطة", "عميل دائم", "loyalty", "points"],
    route: "/settings/returns",
    controlId: "loyalty",
  },

  // ---- v2 audit homes ----
  { id: "shop-tenant-name", label: "اسم النشاط في النظام", helper: "مختلف عن اسم المحل في الفاتورة.", synonyms: ["اسم النشاط", "اسم البراند", "brand name", "tenant name"], route: "/settings/shop", controlId: "shop-tenant-name" },
  { id: "shop-brand-color", label: "لون العلامة التجارية", helper: "لون محلك الأساسي.", synonyms: ["لون المحل", "لون البراند", "brand color", "colour"], route: "/settings/shop", controlId: "shop-brand-color" },
  { id: "shop-inventory", label: "المخزون والطلبات", helper: "الحجز التلقائي والراكد ومواعيد خصم المخزون.", synonyms: ["مخزون", "حجز", "راكد", "inventory", "stock"], route: "/settings/shop", controlId: "reg-inventory-auto-reserve" },
  { id: "shop-purchasing", label: "المشتريات", helper: "اعتماد أمر الشراء والاستلام.", synonyms: ["مشتريات", "أمر شراء", "purchasing", "purchase order"], route: "/settings/shop", controlId: "reg-purchasing-approval-required" },
  { id: "shop-catalog", label: "المنتجات: الرمز والمقاسات", helper: "صيغة SKU ونظام المقاسات والمتغيرات.", synonyms: ["SKU", "رمز المنتج", "نظام المقاسات", "متغيرات"], route: "/settings/shop", controlId: "reg-catalog-sku-format" },
  { id: "shop-policies", label: "سياسات المحل", helper: "الضمان والإلغاء والشحن وطريقة الطلب.", synonyms: ["ضمان", "إلغاء", "شحن", "سياسة الشحن", "warranty", "shipping policy"], route: "/settings/shop", controlId: "policy-warranty" },
  { id: "staff-require-2fa", label: "إلزام المصادقة الثنائية", helper: "كل الأعضاء لازم يفعّلوا التحقق بخطوتين.", synonyms: ["مصادقة ثنائية", "تحقق بخطوتين", "2FA", "two factor"], route: "/settings/staff", controlId: "reg-team-require-2fa" },
  { id: "staff-default-role", label: "دور العضو الجديد الافتراضي", helper: "الدور الافتراضي وقت الدعوة.", synonyms: ["دور افتراضي", "default role"], route: "/settings/staff", controlId: "reg-team-default-role" },
  { id: "receipt-take-payments", label: "تسجيل وسائل الدفع", helper: "الكاشير يسأل العميل دفع إزاي ولا لأ.", synonyms: ["تسجيل الدفع", "تحصيل", "take payments"], route: "/settings/receipt", controlId: "receipt-take-payments" },
  { id: "receipt-reference", label: "رقم مرجعي للدفع", helper: "الكارت/المحفظة يحتاج رقم عملية.", synonyms: ["رقم مرجعي", "رقم العملية", "reference number"], route: "/settings/receipt", controlId: "receipt-ref-card" },
  { id: "returns-pricing", label: "سياسة الأسعار", helper: "قوائم الأسعار والتقريب والبيع تحت التكلفة.", synonyms: ["قوائم أسعار", "تقريب السعر", "تحت التكلفة", "price list"], route: "/settings/returns", controlId: "reg-pricing-price-lists-enabled" },
  { id: "returns-deposit", label: "العربون", helper: "مقدم الحجز على الطلبات.", synonyms: ["عربون", "مقدم", "deposit"], route: "/settings/returns", controlId: "returns-deposit" },
  // ---- Notifications (W3 owns the page; the entry points there) ----
  {
    id: "notif-low-stock",
    label: "نبّهني قبل نفاد المقاس",
    helper: "عندما يتبقى 3 قطع من مقاس معين، سنرسل لك تنبيهاً. يمكنك تغيير الرقم في أي وقت.",
    synonyms: ["نفاد المقاس", "مقاس خلص", "انخفاض المخزون", "تنبيه المخزون", "low stock", "stock alert"],
    route: "/settings/notifications",
    controlId: "rd-notif-low_stock",
  },
];

export default shopStaffSearchEntries;
