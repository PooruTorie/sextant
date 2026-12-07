import test from "node:test";
import assert from "node:assert/strict";
import { occupancyByFloor, spotInRoom } from "../../custom_components/sextant/frontend/sextant-occupancy-data.js";

const st = (state, room, floor, extra = {}) => ({ state, attributes: { room, floor, people: [], pets: [], sources: [], ...extra } });

test("rooms group by floor, top floor first, with people and pets counted", () => {
  const states = {
    "binary_sensor.great_room_sextant_occupancy": st("on", "Great Room", "Ground", { people: ["Jack"], pets: ["Primrose"], sources: ["bluetooth", "media_player"] }),
    "binary_sensor.great_room_sextant_people_occupancy": st("on", "Great Room", "Ground", { people_only: true }),
    "binary_sensor.kitchen_sextant_occupancy": st("on", "Kitchen", "Ground", { pets: ["Cat"] }),
    "binary_sensor.kitchen_sextant_people_occupancy": st("off", "Kitchen", "Ground", { people_only: true }),
    "binary_sensor.renamed": st("on", "Den", "constructor"),
    "binary_sensor.office_sextant_occupancy": st("off", "Office", "Upper"),
    "sensor.other": { state: "1", attributes: {} },
  };
  const out = occupancyByFloor(states, [{ name: "Ground", level: 0 }, { name: "Upper", level: 1 }]);
  assert.deepEqual(out.map((f) => f.name), ["Upper", "Ground", "constructor"]);
  const g = out[1];
  assert.equal(out[2].rooms[0].room, "Den");
  assert.equal(g.people, 1); assert.equal(g.pets, 2);
  assert.equal(g.rooms.find((r) => r.room === "Kitchen").peopleOn, false);
  assert.deepEqual(g.rooms.find((r) => r.room === "Great Room").sources, ["bluetooth", "media_player"]);
});

test("chipDetail finds a pet's spot through its person, and a bare thing through the room's ids", async () => {
  const { chipDetail } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "person.fry": { state: "home", attributes: { friendly_name: "Fry", entity_picture: "/local/fry.jpg" } },
    "sensor.fry_sextant_pet_location": { state: "Meg's Cafe", attributes: { room: "Catwalk", spot: "Meg's Cafe", floor: "Second Floor", conf: 0.72, source: "ble", via: "fry_tag" } },
    "sensor.fry_tag_sextant_location": { state: "Meg's Cafe", attributes: { room: "Catwalk", spot: "Meg's Cafe", last_heard: "2026-11-18T18:30:26+00:00" } },
    "sensor.cat_tag_sextant_location": { state: "Kitchen", attributes: { room: "Kitchen", spot: null, floor: "Ground", conf: 0.5 } },
    "person.david": { state: "home", attributes: { friendly_name: "David" } },
    "sensor.david_sextant_person_location": { state: "home", attributes: { room: "unknown", floor: "Ground", source: "wifi", via: "device_tracker.david_phone", access_point: "Hall AP" } },
  };
  const fry = chipDetail(states, "Fry", {});
  assert.equal(fry.spot, "Meg's Cafe"); assert.equal(fry.thing, "fry_tag");
  assert.equal(fry.heardAt, Date.parse("2026-11-18T18:30:26+00:00"));
  const cat = chipDetail(states, "Cat", { Cat: "cat_tag" });
  assert.equal(cat.room, "Kitchen"); assert.equal(cat.spot, null); assert.equal(cat.source, "ble");
  const david = chipDetail(states, "David", {});
  assert.equal(david.thing, null); assert.equal(david.source, "wifi"); assert.equal(david.accessPoint, "Hall AP");
  assert.equal(chipDetail(states, "Nobody", {}), null);
  assert.equal(fry.locked, false); assert.equal(david.locked, false);
  assert.equal(fry.picture, "/local/fry.jpg"); assert.equal(david.picture, null); assert.equal(cat.picture, null);   // the sheet's photo
  // No layout (the Where card): the class comes from the sensor's via_class; a layout's class wins.
  states["sensor.fry_sextant_pet_location"].attributes.via_class = "cat";
  assert.equal(chipDetail(states, "Fry", {}).thingClass, "cat");
  assert.equal(chipDetail(states, "Fry", {}, { fry_tag: "dog" }).thingClass, "dog");
  // Shut in: from its thing's location sensor, only while the thing is in the room the person is shown in.
  assert.equal(fry.shutIn, false);
  Object.assign(states["sensor.fry_tag_sextant_location"].attributes, { shut_in: true, floor: "Second Floor" });
  assert.equal(chipDetail(states, "Fry", {}).shutIn, true);
  states["sensor.fry_tag_sextant_location"].attributes.floor = "Ground";   // a same-named room on another floor
  assert.equal(chipDetail(states, "Fry", {}).shutIn, false);
  states["sensor.fry_tag_sextant_location"].attributes.floor = "Second Floor";
  states["sensor.fry_tag_sextant_location"].attributes.room = "Office";
  assert.equal(chipDetail(states, "Fry", {}).shutIn, false);
});

test("chipDetail marks a person tracked by a locked phone", async () => {
  const { chipDetail } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const at = (via, phones) => ({
    "person.eilee": { state: "home", attributes: { friendly_name: "Eilee" } },
    "sensor.eilee_sextant_person_location": { state: "Foyer", attributes: { room: "Foyer", via, phones } },
  });
  const cls = { eilee_phone: "phone", eilee_watch: "watch" };
  assert.equal(chipDetail(at("eilee_phone", { eilee_phone: false }), "Eilee", {}, cls).locked, true);
  assert.equal(chipDetail(at("eilee_phone", { eilee_phone: true }), "Eilee", {}, cls).locked, false);
  assert.equal(chipDetail(at("eilee_phone", {}), "Eilee", {}, cls).locked, false);   // not an iPhone: no lock state
  assert.equal(chipDetail(at("eilee_watch", { eilee_phone: false }), "Eilee", {}, cls).locked, false);   // the watch speaks, not the phone
  // A phone beside the worn watch (the sensor's `with`) is a pair; alone it is not.
  const both = at("eilee_phone", {}); both["sensor.eilee_sextant_person_location"].attributes.with = "eilee_watch";
  assert.equal(chipDetail(both, "Eilee", {}, cls).paired, true);
  both["sensor.eilee_sextant_person_location"].attributes.phones = { eilee_phone: false };
  assert.equal(chipDetail(both, "Eilee", {}, cls).locked, false);   // the worn watch confirms a locked phone
  assert.equal(chipDetail(at("eilee_phone", {}), "Eilee", {}, cls).paired, false);
});

