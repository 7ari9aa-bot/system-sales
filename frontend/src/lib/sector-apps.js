// تطبيقات القطاعات: تطبيق واحد لكل نوع نشاط، وكل واحد بياخد صفحته الكاملة.
//
// القاعدة: الصفحة بتقول اللي الكود بيعمله فعلاً. اللي لسه مش مبني بيتكتب «قريباً»
// ومابيتوعدش بيه، والقطاع اللي مش مبني مابيديش زرار تسجيل — عشان اللي يسجّل
// مايدخلش متجر فاضي. مفاتيح `modules` بتشاور على نفس مفاتيح السجل في الخلفية
// (backend/app/platform/applications + registry)، والخطط من app/platform/billing.

export const SECTOR_APPS = {
  apparel: {
    slug: 'apparel',
    status: 'live',
    name: { ar: 'تطبيق الملابس', en: 'Apparel' },
    kicker: { ar: 'محل الملابس', en: 'Clothing store' },
    seo: {
      title: { ar: 'تطبيق الملابس | نظام بيع ومخزون لمحل ملابس', en: 'Apparel | A clothing store POS and stock system' },
      description: {
        ar: 'تطبيق الملابس: كتالوج بمقاسات وكاشير ومخزون وأرصدة وعملاء ومحادثات ومشتريات. تختاره في التسجيل فيفتح الحساب بمزاياه.',
        en: 'The apparel application: sized catalog, till, stock, balances, customers, conversations and purchasing. Pick it at sign-up.',
      },
    },
    tagline: {
      ar: 'من أول مقاس على الرف لحد آخر فاتورة في الكاشير.',
      en: 'From the first size on the shelf to the last receipt at the till.',
    },
    description: {
      ar: 'تطبيق واحد بيمسك المحل كله: المنتجات بمقاساتها وألوانها، والأرصدة اللي بتتحرك مع كل بيع ومرتجع، والكاشير اللي بيبيع من الديسكتوب والموبايل، والعملاء ومحادثاتهم، والمشتريات والموردين، والتقارير اللي بتقولك إيه اللي ماشي وإيه اللي قاعد على الرف.',
      en: 'One application holds the whole store: products with their sizes and colours, balances that move with every sale and return, a till that runs on desktop and mobile, customers and their conversations, purchasing and suppliers, and reports that say what is moving and what is sitting on the shelf.',
    },
    highlights: {
      ar: ['مقاسات وألوان وباركود وصور لكل منتج', 'كاشير بيشتغل أوفلاين ويرجع يزامن', 'مرتجعات بترجّع القطعة للمخزون وللعميل'],
      en: ['Sizes, colours, barcodes and photos per product', 'A till that keeps selling offline and syncs back', 'Returns that put the piece back in stock and on the customer file'],
    },
    capabilities: [
      {
        title: { ar: 'الكتالوج والمقاسات', en: 'Catalog and sizes' },
        body: {
          ar: 'منتج واحد بعدة مقاسات وألوان، تصنيفات وماركات، باركود وصور، وسعر بيع وتكلفة. البحث بالاسم أو الباركود من الكاشير مباشرة.',
          en: 'One product with several sizes and colours, categories and brands, barcodes and photos, a selling price and a cost. Search by name or barcode straight from the till.',
        },
      },
      {
        title: { ar: 'المخزون والأرصدة', en: 'Stock and balances' },
        body: {
          ar: 'رصيد لكل مقاس، بيتحرك مع البيع والمرتجع والاستلام والتسوية. حد تنبيه لكل منتج وقائمة نواقص قبل ما تبيع آخر قطعة.',
          en: 'A balance per size that moves with sales, returns, receipts and adjustments. A threshold per product and a shortage list before the last piece goes.',
        },
      },
      {
        title: { ar: 'الكاشير والبيع', en: 'The till' },
        body: {
          ar: 'فاتورة سريعة، خصم مسموح بحدود، أكثر من طريقة دفع، ورد فوري لو النت قطع. جلسة كاشير مفتوحة ومقفولة بسجل، وتقفيل يومي بالفرق.',
          en: 'A fast receipt, a discount with a limit, several payment methods, and instant answers when the connection drops. A cashier session opened and closed with a record, and a daily close with the difference.',
        },
      },
      {
        title: { ar: 'العملاء والمحادثات', en: 'Customers and conversations' },
        body: {
          ar: 'ملف عميل واحد بيجمع مشترياته ومرتجعاته ومحادثاته على واتساب وماسنجر وإنستجرام، ومتابعة اللي سكتوا. الوكيل بيرد من نفس الملف.',
          en: 'One customer file that gathers purchases, returns and conversations from WhatsApp, Messenger and Instagram, plus follow-up on the ones who went quiet. The agent answers from the same file.',
        },
      },
      {
        title: { ar: 'المشتريات والموردين', en: 'Purchasing and suppliers' },
        body: {
          ar: 'أمر شراء بسعر التكلفة، استلام بيرفع الرصيد، وسجل لكل مورد: أسعاره ومدد توريده. تقدر تعرف القطعة جت منين وراحت فين.',
          en: 'A purchase order at cost, a receipt that raises the balance, and a history per supplier: their prices and lead times. Every piece has a traceable origin.',
        },
      },
      {
        title: { ar: 'الفروع والتحويلات', en: 'Branches and transfers' },
        body: {
          ar: 'أكتر من فرع أو مخزن مركزي، تحويل بينهم بيراجع الفرق قبل الاعتماد، ورصيد منفصل لكل موقع عشان مايختلطش.',
          en: 'More than one branch or a central warehouse, transfers that check the difference before approval, and a separate balance per location so nothing mixes.',
        },
      },
      {
        title: { ar: 'التقارير والربح', en: 'Reports and profit' },
        body: {
          ar: 'مبيعات اليوم والشهر، الأكثر مبيعاً، هامش كل منتج ومقاس، وأداء كل موظف. الأرقام بتتقرأ من دفتر واحد: كل بيع ومرتجع وتحصيل بيتسجلوا في نفس اللحظة.',
          en: 'Sales for the day and the month, the best sellers, the margin per product and size, and each staff member. The numbers come from one ledger: every sale, return and collection is written at the same moment.',
        },
      },
    ],
    modules: ['retail-core', 'retail-purchasing', 'retail-warehouse', 'inventory-advanced', 'customer-engagement', 'ai-support', 'business-intelligence'],
    plans: {
      note: {
        ar: 'الأسعار التفصيلية بتتظبط قبل الإطلاق. اللي تحت هو اللي الحساب بيبدأ بيه فعلاً دلوقتي.',
        en: 'Detailed pricing is being set before launch. What follows is what an account actually starts with today.',
      },
      tiers: [
        {
          code: 'starter',
          name: { ar: 'المجاني', en: 'Free' },
          price: { ar: 'بدون مقابل', en: 'No charge' },
          body: {
            ar: 'دائم، مش تجربة: المتجر وعملاؤه. 3 مستخدمين، وكيل واحد، فرع واحد.',
            en: 'Permanent, not a trial: the store and its customers. Three users, one agent, one branch.',
          },
          items: {
            ar: ['الكتالوج والمقاسات والكاشير', 'المخزون والأرصدة والمرتجعات', 'العملاء والمحادثات والمتابعة', '3 مستخدمين وفرع واحد'],
            en: ['Catalog, sizes and the till', 'Stock, balances and returns', 'Customers, conversations and follow-up', 'Three users and one branch'],
          },
        },
        {
          code: 'pro',
          name: { ar: 'برو', en: 'Pro' },
          price: { ar: '14 يوم تجربة', en: '14-day trial' },
          body: {
            ar: 'كل اللي في المجاني، وبيضيف المشتريات والموردين والمخزن والتحويلات والمخزون المتقدم. لحد 15 مستخدم و5 فروع.',
            en: 'Everything in Free, plus purchasing and suppliers, the warehouse and transfers, and advanced inventory. Up to fifteen users and five branches.',
          },
          items: {
            ar: ['كل حاجة في المجاني', 'المشتريات والموردين', 'المخزن والتحويلات بين الفروع', 'المخزون المتقدم وحدود التنبيه'],
            en: ['Everything in Free', 'Purchasing and suppliers', 'The warehouse and transfers between branches', 'Advanced inventory and alert thresholds'],
          },
        },
      ],
    },
    faq: [
      {
        q: { ar: 'أقدر أبدأ وأنا مش عارف أدير النظام؟', en: 'Can I start without knowing the system?' },
        a: { ar: 'آه. الحساب بيبدأ بالمجاني والمتجر جاهز على طول: تحمّل منتجاتك، وتفتح الكاشير، وتبيع. مفيش خطوة إعداد إجبارية قبل أول فاتورة.', en: 'Yes. The account starts on Free with the store ready: load your products, open the till, and sell. Nothing mandatory stands between you and the first receipt.' },
      },
      {
        q: { ar: 'هل الكاشير بيشتغل من الموبايل؟', en: 'Does the till run on a phone?' },
        a: { ar: 'آه، الكاشير على الديسكتوب والموبايل والأندرويد، وبيشتغل لو النت قطع ويزامن لما يرجع.', en: 'Yes, on desktop, mobile and Android, and it keeps working when the connection drops and syncs when it returns.' },
      },
      {
        q: { ar: 'البيانات بتاعت المحل مين بيشوفها؟', en: 'Who can see the store data?' },
        a: { ar: 'كل حساب معزول لوحده على مستوى قاعدة البيانات، والصلاحية بتتحدد من دور الموظف. الخادم بيرفض الطلب اللي مش من حقه، مش بيخفي زرار بس.', en: 'Every account is isolated at the database level, and permission comes from the staff role. The server refuses a request that is not allowed instead of only hiding a button.' },
      },
    ],
    cta: { ar: 'سجّل تطبيق الملابس', en: 'Start the apparel app' },
  },

  restaurants: {
    slug: 'restaurants',
    status: 'soon',
    name: { ar: 'تطبيق المطاعم', en: 'Restaurants' },
    kicker: { ar: 'مطعم وكافيه', en: 'Restaurant and café' },
    seo: {
      title: { ar: 'تطبيق المطاعم | قائمة وطاولة ومطبخ وتوصيل', en: 'Restaurants | Menu, tables, kitchen and delivery' },
      description: {
        ar: 'تطبيق المطاعم جاي قريباً: قائمة وإضافات وطاولات وتوصيل وتكلفة الطبق من مكوناته. سجّل اهتمامك وهنبلّغك أول ما يفتح.',
        en: 'The restaurants application is coming soon: menu, modifiers, tables, delivery and dish costing. Register your interest.',
      },
    },
    tagline: {
      ar: 'قائمة وطاولة ومطبخ وتوصيل على شاشة واحدة.',
      en: 'Menu, table, kitchen and delivery on one screen.',
    },
    description: {
      ar: 'تطبيق للمطاعم والكافيهات: قائمة بمقاسات وإضافات، طاولات وتيك أواي وتوصيل، طلب بيروح للمطبخ ويتقفل على الطاولة، وتكلفة كل طبق على مكوناته.',
      en: 'An application for restaurants and cafés: a menu with sizes and modifiers, tables, takeaway and delivery, orders that go to the kitchen and close on the table, and each dish costed from its ingredients.',
    },
    highlights: {
      ar: ['قائمة بمقاسات وإضافات لكل صنف', 'طاولة وتيك أواي وتوصيل بنفس الشاشة', 'خصم مكونات المخزن مع كل طبق'],
      en: ['A menu with sizes and modifiers per item', 'Table, takeaway and delivery on one screen', 'Stock ingredients deducted with every dish'],
    },
    planned: {
      ar: ['شاشة مطبخ (KDS) وطابعة تحضير', 'تكلفة الوصفة من مكوناتها', 'تعديل الصنف من غير ما يتقفل الطلب', 'توزيع الشيفتات وبقشيش'],
      en: ['A kitchen display and preparation printer', 'Recipe costing from ingredients', 'Changing an item without closing the order', 'Shift allocation and tips'],
    },
  },

  pharmacies: {
    slug: 'pharmacies',
    status: 'soon',
    name: { ar: 'تطبيق الصيدليات', en: 'Pharmacies' },
    kicker: { ar: 'صيدلية', en: 'Pharmacy' },
    seo: {
      title: { ar: 'تطبيق الصيدليات | صلاحية ودفعات ووصفة', en: 'Pharmacies | Expiry, batches and prescriptions' },
      description: {
        ar: 'تطبيق الصيدليات جاي قريباً: أصناف ومادة فعالة، دفعات وتاريخ صلاحية، بديل للصنف الناقص، ووصفة مربوطة بالفاتورة.',
        en: 'The pharmacies application is coming soon: items, active ingredients, batches, expiry, substitutes and prescriptions.',
      },
    },
    tagline: {
      ar: 'دوا وتاريخ صلاحية ووصفة، مفيش حاجة تفوت.',
      en: 'Medicine, expiry and prescriptions, nothing slips.',
    },
    description: {
      ar: 'تطبيق للصيدليات: أصناف بأسماء تجارية ومادة فعالة، تتبع تاريخ الصلاحية والدفعات، بديل للصنف اللي خلص، وفاتورة بتربط بالوصفة.',
      en: 'An application for pharmacies: items with brand names and active ingredients, batch and expiry tracking, a substitute for what ran out, and a receipt tied to the prescription.',
    },
    highlights: {
      ar: ['دفعة وتاريخ صلاحية لكل علبة', 'بديل فوري للصنف الناقص', 'تنبيه قبل الانتهاء بشهر'],
      en: ['A batch and expiry per box', 'An instant substitute for a missing item', 'An alert a month before expiry'],
    },
    planned: {
      ar: ['ربط الوصفة بالفاتورة', 'إدارة المرتجعات والتالف بدقة', 'تقارير حركة الأصناف الموصوفة', 'صلاحية مزدوجة: للصنف وللعلبة'],
      en: ['Tying a prescription to the receipt', 'Precise returns and damage handling', 'Movement reports for prescribed items', 'Double validity: item and box'],
    },
  },
}

export const SECTOR_ORDER = ['apparel', 'restaurants', 'pharmacies']
