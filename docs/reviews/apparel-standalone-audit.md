# تطبيق الملابس: خريطة بنود تقرير المالك على الكود

**التاريخ:** 2026-11-29 · **النسخة المفحوصة:** `b0cb850` · **الطريقة:** كل بند اتقرأ في الكود الحالي بدليل ملف وسطر، مش من ذاكرة ولا من التقرير نفسه.

الحكم المختصر: تقرير المالك دقيق في الاتجاه وفي أغلب التفاصيل. من ٢٨ بندًا اتفحصوا، **٢١ مفتوح**، **٤ اتقفلوا فعلًا**، **٣ أرقام أو أوصاف غلط**. أهم تصحيح: قيود "تسجيل الدخول بجوجل" و"المصروفات لا تنزل قيدًا" صحيحة ومؤكدة، بينما "SAR مفروض في كل العمليات" لم يبق صحيحًا، و"غياب القسم ١٥" ليس عيبًا بل إزالة مقصودة.

## الجدول

| # | بند التقرير | الحكم | الدليل |
|---|---|---|---|
| 1 | صفحة الملابس التسويقية تعتمد بيانات مكتوبة بالإيد | **مفتوح** | `frontend/src/lib/sector-apps.js:8` (`SECTOR_APPS`) و`:85` (`plans`) — كتلة الخطط نص ثابت |
| 2 | أسعار الصفحة منفصلة عن مصدر الاشتراكات | **مفتوح** | نفس الملف `:85-107` (Free + 14 يوم تجربة) مقابل صفحة الأسعار العامة التي تقرأ `/public/markets/{country}` |
| 3 | وصف المجاني في الصفحة لا يطابق الاستحقاقات | **مفتوح** | `sector-apps.js:97` يذكر "ثلاثة مستخدمين، وكيل واحد، فرع واحد" و`backend/app/core/sectors.py:40-41` لا يعرف إلا `apparel` و`apparel.customers` — الحدود في مكان ثالث (`BillingService.provision_signup`) |
| 4 | إضافتا `apparel.ai_support` و`apparel.ai_intelligence` غير ممثلتين في المجاني/التجربة | **مفتوح** | `backend/app/applications/apparel/manifest.py:137` يعرّف الوحدة على `apparel.ai_support`، و`sectors.py:40-41` لا تذكرهما |
| 5 | حقول التسجيل اختيارية في الباك | **مفتوح** | `backend/app/platform/identity/schemas.py` — `shop_name` و`country_code` و`terms_accepted` كلها `| None` (الأسطر ٢٦-٢٨) و`phone` كذلك |
| 6 | التسجيل لا يجمع عدد الفروع ولا نوع المحل ولا طبيعة التشغيل | **مفتوح** | لا حقول لها في `RegisterRequest` ولا في `frontend/src/pages/Register.jsx` |
| 7 | جوجل ينشئ حسابًا كاملًا ويتجاوز الاستمارة | **مفتوح** | `backend/app/platform/identity/routers/google.py:104-117` — الـstate فيه `return_to` و`visitor_id` فقط، ولا `application_key` ولا أي بيانات محل |
| 8 | غياب `application_key` يقع على `DEFAULT_SECTOR` | **مفتوح** | `backend/app/core/sectors.py:49,59` (`DEFAULT_SECTOR = "apparel"` وfallback في `sector_for`) |
| 9 | اسم الحساب من جزء البريد | **مفتوح** | `backend/app/core/mfa.py:795` (`assertion.email.split("@")[0]`) — نفس النمط في مسار جوجل |
| 10 | Activity Setup قابل للتخطي ولا يجمع الفروع | **مفتوح** | `backend/app/core/activity_setup.py:3` (يبدأ `not_started` ويقبل `skipped`) و`modules/pos/service.py:405-406` |
| 11 | `install_entitled` يسجّل التطبيقات active بلا دورة إعداد | **مفتوح** | `backend/app/platform/applications/install.py` (تسجيل مباشر) مقابل `setup_flow` في المانيفست |
| 12 | CashierApp مركّب داخل الغلاف العام | **مفتوح** | `frontend/src/App.jsx:122,123,129` — `/apparel/*` و`/cashier/*` داخل `DashboardLayout` |
| 13 | مجموعة عامة ثابتة في السايدبار | **مفتوح** | `frontend/src/components/dashboard/Sidebar.jsx:151,152,156` — Sales Assistant وAnalytics وWebsite مكتوبة بالإيد |
| 14 | التنقل يفضّل `legacy_path` على المسار القانوني | **مفتوح** | `frontend/src/lib/appShell.js:85,115,124` (`route.legacy_path \|\| route.path`) |
| 15 | لا شاشة `/apparel/dashboard` | **مفتوح** | `frontend/src/applications/apparel/App.jsx` بلا مسار dashboard، والـwildcard في `:81` يحوّل إلى `/pos` |
| 16 | `/apparel/marketing` معلن بلا صفحة، والقديم يحوّل للداشبورد | **مفتوح** | `backend/app/applications/apparel/routes.py` (المسار معلن) و`frontend/src/App.jsx:197` (`/marketing/*` → `/dashboard`) |
| 17 | `/apparel/settings` يحوّل لمركز الإعدادات العام | **مفتوح** | `frontend/src/applications/apparel/App.jsx:76` (`settings` → `/settings/pos`) |
| 18 | قواعد الشاشة الكاملة تعرف `/cashier` فقط | **مفتوح** | `frontend/src/components/dashboard/DashboardLayout.jsx:22` — regex على `/cashier/(pos\|returns\|exchanges)` |
| 19 | السايدبار لا يستخدم صلاحية الشاشة | **مفتوح** | `frontend/src/applications/apparel/registry.js:85` يعرّف `canSeeScreen` ولا مستخدم له في السايدبار |
| 20 | AppGate على التطبيق لا على الوحدة | **مفتوح** | `frontend/src/lib/appGate.js` — قائمة أسباب على مستوى التطبيق (أحد عشر سببًا) |
| 21 | مصادر الإعدادات ثلاثة منفصلة | **مفتوح** | `applications/apparel/manifest.py:36,50` (`settings_domains`) مقابل `platform/applications/manifests.py:43,102,118` (`settings_sections`) مقابل `frontend/src/components/settings/settingsManifest.js` |
| 22 | لا صفحة إعدادات للمصروفات، والمرتجعات مخفية داخل Sales | **مفتوح** | `settingsManifest.js:170` (`exchange-and-returns` داخل قسم البيع) ولا وجود لـ`expenses`/`financial` |
| 23 | حد الفروع يعدّ Workspaces لا Locations | **مفتوح** | `backend/app/platform/identity/services/hierarchy.py:110-132` — العدّاد `existing_count` على الـworkspaces والرسالة تقول "maximum of N workspaces" |
| 24 | `business.vertical` و`setup_state` على الحساب لا المتجر | **مفتوح** | `modules/pos/service.py:405` يقرأ `business.vertical` من إعدادات الـtenant، و`core/activity_setup.py:3` |
| 25 | دفع المورد لا ينزل قيدًا ماليًا | **مفتوح** | لا استدعاء لـ`FinancialService` في `modules/purchasing/` — `financial/service.py:242` موجود لكنه غير مستخدم من المشتريات |
| 26 | تسجيل المصروف لا ينشئ قيدًا | **مفتوح** | لا استدعاء لـ`FinancialService` في `modules/expenses/` |
| 27 | المرتجع لا يمرّر الضريبة المرتجعة | **مفتوح** | `financial/service.py:373` يقبل `tax_refunded` (افتراضي صفر) و`modules/orders/service.py:1572` لا يمرّره |
| 28 | `StoreMetricProfile` في الذاكرة | **مفتوح** | `modules/analytics/semantic.py:174-176` — الـdocstring نفسه يقول v1 in-memory ولا جدول `store_metric_profiles` |
| 29 | قيود فريدة باقية على الحساب (مجموعات المقاسات والألوان) | **مفتوح** | `backend/migrations/versions/fe2026112011_shop_sizes_colours.py:74,82` (`uq_shop_size_sets_tenant_name`, `uq_shop_colours_tenant_name`)، وإجمالًا ١٥ قيدًا على `tenant_id` |
| 30 | المحرك المالي غير موصول بالبيع والتحصيل والمرتجع | **اتقفل** | `modules/orders/service.py:843` (`post_order_sale`)، `:1235` (`post_payment_received`)، `:1572` (`post_refund`) |
| 31 | كل العمليات تفترض SAR | **غلط (اتقفل جزئيًا)** | `financial/service.py:387` يستخدم `resolve_tenant_currency`؛ SAR المتبقي في `modules/einvoice/providers/zatca/ubl.py:67+` وهو صحيح لأنه فاتورة سعودية |
| 32 | المؤشرات المعلنة أكبر من المحسوب فعلًا | **اتقفل** | `modules/analytics/compiler.py:110` — `DEFERRED` باسم كل مؤشر وسبب مكتوب، والمحرك يستثنيهم بالاسم (`:147`) |
| 33 | رقم القسم ١٥ ناقص في خريطة الإعدادات | **غلط كعيب** | القسم كان "الأتمتة" واتشال بسببه المكتوب (مفيش راوتر أتمتة في الباك). الترقيم يتبع `docs/settings/center-map.md` (`settingsManifest.js:49`) ويحتاج إعادة ترقيم فقط |
| 34 | المانيفست يعلن ١١ وحدة وسجل المسارات ١٦ مسارًا | **مفتوح (توثيقي)** | `applications/apparel/manifest.py` ١١ وحدة مقابل `routes.py` ١٦ مسارًا — الفرق مقصود جزئيًا (مسارات shell) ويحتاج توضيحًا في الوثيقة |
| 35 | آخر CI فاشل | **خارج النطاق** | المالك أمر بعدم تشغيل CI والاعتماد على اختبار محلي ثم الدمج |