test("firstName keeps the first word, capitalised", async () => {
  const { firstName } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  assert.equal(firstName("david coulson"), "David");
  assert.equal(firstName("Eilee"), "Eilee");
  assert.equal(firstName("  meg  "), "Meg");
  assert.equal(firstName(""), "");
});

test("outsideNow lists people and pets whose location is Outside", async () => {
  const { outsideNow } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "person.primrose": { attributes: { friendly_name: "Primrose" } },
    "sensor.primrose_sextant_pet_location": { state: "Outside", attributes: { kind: "outside", room: "Outside" } },
    "person.david": { attributes: { friendly_name: "David Coulson" } },
    "sensor.david_sextant_person_location": { state: "Kitchen", attributes: { kind: "room", room: "Kitchen" } },
    "person.alex": { attributes: { friendly_name: "Alex" } },
    "sensor.alex_sextant_person_location": { state: "Outside", attributes: { kind: "outside" } },
  };
  assert.deepEqual(outsideNow(states), { people: ["Alex"], pets: ["Primrose"] });
  assert.deepEqual(outsideNow(undefined), { people: [], pets: [] });
});

test("a spot drops its room's name from its front, but never down to nothing", () => {
  assert.equal(spotInRoom("Eilee Bedside Table", "Eilee's Room"), "Bedside Table");
  assert.equal(spotInRoom("Kitchen Island", "Kitchen"), "Island");
  assert.equal(spotInRoom("Great Room Christmas Tree", "Great Room", "Willow"), "Christmas Tree");
  assert.equal(spotInRoom("David Bedside Table", "Master Bedroom", "David"), "Bedside Table");
  assert.equal(spotInRoom("Meg's Cafe", "Catwalk", "Meg"), "Cafe");
  assert.equal(spotInRoom("Eilee Bedside Table", "Eilee's Room", "Eilee"), "Bedside Table");
  assert.equal(spotInRoom("David", "Office", "David"), "David");
  assert.equal(spotInRoom("David Bedside Table", "Master Bedroom", "david_coulson"), "Bedside Table");
  assert.equal(spotInRoom("Michelle Bedside Table", "Master Bedroom", "Michelle Coulson"), "Bedside Table");
  assert.equal(spotInRoom("Desk", "Office"), "Desk");
  assert.equal(spotInRoom("Kitchen", "Kitchen"), "Kitchen");
  assert.equal(spotInRoom("Bed by the Room door", "Eilee's Room"), "Bed by the Room door");
  assert.equal(spotInRoom("Room Divider", "Living Room"), "Room Divider");
  assert.equal(spotInRoom("Living Room Couch", "Living Room"), "Couch");
  assert.equal(spotInRoom("Living Wall", "Living Room"), "Living Wall");
  assert.equal(spotInRoom("Master Bath Sink", "Master Bedroom"), "Master Bath Sink");
  assert.equal(spotInRoom("Living Room", "Living Room"), "Living Room");
  assert.equal(spotInRoom("Eilee’s Desk", "Eilee's Room"), "Desk");
  assert.equal(spotInRoom(undefined, "Kitchen"), "");
});

test("chipDetail reports how long it has been there and what tracks it", async () => {
  const { chipDetail } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "person.david": { attributes: { friendly_name: "David" } },
    "sensor.david_sextant_person_location": { state: "Bedside Table", attributes: { room: "Master Bedroom", spot: "Bedside Table", via: "david_phone", since: 1000, spot_since: 2000 } },
    "person.michelle": { attributes: { friendly_name: "Michelle" } },
    "sensor.michelle_sextant_person_location": { state: "Kitchen", attributes: { room: "Kitchen", spot: null, via: "michelle_watch", since: 1500, spot_since: 3000 } },
    "person.jack": { attributes: { friendly_name: "Jack" } },
    "sensor.jack_sextant_person_location": { state: "home", attributes: { room: "unknown", source: "wifi", via: "device_tracker.jack_phone" } },
    "device_tracker.jack_phone": { attributes: { friendly_name: "Jack's Pixel" } },
  };
  const classes = { david_phone: "phone", michelle_watch: "watch" };
  const d = chipDetail(states, "David", {}, classes);
  assert.equal(d.since, 1000000); assert.equal(d.spotSince, 2000000); assert.equal(d.thingClass, "phone");   // the room's time; the spot has its own
  const m = chipDetail(states, "Michelle", {}, classes);
  assert.equal(m.since, 1500000); assert.equal(m.thingClass, "watch");
  const j = chipDetail(states, "Jack", {}, classes);
  assert.equal(j.since, null); assert.equal(j.thingClass, null); assert.equal(j.tracker, "Jack's Pixel");
  states["sensor.david_sextant_person_location"].attributes.kind = "outside";
  const out = chipDetail(states, "David", {}, classes);
  assert.equal(out.outside, true); assert.equal(out.since, 1000000);   // Outside: since is the spell's, not the spot's
});

