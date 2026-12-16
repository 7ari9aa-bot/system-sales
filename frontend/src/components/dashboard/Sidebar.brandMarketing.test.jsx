// @vitest-environment jsdom
/** Brand Marketing sidebar plan gate (HAMED): apparel starter/pro see the
 * entry locked with the business plan name/colour and go to the plans
 * page; business/enterprise open it; non-apparel never sees it. */
import React from "react";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";

const mockApi = vi.fn();
const mockUseAuth = vi.fn();
vi.mock("@/lib/api", () => ({ api: (...args) => mockApi(...args), getWorkspaceScope: () => ({}) }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: (...args) => mockUseAuth(...args) }));
vi.mock("@/components/dashboard/ProfileCard", () => ({ default: () => null }));
vi.mock("@/hooks/useSidebarBadges", () => ({
  default: () => ({ unread: 0, stockIssues: 0 }),
}));

const { default: Sidebar } = await import("./Sidebar.jsx");
const { clearApplicationPlanGateCache } = await import(
  "@/hooks/useApplicationPlanGate"
);

const subscriptionFor = (code) => ({
  plan: { code },
  entitled_applications:
    code === "business" || code === "enterprise"
      ? ["retail.core", "growth.marketing"]
      : ["retail.core"],
  application_plans: {
    "growth.marketing": { code: "business", name: "Business" },
  },
});

function renderSidebar(vertical = "apparel") {
  mockUseAuth.mockReturnValue({
    user: { id: "u1", tenants: [] },
    activeApp: { id: "a1", tenant_id: "t1", workspace_id: "w1", vertical },
  });
  return render(
    <I18nProvider forceLang="ar">
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Sidebar open={false} onClose={vi.fn()} />
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("Sidebar Brand Marketing plan gate", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearApplicationPlanGateCache();
  });
  afterEach(() => cleanup());

  it.each(["starter", "pro"])(
    "%s apparel entry is locked: business badge, plans page href",
    async (code) => {
      mockApi.mockResolvedValue(subscriptionFor(code));
      renderSidebar();
      const link = await screen.findByTestId("sidebar-brand-marketing-locked");
      expect(link.getAttribute("href")).toBe("/settings/plan?tab=compare&plan=business");
      expect(link.getAttribute("data-plan-locked")).toBe("business");
      expect(screen.getByTestId("sidebar-brand-marketing-plan").textContent)
        .toBe("الأعمال");
      expect(link.getAttribute("aria-label")).toContain("الأعمال");
    },
  );

  it.each(["business", "enterprise"])("%s apparel entry opens marketing", async (code) => {
    mockApi.mockResolvedValue(subscriptionFor(code));
    renderSidebar();
    const link = await screen.findByTestId("sidebar-brand-marketing");
    await waitFor(() => expect(mockApi).toHaveBeenCalledWith("/billing/subscription"));
    expect(link.getAttribute("href")).toBe("/brand-marketing");
    expect(screen.queryByTestId("sidebar-brand-marketing-plan")).toBeNull();
  });

  it("non-apparel entry is hidden and subscription is not read", async () => {
    mockApi.mockResolvedValue(subscriptionFor("starter"));
    renderSidebar("retail");
    expect(screen.queryByTestId("sidebar-brand-marketing")).toBeNull();
    expect(screen.queryByTestId("sidebar-brand-marketing-locked")).toBeNull();
    expect(mockApi).not.toHaveBeenCalled();
  });
});
