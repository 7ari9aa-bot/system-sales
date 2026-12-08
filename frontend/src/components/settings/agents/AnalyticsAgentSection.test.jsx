// @vitest-environment jsdom
/** The analytics agent's section on /settings/agents (G7): the four keys
 *  move here from the AI console, with named branches instead of pasted
 *  ids and a stepped confidence choice instead of a free number.
 *
 *  The branch list loads in an effect, so this drives the real component in
 *  jsdom (the SSR convention cannot see the buttons at all).
 */
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import AnalyticsAgentSection, {
  analyticsSaveResult,
  confidenceOptions,
  toggleBranch,
} from "./AnalyticsAgentSection";

const DEFS = [
  { key: "analytics_agent.enabled", type: "bool", label_ar: "تفعيل وكيل التحليلات", label_en: "Analytics Agent Enabled", description_ar: "تفعيل الإجابة على أسئلة المالك حول المبيعات والأداء.", description_en: "Enable answering the owner's questions about sales and performance.", default: true, enforced: true },
  { key: "analytics_agent.default_period", type: "enum", allowed_values: ["7d", "30d", "90d", "ytd", "all"], label_ar: "الفترة الافتراضية", label_en: "Default Period", description_ar: "الفترة الزمنية الافتراضية للتقارير عند عدم تحديدها.", description_en: "Default time range for reports when none is specified.", default: "30d", enforced: true },
  { key: "analytics_agent.min_confidence", type: "number", label_ar: "الحد الأدنى للثقة", label_en: "Minimum Confidence", description_ar: "أدنى مستوى ثقة لتقديم توصية. أقل من ذلك يُعرض كاقتراح فقط.", description_en: "Minimum confidence to present a recommendation. Below this, it is a suggestion only.", default: 0.7, enforced: true },
  { key: "analytics_agent.include_branches", type: "list", label_ar: "الفروع المشمولة", label_en: "Included Branches", description_ar: "قائمة معرفات الفروع التي يحق للوكيل تحليل بياناتها. فارغة = جميع الفروع.", description_en: "Branch IDs the agent may analyse. Empty = all branches.", default: [], enforced: true },
];

const BRANCHES = [
  { id: "b-downtown", name: "وسط البلد", hint: "Main" },
  { id: "b-zamalek", name: "الزمالك", hint: "Main" },
];

let state;
let canWrite = true;
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => state,
}));
vi.mock("@/components/settings/scopeOptions", () => ({
  loadScopeOptions: vi.fn(async () => BRANCHES),
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ canWrite }),
}));

function baseState(values) {
  const defMap = {};
  for (const d of DEFS) defMap[d.key] = d;
  return {
    defs: DEFS,
    defMap,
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
  "analytics_agent.enabled": true,
  "analytics_agent.default_period": "30d",
  "analytics_agent.min_confidence": 0.7,
  "analytics_agent.include_branches": [],
};

beforeEach(() => {
  canWrite = true;
  state = baseState({ ...DEFAULTS });
});

afterEach(() => cleanup());

const renderSection = () =>
  render(
    <I18nProvider forceLang="ar">
      <AnalyticsAgentSection onDirtyChange={vi.fn()} />
    </I18nProvider>,
  );

describe("analytics agent section", () => {
  it("renders the four controls with registry labels, dense in one card", async () => {
    renderSection();
    expect(screen.getByTestId("analytics-agent-section")).toBeTruthy();
    expect(screen.getByText("وكيل التحليلات")).toBeTruthy();
    expect(screen.getByText("تفعيل وكيل التحليلات")).toBeTruthy();
    expect(screen.getByText("الفترة الافتراضية")).toBeTruthy();
    expect(screen.getByText("الحد الأدنى للثقة")).toBeTruthy();
    // Branches arrive in an effect: the named buttons, not pasted ids.
    await waitFor(() => expect(screen.getByText("وسط البلد")).toBeTruthy());
    expect(screen.getByText("الزمالك")).toBeTruthy();
    expect(screen.getByText("كل الفروع")).toBeTruthy();
    expect(document.body.textContent).not.toContain("b-downtown");
  });

  it("selects branches by name and keeps 'all branches' for an empty list", async () => {
    renderSection();
    await waitFor(() => expect(screen.getByText("وسط البلد")).toBeTruthy());
    const all = screen.getByText("كل الفروع");
    expect(all.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByText("وسط البلد"));
    expect(state.setValue).toHaveBeenCalledWith("analytics_agent.include_branches", ["b-downtown"]);
  });

  it("keeps a stored branch id the list no longer names, instead of dropping it on save", async () => {
    state = baseState({ ...DEFAULTS, "analytics_agent.include_branches": ["b-gone"] });
    renderSection();
    await waitFor(() => expect(screen.getByText("وسط البلد")).toBeTruthy());
    // The unknown id is shown, not silently removed from the value.
    expect(screen.getByText("b-gone")).toBeTruthy();
  });

  it("instant-saves a dirty section and reports the save (settings v2)", async () => {
    state.dirty = true;
    state.save = vi.fn(async () => {
      state.dirty = false;
      return { saved: [], pending: [], failed: [] };
    });
    renderSection();
    await waitFor(() => expect(state.save).toHaveBeenCalled(), { timeout: 3000 });
    await waitFor(() => expect(screen.getByTestId("analytics-agent-section-saved")).toBeTruthy());
  });

  it("is read-only without settings:write: no instant save, and says so", async () => {
    canWrite = false;
    state.dirty = true;
    renderSection();
    await waitFor(() => expect(screen.getByText("وسط البلد")).toBeTruthy());
    await new Promise((r) => setTimeout(r, 1100));
    expect(state.save).not.toHaveBeenCalled();
  });
});

describe("analytics helpers", () => {
  it("offers the documented confidence steps, and keeps an off-step stored value", () => {
    expect(confidenceOptions(0.7).map((o) => o.value)).toEqual([0.5, 0.7, 0.8, 0.9]);
    expect(confidenceOptions(0.7).find((o) => o.value === 0.7).label).toBe("70%");
    expect(confidenceOptions(0.6).map((o) => o.value)).toEqual([0.5, 0.6, 0.7, 0.8, 0.9]);
    expect(confidenceOptions(null).map((o) => o.value)).toEqual([0.5, 0.7, 0.8, 0.9]);
    // float32 artefact of 0.7 must not become its own raw-float option
    expect(confidenceOptions(0.699999988079071).map((o) => o.value)).toEqual([0.5, 0.7, 0.8, 0.9]);
  });

  it("toggles one branch id in the list", () => {
    expect(toggleBranch([], "b-1")).toEqual(["b-1"]);
    expect(toggleBranch(["b-1", "b-2"], "b-1")).toEqual(["b-2"]);
    expect(toggleBranch(null, "b-1")).toEqual(["b-1"]);
  });

  it("reports a refused key as unstored, and a clean save as stored", () => {
    expect(analyticsSaveResult({ saved: ["a"], failed: [] })).toEqual({ unstored: [] });
    expect(analyticsSaveResult({ saved: [], failed: ["analytics_agent.enabled"] })).toEqual({
      unstored: ["analytics_agent.enabled"],
    });
    expect(analyticsSaveResult(undefined)).toEqual({ unstored: [] });
  });
});