test("chipDetail carries the stay-lifted confidence only while the thing is heard", async () => {
  const { chipDetail } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "person.leela": { attributes: { friendly_name: "Leela" } },
    "sensor.leela_sextant_pet_location": { state: "Morning Room", attributes: { room: "Morning Room", via: "leela_tag", conf: 0.71, settled_conf: 0.86, presence: "here" } },
  };
  const d = chipDetail(states, "Leela", {}, {});
  assert.equal(d.conf, 0.71); assert.equal(d.settled, 0.86);
  states["sensor.leela_sextant_pet_location"].attributes.presence = "quiet";
  // An explicit null on the person sensor is not filled in from the tracker's boost.
  const own = { ...states, "sensor.leela_sextant_pet_location": { state: "Morning Room", attributes: { room: "Morning Room", via: "leela_tag", conf: 0.71, settled_conf: null, presence: "here" } }, "sensor.leela_tag_sextant_location": { state: "x", attributes: { settled_conf: 0.9 } } };
  assert.equal(chipDetail(own, "Leela", {}, {}).settled, null);
  assert.equal(chipDetail(states, "Leela", {}, {}).settled, null);   // a last known place is not fresh evidence
});

test("askStrimmer asks once per connection, again on each reconnect, and swallows HA's refusal", async () => {
  const { askStrimmer, STRIMMER_WANT } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const sent = []; let ready;
  const conn = {
    sendMessagePromise: (m) => { sent.push(m); return Promise.reject(new Error("unknown_command")); },
    addEventListener: (ev, cb) => { if (ev === "ready") ready = cb; },
  };
  askStrimmer(conn); askStrimmer(conn);
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0], { type: "strimmer/want", entity_ids: STRIMMER_WANT });
  ready();
  assert.equal(sent.length, 2);
  askStrimmer(conn, ["sensor.sextant_holiday"]); askStrimmer(conn, ["sensor.sextant_holiday"]);   // another list: once more
  assert.deepEqual(sent.slice(2), [{ type: "strimmer/want", entity_ids: ["sensor.sextant_holiday"] }]);
  askStrimmer(undefined);
  await new Promise((r) => setTimeout(r, 0));   // the rejections must not surface as unhandled
});

test("a room in a mode carries it, and the mode picks an icon", async () => {
  const { modeIcon } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const out = occupancyByFloor({ "binary_sensor.ht": st("on", "Home Theater", "Basement", { mode: "Movie" }), "binary_sensor.den": st("off", "Den", "Basement") }, []);
  const [ht, den] = out[0].rooms;
  assert.equal(ht.mode, "Movie"); assert.equal(den.mode, null);
  assert.equal(modeIcon("Movie"), "mdi:movie-open");
  assert.equal(modeIcon("Gaming"), "mdi:controller");
  assert.equal(modeIcon("Nerding"), "mdi:microsoft-windows");
  for (const [m, i] of [["Workout", "mdi:dumbbell"], ["Bath time", "mdi:shower"], ["Printing", "mdi:printer-3d"], ["Coffee", "mdi:coffee"],
    ["Cleaning", "mdi:robot-vacuum"], ["Meeting", "mdi:briefcase"], ["Party", "mdi:party-popper"], ["Holidays", "mdi:pine-tree"], ["Music", "mdi:music"]]) assert.equal(modeIcon(m), i, m);
  assert.equal(modeIcon("Chill"), "mdi:tag");
  assert.equal(modeIcon("Flowerbed"), "mdi:tag");
  assert.equal(modeIcon("Work then Movie"), "mdi:briefcase");
});

test("a spot sensor does not stand in for its room", () => {
  const out = occupancyByFloor({ "binary_sensor.kitchen": st("off", "Kitchen", "G"),
    "binary_sensor.peninsula_sextant_spot_occupancy": st("on", "Kitchen", "G", { spot: "Peninsula", pets: ["Willow"] }) }, []);
  assert.equal(out[0].rooms.length, 1);
  assert.equal(out[0].rooms[0].on, false);
  assert.deepEqual(out[0].rooms[0].pets, []);
});

test("a class sensor (phone, watch) does not stand in for its room", () => {
  const out = occupancyByFloor({ "binary_sensor.morning_room": st("on", "Morning Room", "G", { people: ["David"], pets: ["Willow"] }),
    "binary_sensor.morning_room_sextant_phone_occupancy": st("off", "Morning Room", "G", { class: "phone" }) }, []);
  assert.equal(out[0].rooms.length, 1);
  assert.equal(out[0].rooms[0].on, true);
  assert.deepEqual(out[0].rooms[0].people, ["David"]);
  assert.deepEqual(out[0].rooms[0].pets, ["Willow"]);
});

test("rooms with activity come first, then empty ones, each alphabetical", () => {
  const out = occupancyByFloor({ "binary_sensor.a": st("off", "Attic", "G"), "binary_sensor.b": st("on", "Study", "G"), "binary_sensor.c": st("off", "Den", "G", { mode: "Movie" }), "binary_sensor.d": st("on", "Hall", "G"), "binary_sensor.e": st("off", "Bath", "G") }, []);
  assert.deepEqual(out[0].rooms.map((r) => r.room), ["Den", "Hall", "Study", "Attic", "Bath"]);
});

test("trackedPeople finds each person's or pet's room and floor sensors", async () => {
  const { trackedPeople } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "person.michelle": { state: "home", attributes: { friendly_name: "Michelle" } },
    "sensor.michelle_sextant_person_room": { state: "Master Bedroom" },
    "person.meg": { state: "home", attributes: { friendly_name: "Meg" } },
    "sensor.meg_sextant_pet_room": { state: "Catwalk" },
    "person.guest": { state: "not_home", attributes: {} },
  };
  assert.deepEqual(trackedPeople(states), [
    { id: "person.meg", name: "Meg", pet: true, room: "sensor.meg_sextant_pet_room", floor: "sensor.meg_sextant_pet_floor" },
    { id: "person.michelle", name: "Michelle", pet: false, room: "sensor.michelle_sextant_person_room", floor: "sensor.michelle_sextant_person_floor" },
  ]);
});

