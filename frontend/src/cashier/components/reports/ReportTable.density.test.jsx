import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ReportTable from "./ReportTable";

const columns = [
  { key: "name", header: "المنتج" },
  { key: "total", header: "الإجمالي", align: "center" },
];

describe("ReportTable normal rows (not a drawn table)", () => {
  it("empty: distributed empty state, no filler rows, real columns listed", () => {
    const html = renderToStaticMarkup(<ReportTable title="تقرير" description="وصف التقرير" columns={columns} rows={[]} />);
    expect(html).not.toContain("<tbody");
    expect(html).not.toContain("data-filler-row");
    expect(html).toContain("لا توجد بيانات في هذه الفترة.");
    expect(html).toContain("وصف التقرير");
    // The report's own columns fill the height instead of an empty card.
    expect(html).toContain("المنتج");
    expect(html).toContain("الإجمالي");
    expect(html).toContain("flex-1");
    expect(html).toContain("bg-white");
    expect(html).not.toContain("max-height:372px");
  });

  it("renders all rows beyond 10 for internal scroll, totals pinned", () => {
    const rows = Array.from({ length: 13 }, (_, i) => ({ id: i, name: `منتج ${i + 1}`, total: i }));
    const html = renderToStaticMarkup(
      <ReportTable title="تقرير" columns={columns} rows={rows} totals={{ name: "الإجمالي", total: 78 }} />,
    );
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(13);
    expect(html).toContain("عرض 1–13 من 13 نتيجة");
  });
});
