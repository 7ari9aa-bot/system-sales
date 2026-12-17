import { expect, test } from "@playwright/test";
import { mockAssistantDay, messages, threads } from "./support/assistantDay.js";

// The owner sees what the assistant did before answering, in plain words — no stopwatch and
// never the model's own thinking (the server strips it; timings live in Agent Settings →
// Advanced). This plays the server's side: a running answer whose steps arrive one by one,
// then the finished answer with its summary.
const THREAD = threads[0].id;
const QUESTION = "قارنلي مبيعات الشهر ده بالشهر اللي فات";
const base = () => [...messages(THREAD)].reverse();
const userRow = {
  id: "q-new", thread_id: THREAD, sequence_no: 61, role: "user", status: "completed",
  content: QUESTION, structured_content: null, run_id: null, analysis_id: null, error_code: null,
  created_at: "2026-11-16T10:00:00Z", progress: null, trace: null,
};
const row = (over) => ({
  id: "a-new", thread_id: THREAD, sequence_no: 62, role: "assistant", status: "generating",
  content: "", structured_content: null, run_id: null, analysis_id: null, error_code: null,
  created_at: "2026-11-16T10:00:01Z", progress: null, trace: null, ...over,
});
const ev = (id, kind, phase, extra = {}) => ({ id, kind, phase, at_ms: 0, ...extra });
const ROUND1 = [
  ev(1, "model", "start", { purpose: "answer" }),
  ev(1, "model", "end", { ms: 4200, ok: true, tokens_out: 80, reasoning: "السؤال عن مقارنة، سأستدعي أداة المبيعات مرتين.", answered: false }),
];
const READ = [ev(2, "tool", "start", { tool: "si_sales_metrics", step: "أقرأ مبيعاتك" }), ev(2, "tool", "end", { ms: 350, ok: true })];
const ROUND2 = [
  ev(3, "model", "start", { purpose: "answer" }),
  ev(3, "model", "end", { ms: 6100, ok: true, tokens_out: 900, reasoning: "الرقمان جاهزان، سأكتب المقارنة.", reasoning_cut: true, answered: true }),
];
const REWRITE = [
  ev(4, "model", "start", { purpose: "rewrite" }),
  ev(4, "model", "end", { ms: 5300, ok: true, tokens_out: 200, reasoning: null, answered: true }),
];
const SUMMARY = {
  id: 0, kind: "summary", phase: "end", total_ms: 17000, model_ms: 15600, tools_ms: 350, other_ms: 1050,
  rounds: 3, tool_calls: 1, tokens_in: 9000, tokens_out: 1180,
  reasons: ["رُفض الرد في مراجعة الأرقام فأُعيدت كتابته", "كتب كثيراً في جولة واحدة"],
};

async function start(page) {
  await page.setViewportSize({ width: 1366, height: 800 });
  const api = await mockAssistantDay(page, { lang: "ar", sendDelayMs: 9000 });
  await page.goto("/sales-assistant");
  await page.waitForLoadState("networkidle");
  await page.getByText(threads[0].title, { exact: true }).first().click();
  await expect(page.getByText("سؤال رقم 30 عن المبيعات")).toBeVisible({ timeout: 8000 });
  return api;
}
const box = (page) => page.getByTestId("assistant-composer-field").locator("textarea");
const ask = async (page) => {
  await box(page).fill(QUESTION);
  await box(page).press("Enter");
};

test("a running answer lists each step in plain words, with no seconds and no thinking to open", async ({ page }) => {
  const api = await start(page);
  await ask(page);
  api.state.custom = [row({ trace: [...ROUND1, ...READ, ev(3, "model", "start", { purpose: "answer" })] }), userRow, ...base()];
  const steps = page.getByTestId("assistant-trace-step");
  await expect(steps).toHaveCount(3, { timeout: 6000 });
  await expect(steps.nth(0)).toContainText("تفكير 1");
  await expect(steps.nth(1)).toContainText("أقرأ مبيعاتك");
  // the round still running is marked not done; the finished ones are
  await expect(steps.nth(0)).toHaveAttribute("data-done", "true");
  await expect(steps.nth(1)).toHaveAttribute("data-done", "true");
  await expect(steps.nth(2)).toHaveAttribute("data-done", "false");
  // no measured seconds anywhere on the client chat, and no step opens to the model's thinking
  const panel = page.getByTestId("assistant-trace");
  await expect(panel).not.toContainText("4.2");
  await expect(panel).not.toContainText("0.3");
  await expect(page.getByTestId("assistant-trace-reasoning")).toHaveCount(0);
  await expect(steps.nth(0).getByRole("button")).toHaveCount(0);
  await expect(panel).not.toContainText("سأستدعي أداة المبيعات");
});

