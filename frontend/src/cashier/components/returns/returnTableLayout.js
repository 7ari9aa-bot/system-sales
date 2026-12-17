// One layout contract for both tables on the returns page (/cashier/returns): the two tables
// are exactly the same size and level, and all 10 numbered rows are visible on screen — no
// row hides in the scroll. Every row — header, body, footer — is h-8 (32px), so the table
// viewport is header + 10 body rows + footer = 12 rows, at a FIXED height that never shrinks
// to fit the screen or the taller bar under one table. The totals/settlement bars below the
// tables take their space below them in normal flow (the page scrolls if it must); they never
// squeeze a table. Only rows beyond the tenth scroll inside the table, under the pinned
// totals footer.
// Filler slots are numbered and carry "—" in every other cell, so an empty table
// honestly reads as ten empty slots, never as ten items.
//
// Column widths are fixed pixels (finding 12 again): the old percentage columns squeezed
// اسم المنتج to «اسم الم…» and المقاس to «المقا…» at ordinary widths. Each column carries a
// narrow container width (@max-[860px] in the table components) so the whole table — total
// column included — fits a 1024 till and one half of the 1800px two-table layout with no
// sideways scroll and no truncated header; the name column takes the flexible remainder.
export const RETURNS_VISIBLE_ROWS = 10;
export const RETURN_TABLE_ROW_HEIGHT_PX = 32;
export const RETURN_TABLE_SCROLL_HEIGHT_PX = (RETURNS_VISIBLE_ROWS + 2) * RETURN_TABLE_ROW_HEIGHT_PX;
export const RETURN_TABLE_HEADER_HEIGHT_PX = 40;
export const RETURN_TABLE_HEIGHT_PX = RETURN_TABLE_HEADER_HEIGHT_PX + RETURN_TABLE_SCROLL_HEIGHT_PX;
