import React from "react";
import { formatCurrency } from "@/lib/dashboardData";
import {
  STATUS_LABELS,
  addressFields,
  centsMoney,
  moneyCents,
  parseItemVariant,
} from "@/lib/ordersAction";
import { label, secondary } from "./OrdersQueue";

// Print-only orders section, extracted from Orders.jsx (maintainer
// ratchet): no state, no fetching — it renders exactly the queue/detail
// the page already loaded, for the print stylesheet only.

/**
 * Print-only section: the loaded queue, a picking list, or a COD
 * label — whichever was asked for, honestly labelled as loaded/shown.
 */
export function PrintableSection({ kind, isAr, stage, rows, detail }) {
  if (!kind) return null;
  const money = (value, currency) => formatCurrency(Number(value), false, currency);
  return (
    <div className="hidden print:block" aria-hidden="true">
      {kind === "queue" && (
        <div>
          <h1 className="text-[20px] font-bold leading-[28px]">
            {isAr ? "الطلبات" : "Orders"} · {isAr ? stage.labelAr : stage.labelEn}
          </h1>
          <p className={secondary}>
            {isAr
              ? `الطلبات المحمّلة المعروضة فقط (${rows.length}) — ليست بالضرورة كل المرحلة.`
              : `Loaded orders shown only (${rows.length}) — not necessarily the whole stage.`}
          </p>
          <table className="mt-3 w-full border-collapse text-[14px] leading-[22px]">
            <thead>
              <tr className="border-b border-border text-start">
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "الطلب" : "Order"}</th>
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "العميل" : "Customer"}</th>
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "القطع" : "Pieces"}</th>
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "الحالة" : "Status"}</th>
                <th className="py-2 text-end font-semibold">{isAr ? "الإجمالي" : "Total"}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-border">
                  <td className="py-2 pe-3 tabular-nums">{row.number}</td>
                  <td className="py-2 pe-3">{row.customer_name || "—"}</td>
                  <td className="py-2 pe-3 tabular-nums">{row.pieces_count ?? "—"}</td>
                  <td className="py-2 pe-3">{label(STATUS_LABELS[row.status], isAr, row.status)}</td>
                  <td className="py-2 text-end tabular-nums">
                    {money(row.grand_total, row.currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(kind === "picking" || kind === "label" || kind === "invoice") && detail?.order && (
        <div>
          <h1 className="text-[20px] font-bold leading-[28px]">
            {kind === "picking"
              ? isAr
                ? "قائمة تجهيز"
                : "Picking list"
              : kind === "invoice"
                ? isAr
                  ? "فاتورة طلب"
                  : "Order invoice"
                : isAr
                  ? "ملصق COD"
                  : "COD label"}{" "}
            · {detail.order.number}
          </h1>
          <p className="mt-1 text-[14px] leading-[22px]">
            {detail.order.customer_name || "—"}
            {detail.order.customer_phone ? ` · ${detail.order.customer_phone}` : ""}
          </p>
          {kind === "label" && (
            <>
              <p className="mt-1 text-[14px] leading-[22px]">
                {addressFields(detail.order.shipping_address, isAr)
                  .map((row) => `${row.label}: ${row.value}`)
                  .join(" · ") || (isAr ? "العنوان غير ظاهر" : "Address not shown")}
              </p>
              <p className="mt-3 text-[24px] font-bold leading-8 tabular-nums">
                {isAr ? "المطلوب عند التسليم: " : "Due on delivery: "}
                {money(
                  detail.order.remaining ??
                    centsMoney(
                      Math.max(
                        moneyCents(detail.order.grand_total) -
                          moneyCents(detail.order.net_collected),
                        0,
                      ),
                    ),
                  detail.order.currency,
                )}
              </p>
            </>
          )}
          {kind === "invoice" && (
            <>
              <table className="mt-3 w-full border-collapse text-[14px] leading-[22px]">
                <tbody>
                  {(detail.order.items || []).map((item) => {
                    const variant = parseItemVariant(item);
                    return (
                      <tr key={item.id} className="border-b border-border">
                        <td className="py-2 pe-3 font-semibold">{variant.name}</td>
                        <td className="py-2 pe-3">{variant.variant || "—"}</td>
                        <td className="py-2 pe-3 tabular-nums">{item.quantity}×</td>
                        <td className="py-2 pe-3 tabular-nums">{money(item.unit_price, detail.order.currency)}</td>
                        <td className="py-2 text-end tabular-nums">{money(item.total, detail.order.currency)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p className="mt-3 text-[16px] font-bold leading-6 tabular-nums">
                {isAr ? "الإجمالي: " : "Total: "}
                {money(detail.order.grand_total, detail.order.currency)}
                {moneyCents(detail.order.discount_total ?? detail.order.discount) !== 0 &&
                  ` · ${isAr ? "بعد خصم" : "after discount"} ${money(detail.order.discount_total ?? detail.order.discount, detail.order.currency)}`}
                {!detail.order.channel?.includes("pos") && moneyCents(detail.order.shipping_total ?? detail.order.shipping) !== 0 &&
                  ` · ${isAr ? "منه شحن" : "incl. shipping"} ${money(detail.order.shipping_total ?? detail.order.shipping, detail.order.currency)}`}
              </p>
              <p className="mt-1 text-[14px] leading-[22px] tabular-nums">
                {isAr ? "وصل المحل: " : "Received in shop: "}
                {money(detail.order.received_in_shop ?? detail.order.net_collected ?? "0", detail.order.currency)}
                {" · "}
                {isAr ? "المتبقي: " : "Remaining: "}
                {money(detail.order.remaining ?? "0", detail.order.currency)}
              </p>
            </>
          )}
          {kind === "picking" && (
            <table className="mt-3 w-full border-collapse text-[14px] leading-[22px]">
              <tbody>
                {(detail.order.items || []).map((item) => {
                  const variant = parseItemVariant(item);
                  return (
                    <tr key={item.id} className="border-b border-border">
                      <td className="py-2 pe-3">☐</td>
                      <td className="py-2 pe-3 font-semibold">{variant.name}</td>
                      <td className="py-2 pe-3">{variant.variant || "—"}</td>
                      <td className="py-2 pe-3 tabular-nums">{item.sku || "—"}</td>
                      <td className="py-2 text-end tabular-nums">{item.quantity}×</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
