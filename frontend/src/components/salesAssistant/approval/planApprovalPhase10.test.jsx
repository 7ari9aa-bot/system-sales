import React from "react";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import PlanApprovalCard from "./PlanApprovalCard";
import PlanApprovalInbox from "./PlanApprovalInbox";
import { normalizePlanApproval } from "./planApprovalContract";
import {
  highImpactReasons,
  isKnownCapability,
  operandParts,
  parseException,
} from "./planApprovalView";

const NOW = Date.parse("2026-12-12T00:00:00Z");
const HASH = "0123456789abcdef".repeat(4);

// Real Phase-9 plan shapes (backend preparers), L2 draft, shadow.
const payload = ({ capability, summary, scope = {}, exceptions = [], changes }) => ({
  request_id: "req-10",
  plan_id: "plan-10",
  task_id: "task-10",
  tenant_id: "tenant-1",
  workspace_id: "ws-1",
  changes_hash: HASH,
  capability,
  risk: "l2_draft",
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
    plan_id: "plan-10",
    status: "prepared",
    summary,
    changes_hash: HASH,
    snapshot_hash: "b".repeat(64),
    data_version: "v1",
    scope,
    exceptions,
    risk: "l2_draft",
    reversibility: "reversible",
    capability,
    capability_version: "1",
    workflow: "assistant_write",
    workflow_version: "1",
    step_id: "step-1",
    created_at: "2026-12-11T23:50:00Z",
    expires_at: "2026-12-12T00:10:00Z",
    supersedes_plan_id: null,
    changes,
  },
});

const html = (data) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <PlanApprovalCard data={data} now={NOW} onDecide={vi.fn()} />
    </I18nProvider>,
  );

