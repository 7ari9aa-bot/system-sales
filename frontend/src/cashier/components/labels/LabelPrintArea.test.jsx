import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { LabelPrintArea, labelPrintStyles } from "./LabelPrintArea";

describe("one label print path for both dialogs (deep-audit D-01/D-25)", () => {
  it("sets a real @page size per paper choice", () => {
    expect(labelPrintStyles("38x25")).toContain("size: 38mm 25mm");
    expect(labelPrintStyles("50x30")).toContain("size: 50mm 30mm");
    expect(labelPrintStyles("a4")).toContain("size: A4 portrait");
    expect(labelPrintStyles("38x25")).toContain("break-after: page");
  });

  it("renders EVERY label into the print area, not the 60-label preview slice", () => {
    const labels = Array.from({ length: 200 }, (_, i) => ({
      key: `v-${i}`,
      productName: "بنطلون",
      color: "أسود",
      size: "32",
      barcode: "2000000000015",
      sellPrice: 499,
    }));
    const html = renderToStaticMarkup(<LabelPrintArea labels={labels} shopName="محل" format="auto" />);
    expect(html.match(/fihrist-label-item/g)).toHaveLength(200);
  });
});
