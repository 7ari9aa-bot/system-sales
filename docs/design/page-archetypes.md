# جرد الصفحات وقوالبها (Page archetypes) — خط الأساس

- **الحالة:** live — مرجع مرحلة التثبيت والقياس من خطة ارتقاء التصميم.
- **مصدر الحقيقة:** الكود عند إنشاء هذا الجرد (`main` عند `773576b`): `frontend/src/App.jsx`،
  `frontend/src/cashier/CashierApp.jsx`، `frontend/src/pages/brandMarketing/routes.js`،
  `frontend/src/components/settings/redesign/settingsRedesignRoutes.jsx`،
  `frontend/src/lib/public-seo-routes.mjs`. لو اختلف هذا الملف عن الكود، الكود يكسب ويُصلَّح الملف.
- **القاعدة:** كل صفحة موصولة براوت لها archetype واحد أساسي. صفحة جديدة بلا archetype
  إما تكشف قالبًا ناقصًا يُعرَّف هنا أولًا، أو هي صفحة زائدة تُدمج/تُحذف.
- **القياس:** `frontend/scripts/design-baseline.mjs` يقرأ هذا الجرد آليًا؟ لا — الجرد مرجع
  بشري، والسكربت يقيس الكود (ألوان خارج tokens، تباين، أهداف لمس، خطوط صغيرة، لقطات).
  تشغيله وحدوده في آخر الملف.

## القوالب

القوالب التسعة الأساسية من خطة الارتقاء، وثلاثة امتدادات فرضها الجرد نفسه
(صفحات حقيقية لا تجد قالبًا في التسعة):

| Archetype | لِمَ | هيكله الحاكم |
|---|---|---|
| شاشة عمل (work surface) | مهمة وعميل واقف | مناطق ثابتة لا تلتف، فعل مهيمن واحد، شريط مال لاصق عند وجود مال |
| دفتر/سجل (ledger) | مراجعة زمنية | فواصل يوم/وردية، إجماليات فرعية، عمود مال مهيمن، فلاتر في URL |
| لوحة قرار (decision) | سؤال وجواب وفعل | إجابات أولًا، كروت ذكية بمقارنة وفترة وفعل، رسم واحد لكل سؤال |
| كتالوج (catalog) | تصفح واختيار | صورة/بطاقة قطعة حقيقية، شارة مشكلة واحدة، أفعال جماعية |
| محادثة (conversation) | قراءة ورد | عمود قراءة محدود، كومبوزر منضبط، كروت قرار داخل الشات؛ داخل القناة طبق الأصل |
| إعدادات (settings) | ضبط بثقة | رأس صفحة + أقسام بعناوين + صفوف كنترول + حالة حفظ + معاينة حيث تنفع |
| مراجعة/اعتماد (review) | قرار على محتوى | مسرح معاينة طبق أصل + قائمة جانبية + اعتماد/تعديل/رفض بكيبورد |
| تقويم/جدولة (calendar) | قرار زمني | شبكة أيام/أسابيع بالصور والحالة، لا قائمة نصية |
| حالة/امتثال (status) | وضع نظام | ملخص حالة فوق، خطوة تالية واحدة لكل حالة، ترتيب بالخطورة |
| دخول (auth) — امتداد | إثبات هوية بلا تشتيت | عمود واحد، فعل واحد، أخطاء تشرح الخطوة التالية |
| تأهيل (onboarding) — امتداد | أول قيمة بسرعة | خطوات معلنة، تقدم ظاهر، تخطٍّ صريح لا فخ |
| عام/تسويقي (public) — امتداد | إقناع زائر | بانر وهرمية تسويقية؛ القانوني منه (خصوصية/شروط/حذف بيانات) نص مقروء لا زخرفة |

الكثافتان المعلنتان: «عمل» (POS/مرتجع/استبدال/إنبوكس/إدخال منتج) و«سجل/إعدادات»
(باقي المنصة). أهداف اللمس: ≥44px موبايل، ≥40px تشغيل.

## المنصة (داشبورد)

