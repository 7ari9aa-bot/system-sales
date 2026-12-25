import React from "react";
import { Link } from "react-router-dom";
import { MessageCircle } from "lucide-react";
import { formatCurrency } from "@/lib/dashboardData";
import {
  CHANNEL_LABELS,
  ageInfo,
  isCounterSale,
  isPickup,
  itemsSummaryText,
  moneyCents,
  placeLabel,
} from "@/lib/ordersAction";
import { whatsappHref } from "@/lib/phoneLinks";
import { cn } from "@/lib/utils";

/**
 * The orders queue surface (stage rail rows + empty state), extracted
 * from Orders.jsx (maintainer MNT-01, staged split): the queue is one
 * responsibility with no form state, while the detail page below it in
 * Orders.jsx owns the mutations. Shared row/badge/style pieces live
 * here and Orders.jsx imports them back for the detail header.
 */

export const focusRing =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";
export const btnGhost = cn(
  "inline-flex h-9 items-center justify-center gap-2 rounded-[8px] border border-input bg-card px-4 text-[14px] font-semibold leading-[22px] text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50",
  focusRing,
);
export const secondary = "text-[12px] leading-[18px] text-muted-foreground";

export function label(pair, isAr, raw) {
  if (pair) return isAr ? pair[0] : pair[1];
  return raw || "—";
}


const BADGE_TONES = {
  neutral: "bg-muted text-muted-foreground",
  accent: "bg-accent-soft text-primary",
  warning: "bg-warning-soft text-warning",
  success: "bg-success-soft text-success",
  danger: "bg-destructive/10 text-destructive",
};

export function Badge({ tone = "neutral", children }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center whitespace-nowrap rounded-full px-2 text-[12px] font-semibold leading-5",
        BADGE_TONES[tone] || BADGE_TONES.neutral,
      )}
    >
      {children}
    </span>
  );
}

export function statusTone(status) {
  if (status === "pending" || status === "processing") return "warning";
  if (status === "shipped" || status === "confirmed") return "accent";
  if (status === "delivered" || status === "completed") return "success";
  if (status === "cancelled" || status === "returned" || status === "refunded") return "danger";
  return "neutral";
}

/** The one badge a queue row earns, as in the approved model: how the
 * order leaves / where its cash is — never its status, which the stage
 * rail already says. Fully-paid delivery orders earn no badge. */
export function rowBadge(order, isAr, stageId) {
  if (isCounterSale(order)) return { tone: "neutral", text: label(CHANNEL_LABELS.pos, isAr) };
  if (moneyCents(order.refund_due) > 0) {
    return { tone: "danger", text: isAr ? "استرداد مستحق" : "Refund due" };
  }
  if (stageId === "problem" || ["returned", "refunded", "cancelled"].includes(order.status)) {
    return { tone: "danger", text: isAr ? "مشكلة" : "Problem" };
  }
  if (moneyCents(order.cod_awaiting_settlement) > 0) {
    return { tone: "warning", text: isAr ? "COD لم يُورَّد" : "COD not settled" };
  }
  if (isPickup(order)) return { tone: "accent", text: isAr ? "استلام فرع" : "Branch pickup" };
  if (moneyCents(order.remaining) > 0) return { tone: "neutral", text: "COD" };
  return null;
}


