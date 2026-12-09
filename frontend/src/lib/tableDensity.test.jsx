import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  ListFillerRows,
  TABLE_SCROLL_MAX_HEIGHT_PX,
  TableFillerRows,
  tableFillerCount,
} from "./tableDensity";

describe("table density contract helper", () => {
  it("fills up to exactly 10 rows and never beyond", () => {
    expect(tableFillerCount(0)).toBe(10);
    expect(tableFillerCount(3)).toBe(7);
    expect(tableFillerCount(10)).toBe(0);
    expect(tableFillerCount(25)).toBe(0);
    expect(TABLE_SCROLL_MAX_HEIGHT_PX).toBe(372);
  });

  it("renders numbered filler rows carrying —, continuing the numbering", () => {
    const html = renderToStaticMarkup(
      <table>
        <tbody>
          <TableFillerRows rowCount={8} columns={2} />
        </tbody>
      </table>,
    );
    expect((html.match(/data-filler-row/g) || []).length).toBe(2);
    expect(html).toContain(">9<");
    expect(html).toContain(">10<");
    expect((html.match(/—/g) || []).length).toBe(4);
  });

  it("marks editable-matrix filler aria-hidden and list filler numbered", () => {
    const table = renderToStaticMarkup(
      <table>
        <tbody>
          <TableFillerRows rowCount={9} columns={1} ariaHidden />
        </tbody>
      </table>,
    );
    expect(table).toContain('aria-hidden="true"');
    const list = renderToStaticMarkup(<ListFillerRows rowCount={0} />);
    expect((list.match(/data-filler-row/g) || []).length).toBe(10);
    expect(list).toContain(">10<");
  });
});
