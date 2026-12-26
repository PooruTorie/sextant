// What add-ons put on Live and on the where card: badges on a thing's picture and rows in its details.
// The elements are built as they are and render() is read as text; nothing is committed to a DOM.
// Run: node --test tests/frontend/*.test.mjs
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";

const stub = new Proxy(function () {}, { get: (_, k) => (k === Symbol.toPrimitive ? () => "" : stub), apply: () => stub });
globalThis.HTMLElement = class {
  style = { getPropertyValue: () => "", setProperty() {}, removeProperty() {} };
  attachShadow() { return { appendChild() {} }; }
  dispatchEvent() {}
  setAttribute() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 800 }; }
};
const elements = new Map();
globalThis.customElements = { get: (n) => elements.get(n), define: (n, c) => elements.set(n, c), whenDefined: () => new Promise(() => {}) };
const events = new EventTarget();
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
globalThis.window = Object.assign(globalThis.window ?? {}, {
  customCards: [],
  addEventListener: (...a) => events.addEventListener(...a), removeEventListener: (...a) => events.removeEventListener(...a),
});
globalThis.document = {
  createTreeWalker: () => ({}), createComment: () => ({}), createElement: () => stub,
  addEventListener() {}, removeEventListener() {}, head: stub, body: stub,
};
const timer = globalThis.setTimeout;   // a toast's few seconds do not hold up the end of the run
globalThis.setTimeout = (fn, ms, ...rest) => { const t = timer(fn, ms, ...rest); return ms >= 1000 ? t.unref() : t; };
const FRONTEND = "../../custom_components/sextant/frontend/";
const { nothing } = await import(`${FRONTEND}lit.js`);
await import(`${FRONTEND}sextant-panel.js`);
await import(`${FRONTEND}sextant-where-card.js`);

const warnings = [];
console.warn = (...a) => warnings.push(a.join(" "));
afterEach(() => { delete globalThis.sextantAddons; warnings.length = 0; });
const register = (kind, ...r) => { (globalThis.sextantAddons ||= { interface: 1, pictures: [] })[kind] = r; };

/** A template as the text it would put on the page. */
function text(t) {
  if (t === nothing || t == null || typeof t === "function" || typeof t === "boolean") return "";
  if (Array.isArray(t)) return t.map(text).join("");
  if (t.strings?.[0].startsWith("<sextant-addon-box")) return text(t.values[0].value);   // an add-on's, in its box
  if (t.strings) return t.strings.reduce((out, s, i) => out + s + (i < t.values.length ? text(t.values[i]) : ""), "");
  return typeof t === "object" ? "" : String(t);
}
const flat = (t) => text(t).replace(/\s+/g, " ").replace(/> </g, "><");

const hass = (over = {}) => ({ states: {}, areas: {}, user: { is_admin: true }, config: { unit_system: { length: "m" } }, ...over });
function live({ row = {}, states = {}, layout = {}, selected = null, admin = true } = {}) {
  const el = new (elements.get("sextant-live"))();
  el.performUpdate = () => {};
  el.hass = hass({ states, user: { is_admin: admin } });
  el.data = { layout, floor: [] };
  el.floor = "Ground";
  el._selected = selected;
  el.positions = { positions: [{ ent: "phone", zone: "Office", floor: "Ground", updated: Date.now() / 1000, ...row }] };
  return el;
}
const rowOf = (el) => flat(el._renderRow(el.positions.positions[0]));
const battery = (v) => ({ "sensor.phone_sextant_battery": { state: String(v) } });

test("a thing's selected mesh-node sensor draws its current placed AP link", () => {
  const entity = "sensor.phone_mesh_node", mac = "aa:bb:cc:00:01:01";
  const el = live({ layout: { thing_mesh_node_entity: { phone: entity } }, selected: "phone" });
  el.positions.wifi_aps = { [entity]: mac };
  el.data.access_points = [{ mac, name: "Hall FRITZ!Box" }];
  el._floorObj = () => ({ access_points: [{ mac, cords: { x: 12, y: 34 } }] });
  let link;
  el._map = { setFocusWifi: (value) => { link = value; } };
  el._pushFocusWifi();
  assert.deepEqual(link, { ent: "phone", x: 12, y: 34, name: "Hall FRITZ!Box" });
});

