/**
 * A real CSV reader for the inventory import: quoted cells, escaped quotes,
 * commas and newlines inside quotes, CRLF, and a UTF-8 BOM (Excel's
 * signature). The import used to split each line on commas, so a product
 * named «تيشيرت، أسود» silently became two columns and every field after
 * it shifted — the row then saved with a wrong price or failed for a
 * reason nobody could see.
 *
 * Returns rows of raw cell strings; header mapping and row validation
 * belong to the caller, which shows them in a preview before anything is
 * saved.
 */
export function parseCsvRows(text: string): string[][] {
  const source = text.startsWith('﻿') ? text.slice(1) : text
  const rows: string[][] = []
  let row: string[] = []
  let cell = ''
  let inQuotes = false
  let cellStarted = false

  const endCell = (): void => {
    row.push(cell)
    cell = ''
    cellStarted = false
  }
  const endRow = (): void => {
    endCell()
    // A trailing empty line is not a row of one empty cell.
    if (row.length > 1 || (row[0] ?? '').trim() !== '') rows.push(row)
    row = []
  }

  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i]!
    if (inQuotes) {
      if (ch === '"') {
        if (source[i + 1] === '"') {
          cell += '"'
          i += 1
        } else {
          inQuotes = false
        }
      } else {
        cell += ch
      }
      continue
    }
    if (ch === '"' && !cellStarted) {
      inQuotes = true
      cellStarted = true
    } else if (ch === ',') {
      endCell()
    } else if (ch === '\n') {
      endRow()
    } else if (ch === '\r') {
      if (source[i + 1] !== '\n') endRow()
    } else {
      cell += ch
      cellStarted = true
    }
  }
  if (cellStarted || cell !== '' || row.length > 0) endRow()
  return rows
}