test("staysFromHistory joins room and floor changes into stays, one move per cycle", async () => {
  const { staysFromHistory } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const room = [{ s: "Great Room", lu: 100 }, { s: "Great Room", lu: 150 }, { s: "Master Bedroom", lu: 200.5 }, { s: "unavailable", lu: 400 }, { s: "Master Bedroom", lc: 700, lu: 710 }];
  const floor = [{ s: "Ground Floor", lu: 100 }, { s: "Second Floor", lu: 200 }];
  assert.deepEqual(staysFromHistory(room, floor, 1000), [
    { start: 100, end: 200, room: "Great Room", floor: "Ground Floor" },
    { start: 200, end: 400, room: "Master Bedroom", floor: "Second Floor" },
    { start: 400, end: 700, room: null, floor: "Second Floor" },
    { start: 700, end: 1000, room: "Master Bedroom", floor: "Second Floor", ongoing: true },
  ]);
  // A reload: both sensors unavailable for 14 s. No stay of its own; the room either side is one stay.
  const reload = staysFromHistory(
    [{ s: "Eilee's Room", lu: 0 }, { s: "unavailable", lu: 300 }, { s: "Eilee's Room", lu: 314 }, { s: "Kitchen", lu: 400 }, { s: "unavailable", lu: 500 }, { s: "Hall", lu: 513 }],
    [{ s: "Second Floor", lu: 0 }, { s: "unavailable", lu: 300 }, { s: "Second Floor", lu: 314 }, { s: "unavailable", lu: 500 }, { s: "Second Floor", lu: 513 }], 600);
  assert.deepEqual(reload.map((s) => [s.room, s.start, s.end]), [["Eilee's Room", 0, 400], ["Kitchen", 400, 513], ["Hall", 513, 600]]);
  // Only the floor dropping out is a reload too: no "A → A".
  assert.deepEqual(staysFromHistory([{ s: "A", lu: 0 }], [{ s: "F", lu: 0 }, { s: "unavailable", lu: 50 }, { s: "F", lu: 63 }], 100).map((s) => [s.room, s.floor]), [["A", "F"]]);
  // Two short pieces of one long outage (the floor changed in between) are one spell of 150 s, so they stay.
  const long = staysFromHistory([{ s: "A", lu: 0 }, { s: "unavailable", lu: 100 }, { s: "A", lu: 250 }], [{ s: "F", lu: 0 }, { s: "G", lu: 175 }, { s: "F", lu: 250 }], 400);
  assert.deepEqual(long.map((s) => [s.room, s.start]), [["A", 0], [null, 100], [null, 175], ["A", 250]]);
  // Unplaced right now is shown, however short.
  assert.equal(staysFromHistory([{ s: "A", lu: 0 }, { s: "unknown", lu: 95 }], [], 100).at(-1).room, null);
  // A floor change a moment before the room flips back is not a stay of its own.
  assert.deepEqual(staysFromHistory([{ s: "A", lu: 0 }, { s: "A", lu: 10.5 }], [{ s: "F", lu: 0 }, { s: "G", lu: 10 }, { s: "F", lu: 11 }], 50),
    [{ start: 0, end: 50, room: "A", floor: "F", ongoing: true }]);
  assert.deepEqual(staysFromHistory(undefined, undefined, 5), []);
});

test("subjectHistory lists a person's stays, or everyone's in a room or on a floor, newest first", async () => {
  const { subjectHistory } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const people = [
    { name: "Michelle", pet: false, stays: [{ start: 100, end: 200, room: "Great Room", floor: "Ground" }, { start: 200, end: 300, room: null, floor: null }, { start: 300, end: 900, room: "Master Bedroom", floor: "Second" }] },
    { name: "Meg", pet: true, stays: [{ start: 50, end: 400, room: "Master Bedroom", floor: "Second" }, { start: 400, end: 900, room: "Catwalk", floor: "Second" }] },
  ];
  assert.deepEqual(subjectHistory(people, { kind: "person", name: "Michelle" }).map((r) => r.room), ["Master Bedroom", null, "Great Room"]);
  assert.deepEqual(subjectHistory(people, { kind: "room", room: "Master Bedroom", floor: "Second" }).map((r) => [r.name, r.start]), [["Michelle", 300], ["Meg", 50]]);
  assert.deepEqual(subjectHistory(people, { kind: "room", room: "Master Bedroom", floor: "Ground" }), []);
  // Each row knows the room it came from: not placed and the first stay have none.
  assert.deepEqual(subjectHistory(people, { kind: "floor", floor: "Second" }).map((r) => r.from), ["Master Bedroom", null, null]);
  assert.deepEqual(subjectHistory(people, { kind: "person", name: "Michelle" }).map((r) => r.from), [null, "Great Room", null]);
  const halls = [{ name: "Jack", pet: false, stays: [{ start: 0, end: 5, room: "Hall", floor: "Ground" }, { start: 5, end: 9, room: "Hall", floor: "Second" }] }];
  assert.equal(subjectHistory(halls, { kind: "person", name: "Jack" })[0].from, "Hall (Ground)");
  assert.deepEqual(subjectHistory(people, { kind: "floor", floor: "Second" }).map((r) => r.room), ["Catwalk", "Master Bedroom", "Master Bedroom"]);
  assert.equal(subjectHistory(people, { kind: "floor", floor: "Second" }, 1).length, 1);
  // Outside keeps the floor it left from, but is not on that floor.
  const out = [{ name: "Primrose", pet: true, stays: [{ start: 0, end: 10, room: "Outside", floor: "Ground" }, { start: 10, end: 20, room: "Kitchen", floor: "Ground" }] }];
  assert.deepEqual(subjectHistory(out, { kind: "floor", floor: "Ground" }).map((r) => r.room), ["Kitchen"]);
});

