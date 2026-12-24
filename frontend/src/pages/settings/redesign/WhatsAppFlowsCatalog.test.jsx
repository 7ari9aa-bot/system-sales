// @vitest-environment jsdom
/**
 * Flows + catalog manager: blockers are stated, a draft can be edited/published, a
 * published Flow can only be deprecated (Meta freezes its JSON), and catalog sync is
 * disabled while its permission blocker stands.
 */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import WhatsAppFlowsCatalog, { flowActions, starterFlowJson } from "./WhatsAppFlowsCatalog";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));

function mockState({ blockers = [] } = {}) {
  apiMock.mockImplementation(async (path) => {
    if (path === "/whatsapp/flows") {
      return {
        items: [
          { id: "F1", name: "حجز", status: "DRAFT" },
          { id: "F2", name: "تواصل", status: "PUBLISHED" },
        ],
      };
    }
    if (path === "/whatsapp/flows/state") {
      return {
        endpoint_uri: "https://fihrist.world/api/v1/whatsapp/flows/endpoint/t1",
        key_uploaded_at: null,
        endpoint_blockers: ["لم يُرفع مفتاح تشفير Flows على الرقم بعد"],
        recorded_flows: {},
      };
    }
    if (path === "/whatsapp/commerce/state") {
      return {
        catalog_id: "CAT9",
        shop_url: "https://shop.example.com",
        last_sync: null,
        settings: { is_cart_enabled: true, is_catalog_visible: false },
        blockers,
        payments_blocker: "حالة الطلب order_status مرتبطة بـWhatsApp Payments",
      };
    }
    return { ok: true };
  });
}

function renderCatalog() {
  return render(
    <I18nProvider forceLang="ar">
      <WhatsAppFlowsCatalog whatsappConnected />
    </I18nProvider>,
  );
}

beforeEach(() => apiMock.mockReset());
afterEach(() => cleanup());

describe("flowActions", () => {
  test("draft edits and publishes; published only deprecates", () => {
    expect(flowActions({ status: "DRAFT" })).toEqual(["edit", "publish"]);
    expect(flowActions({ status: "PUBLISHED" })).toEqual(["deprecate"]);
    expect(flowActions({ status: "DEPRECATED" })).toEqual([]);
  });

  test("the booking starter is an endpoint flow with two screens", () => {
    const json = starterFlowJson("booking", true);
    expect(json.data_api_version).toBe("3.0");
    expect(json.screens.map((s) => s.id)).toEqual(["BOOKING", "DETAILS"]);
    expect(starterFlowJson("lead", true).data_api_version).toBeUndefined();
  });
});

describe("WhatsAppFlowsCatalog", () => {
  test("states the key blocker, the payments blocker and both flow statuses", async () => {
    mockState();
    renderCatalog();
    expect(await screen.findByText(/لم يُرفع مفتاح تشفير/)).toBeTruthy();
    expect(screen.getByText(/WhatsApp Payments/)).toBeTruthy();
    expect(screen.getByText("مسودة")).toBeTruthy();
    expect(screen.getByText("منشور")).toBeTruthy();
    expect(screen.getByRole("button", { name: "نشر" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "إيقاف نهائي" })).toBeTruthy();
  });

  test("catalog sync stays disabled while the permission blocker stands", async () => {
    mockState({ blockers: ["صلاحية catalog_management غير ممنوحة"] });
    renderCatalog();
    const sync = await screen.findByRole("button", { name: /مزامنة المنتجات/ });
    expect(sync.disabled).toBe(true);
    expect(screen.getByText(/catalog_management/)).toBeTruthy();
  });

  test("creating a flow posts name, category, JSON and the endpoint flag", async () => {
    mockState();
    renderCatalog();
    fireEvent.click(await screen.findByRole("button", { name: "نموذج جديد" }));
    fireEvent.change(screen.getByLabelText("اسم النموذج"), { target: { value: "حجز جديد" } });
    fireEvent.click(screen.getByRole("button", { name: "إنشاء النموذج" }));
    await waitFor(() => {
      const call = apiMock.mock.calls.find(
        ([path, opts]) => path === "/whatsapp/flows" && opts?.method === "POST",
      );
      expect(call).toBeTruthy();
      expect(call[1].body.name).toBe("حجز جديد");
      expect(call[1].body.endpoint).toBe(true);
      expect(call[1].body.flow_json.data_api_version).toBe("3.0");
    });
  });
});