| الراوت | الملف | Archetype | ملاحظة قياس |
|---|---|---|---|
| `/dashboard` | `pages/Home.jsx` (+ `apparel/dashboard/ApparelDashboard.jsx` للملابس) | لوحة قرار | لقطة حرجة فاتح/داكن |
| `/setup` | `pages/SetupChecklist.jsx` | تأهيل | |
| `/notifications` | `pages/Notifications.jsx` | دفتر/سجل | الوارد؛ تفضيلات التنبيه في الإعدادات |
| `/customers` | `pages/Customers.jsx` | كتالوج (علاقات) | الخطة: شرائح وآخر رسالة لا جدول محاسبة |
| `/sales-assistant` | `pages/SalesAssistant.jsx` | محادثة | صوت وشات نظام واحد؛ العائم ليس صفحة |
| `/analytics` و`/analytics/:metricId` | `pages/Analytics.jsx` (+ `AnalyticsDetail.jsx`) | لوحة قرار | لقطة حرجة |
| `/products/intake` | `products/intake/ProductIntake.jsx` | شاشة عمل | موبايل أولًا |
| `/website` | `pages/Websites.jsx` | حالة/امتثال | مؤشر لمنصة مواقع خارجية، لا باني مواقع |
| `/owner` | `pages/OwnerConsole.jsx` (+ `OwnerSitesPlatform.jsx`) | حالة/امتثال | كونسول مالك المنصة لا التاجر |
| `*` | `lib/PageNotFound.jsx` | حالة/امتثال | |

تحويلات قديمة ليست صفحات: `/products*` و`/inventory` و`/pos` و`/orders*` للكاشير،
`/plans` لإعدادات الخطط، `/usage` لإعدادات الوكيل، `/marketing*` لتسويق البراند.

## المحادثات والقنوات (طبق الأصل داخل القناة)

| الراوت | الملف | Archetype |
|---|---|---|
| `/inbox` | `pages/Inbox.jsx` (+ `pages/inbox/InboxWorkspace.jsx`) | محادثة |
| `/instagram/direct/*` | `pages/instagram/InstagramDirectPage.jsx` | محادثة |
| `/instagram/activity` | `pages/instagram/InstagramActivityPage.jsx` | دفتر/سجل |
| `/instagram/profile` و`/instagram/p/:postId` | `pages/instagram/InstagramProfilePage.jsx` | كتالوج |
| `/instagram/u/:customerId` | `pages/instagram/InstagramUserPage.jsx` | كتالوج (ملف عميل) |
| `/instagram/settings` | `pages/instagram/InstagramSettingsPage.jsx` | إعدادات (داخل القناة) |
| `/facebook/posts` و`/facebook/posts/:postId` | `pages/facebook/FacebookPostsPage.jsx` | كتالوج |
| `/facebook/activity` | `pages/facebook/FacebookActivityPage.jsx` | دفتر/سجل |
| `/facebook/reels` | `pages/facebook/FacebookReelsPage.jsx` | كتالوج |
| `/facebook/insights` | `pages/facebook/FacebookInsightsPage.jsx` | لوحة قرار |
| `/facebook/messages*` | `pages/facebook/FacebookMessagesRedirect.jsx` | تحويل للإنبوكس، ليست صفحة |

## الكاشير (`/cashier/*` — `cashier/routes/_authed/`)

