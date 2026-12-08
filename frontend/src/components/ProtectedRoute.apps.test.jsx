// @vitest-environment jsdom
// The ProtectedRoute app gate (design §6): a multi-app account with NO
// remembered last app (new device) is sent to the choice screen and keeps
// its deep link in ?returnTo; an account WITH a last app — or a single app —
// goes straight through, no question.
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";

vi.setConfig({ testTimeout: 20000 });

const mockUseAuth = vi.fn();
vi.mock("@/lib/AuthContext", () => ({ useAuth: (...args) => mockUseAuth(...args) }));

const { default: ProtectedRoute } = await import("./ProtectedRoute");
const { I18nProvider } = await import("@/lib/i18n");

afterEach(() => cleanup());
beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
});

const twoAppsNoLast = {
  tenants: [
    { id: "t1", sector: "apparel" },
    { id: "t2", sector: "retail" },
  ],
  apps: [
    { id: "a1", name: "متجر الملابس", vertical: "apparel", tenant_id: "t1", last_used_at: null },
    { id: "a2", name: "متجر البقالة", vertical: "retail", tenant_id: "t2", last_used_at: null },
  ],
};
const twoAppsWithLast = {
  ...twoAppsNoLast,
  apps: [
    { id: "a1", name: "متجر الملابس", vertical: "apparel", tenant_id: "t1", last_used_at: "2026-12-07T10:00:00Z" },
    { id: "a2", name: "متجر البقالة", vertical: "retail", tenant_id: "t2", last_used_at: null },
  ],
};
const oneApp = {
  tenants: [{ id: "t1", sector: "apparel" }],
  apps: [{ id: "a1", name: "متجر الملابس", vertical: "apparel", tenant_id: "t1", last_used_at: null }],
};

const renderAt = (entry, user) => {
  mockUseAuth.mockReturnValue({
    user,
    isAuthenticated: true,
    isLoadingAuth: false,
    authChecked: true,
    authError: null,
    checkUserAuth: vi.fn(),
  });
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <I18nProvider>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/inbox" element={<div>inbox page</div>} />
            <Route path="/choose-app" element={<div>choose page</div>} />
          </Route>
        </Routes>
      </I18nProvider>
    </MemoryRouter>,
  );
};

describe("ProtectedRoute — the app gate", () => {
  it("a new-device multi-app account is sent to the choice screen", async () => {
    renderAt("/inbox", twoAppsNoLast);
    expect(await screen.findByText("choose page")).toBeTruthy();
    expect(screen.queryByText("inbox page")).toBeNull();
  });

  it("an account with a remembered last app goes straight through", async () => {
    renderAt("/inbox", twoAppsWithLast);
    expect(await screen.findByText("inbox page")).toBeTruthy();
  });

  it("a single-app account goes straight through", async () => {
    renderAt("/inbox", oneApp);
    expect(await screen.findByText("inbox page")).toBeTruthy();
  });
});