test("clockAt says the day when it is not today, and a room carries its since", async () => {
  const { clockAt } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const now = new Date(2026, 10, 27, 9, 0).getTime() / 1000;
  assert.doesNotMatch(clockAt(now - 3600, now), /Yesterday/);
  assert.match(clockAt(now - 86400, now), /^Yesterday /);
  assert.doesNotMatch(clockAt(now - 10 * 3600, now), /Yesterday/);   // 11 PM last night, at 9 AM
  const out = occupancyByFloor({ "binary_sensor.a": st("on", "A", "F", { since: "2026-11-27T08:00:00+00:00" }), "binary_sensor.b": st("off", "B", "F", { since: "garbage" }) }, []);
  assert.equal(out[0].rooms.find((r) => r.room === "A").since, Date.parse("2026-11-27T08:00:00+00:00") / 1000);
  assert.equal(out[0].rooms.find((r) => r.room === "B").since, null);
});

test("confidenceLevel turns a confidence into a word and a crosshairs icon", async () => {
  const { confidenceLevel } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  assert.equal(confidenceLevel(0.77).word, "Confident");
  assert.equal(confidenceLevel(0.7).word, "Confident");
  assert.equal(confidenceLevel(0.53).word, "Likely");
  assert.equal(confidenceLevel(0.1).icon, "mdi:crosshairs-question");
  assert.match(confidenceLevel(0.7).colour, /green/);
  assert.match(confidenceLevel(0.1).colour, /red/);
  assert.equal(confidenceLevel(null), null);
  assert.equal(confidenceLevel(NaN), null);
});

import { joinRepeats, modeStays, modeEntityOf } from "../../custom_components/sextant/frontend/sextant-occupancy-data.js";

test("back-to-back repeats of one move are one row", () => {
  const v = (start, end, name = "Willow", from = "Jack's Room") => ({ name, from, room: "Catwalk", floor: "Second", start, end });
  const rows = joinRepeats([v(500, 560, "Meg", null), v(400, 450), v(200, 260), v(100, 130, "Meg", null), v(50, 60)]);
  assert.deepEqual(rows.map((r) => [r.name, r.count, r.start, r.first, r.total]),
    [["Meg", 1, 500, 500, 60], ["Willow", 2, 400, 200, 110], ["Meg", 1, 100, 100, 30], ["Willow", 1, 50, 50, 10]]);
  // Another room or another "from" is another row.
  assert.equal(joinRepeats([v(400, 450), v(200, 260, "Willow", "Foyer")]).length, 2);
  // A mode row only joins the same mode.
  assert.equal(joinRepeats([{ room: "A", floor: "F", mode: "Sleep", start: 5, end: 6 }, { room: "A", floor: "F", mode: "TV", start: 1, end: 2 }]).length, 2);
});

test("mode spells from a mode entity's history", () => {
  // An on/off entity reads as its label while on; a short unavailable spell does not split it.
  const sleep = modeStays([{ s: "off", lu: 0 }, { s: "on", lu: 100 }, { s: "unavailable", lu: 200 }, { s: "on", lu: 213 }, { s: "off", lu: 900 }], "Sleep", false, 1000);
  assert.deepEqual(sleep.map((s) => [s.mode, s.start, s.end, !!s.ongoing]), [["Sleep", 100, 900, false]]);
  // Still on: ongoing to now. With no label it reads "on".
  assert.deepEqual(modeStays([{ s: "on", lu: 10 }], null, false, 50).map((s) => [s.mode, s.end, s.ongoing]), [["on", 50, true]]);
  // A dropdown's option is the mode as it is, "Idle" too; another entity's own state ("gaming") likewise.
  assert.deepEqual(modeStays([{ s: "Movie", lu: 0 }, { s: "Idle", lu: 60 }], null, true, 100).map((s) => s.mode), ["Movie", "Idle"]);
  assert.deepEqual(modeStays([{ s: "idle", lu: 0 }, { s: "Gaming", lu: 60 }], "X", false, 100).map((s) => s.mode), ["Gaming"]);
  // A long outage ends the mode.
  assert.deepEqual(modeStays([{ s: "on", lu: 0 }, { s: "unavailable", lu: 100 }, { s: "on", lu: 400 }], "Sleep", false, 500).map((s) => [s.start, s.end]), [[0, 100], [400, 500]]);
});

test("review fixes: ongoing row, label spells, recent outage, mode entity", () => {
  const v = (start, end, ongoing) => ({ name: "A", from: "Hall", room: "Kitchen", floor: "G", start, end, ongoing });
  assert.equal(joinRepeats([v(500, 800, true), v(100, 300)]).length, 2);
  // "on" then "playing" are both the label: one spell that runs to now.
  assert.deepEqual(modeStays([{ s: "on", lu: 100 }, { s: "playing", lu: 200 }], "TV", false, 500).map((s) => [s.start, s.end, s.ongoing]), [[100, 500, true]]);
  // Unavailable 20 s ago: still in the mode.
  assert.deepEqual(modeStays([{ s: "on", lu: 100 }, { s: "unavailable", lu: 480 }], "Sleep", false, 500).map((s) => [s.mode, s.end, !!s.ongoing]), [["Sleep", 500, true]]);
  assert.equal(modeEntityOf(["bogus", "input_select.theater"]), "input_select.theater");
  assert.equal(modeEntityOf("binary_sensor.a_asleep, switch.b"), "binary_sensor.a_asleep");
  assert.equal(modeEntityOf(null), null);
});

