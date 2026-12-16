// @vitest-environment jsdom
/** Chart blocks in the transcript + bidi-safe Arabic answers.
 *  Layout direction is LTR app-wide; without dir="auto" an Arabic answer
 *  mixing numbers/%/periods renders reordered (the garbled live answer). */
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import BlockRenderer from "./BlockRenderer";
import MessageList from "./MessageList";

afterEach(cleanup);

const wrap = (ui) => render(<MemoryRouter><I18nProvider forceLang="ar">{ui}</I18nProvider></MemoryRouter>);

const lineBlock = {
  type: "chart",
  chart_type: "line",
  title: "صافي المبيعات",
  subtitle: "آخر ٣٠ يوم",
  unit: "currency",
  points: [
    { label: "١ ديسمبر", value: "560.00" },
    { label: "٢ ديسمبر", value: "450.00" },
  ],
  n: 2,
};

describe("chart blocks in the assistant transcript", () => {
  it("renders a line chart block with title, axis labels and the n footnote", async () => {
    const { container } = wrap(<BlockRenderer blocks={[lineBlock]} />);
    expect(await screen.findByText("صافي المبيعات")).toBeTruthy();
    expect(screen.getByText("١ ديسمبر")).toBeTruthy();
    expect(container.querySelectorAll("svg path").length).toBe(2);
    expect(screen.getByTestId("assistant-chart-footnote").textContent).toContain("2");
  });

  it("renders bar and donut blocks, and the honest empty state", async () => {
    wrap(
      <BlockRenderer
        blocks={[
          {
            type: "chart", chart_type: "bar", title: "أفضل المنتجات", unit: "count",
            points: [{ label: "هودي", value: 7 }, { label: "بنطلون", value: 3 }],
          },
          {
            type: "chart", chart_type: "donut", title: "القنوات", unit: "currency",
            points: [{ label: "المحل", value: 60 }, { label: "واتساب", value: 40 }],
          },
          { type: "chart", chart_type: "bar", title: "فاضي", points: [] },
        ]}
      />,
    );
    expect(await screen.findByText("أفضل المنتجات")).toBeTruthy();
    expect(screen.getByText("القنوات")).toBeTruthy();
    expect(screen.getByText(/60\s*%/)).toBeTruthy();
    expect(screen.getByText("لا توجد بيانات لهذا الرسم بعد.")).toBeTruthy();
  });


  it("sparse comparison: EGP bars and labelled KPI cards, no bare 2", async () => {
    wrap(
      <BlockRenderer
        blocks={[
          { type: "kpi", metric: "period_over_period_current_net", label: "صافي مبيعات هذه الفترة", value: "450.00", unit: "EGP", window: "30d" },
          { type: "kpi", metric: "period_over_period_current_orders", label: "عدد طلبات هذه الفترة", value: "2", unit: "count", window: "30d" },
          {
            type: "chart", chart_type: "bar", title: "المقارنة بالفترة السابقة",
            subtitle: "آخر 30 يوم مقارنة بالـ30 يوم اللي قبلهم",
            headline: null, headline_unit: "percent", unit: "currency", n: 2,
            points: [
              { label: "هذه الفترة", value: "450.00", share: null },
              { label: "الفترة اللي قبلها", value: "0.00", share: null },
            ],
            warnings: ["عدد الطلبات قليل (هذه الفترة 2 واللي قبلها 0)، فالمقارنة دي ما تقولش اتجاه ثابت"],
          },
        ]}
      />,
    );
    expect(await screen.findByText("عدد طلبات هذه الفترة")).toBeTruthy();
    expect(screen.getByText("صافي مبيعات هذه الفترة")).toBeTruthy();
    expect(screen.getAllByText(/450.*ج\.م/).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText("450%")).toBeNull();
    expect(screen.queryByText("0%")).toBeNull();
    expect(screen.getByText(/ما تقولش اتجاه ثابت/)).toBeTruthy();
  });

  it("kpi/evidence blocks are unchanged next to a chart", async () => {
    wrap(
      <BlockRenderer
        blocks={[
          { type: "kpi", metric: "net_revenue", value: "450.00", unit: "money", window: "30d" },
          lineBlock,
        ]}
      />,
    );
    // KPI label and chart title share the metric's name — both must show.
    expect((await screen.findAllByText("صافي المبيعات")).length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText(/450/).length).toBeGreaterThanOrEqual(1);
  });
});

describe("bidi-safe message rendering", () => {
  const answer =
    "المبيعات نزلت 20% في آخر 7 أيام: من 560 ج.م إلى 450 ج.م، والمرتجعات 110 ج.م (19.6%).";

  it("assistant answer carries dir=auto so numbers/% stay in reading order", () => {
    const { container } = wrap(
      <MessageList
        messages={[
          {
            id: "m1", role: "assistant", status: "completed", sequence_no: 2,
            content: answer,
            structured_content: [{ type: "text", body: answer }, lineBlock],
          },
        ]}
        outgoing={null}
        pending={false}
        streaming={null}
      />,
    );
    const msg = screen.getByTestId("assistant-message");
    expect(msg.querySelector('[dir="auto"]')).toBeTruthy();
    expect(msg.textContent).toContain("نزلت 20%");
    expect(container.querySelector('[data-testid="assistant-chart-blocks"], svg')).toBeTruthy();
  });

  it("user, streaming and live voice lines are dir=auto too", () => {
    wrap(
      <MessageList
        messages={[
          { id: "u1", role: "user", status: "completed", sequence_no: 1, content: "ليه المبيعات نزلت 20%؟" },
        ]}
        outgoing={null}
        pending
        streaming="المبيعات نزلت من 560 إلى 450 ج.م"
        liveTranscript={{
          lines: [{ role: "assistant", text: answer, blocks: [lineBlock] }],
          interim: { role: "user", text: "طب والمرتجعات 110؟" },
        }}
      />,
    );
    expect(screen.getByTestId("user-message").querySelector('[dir="auto"]')).toBeTruthy();
    expect(screen.getByTestId("assistant-streaming").getAttribute("dir")).toBe("auto");
    const live = screen.getByTestId("assistant-live-line");
    expect(live.querySelector('[dir="auto"]')).toBeTruthy();
    expect(screen.getByTestId("assistant-live-interim").querySelector('[dir="auto"]')).toBeTruthy();
  });
});
