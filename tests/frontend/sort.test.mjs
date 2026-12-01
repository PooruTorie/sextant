// A table sorted by one column (sortRows, sextant-sort.js). Run: node --test tests/frontend/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { sortRows } from "../../custom_components/sextant/frontend/sextant-sort.js";

test("numbers sort by value either way, and blanks stay last", () => {
  const rows = [{ v: -70 }, { v: null }, { v: -50 }, { v: NaN }, { v: -90 }];
  assert.deepEqual(sortRows(rows, (r) => r.v, 1).map((r) => r.v), [-90, -70, -50, null, NaN]);
  assert.deepEqual(sortRows(rows, (r) => r.v, -1).map((r) => r.v), [-50, -70, -90, null, NaN]);
});

test("text sorts naturally and ignores case; an empty name goes last", () => {
  const rows = ["proxy 10", "", "Proxy 2", "apple", undefined].map((v) => ({ v }));
  assert.deepEqual(sortRows(rows, (r) => r.v, 1).map((r) => r.v), ["apple", "Proxy 2", "proxy 10", "", undefined]);
  assert.deepEqual(sortRows(rows, (r) => r.v, -1).map((r) => r.v).slice(0, 3), ["proxy 10", "Proxy 2", "apple"]);
});
