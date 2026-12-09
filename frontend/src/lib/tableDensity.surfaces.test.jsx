import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import PasteRowsCard from "@/cashier/components/imports/PasteRowsCard";
import SizeMatrixTable from "@/cashier/components/inventory/SizeMatrixTable";
import { VariantsMatrixBody } from "@/cashier/components/products/VariantsMatrix";
import { ReceiptsView } from "@/components/settings/EtaReceiptsPanel";

const fillerCount = (html) => (html.match(/data-filler-row/g) || []).length;

describe("10-row scope: non-drawn surfaces are normal (no filler)", () => {
  it("PasteRowsCard preview shows no filler before any paste", () => {
    const html = renderToStaticMarkup(<PasteRowsCard busy={false} error="" onPaste={() => {}} />);
    const body = html.match(/<tbody[\s\S]*?<\/tbody>/)[0];
    expect(fillerCount(html)).toBe(0);
    expect(html).not.toContain("max-height:372px");
  });

  it("SizeMatrixTable empty message with no filler rows", () => {
    const html = renderToStaticMarkup(<SizeMatrixTable rows={[]} />);
    const body = html.match(/<tbody[\s\S]*?<\/tbody>/)[0];
    expect(fillerCount(html)).toBe(0);
  });

  it("VariantsMatrix empty state has no filler, not fake combinations", () => {
    const html = renderToStaticMarkup(
      <VariantsMatrixBody rows={[]} onChange={() => {}} onRemoveRow={() => {}} wide />,
    );
    expect(fillerCount(html)).toBe(0);
    expect(html).toContain("لم يتم توليد التركيبات بعد");
  });

  it("EtaReceiptsPanel list shows no filler when empty", () => {
    const html = renderToStaticMarkup(
      <ReceiptsView summary={{}} receipts={[]} total={0} group="" onGroup={() => {}} t={(key) => key} />,
    );
    expect(fillerCount(html)).toBe(0);
    expect(html).not.toContain("max-height:340px");
  });
});
