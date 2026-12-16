// @vitest-environment jsdom
/**
 * BranchSettings, failing-first: one branch's data, week and active flag.
 *
 * - Loads the branch from the hierarchy lists (no single-location endpoint).
 * - Name/code/active/hours -> PATCH /hierarchy/locations/{id} (hours through
 *   the shared hoursPayload: a half-filled day is dropped, {} means "follows
 *   the store").
 * - No delete endpoint exists, so the danger zone deactivates (is_active=false)
 *   with a two-step confirm; there is no phone/address field on Location.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: (...args) => apiMock(...args) }));

import BranchSettings from "./BranchSettings";

function setupApi() {
  apiMock.mockImplementation(async (path, opts) => {
    if (path === "/hierarchy/workspaces") {
      return { items: [{ id: "w1", name: "بوتيك النور" }] };
    }
    if (path === "/hierarchy/workspaces/w1/locations") {
      return {
        items: [
          {
            id: "b1",
            name: "الفرع الرئيسي",
            code: "MAIN",
            is_active: true,
            hours: { mon: { open: "09:00", close: "22:00" }, fri: { closed: true } },
          },
        ],
      };
    }
    if (opts?.method === "PATCH") return {};
    return {};
  });
}

afterEach(() => {
  cleanup();
  apiMock.mockClear();
});

function renderPage() {
  return render(
    <I18nProvider forceLang="ar">
  <MemoryRouter initialEntries={["/settings/shop/branches/b1"]}>
        <Routes>
          <Route path="/settings/shop/branches/:branchId" element={<BranchSettings />} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("BranchSettings", () => {
  it("shows the branch name and saves a rename", async () => {
    setupApi();
    renderPage();
    const name = await screen.findByLabelText("اسم الفرع");
    expect(name.value).toBe("الفرع الرئيسي");
    fireEvent.change(name, { target: { value: "فرع مدينة نصر" } });
    fireEvent.blur(name);
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/hierarchy/locations/b1",
        expect.objectContaining({
          method: "PATCH",
          body: expect.objectContaining({ name: "فرع مدينة نصر" }),
        }),
      ),
    );
    expect(await screen.findByText("✓ تم الحفظ")).toBeTruthy();
    // Title follows the rename immediately (same source as the field).
    expect(screen.getByText("بيانات الفرع — فرع مدينة نصر")).toBeTruthy();
  });

  it("shows the stored week and saves Monday's new hours", async () => {
    setupApi();
    renderPage();
    const open = await screen.findByLabelText("الاثنين — وقت الفتح");
    expect(open.value).toBe("09:00");
    fireEvent.change(open, { target: { value: "10:00" } });
    fireEvent.click(screen.getByText("حفظ ساعات الفرع"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/hierarchy/locations/b1",
        expect.objectContaining({
          method: "PATCH",
          body: expect.objectContaining({
            hours: expect.objectContaining({ mon: { open: "10:00", close: "22:00" } }),
          }),
        }),
      ),
    );
  });

  it("switching to inherit and saving sends {} — follows the store", async () => {
    setupApi();
    renderPage();
    fireEvent.click(await screen.findByRole("radio", { name: "يتبع ساعات المحل" }));
    // Inherit and the day rows are mutually exclusive — no all-closed
    // contradiction under a "follows the shop" line.
    expect(screen.queryByLabelText("الاثنين — وقت الفتح")).toBeNull();
    fireEvent.click(screen.getByText("حفظ ساعات الفرع"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/hierarchy/locations/b1", {
        method: "PATCH",
        body: { hours: {} },
      }),
    );
  });

  it("the danger zone deactivates with a two-step confirm — there is no delete endpoint", async () => {
    setupApi();
    renderPage();
    const stop = await screen.findByRole("button", { name: "إيقاف الفرع" });
    fireEvent.click(stop);
    // First click opens the confirmation dialog; nothing is sent yet.
    expect(await screen.findByRole("dialog")).toBeTruthy();
    expect(apiMock).not.toHaveBeenCalledWith(
      "/hierarchy/locations/b1",
      expect.objectContaining({ body: expect.objectContaining({ is_active: false }) }),
    );
    fireEvent.click(await screen.findByText("أيوه، أوقف الفرع"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/hierarchy/locations/b1", {
        method: "PATCH",
        body: { is_active: false },
      }),
    );
  });

  it("opening Saturday without times errors by name and sends nothing (silent-loss guard)", async () => {
    setupApi();
    renderPage();
    const satClosed = await screen.findByLabelText(/مغلق/, { selector: "#branch-hours-sat-open" }).catch(() => null);
    const checkbox = satClosed || document.getElementById("branch-hours-sat-open");
    fireEvent.click(checkbox);
    fireEvent.click(screen.getByText("حفظ ساعات الفرع"));
    expect(await screen.findByText(/يوم السبت مفتوح دون مواعيد/)).toBeTruthy();
    expect(apiMock).not.toHaveBeenCalledWith(
      "/hierarchy/locations/b1",
      expect.objectContaining({ body: expect.objectContaining({ hours: expect.anything() }) }),
    );
  });

  it("an unknown branch id explains itself instead of rendering an empty form", async () => {
    setupApi();
    render(
      <I18nProvider forceLang="ar">
  <MemoryRouter initialEntries={["/settings/shop/branches/nope"]}>
          <Routes>
            <Route path="/settings/shop/branches/:branchId" element={<BranchSettings />} />
          </Routes>
        </MemoryRouter>
    </I18nProvider>,
    );
    expect(await screen.findByText("هذا الفرع غير موجود.")).toBeTruthy();
  });
});