test("roomChip lists people before pets with their person pictures; lastOccupants finds the newest names", async () => {
  const { roomChip, fmtFor, lastOccupants } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "binary_sensor.kitchen_sextant_occupancy": { state: "on", attributes: { room: "Kitchen", people: ["Michelle Bauer"], pets: ["Socks"], mode: "Cooking", since: "2026-11-27T10:00:00+00:00" } },
    "person.michelle_bauer": { state: "home", attributes: { entity_picture: "/api/image/m" } },
  };
  const r = roomChip(states, "binary_sensor.kitchen_sextant_occupancy");
  assert.deepEqual(r.faces, [{ name: "Michelle Bauer", pet: false, picture: "/api/image/m", activity: null }, { name: "Socks", pet: true, picture: null, sensor: "sensor.socks_sextant_pet_location", activity: null }]);
  assert.equal(r.on, true); assert.equal(r.mode, "Cooking"); assert.equal(r.since, Date.parse("2026-11-27T10:00:00Z") / 1000);
  assert.equal(r.peopleSince, r.since);   // no location or people sensor: the room's time
  states["sensor.michelle_bauer_sextant_person_location"] = { state: "Kitchen", attributes: { since: 1795000000 } };
  states["binary_sensor.kitchen_sextant_occupancy"].attributes.people.push("Jack");
  states["sensor.jack_sextant_person_location"] = { state: "Kitchen", attributes: { since: 1795003600 } };
  assert.equal(roomChip(states, "binary_sensor.kitchen_sextant_occupancy").peopleSince, 1795000000);   // the first still here
  // Both just home: no since yet, so the people sensor's time stands in.
  delete states["sensor.michelle_bauer_sextant_person_location"].attributes.since;
  delete states["sensor.jack_sextant_person_location"].attributes.since;
  states["binary_sensor.kitchen_sextant_people_occupancy"] = { state: "on", attributes: { since: "2026-11-27T11:00:00+00:00" } };
  assert.equal(roomChip(states, "binary_sensor.kitchen_sextant_occupancy").peopleSince, Date.parse("2026-11-27T11:00:00Z") / 1000);
  assert.equal(roomChip(states, "binary_sensor.kitchen_sextant_occupancy").emptySince, null);
  // Everyone gone, the cat stayed: empty of people since the people sensor turned off.
  states["binary_sensor.kitchen_sextant_people_occupancy"] = { state: "off", attributes: { since: "2026-11-27T12:00:00+00:00" } };
  assert.equal(roomChip(states, "binary_sensor.kitchen_sextant_occupancy").emptySince, Date.parse("2026-11-27T12:00:00Z") / 1000);
  assert.equal(roomChip(states, "binary_sensor.nope"), null);
  assert.deepEqual([fmtFor(59), fmtFor(720), fmtFor(5280), fmtFor(3 * 86400)], ["0m", "12m", "1h 28m", "3d"]);
  assert.deepEqual(lastOccupants([{ a: { people: ["Jack"] } }, { a: { people: ["Michelle"], pets: ["Meg"] } }, { a: { people: [], pets: [] } }]), ["Michelle", "Meg"]);
  assert.deepEqual(lastOccupants(undefined), []);
});

test("the room chip marks a pet whose motion collar says resting or moving, from its pet sensor", async () => {
  const { roomChip } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "binary_sensor.foyer_sextant_occupancy": { state: "on", attributes: { room: "Foyer", people: ["Michelle"], pets: ["Leela", "Socks", "Meg"] } },
    "sensor.leela_sextant_pet_location": { state: "Foyer", attributes: { activity: "still", source: "ble" } },
    "sensor.socks_sextant_pet_location": { state: "Foyer", attributes: { activity: "moving" } },
    "sensor.meg_sextant_pet_location": { state: "Foyer", attributes: { activity: "still", source: "held" } },  // unheard: stale
  };
  const faces = roomChip(states, "binary_sensor.foyer_sextant_occupancy").faces;
  assert.deepEqual(faces.map((f) => f.activity?.label ?? null), [null, "Resting", "Moving", null]);
});

test("the room chip asks Strimmer for the person entities it finds at runtime", async () => {
  // The card needs a DOM to load, so this checks its source: the ask must run on every hass update.
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../../custom_components/sextant/frontend/sextant-room-chip.js", import.meta.url), "utf8");
  assert.match(src, /import \{[^}]*\baskStrimmer\b[^}]*\} from "\.\/sextant-occupancy-data\.js"/);
  assert.match(src, /updated\(changed\) \{[^}]*if \(changed\.has\("hass"\)\) askStrimmer\(this\.hass\?\.connection\);/);
});

test("roomChip finds an accented name's person entity the way Home Assistant slugs it", async () => {
  const { roomChip } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = { "binary_sensor.r": { state: "on", attributes: { people: ["José Silva"] } }, "person.jose_silva": { attributes: { entity_picture: "/p" } } };
  assert.equal(roomChip(states, "binary_sensor.r").faces[0].picture, "/p");
});

test("roomTime merges hand-overs, counts each one's time and the minutes in each clock hour", async () => {
  const { roomTime } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const h0 = new Date(2026, 10, 29, 20, 0, 0).getTime() / 1000;
  const people = [
    { name: "Michelle", stays: [{ start: h0 - 600, end: h0 + 600, room: "Den", floor: "G" }, { start: h0 + 600, end: h0 + 900, room: "Hall", floor: "G" }] },
    { name: "David", stays: [{ start: h0 + 630, end: h0 + 1800, room: "Den", floor: "G" }, { start: h0, end: h0 + 60, room: "Den", floor: "Up" }] },
  ];
  const t = roomTime(people, "Den", "G", h0 - 300, h0 + 3600);
  assert.deepEqual(t.spells, [[h0 - 300, h0 + 1800]]);   // David came in 30 s after Michelle left: one spell
  assert.deepEqual(t.each.map((e) => [e.name, e.secs]), [["David", 1170], ["Michelle", 900]]);
  assert.deepEqual(t.hours.map((x) => Math.round(x.min)), [5, 30]);   // 7:55-8 PM, then 8-9 PM
  assert.equal(roomTime([], "Den", "G", 0, 100).total, 0);
  // A pet's time is occupied time, but not people's: the cat stays on 20 minutes after David leaves.
  const cat = { name: "Fry", pet: true, stays: [{ start: h0, end: h0 + 3000, room: "Den", floor: "G" }] };
  const p = roomTime([...people, cat], "Den", "G", h0 - 300, h0 + 3600);
  assert.deepEqual(p.hours.map((x) => [Math.round(x.min), Math.round(x.people), Math.round(x.pets)]), [[5, 5, 0], [50, 30, 50]]);   // pets: all the cat's time, with people there or not
  assert.equal(Math.round(t.hours[1].people * 60), 1800);   // the 30 s hand-over between Michelle and David is people's time
  // A floor: Michelle's Den then Hall is one visit, David's other-floor stay is not on it.
  const f = roomTime(people, null, "G", h0 - 300, h0 + 3600);
  assert.deepEqual(f.each.map((e) => [e.name, e.secs]), [["Michelle", 1200], ["David", 1170]]);
  assert.equal(f.visits, 2);
  assert.equal(roomTime([{ name: "Fry", pet: true, stays: [{ start: h0, end: h0 + 60, room: "Outside", floor: "G" }] }], null, "G", h0, h0 + 60).total, 0);
});

