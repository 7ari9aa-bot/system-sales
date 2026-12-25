import React, { useEffect, useRef, useState } from "react";
import { Plus, ShoppingBag, Trash2, X } from "lucide-react";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { mayWriteOrders } from "@/lib/ordersAction";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { formatCurrency } from "@/lib/regional";
import { moneyCents } from "@/lib/money";

/**
 * «إنشاء طلب» from an open inbox conversation (A3).
 *
 * One self-contained component on purpose: the frontend is being
 * restructured externally, so this must lift out cleanly. It books the
 * order directly through POST /orders with the conversation's customer,
 * channel and conversation_id — the server verifies the conversation
 * really belongs to that customer. Nothing is sent to the customer
 * automatically; staff tell them the order number in the chat.
 *
 * Duplicate safety is two-layered: one Idempotency-Key per form opening
 * (a retry/double-tap replays the same order), plus a warning when an
 * open order already exists on this conversation (another staff member
 * may have booked it) — a warning, not a block, because a second order
 * can be legitimate.
 */

// Egypt's governorates — delivery orders name one explicitly: the
// courier price and the confirm gate both key off place, and a free
// -text city alone ("المنصورة") never said which governorate's fee
// was agreed. Stored on shipping_address.governorate.
export const EGYPT_GOVERNORATES = [
  "القاهرة", "الجيزة", "الإسكندرية", "الدقهلية", "البحر الأحمر", "البحيرة",
  "الفيوم", "الغربية", "الإسماعيلية", "المنوفية", "المنيا", "القليوبية",
  "الوادي الجديد", "السويس", "أسوان", "أسيوط", "بني سويف", "بورسعيد",
  "دمياط", "الشرقية", "جنوب سيناء", "كفر الشيخ", "مطروح", "الأقصر",
  "قنا", "شمال سيناء", "سوهاج",
];

/** Egyptian mobile, however staff typed it (+20 / 0020 / spaces /
 * Arabic-Indic digits). Returns the national 01… form or "". */
export function normalizeEgyptianMobile(raw) {
  const digits = String(raw || "")
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
    .replace(/[^\d]/g, "");
  const national = digits.startsWith("0020")
    ? digits.slice(4)
    : digits.startsWith("20") && digits.length === 12
      ? digits.slice(2)
      : digits;
  const withZero = national.startsWith("1") && national.length === 10 ? `0${national}` : national;
  return /^01[0125]\d{8}$/.test(withZero) ? withZero : "";
}

function variantLabel(product, variant) {
  const options = Object.values(variant.option_values || {}).filter(Boolean).join(" / ");
  return options ? `${product.title} — ${options}` : product.title;
}

const inputClass =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-[13px] outline-none focus:border-primary";