test("the battery badge comes out the same", () => {
  const low = rowOf(live({ states: battery(8) }));
  assert.match(low, /<span class="avslot" title=>.*<ha-icon class="batterybadge crit" icon=mdi:battery-alert-variant-outline title=Battery 8% - replace it soon; a dead tag reads exactly like one that has left><\/ha-icon><\/span><span class="name">/);
  assert.match(rowOf(live({ states: battery(19) })), /<ha-icon class="batterybadge " icon=mdi:battery-low title=Battery 19%><\/ha-icon><\/span>/);
  assert.doesNotMatch(rowOf(live({ states: battery(80) })), /avslot|batterybadge/);
  const pet = rowOf(live({ layout: { thing_classes: { phone: "cat" } } }));
  assert.match(pet, /<ha-icon class="batterybadge pet none" icon=\S+ title=No battery reading><\/ha-icon>/);
});

test("badges combine in order, after the state badge, and are handed a thing they cannot change", () => {
  const seen = [];
  register("liveBadges",
    { id: "b", order: 200, render: () => "[late]" },
    { id: "a", order: 1, render: ({ lit, ui, thing, hass, data }) => { seen.push({ lit, ui, thing, hass, data }); return lit.html`[early ${thing.ent}]`; } });
  const el = live({ states: battery(8), row: { away: true, floors: { Ground: 1 } } });
  assert.match(rowOf(el), /ghostbadge.*\[early phone\]<ha-icon class="batterybadge crit".*\[late\]<\/span>/);
  const [{ lit, ui, thing, data }] = seen;
  assert.equal(typeof lit.html, "function");
  assert.equal(typeof ui.fmtLen, "function");
  assert.equal(data, el.data);
  assert.notEqual(thing, el.positions.positions[0]);
  assert.ok(Object.isFrozen(thing));
  assert.notEqual(thing.floors, el.positions.positions[0].floors);
});

test("a badge that throws leaves the row and the other badges", async () => {
  register("liveBadges",
    { id: "bad", order: 1, render: () => { throw new Error("boom"); } },
    { id: "later", order: 2, render: async () => { throw new Error("later"); } },
    { id: "good", order: 3, render: () => "[good]" });
  const row = rowOf(live({ states: battery(8) }));
  assert.match(row, /\[good\]<ha-icon class="batterybadge crit".*<span class="name">/);
  assert.doesNotMatch(row, /object Promise/);
  await new Promise((r) => setTimeout(r));
  assert.equal(warnings.length, 2);
});

test("an admin-only badge or detail is not drawn for others", () => {
  register("liveBadges", { id: "x", admin: true, render: () => "[admin]" });
  register("liveDetails", { id: "y", admin: true, rows: () => [{ label: "Secret", value: 1 }] });
  assert.match(flat(live({ selected: "phone" }).render()), /\[admin\].*<dt>Secret<\/dt>/);
  assert.doesNotMatch(flat(live({ selected: "phone", admin: false }).render()), /\[admin\]|Secret/);
});

const PLACED = /<dt>Floor<\/dt><dd>Ground<\/dd><dt>Placed from<\/dt><dd>its own map <span class="muted small">\(docked; the map fits this floor to 0\.\d+ m\)<\/span><\/dd>/;

test("Placed from sits in the same place for a robot and is absent for others", () => {
  const robot = flat(live({ selected: "phone", row: { robot: "vacuum.r", rms_m: 0.2 }, states: { "vacuum.r": { state: "docked" } } }).render());
  assert.match(robot, PLACED);
  assert.doesNotMatch(robot, /<dt>Proxies<\/dt>/);
  const phone = flat(live({ selected: "phone" }).render());
  assert.match(phone, /<dt>Floor<\/dt><dd>Ground<\/dd><dt>Proxies<\/dt><dd>0 in the solve/);
  assert.doesNotMatch(phone, /Placed from/);
});

