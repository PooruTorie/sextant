// The Tuning page draws the settings the server sends (tuning_spec) and knows no setting itself.
// Run: node --test tests/frontend/*.test.mjs
import { elements } from "./fixtures/fake-dom.js";
import { test } from "node:test";
import assert from "node:assert/strict";

await import("../../custom_components/sextant/frontend/sextant-health.js");

const SPEC = {
  z_wait_s: { default: 5, type: "float", min: 0, max: 60, group: "Zebras", label: "Zebra wait (s)", help: "how long a zebra <b>waits</b>" },
  z_bare: { default: 2, type: "int", min: 0, max: 9, group: "Zebras" },
  a_on: { default: true, type: "bool", group: "Apes", label: "Apes on", help: "whether apes count" },
  a_kind: { default: "big", type: "str", choices: ["big", "small"], group: "Apes", label: "Ape kind", help: "which apes" },
  zone_switch_secs: { default: 20, type: "float", min: 0, max: 600, group: "Apes", label: "Server's own name", help: "from the server" },
  loose: { default: 1, type: "float", min: 0, max: 3 },
};
const OLD = Object.fromEntries(Object.entries(SPEC).map(([k, { group, label, help, ...s }]) => [k, s]));

function page(spec, over = {}) {
  const el = new (elements.get("sextant-health"))();
  const sent = [];
  const hass = { states: {}, config: { unit_system: { length: "m" } }, callWS: async (m) => { sent.push(m); return { tuning: m.settings }; } };
  Object.assign(el, { performUpdate() {}, hass, data: { layout: {}, tuning_spec: spec }, _tuning: {}, _tfilter: "", ...over });
  Object.defineProperty(el, "renderRoot", { value: { querySelector: () => ({ appendChild() {}, children: [] }) } });   // the toasts
  return { el, sent };
}
const text = (t) => (Array.isArray(t) ? t.map(text).join(" ") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? text(t.values[i]) : "")).join("")
  : typeof t === "string" || typeof t === "number" ? String(t) : "").replace(/\s+/g, " ");
/** [group, [[key, its text], ...]] for each group drawn. */
const groups = (el) => text(el._renderTuning()).split('<details class="tgroup"').slice(1).map((g) => [g.match(/<b>(.*?)<\/b>/)[1],
  g.split('<div class="tfield">').slice(1).map((f) => [f.match(/<code class="hint">(\w+)/)[1], f])]);
const keys = (el) => groups(el).map(([name, fields]) => [name, fields.map(([k]) => k)]);

test("groups come in the order sent, Other last, with the server's labels and help", () => {
  const { el } = page(SPEC);
  assert.deepEqual(keys(el), [["Zebras", ["z_wait_s", "z_bare"]], ["Apes", ["a_on", "a_kind", "zone_switch_secs"]], ["Other", ["loose"]]]);
  const field = Object.fromEntries(groups(el).flatMap(([, fields]) => fields));
  assert.match(field.z_wait_s, /Zebra wait \(s\)/);
  assert.match(field.z_wait_s, /how long a zebra <b>waits<\/b> Default 5\./);
  assert.match(field.zone_switch_secs, /Server's own name.*from the server Default 20\./);
});

test("a group may have any name", () => {
  assert.deepEqual(keys(page({ a: { ...SPEC.a_on, group: "constructor" }, b: { ...SPEC.a_on, group: "2" } }).el), [["constructor", ["a"]], ["2", ["b"]]]);
});

test("a setting with no label shows its key, and no help", () => {
  const field = Object.fromEntries(groups(page(SPEC).el).flatMap(([, fields]) => fields));
  for (const [key, def] of [["z_bare", 2], ["loose", 1]]) {
    assert.equal(field[key].split(key).length - 1, 2, "as the label and under the box");
    assert.match(field[key], new RegExp(`<span class="thelp">Default ${def}\\.`));
  }
});

test("the filter finds a key, a label and a help text, and leaves out a group with no match", () => {
  for (const [q, want] of [["Z_BARE", [["Zebras", ["z_bare"]]]], ["ape kind", [["Apes", ["a_kind"]]]], ["apes count", [["Apes", ["a_on"]]]], ["nothing like it", []]]) {
    assert.deepEqual(keys(page(SPEC, { _tfilter: q }).el), want, q);
  }
});

test("an older server's spec draws every setting under Other, and Apply sends the same", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });   // a toast takes itself away after a few seconds
  assert.deepEqual(keys(page(OLD).el), [["Other", Object.keys(SPEC)]]);
  const sends = async (spec) => {
    const { el, sent } = page(spec, { _tuning: { z_wait_s: 7, a_on: false, a_kind: "small", loose: 1 } });
    await el._saveTuning();
    return sent;
  };
  const sent = await sends(SPEC);
  assert.deepEqual(sent, [{ type: "sextant/tuning/set", settings: { z_wait_s: 7, a_on: false, a_kind: "small" }, reset: true, keep_maps: true }]);
  assert.deepEqual(await sends(OLD), sent);
});

test("Try a room setting lists the server's labels", () => {
  assert.match(text(page(SPEC).el._renderReplay()), /Server's own name/);
  assert.doesNotMatch(text(page(OLD).el._renderReplay()), /Room switch dwell/);
});