| الراوت | الملف | Archetype |
|---|---|---|
| `pos` | `pos.jsx` | شاشة عمل |
| `exchanges` | `exchanges.index.jsx` | شاشة عمل |
| `exchanges/log` | `exchanges.log.jsx` | دفتر/سجل |
| `returns` | `returns.index.jsx` | شاشة عمل |
| `returns/log` | `returns.log.jsx` | دفتر/سجل |
| `sales` | `sales.index.jsx` | دفتر/سجل (صفوف حقيقية فقط) |
| `sales/:invoiceId` | `sales.$invoiceId.jsx` | دفتر/سجل (تفاصيل فاتورة) |
| `products` | `products.index.jsx` | كتالوج |
| `products/new` | `products.new.jsx` | كتالوج (نموذج إنشاء) |
| `products/:productId/edit` | `products.$productId.edit.jsx` | كتالوج (نموذج تعديل) |
| `inventory` | `inventory.index.jsx` | لوحة قرار |
| `inventory/movements` | `inventory.movements.jsx` | دفتر/سجل |
| `inventory/stocktake` | `inventory.stocktake.jsx` | شاشة عمل |
| `inventory/import` | `inventory.import.jsx` | شاشة عمل (استيراد) |
| `labels` | `labels.jsx` | شاشة عمل (طباعة) |
| `purchases` | `purchases.jsx` | دفتر/سجل |
| `suppliers` | `suppliers.jsx` | دفتر/سجل |
| `supplier-returns` | `supplier-returns.jsx` | دفتر/سجل |
| `expenses` | `expenses.jsx` | دفتر/سجل |
| `reports` | `reports.jsx` | لوحة قرار |
| `shifts` | `shifts.jsx` | دفتر/سجل (حالة وردية) |
| `activity-log` | `activity-log.jsx` | دفتر/سجل |

الجداول المرسومة ذات الـ10 صفوف: المرتجع والاستبدال فقط، بقرار ثابت.

## تسويق البراند (`/brand-marketing/*`)

| الراوت | الملف (`pages/brandMarketing/`) | Archetype |
|---|---|---|
| (الجذر) و`chat/:threadId?` | `chat/BrandMarketingChat.jsx` | محادثة |
| `review` | `pages/ReviewPage.jsx` | مراجعة/اعتماد |
| `scheduling` | `pages/SchedulingPage.jsx` | تقويم/جدولة |
| `studio` | `pages/StudioPage.jsx` | كتالوج |
| `library` | `pages/LibraryPage.jsx` | كتالوج |
| `brand` | `pages/BrandPage.jsx` | حالة/امتثال (هوية البراند) |
| `insights` | `pages/InsightsPage.jsx` | لوحة قرار |
| `accounts` | `pages/AccountsPage.jsx` | حالة/امتثال |
| `settings` | `pages/SettingsPage.jsx` | إعدادات |
| `campaigns` | `pages/CampaignsPage.jsx` | دفتر/سجل |
| `channels` | `pages/ChannelsPage.jsx` | حالة/امتثال |
| `overview` | `pages/OverviewPage.jsx` | لوحة قرار |

## الإعدادات (`/settings/*`)

| الراوت | الملف | Archetype |
|---|---|---|
| `shop` | `pages/settings/redesign/ShopSettings.jsx` | إعدادات |
| `shop/branches/:branchId` | `pages/settings/redesign/BranchSettings.jsx` | إعدادات |
| `staff` | `pages/settings/redesign/StaffSettings.jsx` | إعدادات |
| `receipt` | `pages/settings/redesign/ReceiptSettings.jsx` | إعدادات (معاينة حية) |
| `returns` | `pages/settings/redesign/ReturnsSettings.jsx` | إعدادات |
| `channels` و`channels/:channel` | `pages/settings/redesign/ChannelsSettings.jsx` | حالة/امتثال |
| `notifications` | `pages/settings/redesign/NotificationsSettings.jsx` | إعدادات |
| `account` | `pages/settings/redesign/AccountSettings.jsx` | إعدادات |
| `plans` | `pages/settings/redesign/PlansSettings.jsx` | حالة/امتثال (قفل خطة بالاسم واللون) |
| `advanced/einvoice` | `pages/settings/redesign/AdvancedEinvoiceSettings.jsx` | حالة/امتثال |
| `advanced/barcode` | `pages/settings/redesign/AdvancedBarcodeSettings.jsx` | إعدادات |
| `advanced/billing` | `pages/settings/redesign/AdvancedBillingSettings.jsx` | حالة/امتثال |
| `einvoice/receipts` | `pages/settings/SettingsSection.jsx` | دفتر/سجل (طابور إيصالات، غير مدرج) |
| `agents` | `pages/settings/AgentSettings.jsx` | إعدادات (الوكيل) |

باقي مسارات `/settings/*` القديمة تحويلات للصفحات أعلاه، ليست صفحات.

## الدخول والتأهيل

