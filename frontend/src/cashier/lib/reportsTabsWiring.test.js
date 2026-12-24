import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The reports page and its sections are JSX the test setup cannot render, so the links that carry
// what the owner picked to the server, and the server's answer back to the table, are guarded at
// the source (the same way profitWiring.test.js guards the profit tab).
const read = (rel) => readFileSync(new URL(`../${rel}`, import.meta.url), "utf8");
const page = read("routes/_authed/reports.jsx");

describe("the sell-through tab", () => {
  it("is registered, labelled in Arabic, and has its content", () => {
    expect(page).toMatch(/"sellthrough"/); expect(page).toMatch(/tab\.sellthrough/);
    expect(page).toMatch(/<TabsContent value="sellthrough"/);
  });
  it("asks the server only while its tab is open, so a cashier never triggers a refused request", () => {
    expect(page).toMatch(/enabled: tab === "sellthrough"/);
  });
  it("sends the period, brand, season and material on screen", () => {
    const call = page.match(/useSellThrough\(\{[\s\S]*?\}\)/)?.[0] ?? "";
    expect(call).toMatch(/\bperiod,/);
    expect(call).toMatch(/brandId: profitFilters\.brand,/);
    expect(call).toMatch(/season: profitFilters\.season,/);
    expect(call).toMatch(/material: profitFilters\.material,/);
  });
  it("shares the profit tab's filter fields, in the page's one filter panel", () => {
    // One panel for the whole page: period + brand/season/material, shown for the two
    // tabs those fields apply to -- not a second panel inside each tab.
    expect(page).toMatch(/<ReportsFilters[\s\S]*?<ProfitFilters\s+values=\{profitFilters\}\s+onChange=\{setProfitFilters\}/);
    expect(page).toMatch(/tab === "profit" \|\| tab === "sellthrough"/);
    expect(page).toMatch(/materials=\{materialsQuery\.data \?\? \[\]\}/);
    const tab = page.split('<TabsContent value="sellthrough"')[1]?.split("</TabsContent>")[0] ?? "";
    expect(tab).not.toMatch(/<ProfitFilters/);
  });
  it("a refused or failed request shows its notice instead of a table, and the table gets rows and totals", () => {
    expect(page).toMatch(/sellThroughErrorNotice\(sellThroughResult\.error, errorKind\(sellThroughResult\.error\), t\)/);
    expect(page).toMatch(/rows=\{sellThroughResult\.data\?\.rows \?\? \[\]\}/);
    expect(page).toMatch(/totals=\{sellThroughResult\.data\?\.totals \?\? null\}/);
  });
});

describe("the dead-stock tab", () => {
  it("is registered, labelled in Arabic, and has its content", () => {
    expect(page).toMatch(/"deadstock"/); expect(page).toMatch(/tab\.deadstock/);
    expect(page).toMatch(/<TabsContent value="deadstock"/);
  });
  it("asks the server only while its tab is open", () => {
    expect(page).toMatch(/enabled: tab === "deadstock"/);
  });
  it("sends no days of its own: the window is the owner's shop setting", () => {
    const call = page.match(/useDeadStock\(\{[\s\S]*?\}\)/)?.[0] ?? "";
    expect(call).not.toMatch(/days/);
  });
  it("a refused or failed request shows its notice, and the table gets the window, rows and totals", () => {
    expect(page).toMatch(/deadStockErrorNotice\(deadStockResult\.error, errorKind\(deadStockResult\.error\), t\)/);
    expect(page).toMatch(/days=\{deadStockResult\.data\?\.days \?\? null\}/);
    expect(page).toMatch(/rows=\{deadStockResult\.data\?\.rows \?\? \[\]\}/);
    expect(page).toMatch(/totals=\{deadStockResult\.data\?\.totals \?\? null\}/);
  });
});

describe("the other tabs are untouched", () => {
  it("every earlier tab is still registered, in order", () => {
    const keys = [...page.matchAll(/"(overview|sales|products|inventory|profit|sellthrough|deadstock|stockage|reorder|custody|zreport)"/g)].map((m) => m[1]).filter((k, i, a) => a.indexOf(k) === i);
    expect(keys).toEqual(["overview", "sales", "products", "inventory", "profit", "sellthrough", "deadstock", "stockage", "reorder", "custody", "zreport"]);
  });
});

describe("the api client reaches the two new routes", () => {
  const api = read("api/posApi.js");
  it("sell-through takes the profit query as it is", () => {
    expect(api).toMatch(/sellThrough: \(query = ""\) => api\(`\/reports\/sell-through\$\{query \? `\?\$\{query\}` : ""\}`\)/);
  });
  it("dead stock sends days only when asked, encoded", () => {
    expect(api).toMatch(/deadStock: \(days\) => api\(`\/reports\/dead-stock\$\{days \? `\?days=\$\{encodeURIComponent\(String\(days\)\)\}` : ""\}`\)/);
  });
});

