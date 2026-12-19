import React, { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { CheckCircle2, MapPin, PackageCheck, Truck } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { formatCurrency } from "@/lib/regional";

/**
 * Public checkout behind a draft-cart link (/checkout/<token>).
 *
 * The basket, its prices and the pickup points all come from the server at
 * open; the form sends only who the customer is and how they receive the
 * goods — there is no price to edit and no payment step to fake. Checkout
 * books the order for the merchant to confirm and settle with the
 * customer, and the page says exactly that.
 */

const CLOSED = {
  cancelled: {
    ar: "ألغى المتجر هذه السلة، فلم يعد الرابط صالحًا لإتمام الشراء.",
    en: "The shop cancelled this basket, so the link can no longer be used to check out.",
  },
  expired: {
    ar: "انتهت صلاحية هذا الرابط. اطلب من المتجر رابطًا جديدًا إن كنت ما زلت ترغب في الشراء.",
    en: "This link has expired. Ask the shop for a new link if you still want to buy.",
  },
  completed: {
    ar: "اكتمل الطلب عبر هذا الرابط بالفعل. تواصل مع المتجر إن احتجت تفاصيل طلبك.",
    en: "The order behind this link was already completed. Contact the shop for its details.",
  },
};

export default function DraftCheckout() {
  const { token } = useParams();
  const { lang } = useI18n();
  const L = (ar, en) => (lang === "ar" ? ar : en);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [fulfillment, setFulfillment] = useState("pickup");
  const [pickupPointId, setPickupPointId] = useState("");
  const [address, setAddress] = useState("");
  const [city, setCity] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [placed, setPlaced] = useState(null);

  // keepForm: a refresh after a refused checkout updates the basket
  // without wiping what the customer typed — and never clears the refusal
  // reason the submit handler is about to show.
  const load = useCallback(
    async ({ keepForm = false } = {}) => {
      setLoading(true);
      try {
        const result = await api(`/public/draft-carts/${encodeURIComponent(token)}`);
        setData(result);
        if (!keepForm) {
          setName(result.customer?.name || "");
          setPhone(result.customer?.phone || "");
          setFulfillment(result.fulfillment_type || "pickup");
          const preset = result.pickup_point_id;
          const points = result.pickup_points || [];
          const presetPoint = points.find((point) => point.id === preset);
          const firstFulfilling = points.find((point) => point.can_fulfill);
          // The merchant's preset wins only when it can actually fill the
          // basket; a preset that cannot must not be the default while
          // another branch can.
          setPickupPointId(
            (presetPoint?.can_fulfill ? preset : firstFulfilling?.id) ||
              preset ||
              points[0]?.id ||
              ""
          );
          setError("");
        }
        if (result.order) setPlaced(result.order);
        return result;
      } catch (e) {
        if (!keepForm) {
          setError(
            e?.status === 404
              ? L("هذا الرابط غير صالح.", "This link is not valid.")
              : e?.message || L("تعذّر تحميل السلة.", "Could not load the basket.")
          );
        }
        return null;
      } finally {
        setLoading(false);
      }
    },
    [token]
  );

  useEffect(() => {
    load();
  }, [load]);

  const submit = async () => {
    // The server's bounds, checked before the round trip so the customer
    // hears the reason in place instead of a bare refusal.
    if (name.trim().length > 255) {
      setError(L("الاسم طويل جدًا.", "The name is too long."));
      return;
    }
    if (phone.trim().length < 5 || phone.trim().length > 31) {
      setError(L("رقم الهاتف غير صحيح.", "The phone number is not valid."));
      return;
    }
    if (fulfillment === "delivery" && !address.trim()) {
      setError(L("يلزم إدخال عنوان التوصيل.", "A delivery address is required."));
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const order = await api(`/public/draft-carts/${encodeURIComponent(token)}/checkout`, {
        method: "POST",
        body: {
          customer: {
            name: name.trim() || null,
            phone: phone.trim() || null,
          },
          fulfillment_type: fulfillment,
          pickup_point_id: fulfillment === "pickup" ? pickupPointId || null : null,
          shipping_address:
            fulfillment === "delivery"
              ? { address: address.trim(), ...(city.trim() ? { city: city.trim() } : {}) }
              : null,
        },
      });
      setPlaced(order);
    } catch (e) {
      const refusal =
        e?.message ||
        L(
          "تعذّر إتمام الطلب. قد يكون صنف قد نفد؛ حدّث الصفحة وحاول مرة أخرى.",
          "Could not complete the order. An item may have sold out; refresh and try again."
        );
      // Refresh the basket (stock may have moved) but keep the customer's
      // input, then show the server's refusal reason — the refresh must
      // never erase it. If the refresh shows the order actually landed,
      // the placed view speaks for itself.
      const refreshed = await load({ keepForm: true });
      if (!refreshed?.order) setError(refusal);
    } finally {
      setSubmitting(false);
    }
  };

  const money = (amount) => formatCurrency(Number(amount || 0), false, data?.currency || "EGP");
  const inputClass =
    "w-full rounded-xl border border-border bg-background px-3 py-2.5 text-[14px] outline-none focus:border-primary";

  return (
    <main dir={lang === "ar" ? "rtl" : "ltr"} className="min-h-screen bg-background px-4 py-8">
      <div className="mx-auto flex w-full max-w-2xl flex-col gap-3">
        <header className="rounded-2xl border border-border bg-card px-5 py-5 shadow-card">
          <h1 className="font-display text-[22px] font-semibold">
            {data?.shop_name || L("إتمام الشراء", "Checkout")}
          </h1>
          <p className="mt-1 text-[13.5px] leading-6 text-muted-foreground">
            {L(
              "راجع سلتك وأكمل بياناتك. تُحسب الأسعار من المتجر مباشرة، ولا يُطلب منك الدفع عبر هذه الصفحة.",
              "Review your basket and complete your details. Prices come straight from the shop, and you are not asked to pay on this page."
            )}
          </p>
        </header>

        {loading && (
          <p className="rounded-2xl border border-border bg-card px-5 py-6 text-[14px] text-muted-foreground">
            {L("جارٍ تحميل السلة…", "Loading the basket…")}
          </p>
        )}

        {!loading && error && !data && (
          <p role="alert" className="rounded-2xl border border-destructive/40 bg-destructive/5 px-5 py-6 text-[14px] text-destructive">
            {error}
          </p>
        )}

        {!loading && data && placed && (
          <section className="rounded-2xl border border-border bg-card px-5 py-6 shadow-card">
            <p className="flex items-center gap-2 text-[16px] font-semibold">
              <CheckCircle2 className="h-5 w-5 text-success" />
              {L("تم استلام طلبك", "Your order was received")}
            </p>
            <p className="mt-2 text-[14px] leading-6 text-muted-foreground">
              {L("رقم الطلب", "Order number")} <strong className="text-foreground">{placed.number}</strong>
              {" — "}
              {L("الإجمالي", "Total")} <strong className="text-foreground">{money(placed.grand_total)}</strong>
            </p>
            {placed.fulfillment_type === "pickup" && (
              <p className="mt-2 flex items-start gap-2 text-[14px] leading-6">
                <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                <span>
                  {L("الاستلام من", "Collect from")} <strong>{placed.pickup_point_name}</strong>
                  {placed.pickup_point_address ? ` — ${placed.pickup_point_address}` : ""}
                </span>
              </p>
            )}
            <p className="mt-3 text-[13px] leading-6 text-muted-foreground">
              {L(
                "سيتواصل معك المتجر لتأكيد الطلب وترتيب الدفع والاستلام. لم يتم تحصيل أي مبلغ عبر هذه الصفحة.",
                "The shop will contact you to confirm the order and arrange payment and collection. Nothing was charged on this page."
              )}
            </p>
          </section>
        )}

        {!loading && data && !placed && data.status !== "open" && (
          <p role="alert" className="rounded-2xl border border-border bg-card px-5 py-6 text-[14px] leading-6">
            {lang === "ar" ? CLOSED[data.status]?.ar : CLOSED[data.status]?.en}
          </p>
        )}

        {!loading && data && !placed && data.status === "open" && (
          <>
            <section className="rounded-2xl border border-border bg-card px-5 py-5 shadow-card">
              <h2 className="flex items-center gap-2 font-display text-[16px] font-semibold">
                <PackageCheck className="h-5 w-5 text-primary" />
                {L("سلتك", "Your basket")}
              </h2>
              <ul className="mt-3 flex flex-col divide-y divide-border">
                {data.items.map((item) => (
                  <li key={item.variant_id} className="flex items-center gap-3 py-3">
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[14px] font-medium">{item.title}</span>
                      <span className="block text-[12.5px] text-muted-foreground">
                        {Object.values(item.option_values || {}).filter(Boolean).join(" / ")}
                        {" × "}
                        {item.quantity}
                        {!item.available &&
                          ` — ${L("غير متاح حاليًا بالكمية المطلوبة", "not currently available in this quantity")}`}
                      </span>
                    </span>
                    <strong className="text-[14px]">{money(item.line_total)}</strong>
                  </li>
                ))}
              </ul>
              <p className="mt-3 flex items-center justify-between border-t border-border pt-3 text-[14px]">
                <span>{L("المجموع قبل أي عروض", "Total before any offers")}</span>
                <strong>{money(data.subtotal)}</strong>
              </p>
              <p className="mt-1 text-[12px] leading-5 text-muted-foreground">
                {L(
                  "قد تُطبق عروض المتجر عند إتمام الطلب فتخفض الإجمالي؛ لن يزيد الإجمالي عن المبلغ المعروض هنا بسبب العروض.",
                  "Shop offers may apply at checkout and lower the total; offers will never raise it above the amount shown here."
                )}
              </p>
            </section>

            <section className="rounded-2xl border border-border bg-card px-5 py-5 shadow-card">
              <h2 className="font-display text-[16px] font-semibold">{L("بياناتك", "Your details")}</h2>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <label className="block text-[12.5px] font-medium">
                  {L("الاسم", "Name")}
                  <input value={name} maxLength={255} onChange={(e) => setName(e.target.value)} className={`${inputClass} mt-1.5`} />
                </label>
                <label className="block text-[12.5px] font-medium">
                  {L("رقم الهاتف", "Phone number")}
                  <input value={phone} maxLength={31} onChange={(e) => setPhone(e.target.value)} dir="ltr" className={`${inputClass} mt-1.5`} />
                </label>
              </div>

              <fieldset className="mt-5">
                <legend className="text-[13px] font-semibold">{L("طريقة الاستلام", "How you receive it")}</legend>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={() => setFulfillment("pickup")}
                    aria-pressed={fulfillment === "pickup"}
                    className={`flex items-center gap-2 rounded-xl border px-3 py-3 text-start text-[13.5px] font-medium ${
                      fulfillment === "pickup" ? "border-primary bg-primary/5" : "border-border"
                    }`}
                  >
                    <MapPin className="h-4 w-4 text-primary" />
                    {L("الاستلام من الفرع", "Pick up in store")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setFulfillment("delivery")}
                    aria-pressed={fulfillment === "delivery"}
                    className={`flex items-center gap-2 rounded-xl border px-3 py-3 text-start text-[13.5px] font-medium ${
                      fulfillment === "delivery" ? "border-primary bg-primary/5" : "border-border"
                    }`}
                  >
                    <Truck className="h-4 w-4 text-primary" />
                    {L("التوصيل إلى عنواني", "Deliver to my address")}
                  </button>
                </div>
              </fieldset>

              {fulfillment === "pickup" ? (
                <label className="mt-4 block text-[12.5px] font-medium">
                  {L("فرع الاستلام", "Pickup branch")}
                  <select
                    value={pickupPointId}
                    onChange={(e) => setPickupPointId(e.target.value)}
                    className={`${inputClass} mt-1.5`}
                  >
                    {(data.pickup_points || []).map((point) => (
                      <option key={point.id} value={point.id} disabled={!point.can_fulfill}>
                        {point.name}
                        {point.address ? ` — ${point.address}` : ""}
                        {!point.can_fulfill
                          ? ` (${L("لا تتوفر فيه السلة كاملة", "cannot fill the whole basket")})`
                          : ""}
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <label className="block text-[12.5px] font-medium">
                    {L("العنوان", "Address")}
                    <input value={address} onChange={(e) => setAddress(e.target.value)} className={`${inputClass} mt-1.5`} />
                  </label>
                  <label className="block text-[12.5px] font-medium">
                    {L("المدينة (اختياري)", "City (optional)")}
                    <input value={city} onChange={(e) => setCity(e.target.value)} className={`${inputClass} mt-1.5`} />
                  </label>
                  <p className="text-[12px] leading-5 text-muted-foreground sm:col-span-2">
                    {L(
                      "سيتواصل معك المتجر لتأكيد التوصيل وموعده وأي تكلفة له قبل التنفيذ؛ لا تُحتسب تكلفة توصيل في هذه الصفحة.",
                      "The shop will contact you to confirm delivery, its timing and any cost before it happens; no delivery fee is charged on this page."
                    )}
                  </p>
                </div>
              )}

              {error && (
                <p role="alert" className="mt-4 rounded-xl border border-destructive/40 bg-destructive/5 px-3 py-2.5 text-[13px] text-destructive">
                  {error}
                </p>
              )}

              <button
                type="button"
                disabled={
                  submitting ||
                  !name.trim() ||
                  !phone.trim() ||
                  (fulfillment === "pickup" && !pickupPointId) ||
                  (fulfillment === "delivery" && !address.trim())
                }
                onClick={submit}
                className="mt-5 w-full rounded-xl bg-primary px-4 py-3 text-[15px] font-semibold text-primary-foreground disabled:opacity-50"
              >
                {submitting ? L("جارٍ إتمام الطلب…", "Placing the order…") : L("إتمام الطلب", "Place the order")}
              </button>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
