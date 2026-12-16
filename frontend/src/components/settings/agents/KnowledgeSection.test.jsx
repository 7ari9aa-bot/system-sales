// @vitest-environment jsdom
/** Knowledge (settings v2): real list/add over /ai/knowledge, honest notes
 *  for what has no backend (product-sync toggle, reply hours), policies
 *  link to their one editor. No fake controls. */
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";

const apiMock = vi.fn();
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: (...a) => apiMock(...a) }));

import KnowledgeSection from "./KnowledgeSection";

beforeEach(() => {
  apiMock.mockReset();
  apiMock.mockImplementation(async (path, opts) => {
    if (opts?.method === "POST") return { id: "k2", status: "active", visibility: "public" };
    return { items: [{ id: "k1", title: "مواعيد التوصيل", source_type: "text", status: "active", visibility: "public" }] };
  });
});
afterEach(() => cleanup());

const renderSection = () =>
  render(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <KnowledgeSection />
      </I18nProvider>
    </MemoryRouter>,
  );

describe("knowledge section (settings v2)", () => {
  it("lists knowledge items and states the honest limits", async () => {
    renderSection();
    await waitFor(() => expect(screen.getByText("مواعيد التوصيل")).toBeTruthy());
    expect(screen.getByText(/تُقرأ المنتجات والأسعار والمخزون مباشرة/)).toBeTruthy();
    expect(screen.getByText(/ساعات الرد المخصصة غير متاحة بعد/)).toBeTruthy();
    const policies = screen.getByText(/سياسات المحل/).closest("a");
    expect(policies?.getAttribute("href")).toBe("/settings/returns");
  });

  it("adds a knowledge item through POST /ai/knowledge", async () => {
    renderSection();
    await waitFor(() => expect(screen.getByText("مواعيد التوصيل")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("العنوان"), { target: { value: "الشحن" } });
    fireEvent.change(screen.getByLabelText("النص"), { target: { value: "الشحن خلال يومين" } });
    fireEvent.click(screen.getByText("إضافة للمعرفة"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/ai/knowledge", {
        method: "POST",
        body: { title: "الشحن", content: "الشحن خلال يومين", source_type: "text" },
      }),
    );
  });
});
