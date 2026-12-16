import React from "react";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import PlanApprovalCard, { PlanApprovalCardGate } from "./PlanApprovalCard";
import { normalizePlanApproval } from "./planApprovalContract";

const NOW = Date.parse("2026-12-12T00:00:00Z");
const HASH = "0123456789abcdef".repeat(4);

// Team A card shape (flat request + nested plan), risk as int.
const payload = (overrides = {}) => ({
  request_id: "req-1",
  plan_id: "plan-1",
  task_id: "task-1",
  tenant_id: "tenant-1",
  workspace_id: "ws-1",
  changes_hash: HASH,
  capability: "catalog.price_update",
  risk: 4,
  approval_kind: "explicit",
  requested_by_user_id: "user-1",
  channel: "voice",
  status: "pending",
  created_at: "2026-12-11T23:50:00Z",
  expires_at: "2026-12-12T00:10:00Z",
  is_expired: false,
  decidable: true,
  approval_id: null,
  decided_by_user_id: null,
  decided_at: null,
  currency: "EGP",
  executed: false,
  plan: {
    plan_id: "plan-1",
    status: "prepared",
    summary: "تعديل سعر منتجين بمبلغ 820 ج.م",
    changes_hash: HASH,
    snapshot_hash: "b".repeat(64),
    data_version: "v1",
    scope: { branch_id: "branch-1234567890" },
    exceptions: ["منتج من غير مخزون هيتخطى"],
    risk: 4,
    reversibility: "irreversible",
    capability: "catalog.price_update",
    capability_version: "1",
    workflow: "assistant_write",
    workflow_version: "1",
    step_id: "step-1",
    created_at: "2026-12-11T23:50:00Z",
    expires_at: "2026-12-12T00:10:00Z",
    supersedes_plan_id: null,
    changes: [
      { entity: "product_variant", entity_id: "v1", field: "price", before: 450, after: 500, amount_minor: 50000, quantity: null },
      { entity: "product_variant", entity_id: "v2", field: "price", before: 300, after: 320, amount_minor: 32000, quantity: null },
    ],
    ...overrides.plan,
  },
  ...overrides.card,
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
    expect(out).toContain("خطة تحتاج موافقتك");
    expect(out).toContain("المهمة متوقفة بانتظار قرارك");
    expect(out).toContain("أموال أو إجراء خارج المتجر");
    expect(out).toContain("لا يمكن التراجع عنه");
    expect(out).toContain("منتج من غير مخزون هيتخطى");
    expect(out).toContain("01234567…cdef");
    expect(out).toContain("الموافقة متاحة 10 دقيقة أخرى");
    expect(out).toContain("الموافقة على الخطة");
    expect(out).toContain("رفض الخطة");
    expect(out).toContain("الموافقة من الشاشة فقط");
    expect(out).toContain("820"); // grouped total, minor units converted
    expect(out).toContain("الفرع"); // stored scope branch rendered
    expect(out).toContain("التنفيذ لم يعمل بعد"); // executed:false honesty
  });

  it("expired pending shows no approve/reject buttons", () => {
    const out = html({
      data: normalizePlanApproval(payload()),
      now: Date.parse("2026-12-12T00:11:00Z"),
    });
    expect(out).toContain("انتهت مدة الموافقة");
    expect(out).not.toContain("الموافقة على الخطة");
    expect(out).not.toContain("رفض الخطة");
  });

  it("decided, superseded and reapproval states are terminal text, no buttons", () => {
    for (const [status, text] of [
      ["approved", "وافقت على هذه الخطة"],
      ["rejected", "رفضت هذه الخطة"],
      ["superseded", "استُبدلت هذه الخطة بخطة أحدث"],
      ["reapproval_required", "موافقة جديدة"],
    ]) {
      const out = html({ data: normalizePlanApproval(payload({ card: { status, decidable: false } })) });
      expect(out).toContain(text);
      expect(out).not.toContain("الموافقة على الخطة");
    }
  });

  it("server decidable=false / is_expired offers no buttons", () => {
    const notDecidable = html({ data: normalizePlanApproval(payload({ card: { decidable: false } })) });
    expect(notDecidable).toContain("لم تعد هذه الخطة قابلة للقرار");
    expect(notDecidable).not.toContain("الموافقة على الخطة");
    const expired = html({ data: normalizePlanApproval(payload({ card: { is_expired: true, decidable: false } })) });
    expect(expired).toContain("انتهت مدة الموافقة");
    expect(expired).not.toContain("الموافقة على الخطة");
  });

  it("loading, empty and invalid/error states never offer approval", () => {
    expect(html({ loading: true })).toContain("جارٍ تحميل الخطة");
    expect(html({ data: null })).toContain("لا توجد خطة بانتظار موافقتك");
    const bad = html({ data: null, error: new Error("boom"), onRetry: vi.fn() });
    expect(bad).toContain("لا نستطيع عرض هذه الخطة بأمان");
    expect(bad).toContain("حاول مرة أخرى");
    expect(bad).not.toContain("الموافقة على الخطة");
  });
});
