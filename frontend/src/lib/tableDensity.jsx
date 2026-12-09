// 10-row scope (HAMED correction): ONLY the drawn tables — sales log,
// returns, exchange and the POS invoice table — show 10 numbered rows by
// default. Every other table/list in the system is normal: real rows only,
// no filler. Filler helpers below are therefore opt-in via `minRows`;
// the default is 0 (no filler).
export const TABLE_VISIBLE_ROWS = 10;
export const TABLE_ROW_HEIGHT_PX = 34;
export const TABLE_HEADER_HEIGHT_PX = 32;
// Header + 10 rows. Tables with a pinned totals/footer row add 32px.
export const TABLE_SCROLL_MAX_HEIGHT_PX =
  TABLE_HEADER_HEIGHT_PX + TABLE_VISIBLE_ROWS * TABLE_ROW_HEIGHT_PX;
export const TABLE_SCROLL_MAX_HEIGHT_WITH_FOOTER_PX = TABLE_SCROLL_MAX_HEIGHT_PX + 32;
// Headerless lists: 10 rows, no header.
export const LIST_SCROLL_MAX_HEIGHT_PX = TABLE_VISIBLE_ROWS * TABLE_ROW_HEIGHT_PX;

export function tableFillerCount(rowCount, minRows = 0) {
  return Math.max(0, minRows - rowCount);
}

/**
 * Numbered filler rows for a <tbody>. `columns` is the number of data
 * columns (excluding the leading "م" number column every contract table
 * carries). Filler is non-interactive; pass `ariaHidden` for editable
 * matrices/dialogs where filler must stay out of the editing flow and
 * the accessibility tree.
 */
export function TableFillerRows({
  rowCount,
  columns,
  cellClassName = "h-[34px] px-2.5 py-0 text-center text-[13px]",
  numberCellClassName = "num h-[34px] w-10 px-2.5 py-0 text-center text-xs",
  rowClassName = "border-b border-border/70 text-muted-foreground/70",
  ariaHidden = false,
  minRows = 0,
  startIndex = rowCount,
  columnClassNames = [],
}) {
  return Array.from({ length: tableFillerCount(rowCount, minRows) }).map((_, i) => {
    const index = Math.max(0, startIndex) + i;
    return (
      <tr
        key={`filler-${index}`}
        data-filler-row="true"
        aria-hidden={ariaHidden || undefined}
        className={rowClassName}
      >
        <td className={numberCellClassName}>{index + 1}</td>
        {Array.from({ length: columns }).map((__, colIndex) => (
          <td key={colIndex} className={columnClassNames[colIndex] ?? cellClassName}>
            —
          </td>
        ))}
      </tr>
    );
  });
}

/**
 * Numbered filler rows for list-shaped surfaces (no <table>). Opt-in only
 * via `minRows`; normal lists pass nothing and get no filler.
 */
export function ListFillerRows({
  rowCount,
  rowClassName = "flex h-[34px] items-center gap-2 px-2.5 text-[13px] text-muted-foreground/70",
  numberClassName = "num w-8 shrink-0 text-center text-xs",
  asListItem = false,
  minRows = 0,
}) {
  const Tag = asListItem ? "li" : "div";
  return Array.from({ length: tableFillerCount(rowCount, minRows) }).map((_, i) => {
    const index = rowCount + i;
    return (
      <Tag key={`filler-${index}`} data-filler-row="true" aria-hidden="true" className={rowClassName}>
        <span className={numberClassName}>{index + 1}</span>
        <span>—</span>
      </Tag>
    );
  });
}
