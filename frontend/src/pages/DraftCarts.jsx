import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Copy, Link2, Plus, Trash2, X } from "lucide-react";
import {
  Card, DsButton, DsInput, DsSelect, IconButton, Notice, PageHeader,
  PageState, SearchInput, StatusBadge,
} from "@/components/ds";
import "@/components/ds/ds.css";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { formatCurrency } from "@/lib/regional";

/**
 * «سلال مسودة» — the merchant builds a basket and sends the customer a
 * checkout link. Prices and stock shown here are the server's; the link
 * itself is shown once at creation because only its hash is stored, so a
 * lost link means cancelling the draft and building a new one, never
 * re-reading the old token.
 */

const STATUS = {
  open: { ar: "مفتوحة", en: "Open", tone: "action" },
  completed: { ar: "اكتملت", en: "Completed", tone: "success" },
  cancelled: { ar: "ملغاة", en: "Cancelled", tone: "neutral" },
  expired: { ar: "منتهية", en: "Expired", tone: "warning" },
};

// One ds card shape for the page sections (dashboard SectionCard retired
// here): header row + body, teal tokens, ledger density from the wrapper.
function Section({ title, children }) {
  return (
    <Card style={{ padding: 16 }}>
      <h2 className="mb-3 text-[15px] font-semibold leading-snug text-[var(--ds-ink)]">{title}</h2>
      {children}
    </Card>
  );
}

function variantLabel(product, variant) {
  const options = Object.values(variant.option_values || {}).filter(Boolean).join(" / ");
  return options ? `${product.title} — ${options}` : product.title;
}