test("personTime sums each room, counts moves and the time with each other one in the same room", async () => {
  const { personTime } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const people = [
    { name: "Leela", pet: true, stays: [{ start: -600, end: 600, room: "Den", floor: "G" }, { start: 600, end: 700, room: null, floor: "G" },
      { start: 700, end: 1000, room: "Den", floor: "G" }, { start: 1000, end: 1500, room: "Outside", floor: "G" }, { start: 1500, end: 2000, room: "Den", floor: "Up" }] },
    { name: "David", stays: [{ start: 0, end: 900, room: "Den", floor: "G" }, { start: 900, end: 2000, room: "Outside", floor: "G" }] },
    { name: "Fry", pet: true, stays: [{ start: 1500, end: 2000, room: "Den", floor: "G" }, { start: 0, end: 30, room: "Den", floor: "G" }] },
  ];
  const t = personTime(people, "Leela", 0, 2000);
  assert.deepEqual(t.rooms.map((r) => [r.room, r.floor, r.secs]), [["Den", "G", 900], ["Outside", "G", 500], ["Den", "Up", 500]]);
  assert.equal(t.moves, 2);   // not placed is no move: Den, Den, then Outside, then Den upstairs
  assert.deepEqual(t.longest, { room: "Den", secs: 600 });
  // David: 600 + 200 in the Den (Outside is nobody's company); Fry's 30 s is under a minute, and upstairs is not his Den.
  assert.deepEqual(t.withs.map((w) => [w.name, w.secs]), [["David", 800]]);
  assert.deepEqual(personTime(people, "Nobody", 0, 2000), { rooms: [], moves: 0, longest: null, withs: [] });
});

test("emptySpells lists the gaps of 3 minutes or more, the current one marked ongoing", async () => {
  const { emptySpells } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const stays = [{ start: 0, end: 100 }, { start: 150, end: 400 }, { start: 1000, end: 1200 }];
  assert.deepEqual(emptySpells(stays, 2000).map((e) => [e.start, e.end, e.ongoing]), [[1200, 2000, true], [400, 1000, false]]);
  assert.deepEqual(emptySpells([{ start: 0, end: 2000 }], 2000), []);
});

test("partOfDay heads rows by today's or yesterday's part of the day", async () => {
  const { partOfDay } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const at = (d, h) => new Date(2026, 10, d, h, 30).getTime() / 1000, now = at(29, 21);
  assert.deepEqual([at(29, 20), at(29, 14), at(29, 8), at(29, 2), at(28, 22), at(28, 9)].map((t) => partOfDay(t, now)),
    ["Tonight", "This afternoon", "This morning", "After midnight", "Yesterday evening", "Yesterday morning"]);
});

test("thingGroups puts a person's things with them, elsewhere or not heard lately", async () => {
  const { thingGroups, ownName } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const st = (room, floor, presence, spot = null) => ({ attributes: { room, floor, presence, spot, last_heard: "2026-11-29T20:00:00Z" } });
  const g = thingGroups([
    { slug: "phone", state: st("Great Room", "G", "here", "Couch") },
    { slug: "purse", state: st("Kitchen", "G", "here", "Peninsula") },
    { slug: "hall", state: st("Great Room", "Up", "here") },
    { slug: "pods", state: st("unknown", "unknown", "quiet") },
    { slug: "gone", state: undefined },
  ], "Great Room", "G");
  assert.deepEqual([g.with, g.elsewhere, g.quiet].map((l) => l.map((t) => t.slug)), [["phone"], ["purse", "hall"], ["pods", "gone"]]);
  assert.equal(g.with[0].spot, "Couch");
  assert.equal(g.quiet[0].room, null);
  assert.equal(thingGroups([{ slug: "x", state: st("Den", "G", "here") }], "unknown", "unknown").elsewhere.length, 1);
  assert.deepEqual(["Michelle's Purse", "Michelle S Phone", "michelle watch", "Michelle", "Shelly plug"].map((n) => ownName(n, "Michelle Coulson")),
    ["Purse", "Phone", "Watch", "Michelle", "Shelly plug"]);
  assert.deepEqual(["iPad", "David iPad", "David's keys", "David étiquette É"].map((n) => ownName(n, "David Coulson")), ["iPad", "iPad", "Keys", "étiquette É"]);
});

test("awaySpans finds each spell away from home, unknown ending one, and the last running to now", async () => {
  const { awaySpans } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const rows = [{ s: "home", lu: 0 }, { s: "not_home", lu: 100 }, { s: "School", lu: 150 }, { s: "home", lu: 300 },
    { s: "unavailable", lu: 400 }, { s: "not_home", lu: 500 }, { s: "unavailable", lu: 600 }, { s: "not_home", lu: 620 }];
  assert.deepEqual(awaySpans(rows, 900), [[100, 300], [500, 600], [620, 900]]);
  assert.deepEqual(awaySpans(undefined, 900), []);
});