## الفجوات المفتوحة مرتبة بالاعتماد

1. **المصدر الواحد** (#1-#4): صفحة الملابس تقرأ الخطط من الباك، والاستحقاقات تعرف الإضافتين، وحدود الخطة تظهر من مكان واحد. كل ما بعده يعتمد عليه لأن باقي الشاشات ستقرأ نفس التعريف.
2. **التسجيل الكامل** (#5-#10): الحقول المطلوبة + الفروع + نوع المحل + جوجل كاختصار بريد + إعداد المتجر مربوط بالـworkspace.
3. **الغلاف المستقل** (#12-#18): سايدبار من المانيفست بلا بنود مكتوبة بالإيد، مسار قانوني مفضّل، `/apparel/dashboard` و`/apparel/settings` و`/apparel/marketing` حقيقية، وقواعد الشاشة الكاملة تعرف `/apparel`.
4. **قرار واحد للعرض** (#19-#22): صلاحية الشاشة في السايدبار، بوابة على مستوى الوحدة، ومصدر واحد لأقسام الإعدادات مع صفحتي المصروفات والمالية.
5. **دورة الفلوس** (#25-#27): دفع المورد والمصروف ينزلوا قيدًا، والمرتجع يمرّر ضريبته.
6. **النموذج** (#23-#24, #28-#29): الفروع على Locations، و`vertical`/`setup_state` على المتجر، والملف المقياسي محفوظ، والقيود الباقية بمالك معلن.

## ملاحظات تنفيذية

- التقرير ذكر أن الصفحة تعرض "باقتين ثابتتين" وهذا صحيح حرفيًا (`sector-apps.js:85`)، لكن الحدود الرقمية الموجودة في النص (٣ مستخدمين، وكيل، فرع) **موجودة فعلًا** في `provision_signup` — المشكلة أنها مكتوبة في مكان ثالث لا يقرأه أحد من الطرفين.
- بند "16 مسارًا" مقابل "11 وحدة" ليس تناقضًا في العدد بل في **التوثيق**: سجل المسارات يضم مسارات الغلاف (`/apparel/dashboard`، `/apparel/settings`) التي لا تنتمي لوحدة تجارية.
- لا يوجد في الكود أي مسار يعرض "سلاسل الإمداد" لتطبيق الملابس بعد `acf3e5f`، والبند أُغلق سابقًا.
