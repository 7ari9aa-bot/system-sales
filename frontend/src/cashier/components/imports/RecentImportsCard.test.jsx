import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import RecentImportsCard from "./RecentImportsCard";

const draw = (query) => renderToStaticMarkup(<RecentImportsCard query={query} onOpen={() => {}} />);

describe("recent imports list", () => {
  it("shows file, status and applied/failed counts from the server stats", () => {
    const html = draw({
      data: [
        {
          id: "s-1",
          file_name: "catalog.xlsx",
          status: "completed",
          created_at: "2026-12-20T10:00:00Z",
          stats: { applied: 120, failed: 3 },
        },
        { id: "s-2", file_name: null, status: "running", created_at: null, stats: {} },
      ],
    });
    expect(html).toContain("آخر الاستيرادات");
    expect(html).toContain("catalog.xlsx");
    expect(html).toContain("اكتمل");
    expect(html).toContain("120");
    expect(html).toContain("جارٍ الاستيراد");
  });

  it("says so when there are none, and when loading failed", () => {
    expect(draw({ data: [] })).toContain("لا استيرادات سابقة");
    expect(draw({ isError: true, error: { status: 403 }, refetch: () => {} })).toContain("صلاحية");
  });
});