test("chipDetail gives a cat's collar activity and its place on the day's board", async () => {
  const { chipDetail } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const states = {
    "person.socks": { attributes: { friendly_name: "Socks" } },
    "sensor.socks_sextant_pet_location": { attributes: { room: "Kitchen", via: "socks_tag", activity: "shake" } },
    "sensor.sextant_cat_activity": { attributes: { day: [{ entity: "leela", points: 17.6 }, { entity: "socks", points: 15.9 }] } },
  };
  const d = chipDetail(states, "Socks", {});
  assert.equal(d.activity.label, "Moving");
  assert.deepEqual([d.points, d.rank, d.of, d.tied], [15.9, 2, 2, false]);
  states["sensor.sextant_cat_activity"].attributes.day[0].points = 15.9;
  assert.deepEqual([chipDetail(states, "Socks", {}).rank, chipDetail(states, "Socks", {}).tied], [1, true]);
  states["sensor.socks_sextant_pet_location"].attributes.source = "held";
  delete states["sensor.sextant_cat_activity"];
  const held = chipDetail(states, "Socks", {});
  assert.equal(held.activity, null);
  assert.equal(held.points, undefined);
});

test("hourModes marks an hour with a mode on for at least half the time people were in", async () => {
  const { hourModes } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const h = [{ t: 0, people: 20 }, { t: 3600, people: 60 }, { t: 7200, people: 0 }, { t: 10800, people: 40 }, { t: 14400, people: 5 }, { t: 18000, people: 20 }];
  const peopled = [[0, 1200], [3600, 7200], [10800, 13200], [17700, 18000], [18000, 19200]];
  const modes = [
    { mode: "Sleep", start: 300, end: 1200 },     // hour 0: 15 of the 20 min people were in
    { mode: "Sleep", start: 3600, end: 4800 },    // hour 1: 20 of 60, short of half
    { mode: "Sleep", start: 7200, end: 10800 },   // hour 2: only a cat in
    { mode: "Sleep", start: 10800, end: 11400 }, { mode: "Movie", start: 11400, end: 12600 },   // hour 3: Movie 20 of 40 (exactly half) beats Sleep 10
    { mode: "Sleep", start: 14400, end: 17700 },  // hour 4: on 55 min, all of it before the 5 min someone came in
    { mode: "Sleep", start: 18000, end: 18600 },  // hour 5: 10 of 20, exactly half
  ];
  assert.deepEqual(hourModes(h, modes, peopled), ["Sleep", null, null, "Movie", null, "Sleep"]);
  assert.deepEqual(hourModes(h, undefined, peopled), [null, null, null, null, null, null]);
  assert.deepEqual(hourModes(h, [{ mode: "constructor", start: 0, end: 3600 }], peopled)[0], "constructor");
});

test("occupancySensorOf finds the room's own sensor, not its people-only twin or a spot", async () => {
  const { occupancySensorOf } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  const st = {
    "binary_sensor.office_people": { attributes: { room: "zone.office", floor: "Ground", people_only: true } },
    "binary_sensor.office_desk": { attributes: { room: "zone.office", floor: "Ground", spot: "Desk" } },
    "binary_sensor.office_sextant_occupancy": { attributes: { room: "zone.office", floor: "Ground", mode: "TV" } },
  };
  assert.equal(occupancySensorOf(st, "zone.office", "Ground"), "binary_sensor.office_sextant_occupancy");
  assert.equal(occupancySensorOf(st, "zone.office", "Basement"), null);
  assert.equal(occupancySensorOf(st, "zone.office", "Ground", { "binary_sensor.office_sextant_occupancy": { platform: "template" } }), null);
});

test("chipDetail and awayPlace name where someone away is, and what to map", async () => {
  const { chipDetail, awayPlace } = await import("../../custom_components/sextant/frontend/sextant-occupancy-data.js");
  // Sextant's fix is the phone's (41.2); the person entity may still sit elsewhere.
  const at = (zone, { personLat = 41.2, fixLat = 41.2 } = {}) => ({
    "person.robin": { state: zone, attributes: { friendly_name: "Robin", latitude: personLat, longitude: -81.7 } },
    "device_tracker.robin_phone": { state: zone, attributes: { latitude: 41.2, longitude: -81.7 } },
    "sensor.robin_sextant_person_location": { state: zone === "not_home" ? "away" : zone,
      attributes: { kind: "zone", room: "unknown", floor: "unknown", zone, distance_m: 8657, tracker: "device_tracker.robin_phone", source: "gps", presence: "away",
        latitude: fixLat, longitude: fixLat == null ? null : -81.7 } },
  });
  const away = chipDetail(at("not_home"), "Robin", {});
  assert.equal(awayPlace(away), "Away"); assert.equal(away.homeDistance, 8657); assert.equal(away.mapEntity, "person.robin");
  assert.equal(awayPlace(chipDetail(at("Kent State Dorm"), "Robin", {})), "Kent State Dorm");
  // The person entity still at home: the map shows the GPS source at Sextant's fix, not the person.
  assert.equal(chipDetail(at("not_home", { personLat: 41.4 }), "Robin", {}).mapEntity, "device_tracker.robin_phone");
  // No usable fix: no map, whatever the entities still hold.
  const lost = chipDetail(at("not_home", { fixLat: null }), "Robin", {});
  assert.equal(lost.mapEntity, null); assert.equal(awayPlace(lost), "Away");
  const gpsHome = chipDetail(at("home"), "Robin", {});
  assert.equal(awayPlace(gpsHome), "Home"); assert.equal(gpsHome.mapEntity, null);   // home needs no street map
  const inRoom = { "person.robin": { state: "home", attributes: { friendly_name: "Robin" } },
    "sensor.robin_sextant_person_location": { state: "Kitchen", attributes: { kind: "room", room: "Kitchen", zone: "home" } } };
  assert.equal(awayPlace(chipDetail(inRoom, "Robin", {})), null); assert.equal(chipDetail(inRoom, "Robin", {}).mapEntity, null);
});
