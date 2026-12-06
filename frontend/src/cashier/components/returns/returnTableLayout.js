// One layout contract for both tables on the returns page (/cashier/returns): the two tables
// are the same size, show up to 10 rows, and keep their totals row pinned to the bottom of the
// scroll area. Every row — header, body, footer — is h-8 (32px), so the scroll viewport caps at
// header + 10 body rows + footer = 12 rows. A shorter viewport shrinks both tables equally
// (the page itself never scrolls — see e2e/cashier-no-page-scroll.spec.js); a body row taller
// than 32px (a picked line with its stepper and shelf box) just scrolls sooner instead of
// resizing the table.
export const RETURNS_VISIBLE_ROWS = 10;
export const RETURN_TABLE_ROW_HEIGHT_PX = 32;
export const RETURN_TABLE_SCROLL_MAX_HEIGHT_PX = (RETURNS_VISIBLE_ROWS + 2) * RETURN_TABLE_ROW_HEIGHT_PX;
