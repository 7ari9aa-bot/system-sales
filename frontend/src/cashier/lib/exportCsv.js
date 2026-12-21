// تصدير أي جدول إلى ملف CSV يفتح مباشرة في Excel (بترميز يدعم العربية).
/**
 * A cell a spreadsheet must read as TEXT, never as a formula: a customer
 * named "=2+5" (or +/@/- led) would otherwise execute on open. Numbers stay
 * numbers; only text cells get the apostrophe guard.
 */
export function csvCell(value) {
  if (value === null || value === undefined) return '""';
  if (typeof value === "number") return `"${value}"`;
  let text = String(value).replace(/"/g, '""');
  if (/^[=+\-@\t\r]/.test(text.trimStart())) text = `'${text}`;
  return `"${text}"`;
}

export function buildCsv(columns, rows) {
  const header = columns.map((c) => csvCell(c.header)).join(",");
  const body = rows
    .map((row) => columns.map((c) => csvCell(c.value ? c.value(row) : row[c.key])).join(","))
    .join("\n");
  return `\ufeff${header}\n${body}`;
}

export function exportCsv(filename, columns, rows) {
  const csv = buildCsv(columns, rows);
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}