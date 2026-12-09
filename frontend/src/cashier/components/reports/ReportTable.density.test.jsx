import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ReportTable from "./ReportTable";

const columns = [
  { key: "name", header: "المنتج" },
  { key: "total", header: "الإجمالي", align: "center" },
];

describe("ReportTable density contract", () => {
  it("shows exactly 10 numbered rows when empty, filler carrying —", () => {
    const html = renderToStaticMarkup(<ReportTable title="تقرير" columns={columns} rows={[]} />);
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(10);
    expect((body.match(/data-filler-row/g) || []).length).toBe(10);
    expect(body).toContain("—");
    expect(html).toContain("لا توجد بيانات في هذه الفترة.");
    expect(html).toContain("max-height:372px");
  });

  it("renders all rows beyond 10 for internal scroll, totals pinned", () => {
    const rows = Array.from({ length: 13 }, (_, i) => ({ id: i, name: `منتج ${i + 1}`, total: i }));
    const html = renderToStaticMarkup(
      <ReportTable title="تقرير" columns={columns} rows={rows} totals={{ name: "الإجمالي", total: 78 }} />,
    );
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(13);
    expect(html).toContain("max-height:404px");
    expect(html).toContain("عرض 1–10 من 13 نتيجة");
  });
});