test("detail rows combine in order, and a broken registration is left out of them", async () => {
  register("liveDetails",
    { id: "two", order: 200, rows: () => [{ label: "Two", value: "2" }] },
    { id: "throws", order: 1, rows: () => { throw new Error("boom"); } },
    { id: "shape", order: 2, rows: () => [null, { get label() { throw new Error("x"); } }] },
    { id: "no", order: 3, applies: () => false, rows: () => [{ label: "No", value: "" }] },
    { id: "async", order: 5, rows: async () => { throw new Error("later"); } },
    { id: "one", order: 4, applies: (thing) => thing.ent === "phone", rows: () => [{ label: "One", value: "1" }] });
  const got = flat(live({ selected: "phone" }).render());
  assert.match(got, /<dd>Ground<\/dd><dt>One<\/dt><dd>1<\/dd><dt>Two<\/dt><dd>2<\/dd><dt>Proxies<\/dt>/);
  assert.doesNotMatch(got, /<dt>No<\/dt>/);
  await new Promise((r) => setTimeout(r));
  assert.ok(warnings.some((w) => w.includes("async: rows")));
});

test("Live redraws when an add-on arrives late, and stops listening when it goes", () => {
  const el = live();
  el._setup = () => {};
  let asked = 0;
  el.connectedCallback();
  el.requestUpdate = () => { asked++; };
  events.dispatchEvent(new Event("sextant-addons"));
  assert.equal(asked, 1);
  el.disconnectedCallback();
  events.dispatchEvent(new Event("sextant-addons"));
  assert.equal(asked, 1);
});

let asks = [];
function card(layout, { admin = true } = {}) {
  const el = new (elements.get("sextant-where-card"))();
  el.performUpdate = () => {};
  el.setConfig({ layout, entities: ["sensor.fry_sextant_pet_location"] });
  Object.defineProperty(el, "renderRoot", { value: { querySelectorAll: () => [], querySelector: () => null }, configurable: true });
  el.hass = hass({
    user: { is_admin: admin },
    states: { "sensor.fry_sextant_pet_location": { state: "Office", attributes: { room: "Office" }, last_changed: new Date().toISOString() } },
    connection: { sendMessagePromise: (m) => { asks.push(m); return Promise.resolve(); } },
  });
  el._fetchDays = () => {};
  return el;
}
const LAYOUTS = ["tiles", "rooms", "strip", "rings", "pets", "glance", "faces"];
const badge = { id: "c", entities: () => ["sensor.fry_extra", 5], render: ({ row }) => `[${row.name}]` };

test("a card badge is drawn over the picture in every layout, and the markup is unchanged with none", () => {
  for (const layout of LAYOUTS) {
    const bare = flat(card(layout).render());
    assert.doesNotMatch(bare, /class="cb"/, layout);
    register("cardBadges", { id: "quiet", render: () => nothing });
    assert.equal(flat(card(layout).render()), bare, layout);
    register("cardBadges", badge);
    assert.match(flat(card(layout).render()), /<span class="cb">\[Fry\]<\/span>/, layout);
    delete globalThis.sextantAddons;
  }
});

test("the card asks for a badge's entities", () => {
  asks = [];
  register("cardBadges", badge, { id: "bad", entities: () => { throw new Error("boom"); }, render: () => { throw new Error("boom"); } },
    { id: "admins", admin: true, entities: () => ["sensor.admins"], render: () => "[admins]" });
  const el = card("tiles", { admin: false });
  el.updated(new Map());
  assert.deepEqual(asks, [{ type: "strimmer/want", entity_ids: ["sensor.fry_extra"] }]);
  assert.match(flat(el.render()), /<span class="cb">\[Fry\]<\/span>/);
});