| الراوت | الملف | Archetype |
|---|---|---|
| `/login` | `pages/Login.jsx` | دخول |
| `/register` | `pages/Register.jsx` | دخول (تسجيل بقطاع) |
| `/forgot-password` | `pages/ForgotPassword.jsx` | دخول |
| `/reset-password` | `pages/ResetPassword.jsx` | دخول |
| `/verify-email` | `pages/VerifyEmail.jsx` | دخول (كود لا رابط) |
| `/accept-invitation` | `pages/AcceptInvitation.jsx` | دخول |
| `/confirm-email-change` | `pages/ConfirmEmailChange.jsx` | دخول |
| `/choose-app` | `pages/ChooseApp.jsx` | تأهيل |
| `/apps/new` | `pages/NewApp.jsx` | تأهيل |

## العام/التسويقي (`/{country}/{lang}/…` + مسارات قديمة بلا بادئة)

كلها داخل `pages/Fihrist.jsx` وملفات `pages/fhrist/`، والفهرس القانوني
`lib/public-seo-routes.mjs` (مصر/السعودية كاملة، الإمارات/قطر قائمة انتظار،
الجذر `/` محدد سوق/لغة):

- تسويقي: home، product، features، conversations، context، assistant، automation،
  pricing، support، contact-sales، download، apps، apps/apparel، apps/restaurants،
  apps/pharmacies، solutions (+7 صفحات حلول)، blog (+10 مقالات).
- قانوني/امتثال داخل نفس القالب: security، privacy، terms، data-deletion.

## ملفات صفحات غير موصولة (ديون، لا صفحات)

- حُذفت في مرحلة التثبيت بعد إثبات عدم التوصيل: `pages/Product.jsx` و`pages/Security.jsx`
  (نظيراهما الحيّان في `pages/fhrist/`) و`pages/Usage.jsx` (راوته يحوّل لإعدادات الوكيل).
- باقية في الشجرة خارج نطاق هذه المرحلة، تُحسم عند دمج نظام صفحة الإعدادات الواحد:
  صفحات إعدادات قديمة (`pages/settings/ProfileSettings.jsx`، `WorkspaceSettings.jsx`،
  `TeamSettings.jsx`، `MembersSettings.jsx`، `SecuritySettings.jsx`، `UnifiedSettings.jsx`،
  `ChannelSectionPage.jsx` وغيرها) ما زالت مربوطة باختبارات ومكوّنات، فحذفها قرار مرحلة
  الإعدادات لا مرحلة القياس.
- `components/settings/settingsManifest.js` **ليس ميتًا**: حارس راوت الإعدادات الحي
  (`SettingsRedesignLayout.jsx`) و`ScopeBadge` و`SettingsSection` (طابور الإيصالات)
  يقرؤونه. حذفه قبل نقل الحارس يكسر الحارس؛ يُنقل ثم يُحذف في مرحلة الإعدادات.

## خط الأساس والقياس

```bash
cd frontend
node scripts/design-baseline.mjs                 # تقرير ثابت: ألوان/تباين/لمس/خطوط
node scripts/design-baseline.mjs --screenshots   # + لقطات (يحتاج بناءً يعمل على BASE_URL)
```

- التقرير تقريري فقط: يخرج بصفر دائمًا ما لم يُمرَّر `--strict` (بوابة مستقبلية بعد
  اعتماد النظام، ليست مفعّلة الآن). في CI يعمل كوظيفة `design-baseline` غير حاجبة
  ويرفع التقرير واللقطات كـartifact.
- حدود القياس الثابت معلنة في التقرير نفسه: عدّ الألوان نصّي (لا يرى لونًا محسوبًا وقت
  التشغيل)، وأهداف اللمس من كلاسات الارتفاع/العرض (لا من التخطيط الفعلي)، والتباين من
  أزواج tokens معرّفة لا من كل نص مرسوم. اللقطات للمسارات العامة والدخول؛ الصفحات
  المحمية تحتاج بيئة بيانات (mock API أو backend تجريبي) وتُدرج في التقرير كـ«لم تُصوَّر»
  بسببها بدل ادعاء تغطية.
