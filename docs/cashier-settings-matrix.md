# مصفوفة قرارات إعدادات المحل — كل مفتاح في registry.py

مولّدة بالقياس على الكود مش بالرأي. لكل مفتاح: مواقع القراءة في الخادم، مواقع القراءة في الواجهة، وعدد القراءات اللي القيمة فيها بتدخل **شرط** (if/مقارنة/raise/min/max) — يعني الإعداد بيغيّر مسار التنفيذ.

**الحكم** مشروع من القياس: `منطق` = القيمة بتدخل شرط فبتغيّر السلوك؛ `مخرج` = القيمة بتدخل مخرج (مستند/برومبت/إيصال) وده أثر حقيقي برضه، ومسجّل بسبب مكتوب تحت. `+ واجهة` = ليها قراءة في `frontend/src`.

إجمالي المفاتيح: **134** · لها قراءة في الخادم: **134** · بتغيّر مسار التنفيذ: **127** · بتدخل مخرج بس: **7** · ليها قراءة في الواجهة: **89**

| المفتاح | قراءات الخادم | الواجهة | قراءات فيها شرط | أول موقع قراءة | الحكم |
|---|---|---|---|---|---|
| `business.legal_name` | 3 | 13 | 2 | `app/modules/pos/eta_adapter.py:99` | منطق + واجهة |
| `business.trade_name` | 5 | 33 | 4 | `app/modules/identity/services/auth.py:501` | منطق + واجهة |
| `business.tax_id` | 3 | 21 | 2 | `app/modules/pos/eta_adapter.py:100` | منطق + واجهة |
| `business.commercial_register` | 2 | 4 | 1 | `app/modules/pos/receipt_settings.py:28` | منطق + واجهة |
| `business.phone` | 3 | 34 | 2 | `app/modules/pos/receipt_settings.py:24` | منطق + واجهة |
| `business.email` | 2 | 7 | 1 | `app/modules/pos/receipt_settings.py:26` | منطق + واجهة |
| `business.website` | 2 | 9 | 1 | `app/modules/pos/receipt_settings.py:27` | منطق + واجهة |
| `business.address.line1` | 2 | 7 | 1 | `app/modules/pos/receipt_settings.py:22` | منطق + واجهة |
| `business.address.city` | 3 | 7 | 2 | `app/modules/pos/receipt_settings.py:23` | منطق + واجهة |
| `business.address.postal_code` | 2 | 6 | 1 | `app/modules/pos/receipt_settings.py:29` | منطق + واجهة |
| `business.type` | 4 | 6 | 3 | `app/core/shop_type.py:100` | منطق + واجهة |
| `business.vertical` | 17 | 18 | 16 | `app/core/shop_type.py:96` | منطق + واجهة |
| `business.setup_state` | 1 | 2 | 1 | `app/core/activity_setup.py:40` | منطق + واجهة |
| `reports.managers_see_profit` | 1 | 9 | 1 | `app/core/profit_report.py:501` | منطق + واجهة |
| `business.terms_accepted_at` | 1 | 0 | 1 | `app/core/activity_setup.py:41` | منطق |
| `pos.require_customer` | 4 | 5 | 2 | `app/modules/pos/service.py:2146` | منطق + واجهة |
| `einvoice.eta_enabled` | 1 | 21 | 0 | `app/modules/pos/eta_adapter.py:66` | مخرج + واجهة |
| `einvoice.settings_confirmed` | 1 | 17 | 1 | `app/modules/pos/eta_adapter.py:74` | منطق + واجهة |
| `einvoice.prices_include_vat` | 1 | 15 | 0 | `app/modules/pos/eta_adapter.py:67` | مخرج + واجهة |
| `einvoice.default_payment_method` | 1 | 13 | 0 | `app/modules/pos/eta_adapter.py:68` | مخرج + واجهة |
| `einvoice.split_payment_rule` | 1 | 10 | 1 | `app/modules/pos/eta_adapter.py:73` | منطق + واجهة |
| `einvoice.vat_category` | 1 | 15 | 0 | `app/modules/pos/eta_adapter.py:69` | مخرج + واجهة |
| `einvoice.unit_code` | 1 | 10 | 1 | `app/modules/pos/eta_adapter.py:70` | منطق + واجهة |
| `einvoice.delivery_mode` | 1 | 12 | 1 | `app/modules/pos/eta_adapter.py:71` | منطق + واجهة |
| `einvoice.warn_hours_before_deadline` | 2 | 11 | 2 | `app/modules/einvoice/providers/eta/delivery.py:94` | منطق + واجهة |
| `einvoice.branch_code` | 1 | 20 | 1 | `app/modules/pos/eta_adapter.py:84` | منطق + واجهة |
| `einvoice.activity_code` | 1 | 14 | 1 | `app/modules/pos/eta_adapter.py:85` | منطق + واجهة |
| `einvoice.branch_governate` | 1 | 10 | 1 | `app/modules/pos/eta_adapter.py:87` | منطق + واجهة |
| `einvoice.branch_region_city` | 1 | 10 | 1 | `app/modules/pos/eta_adapter.py:88` | منطق + واجهة |
| `einvoice.branch_street` | 1 | 12 | 1 | `app/modules/pos/eta_adapter.py:89` | منطق + واجهة |
| `einvoice.branch_building_number` | 1 | 10 | 1 | `app/modules/pos/eta_adapter.py:90` | منطق + واجهة |
| `pos.cash_movement_limit` | 1 | 8 | 1 | `app/modules/pos/service.py:487` | منطق + واجهة |
| `pos.max_discount_pct` | 4 | 11 | 3 | `app/modules/pos/service.py:1201` | منطق + واجهة |
| `pos.allow_hold_cart` | 2 | 5 | 1 | `app/modules/pos/service.py:3397` | منطق + واجهة |
| `pos.return_max_days` | 13 | 11 | 9 | `app/modules/pos/receipt_settings.py:41` | منطق + واجهة |
| `pos.exchange_max_days` | 8 | 5 | 7 | `app/modules/pos/receipt_settings.py:40` | منطق + واجهة |
| `pos.return_restock_default` | 2 | 5 | 2 | `app/modules/pos/service.py:1092` | منطق + واجهة |
| `pos.refund_cash_only` | 1 | 5 | 1 | `app/modules/pos/service.py:4438` | منطق + واجهة |
| `pos.return_reasons` | 4 | 8 | 4 | `app/modules/pos/service.py:1093` | منطق + واجهة |
| `pos.take_payments` | 12 | 6 | 12 | `app/modules/pos/service.py:396` | منطق |
| `pos.allow_record_only_sales` | 1 | 5 | 1 | `app/modules/pos/service.py:4013` | منطق + واجهة |
| `pos.payment_methods` | 1 | 8 | 1 | `app/modules/pos/service.py:1009` | منطق + واجهة |
| `pos.settle_payment_methods` | 5 | 5 | 5 | `app/modules/pos/service.py:1938` | منطق + واجهة |
| `pos.allow_sale_on_account` | 2 | 6 | 2 | `app/modules/pos/service.py:1043` | منطق + واجهة |
| `pos.reference_required_methods` | 3 | 9 | 3 | `app/modules/pos/service.py:1054` | منطق |
| `pos.variance_reason_required` | 2 | 6 | 2 | `app/modules/pos/service.py:1983` | منطق + واجهة |
| `imports.legacy_csv_endpoint` | 1 | 0 | 1 | `app/modules/catalog/routers/imports.py:57` | منطق |
| `pos.variance_approval_threshold` | 2 | 7 | 2 | `app/modules/pos/service.py:1989` | منطق + واجهة |
| `inventory.auto_reserve` | 8 | 4 | 6 | `app/modules/orders/service.py:665` | منطق |
| `inventory.expiry_alert_days` | 3 | 2 | 2 | `app/modules/inventory/services/expiry.py:57` | منطق |
| `inventory.dead_stock_days` | 3 | 2 | 2 | `app/core/dead_stock_report.py:80` | منطق |
| `inventory.reserve_ttl_minutes` | 3 | 2 | 2 | `app/modules/orders/service.py:98` | منطق |
| `inventory.fifo_enabled` | 4 | 2 | 1 | `app/modules/inventory/services/valuation.py:225` | منطق |
| `inventory.track_locations` | 3 | 2 | 1 | `app/modules/inventory/services/locations.py:72` | منطق |
| `inventory.show_warehouse_transfers` | 4 | 2 | 4 | `app/modules/inventory/services/screens.py:33` | منطق |
| `inventory.show_channel_allocation` | 4 | 2 | 4 | `app/modules/inventory/services/screens.py:34` | منطق |
| `inventory.quality_check_on_receipt` | 3 | 2 | 1 | `app/modules/purchasing/service.py:632` | منطق |
| `inventory.stocktake_approval_required` | 2 | 2 | 1 | `app/modules/inventory/services/stocktakes.py:349` | منطق |
| `inventory.safety_stock_default` | 3 | 2 | 3 | `app/modules/inventory/services/replenishment.py:95` | منطق |
| `inventory.low_stock_threshold` | 1 | 6 | 1 | `app/modules/inventory/stock_view.py:53` | منطق + واجهة |
| `purchasing.approval_required` | 4 | 1 | 3 | `app/modules/purchasing/service.py:538` | منطق |
| `purchasing.approval_threshold` | 3 | 1 | 3 | `app/modules/purchasing/service.py:540` | منطق |
| `purchasing.allow_partial_receipt` | 3 | 1 | 2 | `app/modules/purchasing/service.py:1224` | منطق |
| `purchasing.allow_over_receipt` | 2 | 1 | 2 | `app/modules/purchasing/service.py:1221` | منطق |
| `purchasing.centralized` | 2 | 1 | 2 | `app/modules/purchasing/service.py:541` | منطق |
| `orders.reserve_on` | 4 | 3 | 2 | `app/modules/orders/service.py:666` | منطق |
| `orders.deduct_stock_on` | 5 | 3 | 4 | `app/modules/orders/service.py:1190` | منطق |
| `pricing.price_lists_enabled` | 2 | 2 | 1 | `app/modules/pricing/service.py:50` | منطق |
| `pricing.quantity_tiers_enabled` | 3 | 2 | 2 | `app/modules/pricing/service.py:51` | منطق |
| `pricing.round_prices_to` | 2 | 4 | 1 | `app/modules/pricing/service.py:52` | منطق |
| `pricing.allow_price_below_cost` | 2 | 3 | 1 | `app/modules/pricing/service.py:53` | منطق |
| `pricing.auto_apply_offers` | 2 | 5 | 2 | `app/modules/pricing/service.py:54` | منطق + واجهة |
| `pricing.stacked_discounts` | 2 | 5 | 2 | `app/modules/pricing/service.py:55` | منطق + واجهة |
| `pricing.max_order_discount_pct` | 2 | 5 | 2 | `app/modules/pricing/service.py:56` | منطق + واجهة |
| `print.paper_width` | 5 | 9 | 3 | `app/modules/pos/receipt_settings.py:30` | منطق + واجهة |
| `print.show_logo` | 2 | 7 | 1 | `app/modules/pos/receipt_settings.py:31` | منطق + واجهة |
| `print.header_text` | 3 | 8 | 2 | `app/modules/pos/receipt_settings.py:32` | منطق + واجهة |
| `print.footer_text` | 3 | 9 | 2 | `app/modules/pos/receipt_settings.py:33` | منطق + واجهة |
| `print.copies` | 5 | 14 | 3 | `app/modules/pos/receipt_settings.py:34` | منطق + واجهة |
| `print.show_tax_detail` | 2 | 8 | 1 | `app/modules/pos/receipt_settings.py:35` | منطق + واجهة |
| `print.barcode_format` | 2 | 17 | 2 | `app/modules/pos/receipt_settings.py:36` | منطق + واجهة |
| `print.label_size` | 2 | 7 | 2 | `app/modules/pos/receipt_settings.py:37` | منطق + واجهة |
| `print.label_show_price` | 2 | 7 | 2 | `app/modules/pos/receipt_settings.py:38` | منطق + واجهة |
| `print.invoice_prefix` | 2 | 10 | 2 | `app/modules/pos/receipt_settings.py:39` | منطق + واجهة |
| `notifications.low_stock_alert` | 3 | 11 | 2 | `app/modules/settings/presets.py:72` | منطق + واجهة |
| `notifications.order_received` | 6 | 10 | 4 | `app/modules/orders/service.py:834` | منطق + واجهة |
| `customer_agent.enabled` | 1 | 3 | 1 | `app/modules/ai/hooks.py:232` | منطق + واجهة |
| `customer_agent.formality` | 2 | 3 | 0 | `app/modules/ai/hooks.py:571` | مخرج + واجهة |
| `customer_agent.response_language` | 2 | 3 | 0 | `app/modules/ai/hooks.py:572` | مخرج + واجهة |
| `customer_agent.handoff_enabled` | 4 | 3 | 4 | `app/modules/ai/agents/customer/tools/support.py:251` | منطق + واجهة |
| `customer_agent.max_turns_before_handoff` | 1 | 3 | 1 | `app/modules/ai/hooks.py:602` | منطق + واجهة |
| `customer_agent.show_prices` | 4 | 3 | 3 | `app/modules/ai/agents/customer/tools/catalog.py:298` | منطق + واجهة |
| `customer_agent.show_stock` | 4 | 3 | 3 | `app/modules/ai/agents/customer/tools/catalog.py:299` | منطق + واجهة |
| `analytics_agent.enabled` | 2 | 5 | 2 | `app/modules/ai/agents/sales_intelligence/agent.py:485` | منطق + واجهة |
| `analytics_agent.default_period` | 3 | 3 | 2 | `app/modules/ai/agents/sales_intelligence/agent.py:522` | منطق + واجهة |
| `analytics_agent.include_branches` | 2 | 5 | 2 | `app/modules/ai/agents/sales_intelligence/agent.py:535` | منطق + واجهة |
| `analytics_agent.min_confidence` | 2 | 3 | 2 | `app/modules/ai/agents/sales_intelligence/agent.py:657` | منطق + واجهة |
| `voice.transcript_retention_days` | 1 | 4 | 1 | `app/workers/scheduler_worker.py:1394` | منطق + واجهة |
| `organization.fiscal_year_start_month` | 3 | 11 | 3 | `app/core/organization_settings.py:25` | منطق + واجهة |
| `organization.multi_branch` | 2 | 7 | 1 | `app/modules/identity/services/hierarchy.py:244` | منطق + واجهة |
| `organization.max_branches` | 2 | 0 | 1 | `app/modules/identity/services/hierarchy.py:244` | منطق |
| `organization.default_language` | 3 | 11 | 3 | `app/core/organization_settings.py:23` | منطق + واجهة |
| `organization.brand_color` | 3 | 13 | 3 | `app/core/organization_settings.py:24` | منطق + واجهة |
| `branch.auto_close_shift` | 1 | 3 | 1 | `app/workers/scheduler_worker.py:1247` | منطق |
| `branch.shift_end_time` | 1 | 3 | 1 | `app/workers/scheduler_worker.py:1251` | منطق |
| `branch.notify_manager_on_variance` | 1 | 2 | 1 | `app/modules/pos/service.py:2039` | منطق |
| `branch.allow_independent_purchasing` | 1 | 2 | 1 | `app/modules/purchasing/service.py:551` | منطق |
| `catalog.sku_format` | 1 | 2 | 1 | `app/modules/catalog/services/variants.py:189` | منطق |
| `catalog.barcode_auto_generate` | 2 | 7 | 2 | `app/modules/catalog/services/variants.py:142` | منطق + واجهة |
| `catalog.size_system` | 1 | 2 | 1 | `app/modules/catalog/apparel/options.py:116` | منطق |
| `catalog.default_tax_rate` | 1 | 9 | 1 | `app/modules/catalog/services/products.py:136` | منطق + واجهة |
| `catalog.show_out_of_stock` | 3 | 2 | 2 | `app/modules/ai/agents/customer/tools/catalog.py:300` | منطق |
| `catalog.max_variants_per_product` | 3 | 2 | 3 | `app/modules/catalog/services/variants.py:78` | منطق |
| `team.default_role` | 2 | 5 | 2 | `app/modules/identity/services/tenant.py:117` | منطق |
| `team.require_2fa` | 3 | 6 | 3 | `app/modules/identity/services/auth.py:673` | منطق + واجهة |
| `team.session_timeout_minutes` | 1 | 7 | 1 | `app/modules/identity/services/auth.py:1321` | منطق + واجهة |
| `team.allow_member_invites` | 2 | 2 | 2 | `app/modules/identity/services/tenant.py:117` | منطق |
| `security.require_strong_passwords` | 2 | 2 | 2 | `app/modules/identity/services/auth.py:138` | منطق |
| `security.api_key_rotation_days` | 1 | 1 | 1 | `app/core/api_key_rotation.py:56` | منطق |
| `security.audit_retention_days` | 1 | 2 | 1 | `app/modules/settings/router.py:631` | منطق |
| `security.ip_allowlist` | 3 | 2 | 3 | `app/modules/identity/deps.py:216` | منطق |
| `billing.auto_renew` | 1 | 2 | 1 | `app/modules/billing/services/subscriptions.py:150` | منطق |
| `billing.notify_before_renewal_days` | 2 | 2 | 2 | `app/modules/billing/services/trial_expiry.py:110` | منطق |
| `notifications.quiet_hours_start` | 3 | 2 | 3 | `app/modules/notifications/digest.py:149` | منطق |
| `notifications.quiet_hours_end` | 3 | 2 | 3 | `app/modules/notifications/digest.py:149` | منطق |
| `notifications.digest_mode` | 4 | 9 | 4 | `app/modules/notifications/digest.py:135` | منطق + واجهة |
| `notifications.email_enabled` | 7 | 8 | 6 | `app/modules/notifications/router.py:180` | منطق + واجهة |
| `notifications.push_enabled` | 7 | 4 | 6 | `app/modules/notifications/router.py:180` | منطق + واجهة |
| `notifications.sound.whatsapp` | 1 | 8 | 1 | `app/modules/notifications/push_tokens.py:85` | منطق + واجهة |
| `notifications.sound.messenger` | 1 | 4 | 1 | `app/modules/notifications/push_tokens.py:86` | منطق + واجهة |
| `notifications.sound.instagram` | 1 | 4 | 0 | `app/modules/notifications/push_tokens.py:87` | مخرج + واجهة |
| `notifications.sound.enabled` | 1 | 9 | 1 | `app/modules/notifications/push_tokens.py:89` | منطق + واجهة |
| `notifications.sound.repeat_urgent` | 1 | 7 | 1 | `app/modules/notifications/push_tokens.py:90` | منطق + واجهة |

