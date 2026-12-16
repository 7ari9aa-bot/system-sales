// @vitest-environment jsdom
/** AI-console functions on the agent page (settings v2): provision missing
 *  agents, activate/deactivate, pending approvals, usage — moved from
 *  /settings/ai so the owner never hunts a second screen. */
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";

const apiMock = vi.fn();
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: (...a) => apiMock(...a),
  apiCached: vi.fn(async (path) =>
    path.includes("agent-kinds")
      ? [
          { kind: "sales_intelligence", name: "Sales Intelligence Agent", default_model: "m1", description: "d", allowed_tools: [] },
          { kind: "customer", name: "Customer Service Agent", default_model: "m1", description: "d", allowed_tools: [] },
        ]
      : [],
  ),
  invalidateCache: vi.fn(),
  peekCache: vi.fn(() => null),
}));
vi.mock("@/hooks/useApprovals", () => ({
  default: () => ({
    items: [{ id: "ap1", action: "refund", risk_level: "high", entity_type: "order", payload: {} }],
    truncated: false,
    error: null,
    retry: vi.fn(),
  }),
}));
vi.mock("@/hooks/useUsageSummary", () => ({
  default: () => ({ totals: { tokens_in: 1000, tokens_out: 500, cost: 1.25 }, error: "", retry: vi.fn() }),
}));

import ConsoleSection from "./ConsoleSection";

const agents = [
  { id: "a1", kind: "sales_intelligence", name: "Sales Intelligence Agent", version: 2, is_active: true },
];
const onAgentsChange = vi.fn(async () => {});

beforeEach(() => {
  apiMock.mockReset();
  apiMock.mockResolvedValue({});
  onAgentsChange.mockClear();
});
afterEach(() => cleanup());

const renderSection = () =>
  render(
    <I18nProvider forceLang="ar">
      <ConsoleSection agents={agents} onAgentsChange={onAgentsChange} />
    </I18nProvider>,
  );

describe("console section (settings v2)", () => {
  it("shows usage, pending approval, active agent and the missing kind to provision", async () => {
    renderSection();
    expect(screen.getByTestId("agent-console")).toBeTruthy();
    expect(screen.getByText(/1,500/)).toBeTruthy();
    expect(screen.getByText("موافقة")).toBeTruthy();
    await waitFor(() => expect(screen.getByText("تجهيز وكيل الرد")).toBeTruthy());
  });

  it("provisions the missing reply agent through POST /ai/agents", async () => {
    renderSection();
    fireEvent.click(await screen.findByText("تجهيز وكيل الرد"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/ai/agents",
        expect.objectContaining({ method: "POST", body: expect.objectContaining({ kind: "customer" }) }),
      ),
    );
    await waitFor(() => expect(onAgentsChange).toHaveBeenCalled());
  });

  it("deactivates an active agent with If-Match version", async () => {
    renderSection();
    fireEvent.click(screen.getByText("إيقاف مساعد المتجر"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/ai/agents/a1",
        expect.objectContaining({ method: "PATCH", body: { is_active: false }, headers: { "If-Match": '"2"' } }),
      ),
    );
  });

  it("approves a pending approval", async () => {
    renderSection();
    fireEvent.click(screen.getByText("موافقة"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/ai/approvals/ap1/decide", {
        method: "POST",
        body: { decision: "APPROVED" },
      }),
    );
  });
});
