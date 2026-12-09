import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import DataTable from "./DataTable";

const columns = [
  { key: "number", header: "رقم الوردية" },
  { key: "employee", header: "الموظف" },
];
const rows = [{ id: "1", number: "7", employee: "منى" }];

// Regression guard for the shifts page reading "عرض1–1من1نتيجة": the footer
// is built with spaces around every number in the source, and the rendered
// text must keep them.
describe("DataTable footer spacing", () => {
  it("keeps a space between every word and number in the range line", () => {
    const html = renderToStaticMarkup(<DataTable columns={columns} rows={rows} />);
    expect(html).toContain("عرض 1–1 من 1 نتيجة");
    expect(html).not.toContain("عرض1");
    expect(html).not.toContain("من1نتيجة");
  });

  it("normal table: real rows only, no 10-row filler by default", () => {
    const html = renderToStaticMarkup(<DataTable columns={columns} rows={rows} pageSize={25} />);
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(1);
    expect((body.match(/data-filler-row/g) || []).length).toBe(0);
    expect(html).not.toContain("السابق");
    expect(html).not.toContain("التالي");
    expect(html).toContain("overflow-auto");
  });

  it("renders every row beyond 10 for internal scroll instead of paginating", () => {
    const many = Array.from({ length: 14 }, (_, i) => ({ id: String(i), number: String(i + 1), employee: "منى" }));
    const html = renderToStaticMarkup(<DataTable columns={columns} rows={many} pageSize={8} />);
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(14);
    expect(html).toContain("عرض 1–14 من 14 نتيجة");
  });
  it("drawn table opt-in minRows={10} pads to exactly 10 numbered rows", () => {
    const html = renderToStaticMarkup(<DataTable columns={columns} rows={rows} minRows={10} />);
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(10);
    expect((body.match(/data-filler-row/g) || []).length).toBe(9);
  });
});
