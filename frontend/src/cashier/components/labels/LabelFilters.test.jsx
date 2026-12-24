import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import LabelFilters from "./LabelFilters";

const choices = {
  labelSize: "38x25", setLabelSize: () => {},
  showPrice: true, setShowPrice: () => {},
  showShop: true, setShowShop: () => {},
};
const draw = (categories) =>
  renderToStaticMarkup(
    <LabelFilters source="manual" onSource={() => {}} orders={[]} poId="" onPo={() => {}}
      term="" onTerm={() => {}} category="" onCategory={() => {}}
      categories={categories} choices={choices} />,
  );

describe("barcode category filter", () => {
  it("no categories yet: disabled select that says so and how they appear", () => {
    const html = draw([]);
    expect(html).toContain("لا تصنيفات بعد");
    expect(html).toContain("التصنيفات والعلامات");
    expect(html).toMatch(/disabled=""[^>]*id="lbl-category"/);
    expect(html).not.toContain("كل التصنيفات");
  });

  it("with categories: enabled, all-categories choice, no empty hint", () => {
    const html = draw(["قمصان"]);
    expect(html).toContain("كل التصنيفات");
    expect(html).not.toContain("لا تصنيفات بعد");
    expect(html).not.toMatch(/disabled=""[^>]*id="lbl-category"/);
  });
});