export default function CreateOrderFromConversation({ conversation, channel }) {
  const t = useT();
  const [access, setAccess] = useState(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [lines, setLines] = useState([]);
  const [fulfillment, setFulfillment] = useState("delivery");
  const [warehouses, setWarehouses] = useState([]);
  const [pickupPointId, setPickupPointId] = useState("");
  const [address, setAddress] = useState("");
  const [city, setCity] = useState("");
  const [governorate, setGovernorate] = useState("");
  const [phone, setPhone] = useState("");
  const [refusals, setRefusals] = useState(null);
  const [depositQuote, setDepositQuote] = useState(null);
  const [shippingFee, setShippingFee] = useState("");
  const [note, setNote] = useState("");
  const [existing, setExisting] = useState([]);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState(null);
  const idempotencyKeyRef = useRef(null);

  useEffect(() => {
    let live = true;
    loadSettingsAccess()
      .then((answer) => live && setAccess(answer))
      .catch(() => live && setAccess({ unknown: true }));
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    if (!open) return undefined;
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
  }, [open, query]);

  // Deposit the policy will demand, quoted before the order exists so
  // staff can tell the customer in this chat — not discovered at the
  // confirm gate after promising COD.
  useEffect(() => {
    if (!open || lines.length === 0) {
      setDepositQuote(null);
      return undefined;
    }
    const timer = setTimeout(async () => {
      try {
        const subtotal = lines.reduce(
          (sum, line) => sum + Number(line.price || 0) * line.quantity,
          0
        );
        const feeNumber = Number(shippingFee || 0);
        const shipping = fulfillment === "delivery" && Number.isFinite(feeNumber) && feeNumber >= 0
          ? feeNumber
          : 0;
        const quote = await api("/orders/deposit-quote", {
          method: "POST",
          body: { subtotal, shipping_total: shipping, grand_total: subtotal + shipping },
        });
        setDepositQuote(quote);
      } catch {
        setDepositQuote(null);
      }
    }, 350);
    return () => clearTimeout(timer);
  }, [open, lines, fulfillment, shippingFee]);

  if (!conversation?.customerId || !mayWriteOrders(access)) return null;

  const openForm = async () => {
    idempotencyKeyRef.current =
      globalThis.crypto?.randomUUID?.() || `inbox-order-${Date.now()}-${Math.random()}`;
    setLines([]);
    setQuery("");
    setResults([]);
    setAddress("");
    setCity("");
    setGovernorate("");
    setPhone(conversation.phone || "");
    setRefusals(null);
    setDepositQuote(null);
    setShippingFee("");
    setNote("");
    setError("");
    setCreated(null);
    setExisting([]);
    setOpen(true);
    try {
      const [warehouseData, ordersData, refusalData] = await Promise.all([
        api("/warehouses"),
        // Shipped counts too: a parcel already with the courier is
        // exactly the duplicate a second booking would double-ship.
        api(
          `/orders?conversation_id=${encodeURIComponent(conversation.id)}&status=pending,confirmed,processing,shipped&limit=5`
        ),
        api(`/customers/${encodeURIComponent(conversation.customerId)}/refusal-history`).catch(
          () => null
        ),
      ]);
      setRefusals(refusalData);
      const active = (Array.isArray(warehouseData) ? warehouseData : []).filter(
        (warehouse) => warehouse.is_active !== false
      );
      setWarehouses(active);
      setPickupPointId((prev) => prev || active[0]?.id || "");
      setExisting(ordersData.items || []);
    } catch {
      // The warning and pickup list are aids; the server still rules.
    }
  };

  const addLine = (product, variant) => {
    // Available = on-hand minus quarantined minus reserved (server
    // stated). Unknown (old payload) never blocks; known zero does.
    const available = Number.isFinite(Number(variant.available)) && variant.available != null
      ? Number(variant.available)
      : null;
    if (available != null && available <= 0) return;
    setLines((prev) => {
      const found = prev.find((line) => line.variant_id === variant.id);
      if (found) {
        return prev.map((line) =>
          line.variant_id === variant.id
            ? {
                ...line,
                available,
                quantity: Math.min(available ?? 1000, 1000, line.quantity + 1),
              }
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
          available,
        },
      ];
    });
  };

  const fee = Number(shippingFee || 0);
  const feeValid = Number.isFinite(fee) && fee >= 0;
  const approxTotal =
    lines.reduce((sum, line) => sum + Number(line.price || 0) * line.quantity, 0) +
    (fulfillment === "delivery" && feeValid ? fee : 0);
  const normalizedPhone = normalizeEgyptianMobile(phone);
  const overStock = lines.some(
    (line) => line.available != null && line.quantity > line.available
  );

  const canCreate =
    lines.length > 0 &&
    !creating &&
    !created &&
    feeValid &&
    !overStock &&
    (fulfillment === "pickup"
      ? Boolean(pickupPointId)
      : address.trim().length > 0 && Boolean(governorate) && Boolean(normalizedPhone));

  const create = async () => {
    setCreating(true);
    setError("");
    try {
      const order = await api("/orders", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKeyRef.current },
        body: {
          customer_id: conversation.customerId,
          items: lines.map((line) => ({ variant_id: line.variant_id, quantity: line.quantity })),
          channel: conversation.channel || channel || "whatsapp",
          conversation_id: conversation.id,
          fulfillment_type: fulfillment,
          pickup_warehouse_id: fulfillment === "pickup" ? pickupPointId : null,
          shipping_address:
            fulfillment === "delivery"
              ? {
                  address: address.trim(),
                  governorate,
                  phone: normalizedPhone,
                  ...(city.trim() ? { city: city.trim() } : {}),
                }
              : null,
          shipping_total: fulfillment === "delivery" && fee > 0 ? fee : null,
          note: note.trim() || null,
        },
      });
      setCreated(order);
    } catch (e) {
      setError(e?.message || t("inbox.createOrder.failed"));
    } finally {
      setCreating(false);
    }
  };

  return (
    <>
      <button
        type="button"
        onClick={openForm}
        className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-[12.5px] font-semibold hover:border-primary"
      >
        <ShoppingBag className="h-3.5 w-3.5" />
        {t("inbox.createOrder")}
      </button>
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4"
          role="dialog"
          aria-modal="true"
          aria-label={t("inbox.createOrder")}
        >
          <div className="max-h-[92vh] w-full max-w-xl overflow-y-auto rounded-t-2xl bg-card p-4 shadow-xl sm:rounded-2xl">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-[15px] font-bold">
                {t("inbox.createOrder")} — {conversation.customer}
              </h2>
              <button
                type="button"
                aria-label={t("inbox.createOrder.close")}
                onClick={() => setOpen(false)}
                className="rounded-lg p-1.5 text-muted-foreground hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {created ? (
              <div className="mt-4 rounded-xl border border-border bg-surface p-4 text-[13px] leading-6">
                <p className="font-semibold">
                  {t("inbox.createOrder.created", { number: created.number })}
                </p>
                <p className="text-muted-foreground">
                  {t("inbox.createOrder.createdHint", {
                    total: formatCurrency(Number(created.grand_total || 0)),
                  })}
                </p>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  className="mt-3 rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground"
                >
                  {t("inbox.createOrder.close")}
                </button>
              </div>
            ) : (
              <>
                {existing.length > 0 && (
                  <p className="mt-3 rounded-xl border border-warning/40 bg-warning/15 p-3 text-[12.5px] leading-5 text-warning">
                    {t("inbox.createOrder.duplicateWarning", {
                      numbers: existing.map((order) => order.number).join("، "),
                    })}
                  </p>
                )}
                {refusals?.warn && (
                  <p className="mt-3 rounded-xl border border-warning/40 bg-warning/15 p-3 text-[12.5px] leading-5 text-warning">
                    {t(
                      refusals.strong_warn
                        ? "inbox.createOrder.refusalStrong"
                        : "inbox.createOrder.refusalWarn",
                      {
                        n: refusals.recent_180d,
                        date: refusals.last_at
                          ? new Date(refusals.last_at).toLocaleDateString()
                          : "—",
                      }
                    )}
                    {moneyCents(refusals.fee_due) > 0
                      ? ` ${t("inbox.createOrder.refusalFeeDue", {
                          amount: formatCurrency(Number(refusals.fee_due)),
                        })}`
                      : ""}
                  </p>
                )}

                <label className="mt-4 block text-[12.5px] font-medium">
                  {t("inbox.createOrder.search")}
                  <input
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    className={`${inputClass} mt-1.5`}
                  />
                </label>
                {results.length > 0 && (
                  <ul className="mt-2 flex flex-col gap-2">
                    {results.flatMap((product) =>
                      (product.variants || [])
                        .filter((variant) => variant.is_active)
                        .map((variant) => (
                          <li
                            key={variant.id}
                            className="flex items-center gap-3 rounded-xl border border-border px-3 py-2"
                          >
                            <span className="min-w-0 flex-1 truncate text-[13px]">
                              {variantLabel(product, variant)}
                            </span>
                            <span className="text-[12.5px] text-muted-foreground">
                              {formatCurrency(Number(variant.price || 0))}
                              {variant.available != null
                                ? ` · ${
                                    Number(variant.available) > 0
                                      ? t("inbox.createOrder.available", {
                                          n: Number(variant.available),
                                        })
                                      : t("inbox.createOrder.outOfStock")
                                  }`
                                : ""}
                            </span>
                            <button
                              type="button"
                              disabled={variant.available != null && Number(variant.available) <= 0}
                              onClick={() => addLine(product, variant)}
                              className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-primary disabled:opacity-50"
                            >
                              <Plus className="h-3.5 w-3.5" />
                              {t("inbox.createOrder.add")}
                            </button>
                          </li>
                        ))
                    )}
                  </ul>
                )}

                {lines.length > 0 && (
                  <ul className="mt-3 flex flex-col gap-2">
                    {lines.map((line) => (
                      <li
                        key={line.variant_id}
                        className="flex items-center gap-3 rounded-xl bg-surface px-3 py-2"
                      >
                        <span className="min-w-0 flex-1 truncate text-[13px]">{line.label}</span>
                        <input
                          type="number"
                          min="1"
                          max="1000"
                          value={line.quantity}
                          aria-label={t("inbox.createOrder.quantity")}
                          onChange={(e) =>
                            setLines((prev) =>
                              prev.map((item) =>
                                item.variant_id === line.variant_id
                                  ? {
                                      ...item,
                                      quantity: Math.min(
                                        1000,
                                        Math.max(1, Number(e.target.value) || 1)
                                      ),
                                    }
                                  : item
                              )
                            )
                          }
                          className="w-20 rounded-lg border border-border bg-background px-2 py-1.5 text-center text-[13px]"
                        />
                        <button
                          type="button"
                          aria-label={t("inbox.createOrder.removeLine")}
                          onClick={() =>
                            setLines((prev) =>
                              prev.filter((item) => item.variant_id !== line.variant_id)
                            )
                          }
                          className="rounded-lg p-1.5 text-muted-foreground hover:text-destructive"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}

                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <label className="block text-[12.5px] font-medium">
                    {t("inbox.createOrder.fulfillment")}
                    <select
                      value={fulfillment}
                      onChange={(e) => setFulfillment(e.target.value)}
                      className={`${inputClass} mt-1.5`}
                    >
                      <option value="delivery">{t("inbox.createOrder.delivery")}</option>
                      <option value="pickup">{t("inbox.createOrder.pickup")}</option>
                    </select>
                  </label>
                  {fulfillment === "pickup" ? (
                    <label className="block text-[12.5px] font-medium">
                      {t("inbox.createOrder.pickupBranch")}
                      <select
                        value={pickupPointId}
                        onChange={(e) => setPickupPointId(e.target.value)}
                        className={`${inputClass} mt-1.5`}
                      >
                        <option value="">{t("inbox.createOrder.chooseBranch")}</option>
                        {warehouses.map((warehouse) => (
                          <option key={warehouse.id} value={warehouse.id}>
                            {warehouse.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : (
                    <label className="block text-[12.5px] font-medium">
                      {t("inbox.createOrder.shippingFee")}
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        value={shippingFee}
                        onChange={(e) => setShippingFee(e.target.value)}
                        className={`${inputClass} mt-1.5`}
                      />
                    </label>
                  )}
                  {fulfillment === "delivery" && (
                    <>
                      <label className="block text-[12.5px] font-medium">
                        {t("inbox.createOrder.address")}
                        <input
                          value={address}
                          onChange={(e) => setAddress(e.target.value)}
                          className={`${inputClass} mt-1.5`}
                        />
                      </label>
                      <label className="block text-[12.5px] font-medium">
                        {t("inbox.createOrder.city")}
                        <input
                          value={city}
                          onChange={(e) => setCity(e.target.value)}
                          className={`${inputClass} mt-1.5`}
                        />
                      </label>
                      <label className="block text-[12.5px] font-medium">
                        {t("inbox.createOrder.governorate")}
                        <select
                          value={governorate}
                          onChange={(e) => setGovernorate(e.target.value)}
                          className={`${inputClass} mt-1.5`}
                        >
                          <option value="">{t("inbox.createOrder.chooseGovernorate")}</option>
                          {EGYPT_GOVERNORATES.map((name) => (
                            <option key={name} value={name}>
                              {name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="block text-[12.5px] font-medium">
                        {t("inbox.createOrder.phone")}
                        <input
                          value={phone}
                          onChange={(e) => setPhone(e.target.value)}
                          inputMode="tel"
                          dir="ltr"
                          className={`${inputClass} mt-1.5`}
                        />
                        <span className="mt-1 block text-[11.5px] font-normal text-muted-foreground">
                          {phone && !normalizedPhone
                            ? t("inbox.createOrder.phoneInvalid")
                            : t("inbox.createOrder.phoneHint")}
                        </span>
                      </label>
                    </>
                  )}
                  <label className="block text-[12.5px] font-medium sm:col-span-2">
                    {t("inbox.createOrder.note")}
                    <input
                      value={note}
                      maxLength={500}
                      onChange={(e) => setNote(e.target.value)}
                      className={`${inputClass} mt-1.5`}
                    />
                  </label>
                </div>

                {overStock && (
                  <p className="mt-3 text-[12.5px] text-destructive">
                    {t("inbox.createOrder.overStock", {
                      n: Math.min(
                        ...lines
                          .filter((line) => line.available != null)
                          .map((line) => line.available)
                      ),
                    })}
                  </p>
                )}
                {depositQuote && moneyCents(depositQuote.deposit) > 0 && (
                  <p className="mt-3 rounded-xl border border-border bg-surface p-3 text-[12.5px] leading-5">
                    {t("inbox.createOrder.depositRequired", {
                      amount: formatCurrency(Number(depositQuote.deposit)),
                    })}
                  </p>
                )}
                {error && <p className="mt-3 text-[12.5px] text-destructive">{error}</p>}

                <div className="mt-4 flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    disabled={!canCreate}
                    onClick={create}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-primary px-4 py-2.5 text-[13.5px] font-semibold text-primary-foreground disabled:opacity-50"
                  >
                    <ShoppingBag className="h-4 w-4" />
                    {creating ? t("inbox.createOrder.creating") : t("inbox.createOrder.submit")}
                  </button>
                  {lines.length > 0 && (
                    <span className="text-[13px] text-muted-foreground">
                      {t("inbox.createOrder.approxTotal")}{" "}
                      <strong className="text-foreground">{formatCurrency(approxTotal)}</strong>
                    </span>
                  )}
                </div>
                <p className="mt-3 text-[12px] leading-5 text-muted-foreground">
                  {t("inbox.createOrder.noAutoSend")}
                </p>
              </>
            )}
          </div>
        </div>
      )}
    </>
  );
}
