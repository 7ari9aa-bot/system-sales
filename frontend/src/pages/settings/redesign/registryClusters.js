/**
 * Registry clusters that had no designed home (completeness audit
 * 2026-12-08, §A1) — declarative field specs rendered as folded sections
 * on their natural pages (slice B):
 *   shop folded:    inventory 11 + orders 2, purchasing 5, catalog policy 4
 *   returns folded: pricing policy 4
 *   staff:          team policy 3 (incl. require_2fa — previously NO UI),
 *                   reports.managers_see_profit, branch/shift 4
 * Defaults/min/max/enums mirror backend/app/modules/settings/registry.py.
 * Every key saves through the same POST /settings/bulk instant-save path
 * as the rest of the page (useBulkSettings) — no new backend.
 */
// controlId is explicit per field (not derived) so the search-target test
// can verify every search entry lands on a real control in source.
// Named tog, not the i18n helper name: the missing-keys guard would
// read every registry key below as a translation key.
// i18n (live-review round 2): the Arabic label/helper/unit/option text stays
// as the fallback; labelKey/helperKey/unitKey/option.labelKey point at the
// rd.reg.* dictionary entries the renderer resolves with t().
const withKeys = (f) => ({
  ...f,
  labelKey: `rd.reg.${f.key}.label`,
  helperKey: f.helper ? `rd.reg.${f.key}.helper` : undefined,
  unitKey: f.unit ? `rd.reg.${f.key}.unit` : undefined,
  options: f.options?.map((o) => ({ ...o, labelKey: `rd.reg.${f.key}.option.${o.value}` })),
});
const tog = (key, label, def, helper, controlId) =>
  withKeys(controlId ? { key, label, helper, type: "toggle", default: def, controlId }
            : { key, label, helper: undefined, type: "toggle", default: def, controlId: helper });
const n = (key, label, def, min, max, unit, helper, controlId) =>
  withKeys(controlId ? { key, label, helper, type: "number", default: def, min, max, unit, controlId }
            : { key, label, helper: undefined, type: "number", default: def, min, max, unit, controlId: helper });
const sel = (key, label, def, options, helper, controlId) => withKeys({ key, label, helper, type: "select", default: def, options, controlId });
const txt = (key, label, def, helper, type, controlId) => withKeys({ key, label, helper, type, default: def, controlId });

export const INVENTORY_ORDERS = [
  tog("inventory.auto_reserve", "حجز تلقائي للطلبات", true, "القطعة بتتحجز للعميل أول ما الطلب يتعمل.", "reg-inventory-auto-reserve"),
  n("inventory.expiry_alert_days", "تنبيه قرب الانتهاء", 30, 1, 730, "يوم", "reg-inventory-expiry-alert-days"),
  n("inventory.dead_stock_days", "اعتبار الصنف راكد بعد", 60, 7, 730, "يوم بلا بيع", "reg-inventory-dead-stock-days"),
  n("inventory.reserve_ttl_minutes", "مدة الحجز", 15, 5, 43200, "دقيقة", "reg-inventory-reserve-ttl-minutes"),
  tog("inventory.fifo_enabled", "الصرف بالأقدم أولاً (FIFO)", true, "reg-inventory-fifo-enabled"),
  tog("inventory.track_locations", "تفعيل مواقع التخزين", false, "reg-inventory-track-locations"),
  tog("inventory.show_warehouse_transfers", "إظهار التحويلات بين المخازن", true, "reg-inventory-show-warehouse-transfers"),
  tog("inventory.show_channel_allocation", "إظهار تخصيص المخزون للبيع أونلاين", true, "reg-inventory-show-channel-allocation"),
  tog("inventory.quality_check_on_receipt", "الفحص عند الاستلام", false, "reg-inventory-quality-check-on-receipt"),
  tog("inventory.stocktake_approval_required", "اعتماد الجرد قبل تطبيقه", true, "reg-inventory-stocktake-approval-required"),
  n("inventory.safety_stock_default", "مخزون الأمان الافتراضي", 0, 0, 1000000, "قطعة", "reg-inventory-safety-stock-default"),
  sel("orders.reserve_on", "وقت حجز المخزون للطلب", "create", [
    { value: "create", label: "عند إنشاء الطلب" },
    { value: "confirm", label: "عند تأكيد الطلب" },
  ], undefined, "reg-orders-reserve-on"),
  sel("orders.deduct_stock_on", "وقت خصم مخزون الطلبات", "confirm", [
    { value: "confirm", label: "عند تأكيد الطلب" },
    { value: "ship", label: "عند الشحن" },
    { value: "deliver", label: "عند التسليم" },
  ], undefined, "reg-orders-deduct-stock-on"),
];

