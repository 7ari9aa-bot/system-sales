import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ProductImageCard from "@/cashier/components/products/ProductImageCard";

// U-07: تلميح «ليه صور الموديلات مهمة» كان بيتفتح بالهوفر بس، فالكيبورد وقارئ الشاشة ما يشوفوهوش.
// الاختبار بيقفل التلاتة مع بعض: الزرار بيشاور على التلميح (aria-describedby)، والتلميح معرّف
// كـrole="tooltip"، والفتح بقى مشروط بالتركيز كمان (group-focus-within/info:opacity-100).
const html = renderToStaticMarkup(<ProductImageCard />);

describe("ProductImageCard tooltip is reachable without a mouse", () => {
  it("the info button names the tooltip it describes", () => {
    const describedBy = html.match(/aria-describedby="([^"]+)"/)?.[1];
    expect(describedBy, "الزرار لازم يشاور على التلميح").toBeTruthy();
    expect(html).toContain(`id="${describedBy}"`);
  });

  it("the tooltip is announced as a tooltip", () => {
    expect(html).toContain('role="tooltip"');
  });

  it("the tooltip opens on keyboard focus, not hover only", () => {
    const tooltipTag = html.match(/<div[^>]*role="tooltip"[^>]*>/)?.[0] ?? "";
    expect(tooltipTag).toContain("group-focus-within/info:opacity-100");
    expect(tooltipTag).toContain("group-hover/info:opacity-100");
  });
});
