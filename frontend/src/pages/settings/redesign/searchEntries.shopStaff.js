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
  {
    id: "shop-shared-stock",
    label: "هل المخزون واحد لكل الفروع؟",
    helper: "إعداد المخزون المشترك بين الفروع لسه مش موجود في النظام.",
    synonyms: ["مخزون موحد", "مخزون واحد", "مزامنة المخزون", "مخزون الفروع", "shared stock", "inventory sync"],
    route: "/settings/shop",
    controlId: "shop-shared-stock",
  },
  // ---- Branch detail (/settings/shop/branches/:branchId) ----
  {
    id: "branch-name",
    label: "اسم الفرع",
    helper: "اسم الفرع ده بس.",
    synonyms: ["اسم الفرع", "branch name"],
    route: "/settings/shop/branches/:branchId",
    controlId: "branch-name",
  },
  {
    id: "branch-hours",
    label: "ساعات عمل الفرع",
    helper: "مواعيد الفرع ده — أو يتبع ساعات المحل.",
    synonyms: ["ساعات الفرع", "مواعيد الفرع", "branch hours"],
    route: "/settings/shop/branches/:branchId",
    controlId: "branch-hours",
  },
  {
    id: "branch-active",
    label: "الفرع شغال وبيبيع دلوقتي",
    helper: "لو وقّفته، مش هيظهر للكاشير ولا للعملاء.",
    synonyms: ["إيقاف الفرع", "قفل الفرع", "حذف الفرع", "فرع شغال", "deactivate branch", "close branch", "delete branch"],
    route: "/settings/shop/branches/:branchId",
    controlId: "branch-active",
  },
  // ---- Staff (/settings/staff) ----
  {
    id: "staff-list",
    label: "الكاشيرون",
    helper: "الكاشيرون اللي بيبيعوا في محلك.",
    synonyms: ["كاشير", "كاشيرون", "موظف", "موظفون", "موظفين", "cashier", "staff", "employee"],
    route: "/settings/staff",
    controlId: "staff-list",
  },
  {
    id: "staff-invite",
    label: "إضافة كاشير",
    helper: "الدعوة بتتبعت على البريد، والكاشير بيقبلها ويدخل.",
    synonyms: ["إضافة كاشير", "كاشير جديد", "دعوة كاشير", "add cashier", "invite cashier"],
    route: "/settings/staff",
    controlId: "staff-invite",
  },
  {
    id: "staff-pin",
    label: "الرقم السري للكاشير",
    helper: "4 أرقام يدخلها الكاشير عند فتح الصندوق. لا تشاركه مع العملاء.",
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
    controlId: "staff-variance",
  },
  // ---- Receipt (/settings/receipt) ----
  {
    id: "receipt-content",
    label: "ماذا يظهر في الفاتورة؟",
    helper: "اسم المحل ورقم التليفون يظهران أعلى الفاتورة. جرّب التغيير وسترى الفاتورة فوراً.",
    synonyms: ["فاتورة", "فاتوره", "إيصال", "وصل", "receipt", "bill", "الفاتورة"],
    route: "/settings/receipt",
    controlId: "receipt-content",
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
    helper: "بعد المدة دي الكاشير مش هيقدر يعمل مرتجع إلا برقمك السري.",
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
    controlId: "return-mode",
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
    helper: "نقاط الولاء لسه مش موجودة في النظام — الخصومات هي أداة العروض الحالية.",
    synonyms: ["نقاط", "ولاء", "نقطة", "عميل دائم", "loyalty", "points"],
    route: "/settings/returns",
    controlId: "discount-add",
  },
  // ---- Notifications (W3 owns the page; the entry points there) ----
  {
    id: "notif-low-stock",
    label: "نبّهني قبل نفاد المقاس",
    helper: "عندما يتبقى 3 قطع من مقاس معين، سنرسل لك تنبيهاً. يمكنك تغيير الرقم في أي وقت.",
    synonyms: ["نفاد المقاس", "مقاس خلص", "انخفاض المخزون", "تنبيه المخزون", "low stock", "stock alert"],
    route: "/settings/notifications",
    controlId: "notif-low-stock",
  },
  // ---- Sizes & colours: product fields, never settings ----
  {
    id: "size-color",
    label: "المقاسات والألوان",
    helper: "المقاسات تُضاف مع المنتج",
    synonyms: ["مقاس", "مقاسات", "لون", "ألوان", "size", "sizes", "colour", "color", "colors", "colours"],
    route: "/cashier/products/new",
    controlId: "product-sizes",
  },
];

export default shopStaffSearchEntries;
