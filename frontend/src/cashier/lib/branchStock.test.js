import { describe, expect, it } from "vitest";
import {
  clampQuantity,
  colourSizeMatrix,
  partialTransferLines,
  suggestionReasonLines,
  transferActions,
  transferStatusLabel,
} from "./branchStock";

describe("transfer lifecycle vocabulary", () => {
  it("names the in-transit state in the merchant's words", () => {
    expect(transferStatusLabel("in_transit")).toBe("في الطريق");
    expect(transferStatusLabel("partially_received")).toBe("استُلم جزئيًا");
    expect(transferStatusLabel("draft")).toBe("مسودة");
  });

  it("offers only the actions each state honestly allows", () => {
    expect(transferActions("draft")).toEqual({
      approve: true,
      ship: true,
      receive: false,
      cancel: true,
    });
    expect(transferActions("in_transit").receive).toBe(true);
    expect(transferActions("in_transit").cancel).toBe(false);
    expect(transferActions("completed")).toEqual({
      approve: false,
      ship: false,
      receive: false,
      cancel: false,
    });
  });
});

describe("colour×size matrix", () => {
  it("groups by product and colour with sizes in run order", () => {
    const rows = [
      { product: "هودي", color: "بيج", size: "L" },
      { product: "هودي", color: "بيج", size: "S" },
      { product: "هودي", color: "رمادي", size: "M" },
      { product: "هودي", color: "بيج", size: "M" },
    ];
    const matrix = colourSizeMatrix(rows, {
      sizeOf: (r) => r.size,
      colourOf: (r) => r.color,
      productOf: (r) => r.product,
    });
    expect(matrix).toHaveLength(2);
    expect(matrix[0].colour).toBe("بيج");
    expect(matrix[0].sortedSizes).toEqual(["S", "M", "L"]);
    expect(matrix[1].sortedSizes).toEqual(["M"]);
  });
});

describe("suggestion arithmetic lines", () => {
  it("explains projected stock, incoming and the level source", () => {
    const lines = suggestionReasonLines({
      projected_stock: 3,
      min_stock: 10,
      incoming_transfers: 2,
      incoming_purchases: 0,
      target_stock: 12,
      level_source: "branch_policy",
    });
    expect(lines.join(" ")).toContain("المتوقع بعد الوارد 3");
    expect(lines.join(" ")).toContain("وارد في الطريق 2");
    expect(lines.join(" ")).toContain("سياسة هذا الفرع");
  });

  it("stays silent on a missing reason instead of inventing numbers", () => {
    expect(suggestionReasonLines(null)).toEqual([]);
    expect(suggestionReasonLines({})).toEqual([]);
  });
});


describe("partial ship/receive quantities stay on their own transfer", () => {
  const transferA = {
    id: "t-a",
    lines: [{ id: "l-1", variant_id: "v-1" }],
  };
  const transferB = {
    id: "t-b",
    lines: [{ id: "l-2", variant_id: "v-2" }],
  };

  it("a quantity typed on one transfer never lines another", () => {
    const quantities = { "t-a:l-1": "3" };
    expect(partialTransferLines(transferA, quantities)).toEqual([
      { variant_id: "v-1", quantity: 3 },
    ]);
    // Empty for B: the page disables B's partial button instead of sending
    // an empty payload the server would read as "receive everything".
    expect(partialTransferLines(transferB, quantities)).toEqual([]);
  });

  it("only whole positive quantities survive, with the condition attached", () => {
    const quantities = { "t-a:l-1": "2.9" };
    expect(partialTransferLines(transferA, quantities, { condition: "good" })).toEqual([
      { variant_id: "v-1", quantity: 2, condition: "good" },
    ]);
    expect(partialTransferLines(transferA, { "t-a:l-1": "0" })).toEqual([]);
  });

  it("clamps to what the shelf can give, whole units only", () => {
    expect(clampQuantity("9", 4)).toBe("4");
    expect(clampQuantity("2.7", 10)).toBe("2");
    expect(clampQuantity("", 10)).toBe("");
    expect(clampQuantity("-3", 10)).toBe("");
  });

  it("two models sharing a title stay two matrix groups", () => {
    const rows = [
      { product: "هودي", productId: "p-1", color: "بيج", size: "M" },
      { product: "هودي", productId: "p-2", color: "بيج", size: "M" },
    ];
    const matrix = colourSizeMatrix(rows, {
      sizeOf: (r) => r.size,
      colourOf: (r) => r.color,
      productOf: (r) => r.product,
      productIdOf: (r) => r.productId,
    });
    expect(matrix).toHaveLength(2);
  });
});