export function QueueEmpty({ isAr, stage, query, firstDay, onClearSearch, counts, onSelectStage }) {
  // Compact centred message only. The stage rail above is the
  // workflow; repeating it as cards (and workflow filler cards)
  // under the empty state was duplication HAMED rejected
  // 2026-12-25.
  const allCount = Number(counts?.all || 0);
  let title;
  let body;
  let action = null;
  if (query) {
    title = isAr ? "مفيش طلبات مطابقة للبحث" : "No orders match this search";
    body = isAr
      ? `لا نتيجة عن «${query}» في مرحلة ${stage.labelAr}. جرّب رقم أو اسم أو موبايل تاني، أو ابحث في «الكل».`
      : `Nothing for “${query}” in ${stage.labelEn}. Try another number, name or phone, or search in All.`;
    action = (
      <button type="button" onClick={onClearSearch} className={cn(btnGhost, "mt-4")}>
        {isAr ? "مسح البحث" : "Clear search"}
      </button>
    );
  } else if (firstDay) {
    title = isAr ? "لسه مفيش طلبات" : "No orders yet";
    body = isAr
      ? "أول طلب هيظهر هنا في مرحلة «بانتظار التأكيد» أول ما يوصل من قناة مربوطة، أو لما تسجّله من محادثة في الرسائل."
      : "Your first order will appear here under Awaiting confirmation as soon as it arrives from a connected channel, or when you create it from a conversation in the inbox.";
    action = (
      <Link to="/inbox" className={cn(btnGhost, "mt-4")}>
        {isAr ? "فتح الرسائل" : "Open the inbox"}
      </Link>
    );
  } else {
    title = isAr ? `مفيش طلبات في «${stage.labelAr}»` : `Nothing in ${stage.labelEn}`;
    body = isAr
      ? `${stage.hintAr}. لما طلب يوصل المرحلة دي هيظهر هنا، الأقدم أولًا.`
      : `${stage.hintEn}. When an order reaches this stage it will appear here, oldest first.`;
    if (allCount > 0 && stage.id !== "all") {
      action = (
        <button type="button" onClick={() => onSelectStage?.("all")} className={cn(btnGhost, "mt-4")}>
          {isAr ? `عرض كل الطلبات (${allCount})` : `View all orders (${allCount})`}
        </button>
      );
    }
  }
  return (
    <div data-testid="orders-queue-empty" className="px-4 py-6 sm:px-6">
      <div className="mx-auto max-w-md text-center">
        <p className="text-[16px] font-semibold leading-6">{title}</p>
        <p className={cn(secondary, "mx-auto mt-2")}>{body}</p>
        {action}
      </div>
    </div>
  );
}

