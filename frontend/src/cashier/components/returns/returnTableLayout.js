// One layout contract for the returns/exchange tables (HAMED): the two tables sit SIDE BY
// SIDE from 1024px, the page fills the available screen with NO whole-page scroll, each
// table owns a thin internal scroll (sticky header), and search, totals and action
// buttons stay visible. The totals footer is pinned OUTSIDE the scroll viewport, so
// row 10 never clips under it at a viewport height that is not a whole number of
// rows; with at most RETURNS_VISIBLE_ROWS rows the table is h-full, distributing
// the card height across the rows instead of leaving a void above the footer, and
// extra rows scroll inside the table with bottom padding. Tables flex to the height
// left by the bars around them; at least RETURNS_VISIBLE_ROWS numbered slots render
// so an empty table honestly reads as empty slots.
// Column widths are fixed pixels with a narrow container set (@max-[860px]) so a table
// fits one half of the 1024px two-table layout with no sideways scroll; the name column
// takes the flexible remainder.
export const RETURNS_VISIBLE_ROWS = 10;
export const RETURN_TABLE_ROW_HEIGHT_PX = 32;