test("the finished answer folds to 'thought about the reply' and says what happened before it", async ({ page }) => {
  const api = await start(page);
  await ask(page);
  api.state.custom = [row({ trace: [...ROUND1, ...READ, ...ROUND2, ...REWRITE] }), userRow, ...base()];
  await expect(page.getByTestId("assistant-trace-step")).toHaveCount(4, { timeout: 6000 });
  api.state.custom = [
    row({ status: "completed", content: "الإيراد ارتفع.", trace: [...ROUND1, ...READ, ...ROUND2, ...REWRITE, SUMMARY] }),
    userRow, ...base(),
  ];
  const toggle = page.getByTestId("assistant-trace-toggle");
  await expect(toggle).toContainText("فكّر في الرد", { timeout: 8000 });
  await expect(toggle).not.toContainText("15.6");
  await expect(page.getByTestId("assistant-pending")).toHaveCount(0);
  // folded: no step list until the owner opens it
  await expect(page.getByTestId("assistant-trace-steps")).toHaveCount(0);
  await toggle.click();
  const steps = page.getByTestId("assistant-trace-step");
  await expect(steps).toHaveCount(4);
  await expect(steps.nth(3)).toContainText("إعادة كتابة الرد");
  await expect(steps.nth(3)).not.toContainText("5.3");
  // the summary says what happened, with no total stopwatch attached
  await expect(page.getByTestId("assistant-trace-summary")).not.toContainText("17.0");
  await expect(page.getByTestId("assistant-trace-why")).toContainText("رُفض الرد في مراجعة الأرقام");
  await expect(page.getByTestId("assistant-trace-why")).toContainText("كتب كثيراً");
});

test("an answer with nothing slow says so, and an old answer with no trace shows no panel", async ({ page }) => {
  const api = await start(page);
  await ask(page);
  const quick = { ...SUMMARY, total_ms: 6000, model_ms: 5500, tools_ms: 300, other_ms: 200, reasons: [] };
  api.state.custom = [
    row({ status: "completed", content: "تمام.", trace: [...ROUND1, quick] }), userRow, ...base(),
  ];
  await page.getByTestId("assistant-trace-toggle").click({ timeout: 8000 });
  await expect(page.getByTestId("assistant-trace-why")).toHaveCount(0);
  await expect(page.getByTestId("assistant-trace-summary")).toContainText("الرد كان مباشراً دون خطوات إضافية");
  // the answers already in the thread were written before tracing existed: no panel on them
  await expect(page.getByTestId("assistant-trace")).toHaveCount(1);
});

test("the reply-speed panel in agent settings shows the measured split, the causes and the slowest replies", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 800 });
  await mockAssistantDay(page, { lang: "ar" });
  const asked = [];
  // later routes win in Playwright, so this sits on top of the day mock
  await page.route("**/api/v1/ai/sales-chat/timing**", (r) => {
    const days = new URL(r.request().url()).searchParams.get("days");
    asked.push(days);
    if (days === "1") return r.fulfill({ json: { days: 1, answers: 0, untraced: 0, median_total_ms: 0, avg_total_ms: 0, avg_model_ms: 0, avg_tools_ms: 0, avg_other_ms: 0, avg_rounds: 0, causes: [], slowest: [] } });
    return r.fulfill({
      json: {
        days: 7, answers: 12, untraced: 3, median_total_ms: 17200, avg_total_ms: 21000, avg_model_ms: 16400,
        avg_tools_ms: 600, avg_other_ms: 4000, avg_rounds: 3.1,
        causes: [{ code: "repeat_source", text: "عاد إلى المصدر نفسه مرات عدة بطلبات مختلفة", answers: 7 }],
        slowest: [{ question: "قارن مبيعات الشهر", total_ms: 53900, model_ms: 48000, rounds: 5, reasons: ["عاد إلى المصدر نفسه 6 مرات بطلبات مختلفة"] }],
      },
    });
  });
  // The panel is a developer diagnostic now: Settings → Agents → Advanced, folded shut
  // until opened — it no longer sits on the client chat page.
  await page.goto("/settings/agents/advanced");
  await page.waitForLoadState("networkidle");
  await expect(page.getByTestId("timing-panel")).toHaveCount(0);
  await page.getByTestId("agent-advanced").getByRole("button").first().click();
  const panel = page.getByTestId("timing-panel");
  await expect(panel.getByTestId("timing-totals")).toContainText("17.2 ث");
  await expect(panel.getByTestId("timing-totals")).toContainText("16.4 ث");
  await expect(panel).toContainText("12 رد، ومتوسط 3.1 جولة تفكير للرد");
  await expect(panel.getByTestId("timing-causes")).toContainText("في 7 من 12");
  await expect(panel.getByTestId("timing-slowest")).toContainText("قارن مبيعات الشهر");
  await expect(panel.getByTestId("timing-slowest")).toContainText("53.9 ث");
  await expect(panel).toContainText("3 ردود كُتبت قبل القياس فلم تُحتسب");
  await panel.getByTestId("timing-range-1").click();
  await expect(panel.getByTestId("timing-empty")).toBeVisible();
  expect(asked).toEqual(["7", "1"]);
  // folding the section shut takes the panel away again
  await page.getByTestId("agent-advanced").getByRole("button").first().click();
  await expect(page.getByTestId("timing-panel")).toHaveCount(0);
});
