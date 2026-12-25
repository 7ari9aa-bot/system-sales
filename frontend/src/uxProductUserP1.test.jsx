// @vitest-environment jsdom
/** UX/product/user P1 (2026-12-25): confirm dialog, waiting order/age,
 * POS age never red, order row number/channel. */
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { ConfirmDialog } from "@/components/inbox/ConfirmDialog";
import { visibleRows } from "@/components/inbox/whatsapp/chatListState";
import { waitingAgeLabel } from "@/pages/inbox/InboxWorkspace";
import { QueueRow } from "@/pages/orders/OrdersQueue";

afterEach(cleanup);

describe("ConfirmDialog replaces window.confirm", () => {
  test("cancel and accept are distinct actions", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(<ConfirmDialog open question="إغلاق؟" lang="ar" onConfirm={onConfirm} onCancel={onCancel} />);
    fireEvent.click(screen.getByText("إلغاء"));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("inbox-confirm-accept"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});

describe("waiting queue order and age", () => {
  test("oldest waiting first", () => {
    const rows = [
      { id: "new", status: "open", lastCustomerMessageAt: "2026-12-25T10:00:00Z" },
      { id: "old", status: "open", lastCustomerMessageAt: "2026-12-24T10:00:00Z" },
    ];
    expect(visibleRows(rows, { tab: "waiting" }).map((r) => r.id)).toEqual(["old", "new"]);
  });
  test("age label states the wait", () => {
    const since = new Date(Date.now() - 2 * 3600e3).toISOString();
    expect(waitingAgeLabel(since, "ar")).toContain("2 ساعة");
    expect(waitingAgeLabel(since, "en")).toBe("Waiting 2h");
  });
});

describe("orders queue row", () => {
  const base = {
    id: "o1", number: "ORD-9", customer_name: "سارة", channel: "instagram",
    status: "pending", grand_total: "900.00", currency: "EGP",
    remaining: "900.00", refund_due: "0.00", cod_awaiting_settlement: "0.00",
    items_count: 1, pieces_count: 1, items_summary: [],
    created_at: new Date(Date.now() - 5 * 86400e3).toISOString(),
  };
  test("row shows order number and channel", () => {
    render(<ul><QueueRow order={base} isAr stageId="confirm" onOpen={() => {}} /></ul>);
    const row = screen.getByTestId("order-row-ORD-9");
    expect(row.textContent).toContain("ORD-9");
    expect(row.textContent).toContain("إنستجرام");
  });
  test("old POS sale age is not red", () => {
    render(<ul><QueueRow order={{ ...base, channel: "pos", status: "completed" }} isAr stageId="all" onOpen={() => {}} /></ul>);
    const row = screen.getByTestId("order-row-ORD-9");
    expect(row.innerHTML).not.toContain("text-destructive");
    expect(row.textContent).toContain("لا إجراء مطلوب");
  });
  test("problem row carries the WhatsApp contact action", () => {
    render(<ul><QueueRow order={{ ...base, customer_phone: "01001234567" }} isAr stageId="problem" onOpen={() => {}} /></ul>);
    expect(screen.getByTestId("order-row-whatsapp-ORD-9")).toBeTruthy();
  });
});
