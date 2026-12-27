// The Wi-Fi pieces of the pages: the signal map over Live's plan, the dashed line to the access point, the access
// points' names in Live and in the editor, the Proxies page's room table and the People card's row.
// Run: node --test tests/frontend/*.test.mjs
import "./fixtures/fake-dom.js";
import { test, beforeEach, mock } from "node:test";
import assert from "node:assert/strict";

const root = "../../custom_components/sextant/frontend/";
globalThis.OffscreenCanvas = class { constructor(w, h) { Object.assign(this, { width: w, height: h }); } getContext() { return null; } };
const { slot } = await import(root + "sextant-addons.js");
const { buildWifiRaster } = await import(root + "sextant-overlay-wifi.js");
const { wifiPills } = await import(root + "sextant-person-wifi.js");
await import(root + "sextant-section-wifi.js");
await import(root + "sextant-layer-wifi.js");

const html = (strings, ...values) => ({ strings, values });
const nothing = Symbol("nothing");
const lit = { html, nothing };
const said = (t) => (Array.isArray(t) ? t.map(said).join(" ") : t?.strings ? t.strings.map((s, i) => s + (i < t.values.length ? said(t.values[i]) : "")).join("")
  : typeof t === "string" || typeof t === "number" ? String(t) : t?.label ? `[${t.label}]` : "").replace(/\s+/g, " ");
const find = (t, label) => (Array.isArray(t) ? t.map((v) => find(v, label)).find(Boolean) : t?.strings ? find(t.values, label) : t?.label === label ? t : undefined);
const clicks = (t) => (Array.isArray(t) ? t.flatMap(clicks) : t?.strings ? t.values.flatMap(clicks) : typeof t === "function" ? [t] : []);
const settle = () => new Promise((r) => setImmediate(r));
const reg = (kind, id) => slot(kind).find((r) => r.id === id);

const CELLS = [{ x: 100, y: 100, size: 100, dbm: -50, ap: "aa" }, { x: 300, y: 100, size: 100, dbm: -75, ap: "bb" }];
const ANSWER = { cells: CELLS, aps: { aa: "Hall", bb: "Attic" }, bands: ["2.4", "5"], field: { models: { 5: { rms: 6.2 } }, grid: null } };

beforeEach(() => { delete globalThis.sextantAddons; });

test("the raster keeps each measured square's level and access point, and nothing far from any", () => {
  const r = buildWifiRaster({ cells: CELLS, mode: "measured", colours: {} });
  const at = (x, y) => Math.round((y - r.y0) / r.t) * r.W + Math.round((x - r.x0) / r.t);
  assert.equal(r.estimated, false);
  assert.deepEqual([Math.round(r.dbm[at(150, 150)]), r.aps[r.ap[at(150, 150)]]], [-50, "aa"]);
  assert.deepEqual([Math.round(r.dbm[at(350, 150)]), r.aps[r.ap[at(350, 150)]]], [-75, "bb"]);
  assert.ok(Number.isNaN(r.dbm[0]));
  assert.equal(buildWifiRaster({ cells: [], mode: "measured" }), null);
});

test("the estimated raster is the strongest access point at each point of the field", () => {
  const field = { x0: 0, y0: 0, step: 50, w: 2, h: 2, aps: ["aa|5", "bb|5"], values: { "aa|5": [-40, -80, -40, -80], "bb|5": [-70, -50, -70, -50] }, conf: [100, 0, 100, 0] };
  const r = buildWifiRaster({ cells: [], field, mode: "estimated" });
  assert.deepEqual([r.estimated, r.W, r.H], [true, 6, 6]);
  assert.deepEqual([r.dbm[0], r.ap[0], r.conf[0]], [-40, 0, 1]);
  assert.deepEqual([r.dbm[5], r.ap[5], r.conf[5]], [-50, 1, 0]);
});