export const QueueRow = React.memo(function QueueRow({ order, isAr, stageId, onOpen }) {
  const badge = rowBadge(order, isAr, stageId);
  const age = ageInfo(order.created_at, isAr, new Date(), stageId);
  const pieces = order.pieces_count ?? order.items_count;
  const money = (value) => formatCurrency(Number(value), false, order.currency);
  const itemsText = itemsSummaryText(order.items_summary);
  // Confirmation is a contact step: the row itself carries the WhatsApp
  // action when the server sent a phone (it only does with pii:read),
  // instead of forcing staff into every detail to start the call.
  const wa = ["confirm", "problem"].includes(stageId) ? whatsappHref(order.customer_phone) : null;
  return (
    <li className="flex items-stretch [content-visibility:auto] [contain-intrinsic-size:auto_76px]">
      <button
        type="button"
        onClick={() => onOpen(order.id)}
        data-testid={`order-row-${order.number}`}
        className={cn(
          "block min-w-0 flex-1 px-4 py-4 text-start transition-colors hover:bg-muted/50 sm:px-6",
          focusRing,
        )}
      >
        {/* Customer + badge + amount, then number · channel · pieces
            · place · age: the row must identify the order (number,
            where it came from) without opening the detail. */}
        <span className="flex items-baseline gap-2">
          <span className="min-w-0 truncate text-[16px] font-semibold leading-6">
            <bdi>{order.customer_name || order.number}</bdi>
          </span>
          {badge && <Badge tone={badge.tone}>{badge.text}</Badge>}
          <span className="ms-auto shrink-0 text-[16px] font-bold leading-6 tabular-nums [unicode-bidi:normal]">
            <bdi>{money(order.grand_total)}</bdi>
          </span>
        </span>
        {itemsText && (
          <span
            data-testid={`order-row-items-${order.number}`}
            className="mt-0.5 block truncate text-[13px] leading-5 text-foreground/80"
            title={itemsText}
          >
            <bdi>{itemsText}</bdi>
            {Number(order.items_count) > (order.items_summary?.length || 0) && (
              <span className="text-muted-foreground">
                {" "}+{Number(order.items_count) - (order.items_summary?.length || 0)}
              </span>
            )}
          </span>
        )}
        <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12px] leading-[18px] text-muted-foreground">
          <span className="tabular-nums"><bdi>{order.number}</bdi></span>
          {order.channel && <span>· {label(CHANNEL_LABELS[order.channel], isAr, order.channel)}</span>}
          {pieces !== undefined && pieces !== null && (
            <span>
              {pieces} {isAr ? "قطعة" : "pieces"} ·
            </span>
          )}
          <span>{placeLabel(order, isAr)}</span>
          {age.text && (
            <span className={cn("font-semibold", age.late && !isCounterSale(order) && "text-destructive")}>
              {age.text}
            </span>
          )}
          {isCounterSale(order) && (
            <span>· {isAr ? "لا إجراء مطلوب" : "No action needed"}</span>
          )}
          {/* The money this row still needs, in the row — a COD queue
              that hides remaining/awaiting sends staff into every
              order to learn whether it needs action. */}
          {!isCounterSale(order) && moneyCents(order.refund_due) > 0 && (
            <span className="font-semibold text-destructive">
              · {isAr ? "استرداد مستحق" : "Refund due"}{" "}
              <bdi className="tabular-nums">{money(order.refund_due)}</bdi>
            </span>
          )}
          {!isCounterSale(order) &&
            moneyCents(order.cod_awaiting_settlement) > 0 && (
              <span className="font-semibold text-warning">
                · {isAr ? "مع المندوب" : "With courier"}{" "}
                <bdi className="tabular-nums">{money(order.cod_awaiting_settlement)}</bdi>
              </span>
            )}
          {!isCounterSale(order) &&
            moneyCents(order.remaining) > 0 &&
            !["cancelled", "returned", "refunded"].includes(order.status) && (
              <span>
                · {isAr ? "متبقي" : "Remaining"}{" "}
                <bdi className="tabular-nums">{money(order.remaining)}</bdi>
              </span>
            )}
        </span>
      </button>
      {wa && (
        <a
          href={wa}
          target="_blank"
          rel="noreferrer"
          data-testid={`order-row-whatsapp-${order.number}`}
          title={isAr ? "تأكيد واتساب مع العميل" : "Confirm with the customer on WhatsApp"}
          aria-label={isAr ? `واتساب ${order.customer_name || order.number}` : `WhatsApp ${order.customer_name || order.number}`}
          className={cn(
            "grid w-12 shrink-0 place-items-center text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary",
            focusRing,
          )}
        >
          <MessageCircle className="h-5 w-5" aria-hidden="true" />
        </a>
      )}
    </li>
  );
});


/** Call / WhatsApp actions for the order detail header — contact is
 * part of resolving confirm/problem orders, not buried in a form. */
export function ContactActions({ phone, isAr }) {
  if (!phone) return null;
  const wa = whatsappHref(phone);
  const cls = cn("rounded-[8px] px-2 py-1 text-[12px] font-semibold leading-[18px] text-primary hover:bg-accent-soft", focusRing);
  return (
    <p className="mt-1 flex flex-wrap justify-end gap-1">
      <a href={`tel:${phone}`} className={cls}>{isAr ? "اتصال" : "Call"}</a>
      {wa && <a href={wa} target="_blank" rel="noreferrer" className={cls}>{isAr ? "واتساب" : "WhatsApp"}</a>}
    </p>
  );
}

/** Server COD-awaiting total beside the queue hint. */
export function CodAwaitingTotal({ stages, isAr }) {
  const entries = Object.entries(stages?.cod_awaiting_settlement_by_currency || {})
    .filter(([, amount]) => moneyCents(amount) > 0);
  if (!entries.length) return null;
  return (
    <span data-testid="orders-cod-awaiting-total" className="ms-auto text-[12px] font-semibold leading-[18px] text-warning">
      {isAr ? "مع المناديب لسه ما اتورّدش: " : "With couriers, not yet settled: "}
      {entries.map(([currency, amount]) => formatCurrency(Number(amount), false, currency)).join(" · ")}
    </span>
  );
}
