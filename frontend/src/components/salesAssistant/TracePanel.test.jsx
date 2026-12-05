import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import TracePanel from "./TracePanel";

const trace = [
  { id: 1, kind: "model", phase: "start", at_ms: 0, purpose: "answer" },
  { id: 1, kind: "model", phase: "end", ms: 4200, ok: true, tokens_out: 120, answered: true },
  { id: 2, kind: "tool", phase: "start", at_ms: 100, tool: "sales", step: "قراءة المبيعات" },
  { id: 2, kind: "tool", phase: "end", ms: 1800, ok: true },
  { id: 3, kind: "summary", total_ms: 6400, model_ms: 4200, tools_ms: 1800, other_ms: 400, reasons: ["قرأت بيانات المبيعات"] },
];

const html = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <TracePanel trace={trace} {...props} />
    </I18nProvider>,
  );

describe("TracePanel without timings", () => {
  it("shows the steps and the why-summary, but no seconds anywhere", () => {
    // Live (open) so the steps and the summary are in the markup at all.
    // Text only: the SVG icons' path data contains number-like strings.
    const text = html({ live: true }).replace(/<[^>]+>/g, "");
    expect(text).toContain("قراءة المبيعات");
    expect(text).toContain("قرأت بيانات المبيعات");
    expect(text).toContain("يفكر الآن");
    expect(text).not.toMatch(/فكّر لمدة/);
    expect(text).not.toMatch(/Thought for/);
    // The measured values the panel used to print (4.2s thinking, 6.4s total)
    // must not appear as text anywhere in the panel.
    expect(text).not.toContain("4.2");
    expect(text).not.toContain("6.4");
    expect(text).not.toContain("1.8");
  });

  it("names a finished answer without a stopwatch", () => {
    const out = html();
    expect(out).toContain("فكّر في الرد");
    expect(out).not.toMatch(/فكّر لمدة/);
  });

  it("keeps the live state as words, not a ticking timer", () => {
    const out = html({ live: true });
    expect(out).toContain("يفكر الآن");
    expect(out).not.toContain("4.2");
  });

  it("renders nothing when there is no trace at all", () => {
    const out = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <TracePanel trace={[]} />
      </I18nProvider>,
    );
    expect(out).toBe("");
  });
});
