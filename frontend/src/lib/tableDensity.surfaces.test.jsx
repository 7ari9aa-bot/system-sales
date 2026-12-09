import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import PasteRowsCard from "@/cashier/components/imports/PasteRowsCard";
import SizeMatrixTable from "@/cashier/components/inventory/SizeMatrixTable";
import { VariantsMatrixBody } from "@/cashier/components/products/VariantsMatrix";
import { ReceiptsView } from "@/components/settings/EtaReceiptsPanel";

const fillerCount = (html) => (html.match(/data-filler-row/g) || []).length;

describe("remaining-table density contract", () => {
  it("PasteRowsCard preview shows 10 numbered filler rows before any paste", () => {
    const html = renderToStaticMarkup(<PasteRowsCard busy={false} error="" onPaste={() => {}} />);
    const body = html.match(/<tbody[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(10);
    expect(fillerCount(html)).toBe(10);
    expect(html).toContain("max-height:372px");
  });

  it("SizeMatrixTable empty message plus filler still totals 10 rows", () => {
    const html = renderToStaticMarkup(<SizeMatrixTable rows={[]} />);
    const body = html.match(/<tbody[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(10);
    expect(fillerCount(html)).toBe(9);
  });

  it("VariantsMatrix empty state carries aria-hidden numbered filler, not fake combinations", () => {
    const html = renderToStaticMarkup(
      <VariantsMatrixBody rows={[]} onChange={() => {}} onRemoveRow={() => {}} wide />,
    );
    expect(fillerCount(html)).toBe(10);
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain("لم يتم توليد التركيبات بعد");
  });

  it("EtaReceiptsPanel list shows 10 numbered filler rows when empty", () => {
    const html = renderToStaticMarkup(
      <ReceiptsView summary={{}} receipts={[]} total={0} group="" onGroup={() => {}} t={(key) => key} />,
    );
    expect(fillerCount(html)).toBe(10);
    expect(html).toContain("max-height:340px");
  });
});