test("the card redraws when an add-on arrives late", () => {
  asks = [];
  const el = card("tiles");
  let asked = 0;
  el.connectedCallback();
  el.requestUpdate = () => { asked++; };
  el.updated(new Map());
  register("cardBadges", badge);
  events.dispatchEvent(new Event("sextant-addons"));
  assert.equal(asked, 1);
  el.updated(new Map());
  assert.match(flat(el.render()), /\[Fry\]/);
  assert.equal(asks.length, 1);
  el.disconnectedCallback();
});

test("the row is copied once, however many badges a thing or a card picture has", () => {
  const things = [], cards = [];
  const take = (to, key) => ({ render: (ctx) => (to.push(ctx[key]), "x") });
  register("liveBadges", { id: "a", ...take(things, "thing") }, { id: "b", ...take(things, "thing") });
  globalThis.sextantAddons.cardBadges = [{ id: "a", ...take(cards, "row") }, { id: "b", ...take(cards, "row") }];
  rowOf(live());
  new (elements.get("sextant-where-card"))()._badges({ id: "sensor.meg" });
  assert.equal(things[0], things[1]);
  assert.equal(cards[0], cards[1]);
});

test("Live's map follows a change of admin at once", () => {
  const el = live();
  let drawn = 0;
  el._map = { isAdmin: true, invalidate: () => drawn++, setAreas() {}, setOverlays() {}, setLayerData() {} };
  const old = el.hass;
  el.hass = hass({ user: { is_admin: false }, areas: old.areas });
  el.updated(new Map([["hass", old]]));
  assert.deepEqual([el._map.isAdmin, drawn], [false, 1]);
  el.updated(new Map([["hass", old]]));
  assert.equal(drawn, 1);
});

await import(`${FRONTEND}sextant-map-card.js`);
function mapCard({ admin }) {
  const el = new (elements.get("sextant-map-card"))();
  el.performUpdate = () => {};
  el.hass = hass({ user: { is_admin: admin } });
  Object.assign(el, { _config: {}, _data: {}, _unsub: Promise.resolve(() => {}) });
  return el;
}

test("the map card's map follows a change of admin at once", () => {
  const el = mapCard({ admin: true });
  let drawn = 0;
  el._map = { isAdmin: true, invalidate: () => drawn++, setAreas() {} };
  const old = el.hass;
  el.hass = hass({ user: { is_admin: false }, areas: old.areas });
  el.updated(new Map([["hass", old]]));
  assert.deepEqual([el._map.isAdmin, drawn], [false, 1]);
});

test("an answer that comes after the map card was removed builds no map", () => {
  const el = mapCard({ admin: true });
  let asked = 0;
  Object.defineProperty(el, "renderRoot", { value: { querySelector: () => { asked++; return null; } }, configurable: true });
  el.isConnected = false;
  el.updated(new Map([["_data", null]]));
  assert.equal(asked, 0);
});

test("with no card badge no row is copied, and each list is looked up once per render", () => {
  const badges = () => new (elements.get("sextant-where-card"))()._badges({ id: "sensor.meg", f() {} });   // a function cannot be copied
  assert.doesNotThrow(badges);
  let asked = 0;
  const count = { id: "n", get admin() { return false; }, render: () => nothing };
  register("cardBadges", count);
  const el = card("tiles");
  el._cardBadges = ((inner) => () => (asked++, inner.call(el)))(el._cardBadges);
  el.hass = { ...el.hass, states: { ...el.hass.states, "sensor.meg_sextant_pet_location": el.hass.states["sensor.fry_sextant_pet_location"] } };
  el.setConfig({ layout: "tiles", entities: ["sensor.fry_sextant_pet_location", "sensor.meg_sextant_pet_location"] });
  flat(el.render());
  assert.equal(asked, 1);
  const panel = live();
  panel.positions.positions.push({ ...panel.positions.positions[0], ent: "tag" });
  let looked = 0;
  panel._slot = ((inner) => (kind) => (kind === "liveBadges" && looked++, inner.call(panel, kind)))(panel._slot);
  flat(panel.render());
  assert.equal(looked, 1);
});

