// Floors in the order a reader expects for each place they are shown.
import { test } from "node:test";
import assert from "node:assert/strict";
import { sortFloors } from "../../custom_components/sextant/frontend/sextant-floors.js";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { planKey } from "../../custom_components/sextant/frontend/sextant-shapes.js";

const FLOORS = [
  { name: "Ground Floor", level: 0 },
  { name: "Second Floor", level: 1 },
  { name: "Basement", level: -1 },
];

test("a list reads top-down: the top floor first", () => {
  assert.deepEqual(sortFloors(FLOORS).map((f) => f.name), ["Second Floor", "Ground Floor", "Basement"]);
});

test("tabs read bottom-up, left to right, like the building from the side", () => {
  assert.deepEqual(sortFloors(FLOORS, true).map((f) => f.name), ["Basement", "Ground Floor", "Second Floor"]);
});

test("floors on the same level keep their file order either way", () => {
  const twins = [{ name: "A", level: 0 }, { name: "B", level: 0 }];
  assert.deepEqual(sortFloors(twins).map((f) => f.name), ["A", "B"]);
  assert.deepEqual(sortFloors(twins, true).map((f) => f.name), ["A", "B"]);
});

const source = readFileSync(new URL("../../custom_components/sextant/frontend/sextant-edit.js", import.meta.url), "utf8");
const Editor = runInNewContext(source.replace(/^import .*;$/gm, "") + "\nSextantEdit;", {
  LitElement: class {}, css: () => "", sharedStyles: "", widgetStyles: "", mapOverlayStyles: "",
  customElements: { get: () => true }, planKey,
  document: { querySelector: () => null },
  callWS: (host, hass, msg) => hass.callWS(msg), toast: () => {},
  CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
});

function editorWith(reply) {
  const editor = Object.create(Editor.prototype);
  editor.data = { layout: { floor: [{ name: "Ground", scale: 100 }] }, maps: ["Ground.png"] };
  editor.floor = "Ground";
  editor._draft = structuredClone(editor.data.layout);
  editor._dirty = false;
  editor._drawing = () => false;
  editor._pushFloor = () => {};
  editor.calls = [];
  editor.events = [];
  editor.hass = { callWS: async (msg) => { editor.calls.push(msg); return reply; } };
  editor.dispatchEvent = (e) => editor.events.push(e);
  return editor;
}

test("renaming selects the saved floor and refreshes the draft, map and undo history", async () => {
  const editor = editorWith({
    name: "Downstairs", changed: true, version: 3,
    layout: { floor: [{ name: "Downstairs", scale: 100, floor_id: "ha_ground" }] },
    maps: ["Downstairs.png", "Ground.png"],
  });
  editor._undo = ["old plan"];
  await editor._renameFloor(" Downstairs ");
  assert.equal(editor.calls.length, 1);
  assert.equal(editor.calls[0].floor, "Ground");
  assert.equal(editor.calls[0].name, "Downstairs");
  assert.equal(editor.calls[0].type, "sextant/floor/rename");
  assert.equal(editor.floor, "Downstairs");
  assert.equal(editor._floorObj().floor_id, "ha_ground");
  assert.equal(editor.data.maps[0], "Downstairs.png");
  assert.equal(editor._undo.length, 0);
  assert.equal(editor._dirty, false);
  assert.equal(editor._busy, false);
  assert.deepEqual(editor.events.map((e) => e.type), ["floor-changed", "layout-changed"]);
  assert.equal(editor.events[0].detail, "Downstairs");
});

test("a rename cannot discard unsaved edits or race another editor action", async () => {
  for (const blocked of ["dirty", "drawing", "busy", "same name"]) {
    const editor = editorWith({});
    editor._dirty = blocked === "dirty";
    editor._busy = blocked === "busy";
    editor._drawing = () => blocked === "drawing";
    await editor._renameFloor(blocked === "same name" ? " Ground " : "Downstairs");
    assert.equal(editor.calls.length, 0, blocked);
    assert.equal(editor.floor, "Ground", blocked);
  }
});

test("a rejected rename keeps the selected floor and editable draft", async () => {
  const editor = editorWith(null);
  const draft = editor._draft;
  await editor._renameFloor("Downstairs");
  assert.equal(editor.floor, "Ground");
  assert.equal(editor._draft, draft);
  assert.equal(editor._busy, false);
  assert.equal(editor.events.length, 0);
});

test("edits made while the rename is saving are kept under the new floor name", async () => {
  let finish;
  const editor = editorWith(new Promise((resolve) => { finish = resolve; }));
  const pending = editor._renameFloor("Downstairs");
  editor._draft.floor[0].scale = 120;
  editor._dirty = true;
  finish({ name: "Downstairs", changed: true, layout: { floor: [{ name: "Downstairs", scale: 100 }] }, maps: [] });
  await pending;
  assert.equal(editor._floorObj().name, "Downstairs");
  assert.equal(editor._floorObj().scale, 120);
  assert.equal(editor.data.layout.floor[0].scale, 100);
  assert.equal(editor._dirty, true);
  assert.equal(editor._base, planKey(editor.data.layout));
});

test("the unchanged floor name does not prevent an idle editor from refreshing", () => {
  const editor = editorWith(null);
  editor._tool = "select";
  editor._redo = [];
  let name = "Ground";
  editor.renderRoot = { querySelectorAll: () => [{ name: "floor_name", value: name }] };
  assert.equal(editor.atRest, true);
  name = "Downstairs";
  assert.equal(editor.atRest, false);
});