/** The signal map as Live makes it, with the server's answers in the test's hands. */
function overlay(options = {}) {
  const asked = [], replies = [], out = { asked, options: { wifi_heat: true, ...options }, drawn: 0, refreshed: 0 };
  const host = {
    hass: {}, get options() { return out.options; },
    callWS: (m) => { asked.push(m); return new Promise((r) => replies.push(r)); },
    setOption: (k, v) => { out.options = { ...out.options, [k]: v }; },
    refresh: () => { out.refreshed++; }, redraw: () => { out.drawn++; },
  };
  const made = reg("liveOverlays", "wifi_heat").create({ lit, ui: { uiSegmented: (o) => o }, host });
  out.made = made;
  out.show = (over = {}) => made.update({ data: {}, name: "Up", floor: { name: "Up", scale: 100 }, options: out.options, ...over });
  out.reply = async (v, i = replies.length - 1) => { replies[i](v); await settle(); };
  out.canvas = () => {
    const labels = [];
    const ctx = new Proxy({}, { get: (t, k) => t[k] ?? (() => {}), set: (t, k, v) => { t[k] = v; return true; } });
    made.draw(ctx, { k: 1, dark: false, options: out.options, clipRooms() {}, label: (text, x, y, o) => labels.push([text, x, y, o]) });
    return labels;
  };
  return out;
}

test("the signal map is for administrators and has its switch", () => {
  const r = reg("liveOverlays", "wifi_heat");
  assert.equal(r.admin, true);
  assert.deepEqual([r.toggle.option, r.toggle.label, r.toggle.icon], ["wifi_heat", "Signal", "mdi:wifi-strength-3"]);
});

test("it asks again only when the floor, its scale or the band moved, and keeps the old map until the answer", async () => {
  const o = overlay();
  o.show();
  assert.deepEqual(o.asked, [{ type: "sextant/wifi/heat", floor: "Up", field: true }]);
  assert.equal(o.made.render(), nothing);
  await o.reply(ANSWER);
  assert.match(said(o.made.render()), /2 measured squares on this floor/);
  o.options = { ...o.options, labels: false };
  o.show();
  assert.equal(o.asked.length, 1);
  o.options = { ...o.options, wifi_heat_band: "5" };
  o.show();
  assert.deepEqual(o.asked[1], { type: "sextant/wifi/heat", floor: "Up", field: true, band: "5" });
  assert.match(said(o.made.render()), /2 measured squares/, "the old one stays until then");
  o.show({ floor: { name: "Up", scale: 50 } });
  assert.equal(o.asked.length, 3);
  o.made.stop();
});

test("an answer for a floor or band left meanwhile, or after the switch went off, is dropped", async () => {
  const o = overlay();
  o.show();
  o.show({ name: "Down", floor: { name: "Down", scale: 100 } });
  await o.reply(ANSWER, 0);
  assert.equal(o.made.render(), nothing);
  await o.reply({ ...ANSWER, cells: CELLS.slice(0, 1) }, 1);
  assert.match(said(o.made.render()), /1 measured square on/);
  const before = o.refreshed;
  o.show();
  o.made.stop();
  await o.reply(ANSWER);
  assert.equal(o.refreshed, before);
});

test("only the answer to the latest question counts, whatever order they come in", async () => {
  const o = overlay(), one = { ...ANSWER, cells: CELLS.slice(0, 1) };
  o.show();
  o.show({ floor: { name: "Up", scale: 50 } });
  await o.reply(ANSWER, 1);
  await o.reply(one, 0);
  assert.match(said(o.made.render()), /2 measured squares/, "the one asked at the old scale is dropped");
  o.show({ name: "Down" });
  o.show();
  await o.reply(one, 2);
  await o.reply(null, 2);
  assert.match(said(o.made.render()), /2 measured squares/);
  o.options = { ...o.options, wifi_heat_band: "5" };
  o.show();
  o.options = { ...o.options, wifi_heat_band: null };
  o.show();
  await o.reply(one, 4);
  assert.match(said(o.made.render()), /2 measured squares/, "asked for another band");
  await o.reply(one, 5);
  assert.match(said(o.made.render()), /1 measured square on/);
  o.made.stop();
});

