/** "1 ديسمبر 2026" — ledger tables read dates as words, not ISO-ish numbers
 *  (deep-audit D-38). Exports keep fmtDate's numeric form so spreadsheets
 *  can parse it. Kept out of format.js so the initial bundle (which loads
 *  format for the shell) does not carry it; only lazy ledger routes do. */
export function fmtDateLong(iso) {
  const d = new Date(iso);
  return iso && !Number.isNaN(d.getTime())
    ? d.toLocaleDateString("ar-EG-u-nu-latn", { day: "numeric", month: "long", year: "numeric" })
    : "—";
}
