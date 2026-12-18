import { describe, expect, it } from "vitest";
import {
  colourSizeMatrix,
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
