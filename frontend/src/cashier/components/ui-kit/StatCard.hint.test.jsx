import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import StatCard from "./StatCard";

// A long hint was cut mid-word by `truncate` (single-line ellipsis with no
// word boundary), so a stat could read "…والمرتجعا" instead of the whole
// note. The hint wraps now; the label keeps its single-line truncation.
describe("StatCard hint", () => {
  it("shows the whole hint instead of cutting it mid-word", () => {
    const html = renderToStaticMarkup(
      <StatCard label="رصيد نهاية اليوم" value="500.00 ج.م" hint="رصيد البداية + الفواتير − المرتجعات" />,
    );
    expect(html).toContain("رصيد البداية + الفواتير − المرتجعات");
    expect(html).not.toContain("mt-0.5 truncate");
  });
});