test("it asks each minute until it is stopped", () => {
  mock.timers.enable({ apis: ["setInterval"] });
  try {
    const o = overlay();
    o.show();
    mock.timers.tick(60000);
    assert.equal(o.asked.length, 2);
    o.made.stop();
    mock.timers.tick(180000);
    assert.equal(o.asked.length, 2);
  } finally { mock.timers.reset(); }
});

test("the point under the pointer is read out, also from the next answer, and in the view's own words", async () => {
  const o = overlay({ wifi_heat_mode: "measured" });
  o.show();
  await o.reply(ANSWER);
  assert.deepEqual(o.canvas(), []);
  o.made.point({ x: 150, y: 150 });
  const [[words, x, y, how]] = o.canvas();
  assert.deepEqual([words, x, y], ["-50 dBm measured · mostly Hall", 150, 136]);
  assert.deepEqual(how, { px: 10, alpha: 0.95, prio: "focus" });
  o.options = { ...o.options, wifi_heat_mode: "ap" };
  o.show();
  assert.equal(o.canvas()[0][0], "Hall · -50 dBm measured");
  assert.match(said(o.made.render()), /Hall/);
  o.made.point(null);
  assert.deepEqual(o.canvas(), []);
  o.made.stop();
});

test("the legend's buttons set the view and the band", async () => {
  const o = overlay();
  o.show();
  await o.reply(ANSWER);
  const legend = o.made.render();
  assert.match(said(legend), /No estimate: place the access points on the plan/);
  assert.match(said(legend), /select a FRITZ! Mesh node sensor/);
  assert.match(said(legend), /-80.*-50 dBm/);
  find(legend, "Wi-Fi signal map").onChange("ap");
  find(legend, "Band").onChange("2.4");
  assert.deepEqual([o.options.wifi_heat_mode, o.options.wifi_heat_band], ["ap", "2.4"]);
  find(legend, "Band").onChange("all");
  assert.equal(o.options.wifi_heat_band, null);
  o.made.stop();
});

const WATCHED = {
  layout: { floor: [{ name: "Up", access_points: [{ mac: "aa", name: "old", cords: { x: 5, y: 6 } }] }], thing_classes: { ph: "phone", wa: "watch", cat: "cat" }, thing_owners: { ph: "person.a", wa: "person.a", cat: "person.a" } },
  access_points: [{ mac: "aa", name: "Hall" }],
  wifi: { assigned: { "person.a": [{ entity: "device_tracker.w" }, { entity: "device_tracker.p" }] }, candidates: { "device_tracker.w": { name: "A's Watch", home: true, ap: "aa" }, "device_tracker.p": { name: "A's phone", home: true, ap: "aa" } } },
};

test("the line goes to the access point the selected phone or watch is on now, on this floor", () => {
  const line = reg("layers", "wifi_link");
  assert.equal(line.place, "lines");
  const ask = (over) => line.live({ data: WATCHED, floor: "Up", selected: "ph", positions: {}, scrubbed: false, ...over });
  assert.deepEqual(ask(), { ent: "ph", x: 5, y: 6, name: "Hall" });
  assert.deepEqual(ask({ selected: "wa" }), { ent: "wa", x: 5, y: 6, name: "Hall" });
  for (const over of [{ selected: "cat" }, { selected: null }, { floor: "Down" }, { scrubbed: true }, { data: null }]) assert.equal(ask(over), null);
  assert.deepEqual(ask({ positions: { wifi_aps: { "device_tracker.p": "aa" } } })?.ent, "ph");
  assert.equal(ask({ positions: { wifi_aps: { "device_tracker.w": "aa" } } }), null, "the live answer wins over the page's snapshot");
});

