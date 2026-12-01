// Table sorting with no DOM, so the tests can import it.
/** Rows sorted by one column's value: dir 1 ascending, -1 descending. Blanks
 * (missing, empty, not a finite number) always go last; text sorts naturally. */
export function sortRows(rows, valueOf, dir = 1) {
  const blank = (v) => v == null || v === "" || (typeof v === "number" && !Number.isFinite(v));
  return rows.map((row) => [valueOf(row), row])
    .sort(([a], [b]) => blank(a) - blank(b) || (blank(a) ? 0 : dir * (typeof a === "number" && typeof b === "number" ? a - b
      : String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" }))))
    .map(([, row]) => row);
}
