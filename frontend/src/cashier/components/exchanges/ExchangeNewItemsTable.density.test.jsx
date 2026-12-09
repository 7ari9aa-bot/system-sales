import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ExchangeNewItemsTable from "./ExchangeNewItemsTable";

describe("ExchangeNewItemsTable density contract", () => {
  it("shows exactly 10 numbered rows when empty, ignoring a smaller fill count", () => {
    const html = renderToStaticMarkup(
      <ExchangeNewItemsTable
        lines={[]}
        term=""
        onTermChange={() => {}}
        onSubmit={() => {}}
        onQty={() => {}}
        onQtyStep={() => {}}
        onRemove={() => {}}
        matches={[]}
        onPick={() => {}}
        totals={{ pieces: 0, value: 0 }}
        minRows={3}
      />,
    );
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(10);
    expect(body).toContain("—");
    expect(html).toContain("max-height:384px");
  });
});