describe("the sections draw what the pure modules decide", () => {
  const st = read("components/reports/SellThroughSection.jsx");
  const ds = read("components/reports/DeadStockSection.jsx");
  it("sell-through uses its columns, totals row and summary, and clamps the bar through barWidth", () => {
    expect(st).toMatch(/sellThroughColumns\(t\)/);
    expect(st).toMatch(/totals=\{sellThroughTotalsRow\(totals, t\)\}/);
    expect(st).toMatch(/sellThroughSummary\(list, t\)/);
    expect(st).toMatch(/style=\{\{ width: `\$\{c\.bar\(r\)\}%` \}\}/);
  });
  it("sell-through says plainly when nothing sold and nothing is left", () => {
    expect(st).toMatch(/list\.length === 0/);
    expect(st).toMatch(/role="status"/);
  });
  it("dead stock shows the cost-gap warning only when there are rows to be wrong about", () => {
    expect(ds).toMatch(/costGapWarning\(totals, t\)/);
    expect(ds).toMatch(/warning && list\.length > 0/);
    expect(ds).toMatch(/role="alert"/);
  });
  it("dead stock uses its columns, totals row and header", () => {
    expect(ds).toMatch(/deadStockColumns\(t\)/);
    expect(ds).toMatch(/totals=\{deadStockTotalsRow\(totals, t\)\}/);
    expect(ds).toMatch(/deadStockHeader\(days, t\)/);
  });
  it("both sections import every symbol they use from a real module", () => {
    for (const [src, names] of [
      [st, ["ReportTable", "toneClass", "sellThroughColumns", "sellThroughSummary", "sellThroughTotalsRow"]],
      [ds, ["ReportTable", "toneClass", "costGapWarning", "deadStockColumns", "deadStockHeader", "deadStockTotalsRow"]],
    ]) {
      for (const n of names) expect(src).toMatch(new RegExp(`import[^;]*\\b${n}\\b[^;]*from`));
    }
  });
  it("the page imports everything it now uses", () => {
    for (const n of ["SellThroughSection", "DeadStockSection", "useSellThrough", "useDeadStock", "errorKind", "sellThroughErrorNotice", "deadStockErrorNotice"]) {
      expect(page).toMatch(new RegExp(`import[^;]*\\b${n}\\b[^;]*from`));
    }
  });
});

describe("the stock-age and reorder tabs", () => {
  it("are registered, labelled in Arabic, and have their content", () => {
    expect(page).toMatch(/"stockage"/); expect(page).toMatch(/tab\.stockage/);
    expect(page).toMatch(/"reorder"/); expect(page).toMatch(/tab\.reorder/);
    expect(page).toMatch(/<TabsContent value="stockage"/);
    expect(page).toMatch(/<TabsContent value="reorder"/);
  });
  it("ask the server only while their tab is open", () => {
    expect(page).toMatch(/enabled: tab === "stockage"/);
    expect(page).toMatch(/enabled: tab === "reorder"/);
  });
  it("the period filter does not pretend to apply to the shelf-as-of-now reports", () => {
    expect(page).toMatch(/tab !== "stockage" && tab !== "reorder"/);
  });
  it("a refused or failed request shows its notice instead of a table", () => {
    expect(page).toMatch(/stockAgeErrorNotice\(stockAgeResult\.error, errorKind\(stockAgeResult\.error\), t\)/);
    expect(page).toMatch(/reorderErrorNotice\(reorderResult\.error, errorKind\(reorderResult\.error\), t\)/);
  });
  it("the api client reaches the two routes", () => {
    const api = read("api/posApi.js");
    expect(api).toMatch(/stockAge: \(\) => api\("\/reports\/stock-age"\)/);
    expect(api).toMatch(/reorder: \(\) => api\("\/reports\/reorder"\)/);
    expect(api).toMatch(/profitRollups: \(query = ""\) => api\(`\/reports\/profit\/rollups/);
  });
  it("profit rollups ride the profit tab with the same period and filters", () => {
    const call = page.match(/useProfitRollups\(\{[\s\S]*?\}\)/)?.[0] ?? "";
    expect(call).toMatch(/\bperiod,/);
    expect(call).toMatch(/brandId: profitFilters\.brand,/);
    expect(call).toMatch(/enabled: tab === "profit"/);
    expect(page).toMatch(/<ProfitRollupsSection rollups=\{profitRollupsResult\.data\} \/>/);
  });
});