## المفاتيح اللي بتدخل مخرج بس — القرار والسبب

ثمانية مفاتيح مفيهاش شرط عند سطر القراءة، فالحكم عليها لازم يكون بسبب مكتوب مش بتخمين: القيمة بتتحوّل لحقل في مستند أو توجيه في برومبت، وأثرها يظهر في المخرج نفسه.

- `einvoice.eta_enabled` (`app/modules/pos/eta_adapter.py:66`) — بيقراه `eta_settings()` وبيتحوّل لـ`EtaSettings.enabled`، والقرار عليه في مستدعي المحوّل (بعت/عدم بعت للفاتورة الإلكترونية).
- `einvoice.prices_include_vat` (`app/modules/pos/eta_adapter.py:67`) — حقل في `EtaSettings` بيدخل بناء حقل السعر في مستند ETA (شامل/غير شامل الضريبة).
- `einvoice.default_payment_method` (`app/modules/pos/eta_adapter.py:68`) — حقل في `EtaSettings` بيدخل `payment.method` في المستند.
- `einvoice.vat_category` (`app/modules/pos/eta_adapter.py:69`) — حقل في `EtaSettings` بيدخل تصنيف الضريبة في بند المستند.
- `tenants.dialect` (عمود المستأجر، يقرأه `resolve_tenant_dialect` في `app/modules/ai/hooks.py`) — بيتبني منه توجيه أسلوب في برومبت وكيل العملاء (فصحى/مصري/خليجي/شامي) فالرد بيتغيّر لهجته. (Phase 2: كان مفتاح `customer_agent.dialect` في الـregistry يقرأ نفس التوجيه من مكان ثانٍ؛ أُزيل وبقي عمود المستأجر هو المصدر الوحيد.)
- `customer_agent.formality` (`app/modules/ai/hooks.py:506`) — بيتبني منه توجيه درجة الرسمية في نفس البرومبت.
- `customer_agent.response_language` (`app/modules/ai/hooks.py:507`) — بيتبني منه توجيه لغة الرد في نفس البرومبت.
- `notifications.sound.instagram` (`app/modules/notifications/push_tokens.py:87`) — اسم نغمة قناة إنستغرام في خريطة `resolve_push_sound`؛ القيمة بتدخل مخرج الإشعار (اسم الصوت المرسل للعميل) والقرار عليها عند التشغيل في الواجهة.
