import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import CostCapsSection, { formatAgentCost, formatCostPercent } from "./CostCapsSection";

const agent = { id: "a1", kind: "sales_intelligence", name: "مساعد المتجر", version: 3 };

const policy = {
  hard_cap: "50",
  soft_cap: "40",
  warning_threshold: 80,
  on_exceed: "block",
  fallback_alias: null,
  cap_source: "default",
  month_spend: "12.50",
  day_spend: "1.25",
  ratio_percent: 25,
  hard_stopped: false,
  agents: [
    { agent_id: "a1", name: "وكيل الرد", cost: "10" },
    { agent_id: null, name: "platform", cost: "2.50" },
  ],
};

const models = {
  gating_enabled: true,
  models: [
    { alias: "fast", tier: "cheap", provider: "openai", model: "gpt-fast", configured: true, allowed: true, allowed_reason: "listed", provider_status: "allowed" },
    { alias: "strong", tier: "expensive", provider: "openai", model: "gpt-strong", configured: true, allowed: false, allowed_reason: "not_listed", provider_status: "allowed" },
    { alias: "omni", tier: "expensive", provider: "openai", model: "gpt-omni", configured: true, allowed: false, allowed_reason: "not_listed", provider_status: "allowed" },
    { alias: "cheap", tier: "cheap", provider: "openai", model: "gpt-cheap", configured: false, allowed: null, allowed_reason: "unconfigured", provider_status: null },
  ],
  providers: [],
};

const html = (props = {}) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <CostCapsSection agent={agent} onDirtyChange={vi.fn()} initialPolicy={policy} initialModels={models} {...props} />
      </I18nProvider>
    </MemoryRouter>,
  );

describe("cost caps section", () => {
  it("renders the spend meter with month spend against the cap and the default-cap label", () => {
    const out = html();
    expect(out).toContain("$12.50");
    expect(out).toContain("$50");
    // Bidi-isolated units: percent and money never reorder in Arabic
    // ("25%" / "$1.25", never "%25" / "1.25>$").
    expect(out).toContain('dir="ltr"');
    expect(out).toContain(formatCostPercent(25, "ar"));
    expect(out).toContain("السقف الافتراضي");
    expect(out).toContain("إنفاق اليوم:");
    expect(out).toContain("$1.25");
    expect(out).toContain("/settings/usage");
  });

  it("shows the per-agent spend breakdown, read-only", () => {
    const out = html();
    expect(out).toContain("وكيل الرد");
    expect(out).toContain("$10");
    expect(out).toContain("$2.50");
  });

  it("marks expensive models and names the consequence of turning them off", () => {
    const out = html();
    expect(out).toContain("غالي");
    expect(out).toContain("يستخدمه مساعد المتجر للتحليل");
    expect(out).toContain("يستخدمه الرد الصوتي");
    // The gated-out expensive models render unchecked; the cheap one checked.
    expect(out).toContain('aria-label="قوي (استدلال)"');
  });

  it("shows the hard-stopped banner when the cap stopped the service", () => {
    const out = html({ initialPolicy: { ...policy, hard_stopped: true, ratio_percent: 100, month_spend: "50" } });
    expect(out).toContain("توقّف الذكاء الاصطناعي");
    expect(out).toContain("ارفع السقف من هنا لاستئناف الخدمة");
  });

  it("shows the locked note, not the numbers, for a member without billing access", () => {
    const out = html({ initialPolicy: null, initialModels: null, initialForbidden: true });
    expect(out).toContain("للمالك ومدير الفوترة فقط");
    expect(out).not.toContain("$12.50");
  });

  it("renders the cap fields with the saved values (instant save, no button)", () => {
    const out = html();
    expect(out).toContain('id="agent-cost-hard-cap"');
    expect(out).toContain('value="50"');
    expect(out).toContain('id="agent-cost-soft-cap"');
    expect(out).toContain('value="40"');
    expect(out).not.toContain(">حفظ<");
  });
});

describe("formatAgentCost", () => {
  it("rounds owner-facing spend, never $0.00017200", () => {
    expect(formatAgentCost("0.00017200")).toBe("<0.01");
    expect(formatAgentCost("12.5")).toBe("12.50");
    expect(formatAgentCost("0")).toBe("0");
    expect(formatAgentCost(null)).toBe("0");
  });
});

describe("formatCostPercent", () => {
  it("formats percent with Intl in both languages, Latin digits", () => {
    expect(formatCostPercent(0, "ar")).toContain("0");
    expect(formatCostPercent(0, "ar")).toContain("%");
    expect(formatCostPercent(0, "en")).toBe("0%");
    expect(formatCostPercent(70, "en")).toBe("70%");
  });
});