export const PURCHASING = [
  tog("purchasing.approval_required", "اعتماد أمر الشراء قبل تنفيذه", false, "reg-purchasing-approval-required"),
  n("purchasing.approval_threshold", "حد مبلغ الاعتماد", 0, 0, 100000000, "", "أوامر الشراء الأكبر من هذا المبلغ تحتاج إلى اعتماد.", "reg-purchasing-approval-threshold"),
  tog("purchasing.allow_partial_receipt", "السماح بالاستلام الجزئي", true, "reg-purchasing-allow-partial-receipt"),
  tog("purchasing.allow_over_receipt", "السماح باستلام أكثر من المطلوب", false, "reg-purchasing-allow-over-receipt"),
  tog("purchasing.centralized", "شراء مركزي لكل الفروع", false, "reg-purchasing-centralized"),
];

export const CATALOG_POLICY = [
  txt("catalog.sku_format", "صيغة رمز المنتج (SKU)", "{category}-{number}", "مثال: {category}-{number}", "text", "reg-catalog-sku-format"),
  sel("catalog.size_system", "نظام المقاسات", "EU", [
    { value: "EU", label: "أوروبي (EU)" },
    { value: "US", label: "أمريكي (US)" },
    { value: "UK", label: "بريطاني (UK)" },
  ], undefined, "reg-catalog-size-system"),
  tog("catalog.show_out_of_stock", "إظهار المنتجات غير المتوفرة", true, "reg-catalog-show-out-of-stock"),
  n("catalog.max_variants_per_product", "الحد الأقصى للمتغيرات لكل منتج", 100, 1, 10000, "متغير", "reg-catalog-max-variants-per-product"),
];

export const PRICING_POLICY = [
  tog("pricing.price_lists_enabled", "تفعيل قوائم الأسعار", false, "reg-pricing-price-lists-enabled"),
  tog("pricing.quantity_tiers_enabled", "تفعيل شرائح الكمية", true, "سعر أقل لما العميل يشتري كمية أكبر.", "reg-pricing-quantity-tiers-enabled"),
  sel("pricing.round_prices_to", "تقريب السعر", "none", [
    { value: "none", label: "بدون تقريب" },
    { value: "0.25", label: "لأقرب 0.25" },
    { value: "0.5", label: "لأقرب 0.5" },
    { value: "1", label: "لأقرب جنيه/ريال كامل" },
  ], undefined, "reg-pricing-round-prices-to"),
  tog("pricing.allow_price_below_cost", "السماح بالبيع تحت التكلفة", false, "reg-pricing-allow-price-below-cost"),
];

export const STAFF_POLICY = [
  sel("team.default_role", "دور العضو الجديد الافتراضي", "cashier", [
    { value: "cashier", label: "كاشير" },
    { value: "staff", label: "موظف" },
    { value: "manager", label: "مشرف" },
  ], "الدور الذي يحصل عليه العضو الجديد إن لم تختر دورًا وقت الدعوة.", "reg-team-default-role"),
  tog("team.require_2fa", "إلزام المصادقة الثنائية لكل الأعضاء", false, "يجب أن يفعّل كل عضو التحقق بخطوتين ليدخل.", "reg-team-require-2fa"),
  tog("team.allow_member_invites", "السماح بدعوة أعضاء جدد", true, "reg-team-allow-member-invites"),
  tog("reports.managers_see_profit", "المدير يرى تقارير التكلفة والربح", true, "ويقدر يطبّق تخفيض الموسم.", "reg-reports-managers-see-profit"),
  tog("branch.auto_close_shift", "إغلاق الوردية تلقائياً", false, "reg-branch-auto-close-shift"),
  txt("branch.shift_end_time", "وقت نهاية الوردية", "23:59", "تُغلق الوردية في هذا الوقت إن كان الإغلاق التلقائي مفعَّلًا.", "time", "reg-branch-shift-end-time"),
  tog("branch.notify_manager_on_variance", "إشعار المدير بفرق الدرج", true, "reg-branch-notify-manager-on-variance"),
  tog("branch.allow_independent_purchasing", "شراء مستقل للفرع", false, "reg-branch-allow-independent-purchasing"),
];

export function clusterKeys(fields) {
  return fields.map((f) => f.key);
}

export function clusterDefaults(fields) {
  return Object.fromEntries(fields.map((f) => [f.key, f.default]));
}