test("the selected FRITZ! Mesh sensor supplies a thing's current AP link", () => {
  const line = reg("layers", "wifi_link");
  const entity = "sensor.phone_mesh_node";
  const data = {
    layout: {
      floor: [{ name: "Up", access_points: [{ mac: "aa", name: "old", cords: { x: 5, y: 6 } }] }],
      thing_mesh_node_entity: { ph: entity },
    },
    access_points: [{ mac: "aa", name: "Hall FRITZ!Box" }],
  };
  const ask = (positions) => line.live({ data, floor: "Up", selected: "ph", positions, scrubbed: false });
  assert.deepEqual(ask({ wifi_aps: { [entity]: "aa" } }), { ent: "ph", x: 5, y: 6, name: "Hall FRITZ!Box" });
  assert.equal(ask({ wifi_aps: {} }), null);
});

test("Live gives the access point layer the controller's list by MAC, or null without one", () => {
  const { live } = reg("layers", "access_points");
  assert.deepEqual(live({ data: WATCHED }), { aa: { mac: "aa", name: "Hall" } });
  assert.equal(live({ data: {} }), null);
  assert.equal(live({ data: null }), null);
});

test("the Wi-Fi tool gives the editor's map the same list, at its start and when it changes", async () => {
  await import(root + "sextant-tool-wifi.js");
  const given = [], editor = { data: { access_points: [{ mac: "aa" }] }, map: { setLayerData: (...a) => given.push(a) }, refresh() {} };
  const tool = reg("tools", "ap").create({ lit, ui: {}, editor });
  tool.start();
  editor.data = {};
  tool.update();
  assert.deepEqual(given, [["access_points", { aa: { mac: "aa" } }], ["access_points", null]]);
});

test("the Proxies page's room table loads quietly, and starts over only once confirmed", async () => {
  const asked = [], toasts = [];
  let answer = { rooms: [{ room: "Den", floor: "Up", dbm: -58, worst: -71, ap: "aa", cells: 4 }], aps: { aa: "Hall" }, samples: 12, bias: { Phone: 2 } }, sure = false;
  const host = { hass: { callWS: async (m) => { asked.push(m.type); if (!answer) throw new Error("no"); return answer; } }, callWS: async (m) => { asked.push(m.type); return {}; }, refresh() {} };
  const ui = { fmtNum: (v, d) => v.toFixed(d), uiButton: (o) => o, confirmAsync: async () => sure, toast: (h, m) => toasts.push(m) };
  const r = reg("proxySections", "wifi_rooms");
  assert.equal(r.admin, true);
  const section = r.create({ lit, ui, host });
  assert.equal(section.render(), nothing);
  await section.load();
  const words = said(section.render());
  for (const w of [/Wi-Fi signal by room/, /Den/, /pill ok/, /-58 dBm/, /-71 dBm/, /Hall/, /12 samples so far/, /Phone \+2\.0 dB/]) assert.match(words, w);
  await find(section.render(), "Start over").onClick();
  assert.deepEqual(asked, ["sextant/wifi/heat"]);
  sure = true;
  await find(section.render(), "Start over").onClick();
  assert.deepEqual(asked, ["sextant/wifi/heat", "sextant/wifi/heat/clear", "sextant/wifi/heat"]);
  assert.deepEqual(toasts, ["Wi-Fi signal map cleared"]);
  answer = null;
  await section.load();
  assert.equal(section.render(), nothing, "a refused one shows nothing");
});

