// @vitest-environment jsdom
/**
 * StaffSettings, failing-first.
 *
 * - Cashiers are members: list from GET /users, invite via
 *   POST /tenants/{id}/invitations {email, role_code: "cashier"}, remove via
 *   DELETE /tenants/{id}/members/{id}, role change via PUT same path.
 * - The only PIN in the system is the MANAGER PIN: the number-pad modal calls
 *   managerPins.setPin (current PIN required when one already exists).
 * - Permissions map to real keys only: pos.max_discount_pct,
 *   pos.require_customer, pos.allow_hold_cart, pos.allow_record_only_sales,
 *   pos.settle_payment_methods, pos.variance_reason_required,
 *   pos.variance_approval_threshold, pos.cash_movement_limit.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiMock = vi.hoisted(() => vi.fn());
const pinsMock = vi.hoisted(() => ({
  hasPin: false,
  setPin: vi.fn(async () => ({})),
  deletePin: vi.fn(async () => ({})),
}));

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: (...args) => apiMock(...args) }));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { tenants: [{ id: "tenant-1", name: "بوتيك النور", slug: "nour", role_code: "owner" }] },
    refreshUser: vi.fn(async () => ({})),
  }),
}));

vi.mock("@/cashier/api/managerPins", () => ({
  managerPins: {
    getMe: async () => ({ has_pin: pinsMock.hasPin }),
    setPin: (...args) => pinsMock.setPin(...args),
    deletePin: (...args) => pinsMock.deletePin(...args),
  },
}));

import StaffSettings from "./StaffSettings";

const EFFECTIVE = {
  "pos.max_discount_pct": { value: 10 },
  "pos.require_customer": { value: false },
  "pos.allow_hold_cart": { value: true },
  "pos.allow_record_only_sales": { value: false },
  "pos.settle_payment_methods": { value: false },
  "pos.variance_reason_required": { value: true },
  "pos.variance_approval_threshold": { value: 500 },
  "pos.cash_movement_limit": { value: 1000 },
};

const MEMBERS = [
  { id: "u1", full_name: "أحمد سامي", email: "ahmed@example.com", role_code: "cashier" },
  { id: "u2", full_name: "سارة محمود", email: "sara@example.com", role_code: "cashier" },
  { id: "u3", full_name: "حامد", email: "hamed@example.com", role_code: "owner" },
];

function setupApi() {
  apiMock.mockImplementation(async (path, opts) => {
    if (path.startsWith("/settings/effective")) return EFFECTIVE;
    if (path === "/users") return MEMBERS;
    if (path === "/invitations") return [];
    if (opts?.method === "POST" || opts?.method === "PUT" || opts?.method === "DELETE") return {};
    return {};
  });
}

afterEach(() => {
  cleanup();
  apiMock.mockClear();
  pinsMock.setPin.mockClear();
  pinsMock.deletePin.mockClear();
  pinsMock.hasPin = false;
});

function renderPage(page) {
  return render(
    <I18nProvider forceLang="ar">
  <MemoryRouter>
        <StaffSettings page={page} />
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("StaffSettings", () => {
  it("lists cashiers (not the owner) and invites a new one by email", async () => {
    setupApi();
    renderPage();
    expect(await screen.findByText("أحمد سامي")).toBeTruthy();
    expect(screen.getByText("سارة محمود")).toBeTruthy();
    expect(screen.getByText("حامد")).toBeTruthy(); // full roster incl. owner (v2 audit)
    fireEvent.change(screen.getByPlaceholderText("بريد الموظف الجديد (كاشير)"), {
      target: { value: "new@example.com" },
    });
    fireEvent.click(screen.getByText("إرسال الدعوة"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/tenants/tenant-1/invitations", {
        method: "POST",
        body: { email: "new@example.com", role_code: "cashier" },
      }),
    );
  });

  it("removing a cashier calls DELETE on the member", async () => {
    setupApi();
    renderPage();
    await screen.findByText("أحمد سامي");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(screen.getByLabelText("إلغاء دخول أحمد سامي"));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("إلغاء دخول"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/tenants/tenant-1/members/u1", { method: "DELETE" }),
    );
  });

  it("raising the cashier discount ceiling writes pos.max_discount_pct", async () => {
    setupApi();
    renderPage("permissions");
    fireEvent.click(await screen.findByLabelText("زيادة أقصى خصم يمكن للكاشير منحه (%)"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          body: expect.objectContaining({ settings: { "pos.max_discount_pct": 11 } }),
        }),
      ),
    );
  });

  it("the number-pad modal sets the manager PIN with four digits", async () => {
    setupApi();
    renderPage("pin");
    // No PIN yet: the button must say تعيين, not تغيير.
    expect(screen.queryByText("تغيير الرقم السري للمالك")).toBeNull();
    fireEvent.click(await screen.findByText("تعيين الرقم السري للمالك"));
    // Pad reads 1 2 3 left-to-right and dots match the 4-digit minimum.
    const padButtons = screen.getAllByRole("button").map((b) => b.textContent);
    expect(padButtons.indexOf("1")).toBeLessThan(padButtons.indexOf("2"));
    expect(padButtons.indexOf("2")).toBeLessThan(padButtons.indexOf("3"));
    expect(document.querySelectorAll("[data-pin-dot]")).toHaveLength(4);
    expect(screen.getByText("مسح الكل")).toBeTruthy();
    expect(screen.getByText("حذف رقم")).toBeTruthy();
    for (const d of ["7", "3", "9", "1"]) {
      fireEvent.click(screen.getByRole("button", { name: d }));
    }
    fireEvent.change(screen.getByLabelText("أكّد الرقم السري الجديد"), { target: { value: "7391" } });
    fireEvent.click(screen.getByText("حفظ الرقم السري"));
    await waitFor(() =>
      expect(pinsMock.setPin).toHaveBeenCalledWith({ pin: "7391", currentPin: undefined }),
    );
    expect(await screen.findByText("عُيّن الرقم السري للمالك.")).toBeTruthy();
  });

  it("changing an existing PIN requires the current one first", async () => {
    pinsMock.hasPin = true;
    setupApi();
    renderPage("pin");
    fireEvent.click(await screen.findByText("تغيير الرقم السري للمالك"));
    fireEvent.change(screen.getByLabelText("الرقم السري الحالي"), { target: { value: "1234" } });
    for (const d of ["4", "8", "2", "6"]) {
      fireEvent.click(screen.getByRole("button", { name: d }));
    }
    fireEvent.change(screen.getByLabelText("أكّد الرقم السري الجديد"), { target: { value: "4826" } });
    fireEvent.click(screen.getByText("حفظ الرقم الجديد"));
    await waitFor(() =>
      expect(pinsMock.setPin).toHaveBeenCalledWith({ pin: "4826", currentPin: "1234" }),
    );
  });

  it("a shift-variance threshold change writes its key", async () => {
    setupApi();
    renderPage("shift-cash");
    fireEvent.click(
      await screen.findByLabelText("زيادة فرق أكبر من هذا المبلغ يحتاج إلى موافقة"),
    );
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          body: expect.objectContaining({ settings: { "pos.variance_approval_threshold": 501 } }),
        }),
      ),
    );
  });
});

describe("StaffSettings v2 completeness (audit)", () => {
  it("invite with chosen role, pending list + revoke, change member role", async () => {
    apiMock.mockImplementation(async (path, opts) => {
      if (path.startsWith("/settings/effective")) return EFFECTIVE;
      if (path === "/users") return [...MEMBERS, { id: "u4", full_name: "منى مديرة", email: "mona@example.com", role_code: "manager" }];
      if (path === "/invitations") return [{ id: "inv1", email: "pending@example.com", role_code: "staff", status: "pending" }];
      if (path === "/tenants/tenant-1/invitations" && opts?.method === "POST")
        return { id: "inv2", email: opts.body.email, role_code: opts.body.role_code, status: "pending", token: "tok-123" };
      return {};
    });
    renderPage();
    expect(await screen.findByText("منى مديرة")).toBeTruthy();
    expect(screen.getByText("pending@example.com")).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("بريد الموظف الجديد (كاشير)"), { target: { value: "boss@example.com" } });
    fireEvent.change(screen.getByLabelText("دور الموظف الجديد"), { target: { value: "manager" } });
    fireEvent.click(screen.getByText("إرسال الدعوة"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/tenants/tenant-1/invitations", { method: "POST", body: { email: "boss@example.com", role_code: "manager" } }));
    expect(await screen.findByText("نسخ رابط الدعوة")).toBeTruthy();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(screen.getByLabelText("إلغاء دعوة pending@example.com"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/invitations/inv1", { method: "DELETE" }));
    fireEvent.change(screen.getByLabelText("دور أحمد سامي"), { target: { value: "manager" } });
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/tenants/tenant-1/members/u1", { method: "PUT", body: { role_code: "manager" } }));
  });

  it("team policy + shift keys save through bulk (require_2fa has a UI)", async () => {
    setupApi();
    renderPage("policy");
    fireEvent.click(await screen.findByLabelText("إلزام المصادقة الثنائية لكل الأعضاء"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: { "team.require_2fa": true } }) })));
    fireEvent.change(screen.getByLabelText("دور العضو الجديد الافتراضي"), { target: { value: "staff" } });
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: { "team.default_role": "staff" } }) })));
    fireEvent.click(screen.getByLabelText("المدير يرى تقارير التكلفة والربح"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: { "reports.managers_see_profit": false } }) })));
    fireEvent.click(screen.getByLabelText("إغلاق الوردية تلقائياً"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: { "branch.auto_close_shift": true } }) })));
  });
});
