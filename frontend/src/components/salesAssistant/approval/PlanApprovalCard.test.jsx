import React from "react";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import PlanApprovalCard, { PlanApprovalCardGate } from "./PlanApprovalCard";
import { normalizePlanApproval } from "./planApprovalContract";

const NOW = Date.parse("2026-12-12T00:00:00Z");
const HASH = "0123456789abcdef".repeat(4);

const payload = (overrides = {}) => ({
  request: {
    request_id: "req-1",
    plan_id: "plan-1",
    task_id: "task-1",
    changes_hash: HASH,
    capability: "catalog.price_update",
    risk: "L4_EXTERNAL_OR_MONEY",
    channel: "voice",
    status: "pending",
    expires_at: "2026-12-12T00:10:00Z",
    ...overrides.request,
  },
  plan: {
    plan_id: "plan-1",
    task_id: "task-1",
    summary: "تعديل سعر منتجين بمبلغ 820 ج.م",
    changes_hash: HASH,
    risk: "L4_EXTERNAL_OR_MONEY",
    reversibility: "irreversible",
    exceptions: ["منتج من غير مخزون هيتخطى"],
    currency: "EGP",
    expires_at: "2026-12-12T00:10:00Z",
    changes: [
      { entity: "product_variant", entity_id: "v1", field: "price", before: 450, after: 500, amount_minor: 50000, quantity: null, label: "قميص أبيض" },
      { entity: "product_variant", entity_id: "v2", field: "price", before: 300, after: 320, amount_minor: 32000, quantity: null, label: "بنطلون بيج" },
    ],
    ...overrides.plan,
  },
  task: { task_id: "task-1", status: "waiting_approval" },
});

const html = (props) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <PlanApprovalCard now={NOW} onDecide={vi.fn()} {...props} />
    </I18nProvider>,
  );

describe("PlanApprovalCard states (mock data, flag OFF in prod)", () => {
  it("gate renders nothing while the flag is OFF (default)", () => {
    const out = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <PlanApprovalCardGate data={normalizePlanApproval(payload())} now={NOW} />
      </I18nProvider>,
    );
    expect(out).toBe("");
  });

  it("pending L4: grouped summary, exceptions, hash, expiry, task waiting, screen-only", () => {
    const out = html({ data: normalizePlanApproval(payload()) });
    expect(out).toContain("خطة محتاجة موافقتك");
    expect(out).toContain("المهمة واقفة ومستنية قرارك");
    expect(out).toContain("فلوس أو إجراء خارج المتجر");
    expect(out).toContain("مش هينفع يتراجع عنه");
    expect(out).toContain("منتج من غير مخزون هيتخطى");
    expect(out).toContain("01234567…cdef");
    expect(out).toContain("الموافقة متاحة 10 دقيقة كمان");
    expect(out).toContain("وافق ونفّذ الخطة");
    expect(out).toContain("ارفض الخطة");
    expect(out).toContain("الموافقة من الشاشة بس");
    expect(out).toContain("820"); // grouped total, minor units converted
  });

  it("expired pending shows no approve/reject buttons", () => {
    const out = html({
      data: normalizePlanApproval(payload()),
      now: Date.parse("2026-12-12T00:11:00Z"),
    });
    expect(out).toContain("انتهت مدة الموافقة");
    expect(out).not.toContain("وافق ونفّذ الخطة");
    expect(out).not.toContain("ارفض الخطة");
  });

  it("decided, superseded and reapproval states are terminal text, no buttons", () => {
    for (const [status, text] of [
      ["approved", "وافقت على الخطة دي"],
      ["rejected", "رفضت الخطة دي"],
      ["superseded", "اتبدلت بخطة أحدث"],
      ["reapproval_required", "موافقة جديدة"],
    ]) {
      const out = html({ data: normalizePlanApproval(payload({ request: { status } })) });
      expect(out).toContain(text);
      expect(out).not.toContain("وافق ونفّذ الخطة");
    }
  });

  it("loading, empty and invalid/error states never offer approval", () => {
    expect(html({ loading: true })).toContain("بنحمّل الخطة");
    expect(html({ data: null })).toContain("مفيش خطة مستنية موافقتك");
    const bad = html({ data: null, error: new Error("boom"), onRetry: vi.fn() });
    expect(bad).toContain("مش قادرين نعرض الخطة دي بأمان");
    expect(bad).toContain("حاول تاني");
    expect(bad).not.toContain("وافق ونفّذ الخطة");
  });
});
