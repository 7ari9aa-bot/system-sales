// One layout contract for both tables on the returns page (/cashier/returns): the two tables
// are the same size, show up to 6 rows, and keep their totals row pinned to the bottom of the
// scroll area. Every row — header, body, footer — is h-8 (32px), so the scroll viewport caps at
// header + 6 body rows + footer = 8 rows. A shorter viewport shrinks both tables equally
// (the page itself never scrolls — see e2e/cashier-no-page-scroll.spec.js); a body row taller
// than 32px (a picked line with its stepper and shelf box) just scrolls sooner instead of
// resizing the table.
//
// 6 rows, not the old 10 (UX pass part 2, finding 12): two stacked 10-row tables of empty
// scaffolding read as one huge ~15-row empty grid before any invoice was even picked. Six
// keeps the totals from jumping when lines land without the empty-grid wall.
//
// Column widths are fixed pixels with a table min-width (finding 12 again): the old
// percentage columns squeezed اسم المنتج to «اسم الم…» and المقاس to «المقا…» at ordinary
// widths. Now the name column is a real 180px and a narrow screen scrolls the table
// sideways instead of truncating its headers.
export const RETURNS_VISIBLE_ROWS = 6;
export const RETURN_TABLE_ROW_HEIGHT_PX = 32;
export const RETURN_TABLE_SCROLL_MAX_HEIGHT_PX = (RETURNS_VISIBLE_ROWS + 2) * RETURN_TABLE_ROW_HEIGHT_PX;
