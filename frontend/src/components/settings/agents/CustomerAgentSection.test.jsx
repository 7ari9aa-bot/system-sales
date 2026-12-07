// @vitest-environment jsdom
/**
 * The customer agent's registry settings on /settings/agents (2026-12-07 merge).
 *
 * The nine /settings/ai/:page governance views are gone; the merged AI screen is
 * /settings/agents. The analytics_agent.* keys and the voice.* keys already lived on
 * that page (AnalyticsAgentSection, RecordingSection) — the customer_agent.* keys are
 * the only AI-settings content the merge must carry over, so this section renders
 * them here through the settings API, next to the agent editor.
 */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import CustomerAgentSection from "./CustomerAgentSection";

const DEFS = [
  { key: "customer_agent.enabled", type: "bool", label_ar: "تفعيل وكيل العملاء", label_en: "Customer Agent Enabled", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "customer_agent.formality", type: "enum", allowed_values: ["formal", "friendly", "casual"], label_ar: "مستوى الرسمية", label_en: "Formality Level", description_ar: "", description_en: "", default: "friendly", enforced: true },
  { key: "customer_agent.response_language", type: "enum", allowed_values: ["ar", "en", "auto"], label_ar: "لغة الرد", label_en: "Response Language", description_ar: "", description_en: "", default: "ar", enforced: true },
  { key: "customer_agent.handoff_enabled", type: "bool", label_ar: "التسليم لموظف", label_en: "Human Handoff", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "customer_agent.max_turns_before_handoff", type: "number", label_ar: "أقصى عدد للردود قبل التسليم", label_en: "Max Turns Before Handoff", description_ar: "", description_en: "", default: 5, enforced: true },
  { key: "customer_agent.show_prices", type: "bool", label_ar: "إظهار الأسعار", label_en: "Show Prices", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "customer_agent.show_stock", type: "bool", label_ar: "إظهار المخزون", label_en: "Show Stock", description_ar: "", description_en: "", default: true, enforced: true },
];

let state;
let canWrite = true;
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => state,
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ canWrite }),
}));

function baseState(values) {
  return {
    defs: DEFS,
    values,
    sources: {},
    setValue: vi.fn(),
    save: vi.fn(async () => ({ saved: [], pending: [], failed: [] })),
    saving: false,
    dirty: false,
    loading: false,
    error: "",
    notice: "",
    conflict: null,
  };
}

const DEFAULTS = {
  "customer_agent.enabled": true,
  "customer_agent.formality": "friendly",
  "customer_agent.response_language": "ar",
  "customer_agent.handoff_enabled": true,
  "customer_agent.max_turns_before_handoff": 5,
  "customer_agent.show_prices": true,
  "customer_agent.show_stock": true,
};

beforeEach(() => {
  canWrite = true;
  state = baseState({ ...DEFAULTS });
});

afterEach(() => cleanup());

const renderSection = () =>
  render(
    <I18nProvider>
      <CustomerAgentSection onDirtyChange={vi.fn()} />
    </I18nProvider>,
  );

describe("CustomerAgentSection", () => {
  it("renders all seven customer-agent settings", () => {
    renderSection();
    for (const label of [
      "Customer Agent Enabled",
      "Formality Level",
      "Response Language",
      "Human Handoff",
      "Max Turns Before Handoff",
      "Show Prices",
      "Show Stock",
    ]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
  });

  it("saves through the settings API, not the agent PATCH", async () => {
    const { container } = renderSection();
    const saveButton = container.querySelector('[data-testid="agent-customer-agent-save"]');
    expect(saveButton).not.toBeNull();
    saveButton.click();
    expect(state.save).toHaveBeenCalled();
  });
});
