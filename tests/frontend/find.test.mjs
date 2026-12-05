// Type-to-find in device pickers (optionMatches, sextant-find.js). Run: node --test tests/frontend/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { optionMatches, optionMatcher } from "../../custom_components/sextant/frontend/sextant-find.js";

const apollo = { value: "d1", label: "Apollo R_PRO-1 eeec00 · R-PRO-1-W", find: "AA:BB:CC:EE:EC:00" };
const puck = { value: "d2", label: "Flex Puck · Respeaker XVF3800 Satellite", find: "30:30:f9:f5:ef:f0" };

test("an empty query matches everything", () => {
  assert.ok(optionMatches(apollo, ""));
  assert.ok(optionMatches(apollo, undefined));
});

test("a MAC matches with or without separators, in any case", () => {
  for (const q of ["eeec00", "EEEC00", "ee:ec:00", "EE-EC-00", "cc:ee", "ccee"]) assert.ok(optionMatches(apollo, q), q);
});

test("a partial MAC finds a device whose name does not show it", () => {
  assert.ok(optionMatches(puck, "f5eff0"));
  assert.ok(optionMatches(puck, "F5:EF"));
  assert.ok(!optionMatches(apollo, "f5eff0"));
});

test("the label matches case-insensitively, ignoring its dashes", () => {
  assert.ok(optionMatches(apollo, "apollo"));
  assert.ok(optionMatches(apollo, "rpro1w"));
  assert.ok(optionMatches(puck, "respeaker"));
  assert.ok(!optionMatches(puck, "apollo"));
});

test("an option with no find text still matches on its label", () => {
  assert.ok(optionMatches({ value: "x", label: "Kitchen Lumary f9c38c" }, "F9C38C"));
  assert.ok(!optionMatches({ value: "x", label: "Kitchen Lumary f9c38c" }, "aa:bb"));
});

test("every MAC in a list is matched, and a missing one is skipped", () => {
  const radar = { value: "d3", label: "Office radar", find: ["aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02", null] };
  assert.ok(optionMatches(radar, "ee01"));
  assert.ok(optionMatches(radar, "EE-02"));
  assert.ok(!optionMatches(radar, "ee03"));
});

test("a proxy is found by its Wi-Fi MAC as well as its Bluetooth address", () => {
  const proxy = { label: "Hall proxy  Hallway", find: ["AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:00"] };
  assert.ok(optionMatches(proxy, "aa-bb-cc-dd-ee-01"));
  assert.ok(optionMatches(proxy, "ddee00"));
});

test("Greek final sigma and compatibility forms do not break a prefix search", () => {
  assert.ok(optionMatches({ label: "ΚΟΣΜΟΣ" }, "ΚΟΣ"));
  assert.ok(optionMatches({ label: "Ｋitchen" }, "kitchen"));   // full-width K
});

test("a matcher reads the query once and tests many options", () => {
  const hit = optionMatcher("ee:ec");
  assert.deepEqual([apollo, puck].map(hit), [true, false]);
});
