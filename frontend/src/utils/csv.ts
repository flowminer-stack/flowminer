/**
 * One CSV cell, safe to open in a spreadsheet.
 *
 * Excel, LibreOffice and Google Sheets run a cell that starts with =, +, -
 * or @ (or a tab or carriage return) as a formula. Activity names and case
 * attributes are text other people control, so such a cell gets an
 * apostrophe in front and the spreadsheet shows it as text. Plain numbers
 * such as -5 or +3.2e4 stay as they are. The backend exports use the same
 * rule (app/services/infra/spreadsheet.py).
 *
 * The result is quoted when it holds a comma, a quote or a line break.
 */
const FORMULA_START = /^[=+\-@\t\r]/;
const PLAIN_NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;

export function neutraliseCell(value: string): string {
  return FORMULA_START.test(value) && !PLAIN_NUMBER.test(value) ? `'${value}` : value;
}

export function csvCell(value: unknown): string {
  if (value === null || value === undefined) return '';
  const str = neutraliseCell(String(value));
  return /[",\n\r]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
}