const OWN = { icon: "mdi:own", label: "Own", tip: "own tip", prompt: "own prompt", title: "own title", marking: "own marking", where: "own where?", ring: "own ring", place: "own place" };
const settle = () => new Promise((r) => setTimeout(r));
/** Live with one thing selected, what it sends and whether it said the layout changed. */
function marking(over, answer) {
  const el = live({ selected: "phone", ...over }), seen = { sent: [], changed: 0 };
  el.hass.callWS = async (m) => { seen.sent.push(m); if (answer instanceof Error) throw answer; return answer; };
  el.dispatchEvent = (e) => { if (e.type === "layout-changed") seen.changed += 1; };
  el._loadMarks = () => {};
  Object.defineProperty(el, "renderRoot", { value: { querySelector: () => stub } });
  return { el, seen };
}

test("a robot's dock is marked from the plan and from the phone's ring", async () => {
  const fit = { fit: { pairs: [1, 2, 3], rms_m: 0.123 } };
  const { el, seen } = marking({ row: { robot: "vacuum.r" } }, fit);
  assert.match(flat(el._renderQuick(el.positions.positions[0])), /title=Tap where Phone's dock is .*icon=mdi:home-import-outline><\/ha-icon><span>Dock<\/span>/);
  el._marking = true;
  assert.match(flat(el._renderMarkingPrompt("phone")), /Tap where Phone's dock is on the Ground plan \(the robot need not be on it\)\./);
  assert.equal(el._placeMark({ x: 3, y: 4 }), true);
  await settle();
  const dock = { type: "sextant/robot/dock", vacuum: "vacuum.r", floor: "Ground", x: 3, y: 4 };
  assert.deepEqual([seen.sent, seen.changed], [[dock], 1]);

  el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
  el._endPin = () => { el._pin = null; };
  el._pin = { step: "where", ent: "phone" };
  assert.match(flat(el._renderPinWhere()), /Where is Phone's dock\?.*ring is on the dock<.*icon=mdi:home-import-outline><\/ha-icon>Mark Phone's dock here</);
  await el._pinPlace();
  assert.deepEqual([seen.sent.at(-1), seen.changed, el._pin], [dock, 2, null]);
});

test("a dock that could not be marked leaves the wizard where it was", async () => {
  const { el, seen } = marking({ row: { robot: "vacuum.r" } }, new Error("no"));
  el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
  const pin = el._pin = { step: "where", ent: "phone" };
  await el._pinPlace();
  assert.deepEqual([seen.sent.length, seen.changed, el._pin], [1, 0, pin]);
});

test("an add-on's own place takes over the button and hides what is about proxies", async () => {
  const marks = [];
  register("ownPlaces", { id: "mower", applies: (t) => t.ent === "phone", words: () => OWN, mark: (m) => { marks.push(m); return "done"; } });
  const { el, seen } = marking({}, null);
  const page = flat(el.render());
  assert.match(page, /own title/);
  assert.doesNotMatch(page, /<dt>Proxies<\/dt>|Release Phone/);
  el._marking = true;
  el._placeMark({ x: 1, y: 2 });
  await settle();
  assert.deepEqual([marks[0].thing.ent, marks[0].floor, marks[0].x, marks[0].y, typeof marks[0].call], ["phone", "Ground", 1, 2, "function"]);
  assert.deepEqual([seen.sent, seen.changed], [[], 1]);
});

test("a broken own place leaves an ordinary thing, and a mark that throws is reported", async () => {
  const boom = () => { throw new Error("boom"); }, good = { applies: () => true, words: () => OWN, mark: boom };
  register("ownPlaces", { ...good, id: "a", applies: boom }, { ...good, id: "b", words: boom },
    { ...good, id: "c", words: () => ({ ...OWN, ring: undefined }) }, { ...good, id: "d", words: async () => OWN });
  assert.match(flat(live({ selected: "phone" }).render()), /<dt>Proxies<\/dt>/);
  assert.equal(warnings.length, 3);
  register("ownPlaces", { ...good, id: "e" });
  const { el, seen } = marking({}, null);
  el._marking = true;
  el._placeMark({ x: 1, y: 2 });
  await settle();
  assert.deepEqual([seen.changed, warnings.length], [0, 4]);
});

test("words are read once, and what mark answers must be a text", async () => {
  let reads = 0;
  const own = (more) => Object.defineProperties({ ...OWN }, Object.getOwnPropertyDescriptors(more));
  register("ownPlaces", { id: "once", applies: () => true, mark: () => "x", words: () => { reads = 0; return own({ get label() { return reads++ ? {} : "Own"; } }); } });
  assert.match(flat(live()._renderQuick({ ent: "phone" })), /<span>Own<\/span>/);
  register("ownPlaces", { id: "a", applies: () => true, mark: () => "x", words: () => own({ get tip() { throw new Error("boom"); } }) });
  assert.match(flat(live({ selected: "phone" }).render()), /<dt>Proxies<\/dt>/);
  assert.equal(warnings.length, 1);
  for (const [n, answer] of [{}, true, { toString() { throw new Error("boom"); } }].entries()) {
    register("ownPlaces", { id: `m${n}`, applies: () => true, words: () => OWN, mark: () => answer });
    const { el, seen } = marking({}, null);
    el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
    const pin = el._pin = { step: "where", ent: "phone" };
    await el._pinPlace();
    assert.deepEqual([seen.changed, el._pin === pin, !!el._pin.busy, warnings.length], [0, true, false, n + 2]);
  }
});

test("a mark that answers late leaves a wizard started since alone", async () => {
  for (const fails of [false, true]) {
    let finish;
    register("ownPlaces", { id: `late${fails}`, applies: () => true, words: () => OWN, mark: () => new Promise((ok, no) => { finish = () => (fails ? no(new Error("no")) : ok("done")); }) });
    const { el } = marking({}, null);
    el._pinUnderRing = () => ({ m: { x: 3, y: 4 }, room: "Office" });
    el._pin = { step: "where", ent: "phone" };
    const placing = el._pinPlace();
    assert.equal(el._pin.busy, true);
    const other = el._pin = { step: "who" };
    finish();
    await placing;
    assert.equal(el._pin, other);
  }
});

test("a layer's data in Live follows the positions, and a broken one gets none", async () => {
  const asked = [], el = live({ selected: "phone" }), given = {};
  register("layers", { id: "beams", draw() {}, live: (m) => { asked.push(m); return [m.floor]; } }, { id: "plain", draw() {} },
    { id: "bad", draw() {}, live: () => { throw new Error("boom"); } }, { id: "late", draw() {}, live: async () => [1] },
    { id: "secret", admin: true, draw() {}, live: () => [1] });
  el._map = new Proxy({ setLayerData: (id, value) => { given[id] = value; } }, { get: (t, k) => t[k] || (() => {}) });
  const here = { floor: "Ground", cords: [1, 2] };
  el.positions = { ...el.positions, radar_targets: [here, { floor: "Second", cords: [3, 4] }] };
  el._pushThings();
  assert.deepEqual(given, { beams: ["Ground"], bad: null, late: null, secret: [1], radar_targets: [here], access_points: null, wifi_link: null });
  assert.deepEqual(asked, [{ positions: el.positions, data: el.data, floor: "Ground", selected: "phone", scrubbed: false }]);
  assert.equal(warnings.length, 1);
  el._loadMarks = el._loadLinks = () => {};
  el._select("tablet");
  assert.equal(asked.at(-1).selected, "tablet");
  el.positions = null;
  el.hass = hass({ user: { is_admin: false } });
  delete given.secret;
  el._pushThings();
  assert.deepEqual([given.radar_targets, "secret" in given], [[], false]);
});

test("a layer that arrives late, or that a new administrator may see, has its data at once", () => {
  const el = live({ admin: false }), given = {};
  el._setup = () => {};
  el.connectedCallback();
  el._map = new Proxy({ isAdmin: false, setLayerData: (id, value) => { given[id] = value; } }, { get: (t, k) => t[k] ?? (() => {}) });
  register("layers", { id: "beams", draw() {}, live: () => 1 }, { id: "secret", admin: true, draw() {}, live: () => 2 });
  events.dispatchEvent(new Event("sextant-addons"));
  assert.deepEqual(given, { beams: 1, radar_targets: [], access_points: null, wifi_link: null });
  const old = el.hass;
  el.hass = hass({ areas: old.areas });
  el.updated(new Map([["hass", old]]));
  assert.equal(given.secret, 2);
  el.disconnectedCallback();
});

test("a Live overlay is made while its switch is on, and stopped when it goes off, the user loses admin or the page goes", () => {
  const el = live(), told = [];
  let shown = null;
  el._map = { isAdmin: true, invalidate() {}, setAreas() {}, setLayerData() {}, setOptions() {}, setMarks() {}, destroy() {}, setOverlays: (l) => { shown = l.map((o) => o.reg.id); } };
  register("liveOverlays", { id: "mine", admin: true, toggle: { option: "mine", label: "My map", tip: "", icon: "mdi:map" },
    create: ({ host }) => { told.push("create"); return { update: ({ options, name }) => told.push(`update ${name} ${options.mine}`), render: () => `legend of ${host.options.mine}`, stop: () => told.push("stop") }; } });
  const turn = (options) => { el._options = { ...el._options, ...options }; el._syncOverlays(); };
  turn({});
  assert.deepEqual([told, shown], [[], []]);
  turn({ mine: true });
  assert.deepEqual(told, ["create", `update ${el.floor} true`]);
  assert.deepEqual(shown, ["mine"]);
  assert.match(flat(el._renderOverlays()), /legend of true/);
  const old = el.hass;
  el.hass = hass({ user: { is_admin: false }, areas: old.areas });
  assert.doesNotMatch(flat(el._renderOverlays()), /legend/, "gone from the page before the next look");
  el.updated(new Map([["hass", old]]));
  assert.deepEqual([told.at(-1), shown], ["stop", []]);
  el.hass = old;
  turn({});
  told.length = 0;
  turn({ mine: false });
  assert.deepEqual(told, ["stop"]);
  turn({ mine: true });
  el.disconnectedCallback();
  assert.equal(told.at(-1), "stop");
});

test("an overlay's first legend is drawn without waiting for anything else, and it stops before the map goes", () => {
  const el = live(), told = [];
  el._map = { isAdmin: true, setLayerData() {}, setOverlays: (l) => told.push(`overlays ${l.length}`), destroy: () => told.push("destroy") };
  register("liveOverlays", { id: "mine", toggle: { option: "mine", label: "My map" }, create: () => ({ render: () => "at once", stop: () => told.push("stop") }) });
  let asked = 0;
  el.requestUpdate = () => { asked++; };
  el._options = { ...el._options, mine: true };
  el._syncOverlays();
  assert.equal(asked, 1);
  el._syncOverlays();
  assert.equal(asked, 1, "once, not at every look");
  told.length = 0;
  el.disconnectedCallback();
  assert.deepEqual(told, ["stop", "overlays 0", "destroy"]);
});

test("a switch whose tip or icon is no text is left out, and a layer's modes cannot be changed later", async () => {
  const { slot } = await import("../../custom_components/sextant/frontend/sextant-addons.js");
  const modes = ["live"], toggle = { option: "mine", label: "My map" };
  register("liveOverlays", { id: "tip", toggle: { ...toggle, tip: Symbol() }, create() {} }, { id: "icon", toggle: { ...toggle, icon: {} }, create() {} }, { id: "good", toggle, create() {} });
  assert.deepEqual(slot("liveOverlays").map((r) => r.id).filter((id) => id !== "wifi_heat"), ["good"]);
  register("layers", { id: "mine", modes, draw() {} });
  const mine = slot("layers").find((r) => r.id === "mine");
  modes.push("edit");
  assert.deepEqual(mine.modes, ["live"]);
});