export default function DraftCarts() {
  const { lang } = useI18n();
  const L = (ar, en) => (lang === "ar" ? ar : en);
  const [drafts, setDrafts] = useState([]);
  const [warehouses, setWarehouses] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [lines, setLines] = useState([]);
  const [customerName, setCustomerName] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [fulfillment, setFulfillment] = useState("pickup");
  const [pickupPointId, setPickupPointId] = useState("");
  const [expiryHours, setExpiryHours] = useState(72);
  const [creating, setCreating] = useState(false);
  const [createdLink, setCreatedLink] = useState("");
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [draftData, warehouseData] = await Promise.all([
        api("/orders/draft-carts"),
        api("/warehouses"),
      ]);
      setDrafts(draftData.items || []);
      // Only active branches can be a pickup point; a closed branch in the
      // list would build a draft the server must refuse.
      setWarehouses(
        (Array.isArray(warehouseData) ? warehouseData : []).filter(
          (warehouse) => warehouse.is_active !== false
        )
      );
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل السلال المسودة.", "Could not load draft carts."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!pickupPointId && warehouses.length > 0) setPickupPointId(warehouses[0].id);
  }, [warehouses, pickupPointId]);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setResults([]);
      return undefined;
    }
    const timer = setTimeout(async () => {
      try {
        const data = await api(`/products/page?q=${encodeURIComponent(q)}&status=active&limit=20`);
        setResults(data.items || []);
      } catch {
        setResults([]);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  const addLine = (product, variant) => {
    setLines((prev) => {
      const existing = prev.find((line) => line.variant_id === variant.id);
      if (existing) {
        return prev.map((line) =>
          line.variant_id === variant.id
            ? { ...line, quantity: Math.min(1000, line.quantity + 1) }
            : line
        );
      }
      if (prev.length >= 50) return prev;
      return [
        ...prev,
        {
          variant_id: variant.id,
          label: variantLabel(product, variant),
          price: variant.price,
          quantity: 1,
        },
      ];
    });
  };

  const expiryValid =
    Number.isInteger(Number(expiryHours)) && Number(expiryHours) >= 1 && Number(expiryHours) <= 720;
  const phoneValid =
    !customerPhone.trim() ||
    (customerPhone.trim().length >= 5 && customerPhone.trim().length <= 31);
  const canCreate =
    lines.length > 0 &&
    lines.length <= 50 &&
    lines.every((line) => line.quantity >= 1 && line.quantity <= 1000) &&
    expiryValid &&
    phoneValid &&
    customerName.trim().length <= 255 &&
    !creating &&
    (fulfillment !== "pickup" || pickupPointId);

  const create = async () => {
    setCreating(true);
    setError("");
    try {
      const created = await api("/orders/draft-carts", {
        method: "POST",
        body: {
          items: lines.map((line) => ({ variant_id: line.variant_id, quantity: line.quantity })),
          customer_name: customerName.trim() || null,
          customer_phone: customerPhone.trim() || null,
          fulfillment_type: fulfillment,
          // A pickup point belongs to pickup only; delivery names none.
          pickup_point_id: fulfillment === "pickup" ? pickupPointId || null : null,
          expires_in_hours: Math.min(720, Math.max(1, Number(expiryHours) || 72)),
        },
      });
      setCreatedLink(`${window.location.origin}${created.checkout_path}`);
      setCopied(false);
      setLines([]);
      setQuery("");
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر إنشاء السلة المسودة.", "Could not create the draft cart."));
    } finally {
      setCreating(false);
    }
  };

  const cancel = async (draft) => {
    try {
      await api(`/orders/draft-carts/${draft.id}/cancel`, { method: "POST" });
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر إلغاء السلة.", "Could not cancel the draft cart."));
    }
  };

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(createdLink);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  const draftTotal = useMemo(
    () => lines.reduce((sum, line) => sum + Number(line.price || 0) * line.quantity, 0),
    [lines]
  );

  return (
    <div data-density="ledger" className="flex w-full flex-col gap-3 text-[var(--ds-ink)]">
      <PageHeader
        title={L("سلال مسودة", "Draft carts")}
        description={L(
          "ابنِ سلة للعميل وأرسل إليه رابط إتمام الشراء. تُحسب الأسعار ويُحجز المخزون من الخادم عند إتمام العميل الطلب.",
          "Build a basket for a customer and send them a checkout link. Prices are computed and stock is reserved by the server when the customer completes the order."
        )}
      />

      {error && <Notice tone="danger">{error}</Notice>}

      {createdLink && (
        <Section title={L("رابط إتمام الشراء", "Checkout link")}>
          <p className="text-[12.5px] leading-5 text-[var(--ds-ink-muted)]">
            {L(
              "انسخ الرابط الآن وأرسله إلى العميل. لن يظهر مرة أخرى؛ إن فقدته فألغِ السلة وأنشئ سلة جديدة.",
              "Copy the link now and send it to the customer. It will not be shown again; if you lose it, cancel the draft and create a new one."
            )}
          </p>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            <DsInput readOnly value={createdLink} dir="ltr" aria-label={L("رابط إتمام الشراء", "Checkout link")} />
            <DsButton onClick={copyLink} className="shrink-0">
              <Copy className="h-4 w-4" aria-hidden />
              {copied ? L("تم النسخ", "Copied") : L("نسخ الرابط", "Copy link")}
            </DsButton>
          </div>
        </Section>
      )}

      <Section title={L("سلة جديدة", "New draft cart")}>
        <div className="grid gap-1.5 [&>.ds-search]:w-full">
          <span className="text-[12.5px] font-medium">{L("ابحث عن منتج", "Search for a product")}</span>
          <SearchInput
            label={L("ابحث عن منتج", "Search for a product")}
            clearLabel={L("مسح البحث", "Clear search")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onClear={() => setQuery("")}
            placeholder={L("اسم المنتج أو رمز الصنف", "Product name or SKU")}
            className="w-full"
          />
        </div>

        {results.length > 0 && (
          <ul className="mt-3 flex flex-col gap-2">
            {results.flatMap((product) =>
              (product.variants || [])
                .filter((variant) => variant.is_active)
                .map((variant) => (
                  <li
                    key={variant.id}
                    className="flex items-center gap-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] px-3 py-2"
                  >
                    <span className="min-w-0 flex-1 truncate text-[13px]">
                      <bdi>{variantLabel(product, variant)}</bdi>
                    </span>
                    <span className="shrink-0 text-[12.5px] tabular-nums text-[var(--ds-ink-muted)]">
                      {formatCurrency(Number(variant.price || 0))}
                    </span>
                    <DsButton variant="secondary" size="sm" onClick={() => addLine(product, variant)}>
                      <Plus className="h-3.5 w-3.5" aria-hidden />
                      {L("إضافة", "Add")}
                    </DsButton>
                  </li>
                ))
            )}
          </ul>
        )}

        {lines.length > 0 && (
          <ul className="mt-4 flex flex-col gap-2">
            {lines.map((line) => (
              <li key={line.variant_id} className="flex items-center gap-3 rounded-[var(--ds-radius-lg)] bg-[var(--ds-surface-subtle)] px-3 py-2">
                <span className="min-w-0 flex-1 truncate text-[13px]"><bdi>{line.label}</bdi></span>
                <DsInput
                  type="number"
                  min="1"
                  max="1000"
                  value={line.quantity}
                  aria-label={L("الكمية", "Quantity")}
                  onChange={(e) =>
                    setLines((prev) =>
                      prev.map((item) =>
                        item.variant_id === line.variant_id
                          ? { ...item, quantity: Math.min(1000, Math.max(1, Number(e.target.value) || 1)) }
                          : item
                      )
                    )
                  }
                  style={{ width: 80 }} className="shrink-0 text-center tabular-nums"
                />
                <IconButton
                  label={L("حذف السطر", "Remove line")}
                  size="sm"
                  onClick={() => setLines((prev) => prev.filter((item) => item.variant_id !== line.variant_id))}
                >
                  <Trash2 className="h-4 w-4" aria-hidden />
                </IconButton>
              </li>
            ))}
          </ul>
        )}

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <label className="block text-[12.5px] font-medium">
            {L("اسم العميل (اختياري)", "Customer name (optional)")}
            <DsInput value={customerName} maxLength={255} onChange={(e) => setCustomerName(e.target.value)} className="mt-1.5" />
          </label>
          <label className="block text-[12.5px] font-medium">
            {L("رقم هاتف العميل (اختياري)", "Customer phone (optional)")}
            <DsInput value={customerPhone} maxLength={31} onChange={(e) => setCustomerPhone(e.target.value)} dir="ltr" inputMode="tel" aria-invalid={!phoneValid || undefined} className="mt-1.5" />
            {!phoneValid && (
              <span role="alert" className="mt-1 block text-[12px] text-[var(--ds-danger)]">
                {L("رقم الهاتف غير صحيح.", "The phone number is not valid.")}
              </span>
            )}
          </label>
          <label className="block text-[12.5px] font-medium">
            {L("طريقة الاستلام المقترحة", "Suggested fulfillment")}
            <DsSelect value={fulfillment} onChange={(e) => setFulfillment(e.target.value)} className="mt-1.5">
              <option value="pickup">{L("الاستلام من الفرع", "Pick up in store")}</option>
              <option value="delivery">{L("التوصيل إلى العنوان", "Delivery to address")}</option>
            </DsSelect>
          </label>
          {fulfillment === "pickup" ? (
            <label className="block text-[12.5px] font-medium">
              {L("فرع الاستلام", "Pickup branch")}
              <DsSelect value={pickupPointId} onChange={(e) => setPickupPointId(e.target.value)} className="mt-1.5">
                <option value="">{L("اختر الفرع", "Choose a branch")}</option>
                {warehouses.map((warehouse) => (
                  <option key={warehouse.id} value={warehouse.id}>
                    {warehouse.name}
                  </option>
                ))}
              </DsSelect>
            </label>
          ) : (
            <p className="self-end pb-2 text-[12px] leading-5 text-[var(--ds-ink-muted)]">
              {L(
                "يُجهَّز طلب التوصيل من المخزن الرئيسي المفعّل، ولا يُحدَّد له فرع استلام.",
                "A delivery order is prepared from the main active warehouse; no pickup branch is named."
              )}
            </p>
          )}
          <label className="block text-[12.5px] font-medium">
            {L("صلاحية الرابط بالساعات", "Link validity in hours")}
            <DsInput
              type="number"
              min="1"
              max="720"
              value={expiryHours}
              onChange={(e) => setExpiryHours(e.target.value)}
              aria-invalid={!expiryValid || undefined}
              className="mt-1.5 tabular-nums"
            />
            {!expiryValid && (
              <span role="alert" className="mt-1 block text-[12px] text-[var(--ds-danger)]">
                {L("الصلاحية بين ساعة و٧٢٠ ساعة.", "Validity must be between 1 and 720 hours.")}
              </span>
            )}
          </label>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <DsButton
            disabled={!canCreate}
            loading={creating}
            disabledReason={
              !creating && lines.length === 0
                ? L("أضف منتجًا واحدًا على الأقل أولًا.", "Add at least one product first.")
                : !creating && fulfillment === "pickup" && !pickupPointId
                  ? L("اختر فرع الاستلام أولًا.", "Choose a pickup branch first.")
                  : undefined
            }
            onClick={create}
          >
            <Link2 className="h-4 w-4" aria-hidden />
            {creating ? L("جارٍ الإنشاء…", "Creating…") : L("إنشاء رابط الإتمام", "Create checkout link")}
          </DsButton>
          {lines.length > 0 && (
            <span className="text-[13px] text-[var(--ds-ink-muted)]">
              {L("المجموع التقريبي قبل العروض:", "Approximate total before offers:")}{" "}
              <strong className="tabular-nums text-[var(--ds-ink)]">{formatCurrency(draftTotal)}</strong>
            </span>
          )}
        </div>
        <p className="mt-3 text-[12px] leading-5 text-[var(--ds-ink-muted)]">
          {L(
            "لا يُحجز المخزون عند إنشاء السلة؛ يُحجز عند إتمام العميل الطلب، فإن نفد صنف قبل ذلك رُفض الإتمام كاملًا دون حجز جزئي.",
            "Stock is not held when the draft is created; it is reserved when the customer checks out, and if an item runs out first the checkout is refused whole with no partial hold."
          )}
        </p>
      </Section>

      <Section title={L("السلال السابقة", "Previous draft carts")}>
        {loading && drafts.length === 0 ? (
          <PageState kind="loading" title={L("جارٍ التحميل…", "Loading…")} />
        ) : drafts.length === 0 && error ? (
          <PageState
            kind="error"
            title={L("تعذّر تحميل السلال السابقة.", "Could not load previous draft carts.")}
            action={{ label: L("إعادة المحاولة", "Retry"), onClick: load }}
          />
        ) : drafts.length === 0 ? (
          <PageState
            kind="empty-first"
            title={L("لا توجد سلال مسودة بعد.", "No draft carts yet.")}
            body={L("أنشئ أول سلة من الأعلى وسيظهر سجلّها هنا.", "Create your first draft cart above and it will be listed here.")}
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {drafts.map((draft) => {
              const status = STATUS[draft.status] || STATUS.open;
              return (
                <li key={draft.id} className="flex flex-wrap items-center gap-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] px-3 py-2.5">
                  <StatusBadge tone={status.tone}>{lang === "ar" ? status.ar : status.en}</StatusBadge>
                  <span className="min-w-0 flex-1 text-[13px] tabular-nums">
                    <bdi>{draft.customer?.name || L("عميل دون اسم محدد", "Unnamed customer")}</bdi>
                    {" — "}
                    {draft.items?.length || 0} {L("سطر", "lines")}
                    {" — "}
                    {formatCurrency(Number(draft.subtotal || 0), false, draft.currency)}
                    {draft.completed_order_number
                      ? ` — ${L("طلب", "Order")} ${draft.completed_order_number}`
                      : ""}
                  </span>
                  <span className="text-[12px] tabular-nums text-[var(--ds-ink-muted)]">
                    {L("تنتهي في", "Expires")} {new Date(draft.expires_at).toLocaleString(lang === "ar" ? "ar-EG" : "en-GB")}
                  </span>
                  {draft.status === "open" && (
                    <DsButton variant="secondary" size="sm" onClick={() => cancel(draft)}>
                      <X className="h-3.5 w-3.5" aria-hidden />
                      {L("إلغاء", "Cancel")}
                    </DsButton>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Section>
    </div>
  );
}
