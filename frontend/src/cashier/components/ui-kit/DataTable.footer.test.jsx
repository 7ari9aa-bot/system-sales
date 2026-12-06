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
});