describe("Phase 10 approval card — Phase 9 capabilities (mock, flag OFF)", () => {
  it("inbox renders nothing while the flag is OFF (no fetch surface)", () => {
    const out = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <PlanApprovalInbox />
      </I18nProvider>,
    );
    expect(out).toBe("");
  });

  it("product.plan_update: Arabic capability/fields, machine summary hidden", () => {
    const data = normalizePlanApproval(
      payload({
        capability: "product.plan_update",
        summary: "product.plan_update: 2 change(s) on product prod-9, 1 exception(s); prepare only",
        scope: { branch_id: null, product_id: "prod-9", change_fields: ["title", "season"] },
        exceptions: ["no_change:material"],
        changes: [
          { entity: "product", entity_id: "prod-9", field: "title", before: "قميص", after: "قميص صيفي", amount_minor: null, quantity: null },
          { entity: "product", entity_id: "prod-9", field: "season", before: null, after: "صيف", amount_minor: null, quantity: null },
        ],
      }),
    );
    const out = html(data);
    expect(out).toContain("تعديل بيانات منتج");
    expect(out).toContain("منتج · اسم المنتج");
    expect(out).toContain("منتج · الموسم");
    expect(out).toContain("من غير تغيير فعلي");
    expect(out).not.toContain("change(s) on product");
    expect(out).toContain("وافق على الخطة");
  });

  it("product.plan_variant_add: colour/size/sku/price operands, duplicate exception in Arabic", () => {
    const data = normalizePlanApproval(
      payload({
        capability: "product.plan_variant_add",
        summary: "product.plan_variant_add: 1 change(s) on product prod-9",
        exceptions: ["duplicate_variant:أبيض:42:already_exists", "duplicate_sku:أسود:44:SKU-1"],
        changes: [
          {
            entity: "product_variant",
            entity_id: "prod-9:أبيض:42",
            field: "create_variant",
            before: null,
            after: { colour: "أبيض", size: "42", sku: "SKU-2", price_minor: 45000 },
            amount_minor: 45000,
            quantity: null,
          },
        ],
      }),
    );
    const out = html(data);
    expect(out).toContain("إضافة لون ومقاس لمنتج");
    expect(out).toContain("متغير منتج (لون ومقاس) · إضافة متغير");
    expect(out).toContain("هذا المتغيّر موجود بالفعل");
    expect(out).toContain("كود المنتج مستخدم أصلًا");
    expect(out).toContain("450"); // grouped money, minor units converted
    // Money is bidi-isolated by formatCurrency (ج.م in the Arabic UI,
    // EGP in this en-default test env; either way never bare digits).
    expect(out).toMatch(/ج\.م|EGP 450/);
    expect(out).not.toContain("duplicate_variant");
  });

  it("purchase.plan_draft: grouped quantity + money, supplier exceptions in Arabic", () => {
    const data = normalizePlanApproval(
      payload({
        capability: "purchase.plan_draft",
        summary: "purchase draft: 2 line(s), 30 unit(s), 1 supplier(s)",
        scope: { branch_id: "branch-1", supplier_ids: ["sup-1"], warehouse_ids: ["wh-1"] },
        exceptions: ["missing_supplier:variant-9", "no_purchase_needed_projected_covers_target:variant-8"],
        changes: [
          { entity: "purchase_draft_line", entity_id: "sup-1:var-1:wh-1", field: "suggested_quantity", before: null, after: 20, amount_minor: 900000, quantity: 20 },
          { entity: "purchase_draft_line", entity_id: "sup-1:var-2:wh-1", field: "suggested_quantity", before: null, after: 10, amount_minor: 450000, quantity: 10 },
        ],
      }),
    );
    const out = html(data);
    expect(out).toContain("مسودة طلب شراء");
    expect(out).toContain("بند طلب شراء · الكمية المقترحة للشراء");
    expect(out).toContain("من غير مورّد");
    expect(out).toContain("بيغطوا الاحتياج");
    expect(out).toContain("13,500"); // total amount
    expect(out).not.toContain("purchase draft:");
  });

  it("stock.adjustment_prepare: before/after, reason, stock-down impact", () => {
    const data = normalizePlanApproval(
      payload({
        capability: "stock.adjustment_prepare",
        summary: "stock adjustment: قميص أبيض 17 -> 15 (-2, damage)",
        scope: { branch_id: "branch-1", warehouse_id: "wh-1", variant_id: "var-1", reason: "damage" },
        exceptions: ["quarantine_clamped_on_apply:16->15"],
        changes: [
          { entity: "inventory_balance", entity_id: "var-1:wh-1", field: "on_hand", before: 17, after: 15, amount_minor: null, quantity: -2 },
        ],
      }),
    );
    const out = html(data);
    expect(out).toContain("تسوية مخزون بالجرد");
    expect(out).toContain("رصيد المخزون · الكمية في المخزون");
    expect(out).toContain("سبب التسوية");
    expect(out).toContain("تالف");
    expect(out).toContain("المخزون هيقل");
    expect(out).toContain("المحجوز للفحص");
    expect(highImpactReasons(data)).toContain("stock_down");
  });

  it("import.session.start: sheet labels, create/update counts, isolated rows", () => {
    const data = normalizePlanApproval(
      payload({
        capability: "import.session.start",
        summary: "product import: 40 ready (30 create, 10 update), 2 skipped, 3 isolated",
        scope: { staging_id: "st-1", ready_rows: 40, isolated_rows: 3 },
        exceptions: ["isolated:Variants:3:missing_price", "mapping_unconfirmed"],
        changes: [
          {
            entity: "import_sheet",
            entity_id: "Variants",
            field: "rows",
            before: null,
            after: { create: 30, update: 10, preview_hash: HASH },
            amount_minor: 1800000,
            quantity: null,
          },
        ],
      }),
    );
    const out = html(data);
    expect(out).toContain("استيراد منتجات من ملف");
    expect(out).toContain("ورقة استيراد · الصفوف الجاهزة");
    expect(out).toContain("صفوف جاهزة للاستيراد");
    expect(out).toContain("صف معزول يحتاج إلى مراجعة");
    expect(out).toContain("ربط الأعمدة غير مؤكد بعد");
    expect(out).not.toContain("product import:");
  });

  it("view helpers: exception parsing, operand parts, known capabilities", () => {
    expect(parseException("duplicate_sku:أسود:44:SKU-1")).toEqual({
      code: "duplicate_sku",
      detail: "أسود · 44 · SKU-1",
      reason: null,
    });
    expect(parseException("duplicate_variant:أبيض:42:already_exists")).toEqual({
      code: "duplicate_variant",
      detail: "أبيض · 42",
      reason: "already_exists",
    });
    expect(parseException("منتج من غير مخزون هيتخطى")).toEqual({
      code: null,
      detail: "منتج من غير مخزون هيتخطى",
      reason: null,
    });
    expect(operandParts({ colour: "أبيض", price_minor: 45000, preview_hash: HASH })).toEqual([
      { key: "colour", value: "أبيض", mono: false },
      { key: "price_minor", amountMinor: 45000 },
      { key: "preview_hash", value: "01234567…cdef", mono: true },
    ]);
    expect(operandParts("نص")).toBeNull();
    expect(isKnownCapability("stock.adjustment_prepare")).toBe(true);
    expect(isKnownCapability("catalog.price_update")).toBe(false);
  });

  it("execution_queued from decide response is carried, executed stays false", () => {
    const raw = payload({
      capability: "stock.adjustment_prepare",
      summary: "x",
      changes: [
        { entity: "inventory_balance", entity_id: "v:w", field: "on_hand", before: 2, after: 1, amount_minor: null, quantity: -1 },
      ],
    });
    raw.execution_queued = true;
    const data = normalizePlanApproval(raw);
    expect(data.executionQueued).toBe(true);
    expect(data.executed).toBe(false);
  });
});