test("a room table that was stopped asks nothing more and drops what was on its way, until it is loaded again", async () => {
  const asked = [], waits = [];
  const wait = (m) => { asked.push(m.type ?? m); return new Promise((r) => waits.push(r)); };
  let drawn = 0;
  const host = { hass: { callWS: wait }, callWS: wait, refresh: () => { drawn++; } };
  const ui = { fmtNum: (v, d) => v.toFixed(d), uiButton: (o) => o, confirmAsync: () => wait("confirm"), toast() {} };
  const section = reg("proxySections", "wifi_rooms").create({ lit, ui, host }), answer = { rooms: [], samples: 3 };
  const next = async (v) => { waits.shift()(v); await settle(); };
  section.load();
  section.stop();
  await next(answer);
  assert.deepEqual([section.render(), drawn], [nothing, 0]);
  section.load();
  await next(answer);
  assert.match(said(section.render()), /3 samples/);
  const over = () => find(section.render(), "Start over").onClick();
  over();
  section.stop();
  await next(true);
  assert.equal(asked.at(-1), "confirm", "confirmed after the page had gone");
  section.load();
  await next(answer);
  over();
  await next(true);
  section.stop();
  await next({});
  assert.equal(asked.at(-1), "sextant/wifi/heat/clear", "not asked again once stopped");
});

test("the People card's Wi-Fi row shows the matches, and picks, keeps and removes them", async () => {
  const sent = [], toasts = [];
  let changed = 0;
  const data = { layout: { person_wifi: { "person.b": ["device_tracker.tv"] } }, wifi: { assigned: { "person.a": [{ entity: "device_tracker.p", how: "name" }] }, candidates: { "device_tracker.p": { name: "Phone" }, "device_tracker.tv": { name: "TV" }, "device_tracker.x": { name: "Tablet", ssid: "Home", home: true, ap: "aa" } }, aps: { aa: { room: "Hall" } } } };
  const host = { data, hass: { states: {} }, callWS: async (m) => { sent.push(m); return {}; }, layoutChanged: () => { changed++; } };
  const ui = { uiSelect: (o) => o, toast: (h, m) => toasts.push(m) };
  const row = (over) => reg("personSections", "wifi").render({ lit, ui, host, person: "person.a", name: "A", pet: false, expert: false, ...over });
  assert.equal(reg("personSections", "wifi").admin, false);
  assert.equal(row({ pet: true }), nothing);
  assert.match(said(row()), /Wi-Fi keeps them home.*Matched by its name.*Phone.*by name/);
  const pick = find(row(), "Add another");
  assert.deepEqual(pick.options.map((o) => o.label), ["…", "Tablet (x) · Home · on Hall"], "not the one given to someone else");
  await pick.onChange("device_tracker.x");
  const [keep, remove] = clicks(row());
  await keep();
  await remove();
  const set = { type: "sextant/person/wifi/set", person: "person.a" };
  assert.deepEqual(sent, [{ ...set, trackers: ["device_tracker.x"] }, { ...set, trackers: ["device_tracker.p"] }, { ...set, trackers: [], ignore: ["device_tracker.p"] }]);
  assert.equal(changed, 3);
  assert.deepEqual(toasts.map((t) => t.split(";")[0]), ["Saved", "Saved", "Removed"]);
  host.data = {};
  assert.equal(row(), nothing);
});

test("Wi-Fi pills: hand picks come from the plan, and a removed or re-picked match is gone at once", () => {
  const wifi = { assigned: { "person.a": [{ entity: "device_tracker.mac", how: "name" }, { entity: "device_tracker.watch", how: "co-location" }, { entity: "device_tracker.old", how: "manual" }] } };
  const layout = { person_wifi: { "person.a": ["device_tracker.phone"], "person.b": ["device_tracker.watch"] }, wifi_ignored: ["device_tracker.mac"] };
  assert.deepEqual(wifiPills(layout, wifi, "person.a").map((w) => [w.entity, w.how]), [["device_tracker.phone", "manual"]]);
  assert.deepEqual(wifiPills({}, wifi, "person.a").map((w) => w.entity), ["device_tracker.mac", "device_tracker.watch"]);
  assert.deepEqual(wifiPills(undefined, undefined, "person.a"), []);
  // An old plan's single tracker as a string is still shown as the pick.
  assert.deepEqual(wifiPills({ person_wifi: { "person.a": "device_tracker.old" } }, wifi, "person.a").map((w) => [w.entity, w.how])[0], ["device_tracker.old", "manual"]);
});
