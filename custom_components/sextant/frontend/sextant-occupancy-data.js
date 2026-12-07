/** Room occupancy grouped by floor, from the room sensors' states. No DOM: the tab and the tests share it. */
import { sortFloors } from "./sextant-floors.js";

export const SOURCE_LABEL = { bluetooth: "Bluetooth", radar: "Radar", media_player: "Media playing", sensor: "Sensor", forced: "Forced on", door: "Door held", restored: "Carried over restart", keep: "Kept on by a sensor", hold: "Holding" };
export const SOURCE_ICON = { bluetooth: "mdi:bluetooth", radar: "mdi:radar", media_player: "mdi:television-play", sensor: "mdi:motion-sensor", forced: "mdi:toggle-switch", door: "mdi:door", restored: "mdi:restart", keep: "mdi:pin", hold: "mdi:timer-sand" };

// A room's mode (Movie, Gaming, ...) picks its icon by its first word that starts like one; anything else gets a tag.
const MODE_ICONS = [[/^(movie|film|cinema|theat)/, "mdi:movie-open"], [/^(tv|watch)/, "mdi:television-play"], [/^gam/, "mdi:controller"], [/^nerd/, "mdi:microsoft-windows"],
  [/^(music|listen)/, "mdi:music"], [/^part/, "mdi:party-popper"], [/^(holiday|christmas|xmas)/, "mdi:pine-tree"], [/^(sleep|night|bed)/, "mdi:sleep"], [/^read/, "mdi:book-open-variant"], [/^(workout|exercis|gym|train)/, "mdi:dumbbell"], [/^(work|meeting|call|office)/, "mdi:briefcase"],
  [/^(cook|dinner|meal|bak)/, "mdi:silverware-fork-knife"], [/^(away|vacation)/, "mdi:airplane"], [/^guest/, "mdi:account-multiple"],
  [/^(bath|shower)/, "mdi:shower"], [/^(print|mak|craft)/, "mdi:printer-3d"],
  [/^(coffee|espresso)/, "mdi:coffee"], [/^(clean|vacuum|mop)/, "mdi:robot-vacuum"]];
export function modeIcon(mode) {
  for (const w of String(mode).toLowerCase().split(/[^a-z0-9]+/)) { const hit = MODE_ICONS.find(([re]) => re.test(w)); if (hit) return hit[1]; }
  return "mdi:tag";
}

/** A room is active when it is on or in a mode. */
export const isActive = (r) => Boolean(r.on || r.mode);

export function occupancyByFloor(states, planFloors) {
  const rooms = new Map(), people = new Map();
  for (const [id, s] of Object.entries(states || {})) {
    const a = s?.attributes || {};
    if (!id.startsWith("binary_sensor.") || a.room == null || a.floor == null || a.spot != null || a.class != null) continue;   // spot and class (phone, watch...) sensors name their room too
    const key = `${a.floor}\u0000${a.room}`;
    if (a.people_only) people.set(key, s.state === "on");
    else rooms.set(key, { room: a.room, floor: a.floor, on: s.state === "on", people: a.people || [], pets: a.pets || [], things: a.things || [], ids: a.ids || {}, sources: a.sources || [], mode: a.mode || null, since: Date.parse(a.since) / 1000 || null });   // ISO; null when missing or unreadable
  }
  const byFloor = new Map();
  for (const [key, r] of rooms) {
    r.peopleOn = people.get(key) ?? r.people.length > 0;
    if (!byFloor.has(r.floor)) byFloor.set(r.floor, []);
    byFloor.get(r.floor).push(r);
  }
  const names = sortFloors(planFloors).map((f) => f.name);
  for (const n of byFloor.keys()) if (!names.includes(n)) names.push(n);
  return names.filter((n) => byFloor.has(n)).map((name) => {
    // Rooms with something going on first, then the empty ones; each group alphabetical.
    const list = byFloor.get(name).sort((a, b) => (isActive(b) - isActive(a)) || a.room.localeCompare(b.room));
    return { name, rooms: list, people: new Set(list.flatMap((r) => r.people)).size, pets: new Set(list.flatMap((r) => r.pets)).size };
  });
}

export const WHERE_SOURCE = { ble: "Bluetooth", wifi: "Wi-Fi", gps: "GPS", held: "Bluetooth (held)", none: "None" };
// A motion collar's activity (the `activity` attribute on a pet's sensors), as the cards mark it.
export const ACTIVITY = { still: { key: "still", label: "Resting", icon: "mdi:weather-night" }, moving: { key: "moving", label: "Moving", icon: "mdi:run" },
  // A Holy-IoT collar's Shake and Fall slots (tag_battery.SLOTS).
  shake: { key: "shake", label: "Moving", icon: "mdi:motion" }, fall: { key: "fall", label: "Zoomies", icon: "mdi:speedometer" } };
/** The activity mark for a sensor's attributes, or null: none, or a held fix (the collar unheard, its activity stale). */
export const activityOf = (a) => (a?.source === "held" ? null : ACTIVITY[a?.activity] || null);
export const WHERE_ICON = { ble: "mdi:bluetooth", wifi: "mdi:wifi", gps: "mdi:map-marker-radius", held: "mdi:bluetooth-off", none: "mdi:help-circle-outline" };

/** People and pets whose Sextant location is Outside (beyond every room, still at home). */
// shortcut: only pets with a person.* entity are listed; a tag-only pet outside shows nowhere. Add layout thing_classes if one appears.
export function outsideNow(states) {
  states = states || {};
  const people = [], pets = [];
  for (const [id, s] of Object.entries(states)) {
    if (!id.startsWith("person.")) continue;
    const slug = id.slice(7);
    const pet = states[`sensor.${slug}_sextant_pet_location`];
    const loc = states[`sensor.${slug}_sextant_person_location`] || pet;
    if (loc?.attributes?.kind === "outside") (loc === pet ? pets : people).push(s.attributes?.friendly_name || slug);
  }
  return { people: people.sort(), pets: pets.sort() };
}

/** Where a chip's person, pet or thing is, from its location sensors; null when it has none.
 *  ``ids`` is the room sensor's {display name: thing slug}; a person (or a pet that is a
 *  person) is found by the friendly name the room sensor listed them under. ``classes`` is the
 *  layout's thing_classes, for the class of the thing doing the tracking. */
/** A cat's place on sensor.sextant_cat_activity's day board: {points, rank, of}, or {} when it is not on it. */
function boardPlace(states, slug) {
  const day = states?.["sensor.sextant_cat_activity"]?.attributes?.day;
  const i = slug && Array.isArray(day) ? day.findIndex((r) => r.entity === slug) : -1;
  if (i < 0) return {};
  const points = Number(day[i].points) || 0;
  // Ties share a rank: one more than the cats strictly ahead; alone at the top only with no equal.
  const ahead = day.filter((r) => (Number(r.points) || 0) > points).length;
  const level = day.filter((r) => (Number(r.points) || 0) === points).length;
  return { points, rank: ahead + 1, of: day.length, tied: level > 1 };
}

export function chipDetail(states, name, ids, classes) {
  states = states || {};
  const person = Object.keys(states).find((id) => id.startsWith("person.") && (states[id]?.attributes?.friendly_name || id.slice(7)) === name);
  const slug = person?.slice(7);
  const loc = slug ? states[`sensor.${slug}_sextant_person_location`] || states[`sensor.${slug}_sextant_pet_location`] : null;
  const via = loc ? loc.attributes?.via : ids?.[name];
  const thing = via && !String(via).includes(".") ? via : null;   // a Wi-Fi via is a device_tracker, not a thing
  const tloc = thing ? states[`sensor.${thing}_sextant_location`] : null;
  const s = loc || tloc;
  if (!s) return null;
  const a = s.attributes || {}, t = tloc?.attributes || {};
  const heard = a.last_heard || t.last_heard;
  const spot = a.spot && a.spot !== "unknown" ? a.spot : null;
  const outside = a.kind === "outside";
  // since: in the room (outside, the spell outside), as the history row counts it; spotSince: at the spot.
  const since = a.since ?? t.since, spotSince = spot && !outside ? a.spot_since ?? t.spot_since : null;
  const tracker = via && String(via).includes(".") ? states[via]?.attributes?.friendly_name || via : null;
  return {
    picture: person ? states[person]?.attributes?.entity_picture || null : null,
    outside, thing, thingClass: thing ? classes?.[thing] || loc?.attributes?.via_class || null : null, tracker,   // via_class: the Where card has no layout
    paired: !!thing && !!loc?.attributes?.with,   // a phone beside the worn watch: the two place them together
    locked: !!thing && !loc?.attributes?.with && loc?.attributes?.phones?.[thing] === false,   // tracked by a locked iPhone: less sure than one in use, unless the worn watch confirms it
    since: typeof since === "number" ? since * 1000 : null, spotSince: typeof spotSince === "number" ? spotSince * 1000 : null,
    room: a.room, spot, floor: a.floor, presence: a.presence,
    conf: a.conf ?? t.conf ?? null, source: a.source || "ble",
    // conf lifted by the stay; only while heard, a quiet thing's last word is no fresh evidence.
    settled: a.presence === "here" && !outside ? a.settled_conf ?? null : null,
    accessPoint: a.access_point || null, gpsAccuracy: a.gps_accuracy ?? null,
    // Away (kind "zone"): the GPS zone, how far from home, and what to put on a map: an entity at Sextant's own fix
    // (the person for their face, else Sextant's tracker or the GPS source), none when there is no fix or none matches.
    away: a.kind === "zone", zone: a.zone || null, homeDistance: a.distance_m ?? null,
    mapEntity: a.kind === "zone" && a.zone !== "home" ? atFix(states, a, [person, slug && `device_tracker.${slug}_sextant`, a.tracker]) : null,
    heardAt: heard ? Date.parse(heard) : null,
    activity: activityOf(a),   // a motion collar's resting / moving / zoomies
    shutIn: !!t.shut_in && !outside && t.room === a.room && t.floor === a.floor,   // its thing is held in this room by the closed door
    ...boardPlace(states, slug),
  };
}

/** The first of ``ids`` whose position is the location sensor's GPS fix (``a``), or null. */
function atFix(states, a, ids) {
  const lat = Number(a.latitude), lon = Number(a.longitude);
  if (a.latitude == null || a.longitude == null || !isFinite(lat) || !isFinite(lon)) return null;
  return ids.find((e) => {
    const s = e && states[e]?.attributes;
    return s && Math.abs(Number(s.latitude) - lat) < 1e-5 && Math.abs(Number(s.longitude) - lon) < 1e-5;
  }) || null;
}

/** Where someone away is, from chipDetail's ``d``: their GPS zone ("Home" when GPS says home but no receiver
 *  hears them), else "Away"; null when they are not away. */
export function awayPlace(d) {
  if (!d?.away || d.outside) return null;
  return d.zone === "home" ? "Home" : d.zone && d.zone !== "not_home" ? d.zone : "Away";
}

/** The people and pets with Sextant room sensors: {id, name, pet, room, floor} (entity ids), by name. */
export function trackedPeople(states) {
  states = states || {};
  const out = [];
  for (const [id, s] of Object.entries(states)) {
    if (!id.startsWith("person.")) continue;
    const slug = id.slice(7);
    for (const kind of ["person", "pet"]) {
      const room = `sensor.${slug}_sextant_${kind}_room`;
      if (states[room]) { out.push({ id, name: s.attributes?.friendly_name || slug, pet: kind === "pet", room, floor: `sensor.${slug}_sextant_${kind}_floor` }); break; }
    }
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}

// What a room or floor sensor reads while nobody knows where its person is.
const NOWHERE = new Set(["unknown", "unavailable", "", "none"]);
const changes = (rows) => (rows || []).map((r) => ({ t: r.lc ?? r.lu, v: NOWHERE.has(String(r.s ?? "").toLowerCase()) ? null : r.s })).filter((r) => typeof r.t === "number");

/** The spans [[start, end]] a person was away, from the history rows of their person entity: any state but
 *  home (a zone or not_home). Unknown and unavailable are not away: a restart leaves a gap of seconds, and
 *  a tracker that is down may hide that they came home. The last span runs to ``now``. */
export function awaySpans(rows, now) {
  const out = [];
  for (const r of changes(rows)) {
    const away = r.v !== null && r.v !== "home", last = out[out.length - 1];
    if (away && !(last && last[1] === null)) out.push([r.t, null]);
    else if (!away && last && last[1] === null) last[1] = r.t;
  }
  if (out.length && out[out.length - 1][1] === null) out[out.length - 1][1] = now;
  return out;
}

/** One person's stays, [{start, end, room, floor}] oldest first, from Home Assistant's history
 *  (history/history_during_period, compressed rows {s, lu, lc?}) of their room and floor sensors.
 *  A stay is a run with the same room on the same floor; room null is "not placed". The last
 *  stay runs to ``now``. */
export function staysFromHistory(roomRows, floorRows, now) {
  const ev = [...changes(roomRows).map((r) => ({ ...r, k: "room" })), ...changes(floorRows).map((r) => ({ ...r, k: "floor" }))].sort((a, b) => a.t - b.t);
  const stays = [];
  const cur = { room: null, floor: null };
  for (const e of ev) {
    cur[e.k] = e.v;
    const last = stays[stays.length - 1];
    if (last && last.room === cur.room && last.floor === cur.floor) continue;
    // The room and floor sensors change in the same cycle, a moment apart: one move, not two.
    if (last && e.t - last.start < 2) {
      Object.assign(last, cur);
      const prev = stays[stays.length - 2];
      if (prev && prev.room === last.room && prev.floor === last.floor) { stays.pop(); prev.end = now; }
      continue;
    }
    if (last) last.end = e.t;
    stays.push({ start: e.t, end: now, room: cur.room, floor: cur.floor });
  }
  // A short spell with the room or the floor missing is Sextant reloading or restarting (its sensors read
  // unavailable for a few seconds), not a move: drop it, give its time to the stay before, and join the same
  // room either side. A run of such stays counts as one spell, and the current state stays however short.
  const kept = [];
  const keep = (s) => {
    const last = kept[kept.length - 1];
    if (last && last.room === s.room && last.floor === s.floor) { last.end = s.end; return; }
    if (last) last.end = s.start;
    kept.push(s);
  };
  const missing = (s) => s.room === null || s.floor === null;
  for (let i = 0; i < stays.length;) {
    if (!missing(stays[i])) { keep(stays[i++]); continue; }
    let j = i;
    while (j < stays.length && missing(stays[j])) j++;
    if (j === stays.length || stays[j - 1].end - stays[i].start >= BLIP_SECS) stays.slice(i, j).forEach(keep);
    i = j;
  }
  // The last stay is still going: the sheet shows it as "now" and counts it to the moment it draws.
  if (kept.length) kept[kept.length - 1].ongoing = true;
  return kept;
}
const BLIP_SECS = 120;

/** The history rows for one subject, newest first: a person's or pet's own stays
 *  ({kind: "person", name}), everyone's stays in a room ({kind: "room", room, floor}),
 *  or on a floor ({kind: "floor", floor}). ``people`` is [{name, pet, stays}]. A room or
 *  floor lists only placed stays; a person's list keeps "not placed" ones. */
export function subjectHistory(people, subject, limit = 100) {
  const rows = [];
  for (const p of people || []) {
    if (subject.kind === "person" && p.name !== subject.name) continue;
    (p.stays || []).forEach((s, i) => {
      if (subject.kind === "room" && !(s.room === subject.room && s.floor === subject.floor)) return;
      // Outside keeps the floor it left from, but is on no floor.
      if (subject.kind === "floor" && !(s.room && s.room !== "Outside" && s.floor === subject.floor)) return;
      // ``from``: the room they came from, for "Great Room → Kitchen"; null when unplaced or the first stay.
      // The same room name on another floor says which floor, or it would read "Hall → Hall".
      const prev = p.stays[i - 1];
      const from = !prev?.room ? null : prev.room === s.room && prev.floor ? `${prev.room} (${prev.floor})` : prev.room;
      rows.push({ name: p.name, pet: p.pet, from, ...s });
    });
  }
  return rows.sort((a, b) => b.start - a.start || a.name.localeCompare(b.name)).slice(0, limit);
}

// rooms.py's mode_of: states that mean no mode, and the on states that mean "the label".
const NO_MODE = new Set(["", "off", "idle", "standby", "paused", "none", "unknown", "unavailable", "not_home", "false"]);
const MODE_ON = new Set(["on", "home", "playing", "occupied", "detected"]);

/** A room's mode entity from its layout zone, as rooms.py's _entity_ids reads it: the first entity id in a list
 *  or a comma/space separated string. */
export function modeEntityOf(value) {
  const ids = typeof value === "string" ? value.split(/[,\s]+/) : Array.isArray(value) ? value : [];
  return ids.map((v) => (typeof v === "string" ? v.trim() : "")).find((v) => /^[a-z0-9]+(_[a-z0-9]+)*\.[a-z0-9]+(_[a-z0-9]+)*$/.test(v)) || null;
}

/** A room's mode spells, [{start, end, mode}] oldest first, from its mode entity's history (compressed rows
 *  {s, lu, lc?}), read as rooms.py's mode_of does: a dropdown's option as it is (``option``), ``label`` (or "on")
 *  while an on/off entity is on. Only spells in a mode are kept. A short spell unavailable is Sextant or the
 *  entity reloading, so it neither ends the mode nor starts a new one. */
export function modeStays(rows, label, option, now) {
  const spells = [];
  for (const r of rows || []) {
    const t = r.lc ?? r.lu, text = String(r.s ?? "").trim(), low = text.toLowerCase();
    if (typeof t !== "number") continue;
    const mode = low === "unknown" || low === "unavailable" ? undefined   // not known, rather than no mode
      : option ? (text ? text.slice(0, 40) : null) : NO_MODE.has(low) ? null : MODE_ON.has(low) ? (label || "on") : text.slice(0, 40);
    const last = spells[spells.length - 1];
    if (last?.mode === mode) continue;   // "on" then "playing" is one spell of the label
    if (last) last.end = t;
    spells.push({ start: t, end: now, mode });
  }
  const kept = [];
  spells.forEach((s) => {
    // Unavailable for a moment, even right now, is a reload: the mode goes on.
    if (s.mode === undefined && s.end - s.start < BLIP_SECS) { if (kept.length) kept[kept.length - 1].end = s.end; return; }
    const last = kept[kept.length - 1];
    if (last && last.mode === s.mode) { last.end = s.end; return; }
    if (last) last.end = s.start;
    kept.push(s);
  });
  if (kept.length) kept[kept.length - 1].ongoing = true;
  return kept.filter((s) => s.mode);
}

/** History rows (newest first) with back-to-back repeats joined: the same one making the same move into the
 *  same room ("Willow Jack's Room → Catwalk" twelve times in a row) is one row, with ``count`` visits,
 *  ``first`` (the earliest start) and ``total`` (seconds there in all). ``start`` stays the latest visit's. */
export function joinRepeats(rows) {
  const out = [];
  for (const r of rows) {
    const g = out[out.length - 1];
    // The current stay stays its own row, so "now" is how long this visit has lasted.
    if (g && !g.ongoing && !r.ongoing && !g.empty && g.name === r.name && g.from === r.from && g.room === r.room && g.floor === r.floor && g.mode === r.mode) {
      g.count += 1; g.first = r.start; g.total += r.end - r.start;
      continue;
    }
    out.push({ ...r, count: 1, first: r.start, total: r.end - r.start });
  }
  return out;
}

/** Visits shorter than this are left out of a room's or floor's timeline: passing through, or a reading that wobbled. */
export const SHORT_VISIT_SECS = 180;
// Stays a moment apart are a hand-over between people, not an empty room.
const HANDOVER_SECS = 60;

/** [[start, end]] spans joined where they overlap or are under ``gap`` seconds apart, oldest first. */
export function mergeSpans(spans, gap = HANDOVER_SECS) {
  const out = [];
  for (const [a, b] of [...spans].sort((x, y) => x[0] - y[0])) {
    const last = out[out.length - 1];
    if (last && a - last[1] < gap) last[1] = Math.max(last[1], b);
    else out.push([a, b]);
  }
  return out;
}

/** A room's time over [from, to] from the people's stays (``people`` is [{name, pet, stays}]): when it was occupied
 *  (``spells``, [[start, end]]), seconds in all (``total``), each one's seconds there (``each``, most first) and the
 *  minutes occupied in each clock hour (``hours``, [{t, min, people, pets}] oldest first; ``pets`` is the minutes a pet was there, with people or not, and ``people`` is the minutes
 *  a person, not only a pet, was there). */
export function roomTime(people, room, floor, from, to) {   // room null: anywhere on the floor (not Outside)
  const spans = [], human = [], animal = [], each = [];
  let visits = 0;
  for (const p of people || []) {
    let secs = 0; const mine = [];
    for (const s of p.stays || []) {
      const a = Math.max(s.start, from), b = Math.min(s.end, to);
      if ((room == null ? !s.room || s.room === "Outside" : s.room !== room) || s.floor !== floor || b <= a) continue;
      secs += b - a; spans.push([a, b]); mine.push([a, b]);
      (p.pet ? animal : human).push([a, b]);
    }
    if (secs) each.push({ name: p.name, pet: p.pet, secs });
    visits += mergeSpans(mine).length;   // room to room on a floor is one visit
  }
  const spells = mergeSpans(spans), peopled = mergeSpans(human), petted = mergeSpans(animal);   // a hand-over between people is people's time, not pets'
  const mins = (list, t) => list.reduce((m, [a, b]) => m + Math.max(0, Math.min(b, t + 3600) - Math.max(a, t)), 0) / 60;
  // The hour ``from`` falls in, back from ``from`` itself: rebuilding it from the local clock picks the wrong
  // one of the two 1 AMs on the night the clocks go back.
  const d = new Date(from * 1000), hours = [];
  for (let t = from - d.getMinutes() * 60 - d.getSeconds() - d.getMilliseconds() / 1000; t < to; t += 3600)
    hours.push({ t, min: mins(spells, t), people: mins(peopled, t), pets: mins(petted, t) });
  return { spells, total: spells.reduce((n, [a, b]) => n + b - a, 0), each: each.sort((x, y) => y.secs - x.secs), hours, visits, peopled };
}

/** The mode a room was in for each of ``hours`` (roomTime's): the one on longest while people were in (``peopled``, roomTime's
 *  [[start, end]]), if that is at least half their time in the hour (in 20 min, 15 of them in a mode, is that mode). Pets do
 *  not count, and a mode on only while the room was empty does not either. */
export function hourModes(hours, modes, peopled) {
  return hours.map(({ t, people }) => {
    const on = Object.create(null);   // mode names are the user's: "constructor" must not find Object's
    for (const m of modes || []) for (const [a, b] of peopled || [])
      on[m.mode] = (on[m.mode] || 0) + Math.max(0, Math.min(m.end, b, t + 3600) - Math.max(m.start, a, t));
    const [mode, secs] = Object.entries(on).sort((x, y) => y[1] - x[1])[0] || [];
    return people > 0 && secs >= people * 30 ? mode : null;
  });
}

/** One person's time over [from, to] from everyone's stays (``people`` as roomTime takes it): their time in each room
 *  (``rooms``, [{room, floor, secs, spans}] most first), how often they changed room (``moves``), their longest stay
 *  (``longest``, {room, secs}) and who they were with (``withs``, [{name, pet, secs}] most first): the same room on
 *  the same floor at the same time, a minute or more. Not placed is no room; Outside is one, but nobody's company. */
export function personTime(people, name, from, to) {
  const clip = (s) => [Math.max(s.start, from), Math.min(s.end, to)];
  const me = (people || []).find((p) => p.name === name);
  const mine = (me?.stays || []).filter((s) => s.room && clip(s)[1] > clip(s)[0]);
  const rooms = new Map();
  let longest = null, moves = 0;
  mine.forEach((s, i) => {
    const [a, b] = clip(s), k = `${s.floor}\n${s.room}`;
    if (!rooms.has(k)) rooms.set(k, { room: s.room, floor: s.floor, secs: 0, spans: [] });
    const r = rooms.get(k);
    r.secs += b - a; r.spans.push([a, b]);
    if (!longest || b - a > longest.secs) longest = { room: s.room, secs: b - a };
    if (i && (s.room !== mine[i - 1].room || s.floor !== mine[i - 1].floor)) moves++;
  });
  const withs = [];
  for (const p of people || []) {
    if (p === me) continue;
    let secs = 0;
    for (const s of mine) {
      if (s.room === "Outside") continue;
      for (const o of p.stays || []) {
        if (o.room !== s.room || o.floor !== s.floor) continue;
        const [a, b] = clip(s), [c, d] = clip(o);
        secs += Math.max(0, Math.min(b, d) - Math.max(a, c));
      }
    }
    if (secs >= 60) withs.push({ name: p.name, pet: p.pet, secs });
  }
  return { rooms: [...rooms.values()].sort((x, y) => y.secs - x.secs), moves, longest, withs: withs.sort((x, y) => y.secs - x.secs) };
}

/** A room's empty spells of ``min`` seconds or more as history rows ({empty, start, end, ongoing}), newest first:
 *  the gaps between ``stays`` (the ones its timeline shows) and from the last of them to ``to``. */
export function emptySpells(stays, to, min = SHORT_VISIT_SECS) {
  const spells = mergeSpans(stays.map((s) => [s.start, s.end]));
  return spells.map(([, b], i) => ({ empty: true, start: b, end: spells[i + 1]?.[0] ?? to, ongoing: i === spells.length - 1 }))
    .filter((e) => e.end - e.start >= min).reverse();
}

/** The heading a timeline row sits under: "Tonight", "This afternoon", "This morning" or "After midnight", the same
 *  for yesterday ("Yesterday evening"), and the weekday before that. */
export function partOfDay(t, now = Date.now() / 1000) {
  const d = new Date(t * 1000), n = new Date(now * 1000), y = new Date(n);
  y.setDate(n.getDate() - 1);
  const h = d.getHours(), part = h < 5 ? 0 : h < 12 ? 1 : h < 17 ? 2 : 3;
  if (d.toDateString() === n.toDateString()) return ["After midnight", "This morning", "This afternoon", "Tonight"][part];
  if (d.toDateString() === y.toDateString()) return ["Yesterday after midnight", "Yesterday morning", "Yesterday afternoon", "Yesterday evening"][part];
  return d.toLocaleDateString([], { weekday: "long" });
}

/** A person's things for their sheet: ``with`` them (heard, in their room), ``elsewhere`` (heard, another room) and
 *  ``quiet`` (not heard lately, or placed nowhere). ``things`` is [{slug, state}], each with its location sensor's
 *  state; ``room``/``floor`` is where the person is. */
export function thingGroups(things, room, floor) {
  const out = { with: [], elsewhere: [], quiet: [] };
  const known = (v) => v != null && !NOWHERE.has(String(v).toLowerCase());
  for (const t of things || []) {
    const a = t.state?.attributes || {}, placed = known(a.room);
    const g = !placed || a.presence !== "here" ? out.quiet : known(room) && a.room === room && a.floor === floor ? out.with : out.elsewhere;
    g.push({ slug: t.slug, room: placed ? a.room : null, spot: known(a.spot) ? a.spot : null, floor: a.floor,
      since: typeof a.since === "number" ? a.since : null, heardAt: a.last_heard ? Date.parse(a.last_heard) / 1000 : null });
  }
  return out;
}

/** A thing's name on its owner's sheet, without the owner: "Michelle's Purse" is "Purse" under Michelle. */
export function ownName(name, owner) {
  const first = String(owner || "").trim().split(/\s+/)[0];
  if (!first) return name;
  const esc = first.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const rest = String(name).replace(new RegExp(`^${esc}(?:['’]s|\\s+s(?=\\s))?\\s+`, "i"), "");
  // A name with its own capitals (iPad, eBay) keeps them; "watch" becomes "Watch".
  return !rest ? name : /\p{Lu}/u.test(rest) ? rest : rest[0].toUpperCase() + rest.slice(1);
}

/** A time of day for a history row. Within the last 24 hours a clock time names one moment, so it needs no
 *  day ("11:50 PM" at 6 AM is last night); older (a stay begun before the window) says "Yesterday" or the weekday. */
export function clockAt(t, now = Date.now() / 1000) {
  const d = new Date(t * 1000), n = new Date(now * 1000);
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (now - t < 86400) return hm;
  const y = new Date(n); y.setDate(n.getDate() - 1);
  return `${d.toDateString() === y.toDateString() ? "Yesterday" : d.toLocaleDateString([], { weekday: "short" })} ${hm}`;
}

/** How sure Sextant is of the room, as a word and a crosshairs icon (not bars, which read as signal strength):
 *  Confident from 70%, Likely from 40%, else Unsure. */
export function confidenceLevel(conf) {
  if (conf == null || !Number.isFinite(conf)) return null;
  return conf >= 0.7 ? { word: "Confident", icon: "mdi:crosshairs-gps", colour: "var(--green-color, #4caf50)" }
    : conf >= 0.4 ? { word: "Likely", icon: "mdi:crosshairs", colour: "var(--amber-color, #ffc107)" }
      : { word: "Unsure", icon: "mdi:crosshairs-question", colour: "var(--red-color, #f44336)" };
}

/** A person's chip label: the first word of their name, capitalised ("david coulson" -> "David"). */
export const firstName = (name) => { const w = String(name ?? "").trim().split(/\s+/)[0]; return w ? w[0].toUpperCase() + w.slice(1) : String(name ?? ""); };

// A spot named after its room or the one in it ("Eilee Bedside Table" in Eilee's Room, "David Bedside Table"
// for David) drops that name from its front: its words in order ("Room Divider" in Living Room stays),
// room first, then the person, and never the whole spot. The room comes off whole, or up to its owner
// ("Eilee" of Eilee's Room), so "Living Wall" in Living Room stays; a person's first name is enough.
export function spotInRoom(spot, room, who) {
  const norm = (w) => w.toLowerCase().replace(/['’]s$/, "");
  const split = (s) => String(s ?? "").split(/[\s_]+/).filter(Boolean);
  let words = split(spot);
  for (const name of [room, who]) {
    const raw = split(name), lead = raw.map(norm);
    let i = 0;
    while (i < words.length && i < lead.length && norm(words[i]) === lead[i]) i++;
    const whole = name === who || i === lead.length || (i > 0 && /['’]s$/i.test(raw[i - 1]));
    if (whole && i < words.length) words = words.slice(i);
  }
  return words.join(" ");
}

// The pages read Sextant's entities straight from hass.states, so a trimming proxy (Strimmer) that
// only forwards what dashboards name would hide them. Ask it for them on each connection; without
// Strimmer, Home Assistant answers unknown_command, which is ignored.
export const STRIMMER_WANT = ["*_sextant_*", "person.*"];
const asked = new WeakMap();   // connection -> the id lists already asked for on it
export function askStrimmer(conn, ids = STRIMMER_WANT) {
  const key = ids.join(","), done = conn && (asked.get(conn) || new Set());
  if (!conn?.sendMessagePromise || done.has(key)) return;
  asked.set(conn, done.add(key));
  const ask = () => conn.sendMessagePromise({ type: "strimmer/want", entity_ids: ids }).catch(() => {});
  ask();
  conn.addEventListener?.("ready", ask);
}

/** A room chip's facts from the room's sensor: faces (people first, with their person entity's picture),
 *  when it last turned on or off, when the first person still here came in (peopleSince), when the last person left (emptySince,
 *  from the room's people-only sensor), and the mode.
 *  Null when the sensor is missing. */
export function roomChip(states, entity) {
  const s = states?.[entity];
  if (!s) return null;
  const a = s.attributes || {};
  const slug = (name) => String(name).normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
  const pic = (name) => states[`person.${slug(name)}`]?.attributes?.entity_picture || null;
  const faces = [...(a.people || []).map((name) => ({ name, pet: false })), ...(a.pets || []).map((name) => ({ name, pet: true }))]
    .map((f) => ({ ...f, picture: pic(f.name), ...(f.pet && { sensor: `sensor.${slug(f.name)}_sextant_pet_location` }) }))
    .map((f) => ({ ...f, activity: f.sensor ? activityOf(states[f.sensor]?.attributes) : null }));
  const since = Date.parse(a.since) / 1000 || null;
  const ps = states[entity.replace(/_sextant_occupancy$/, "_sextant_people_occupancy")];
  const psSince = Date.parse(ps?.attributes?.since) / 1000 || null;
  // The longest any person here has been in the room (their location sensor's since), for time: people.
  // One just home has no since until they change rooms: the people sensor's time stands in.
  const peopleSince = Math.min(...(a.people || []).map((name) => states[`sensor.${slug(name)}_sextant_person_location`]?.attributes?.since)
    .map((t) => (typeof t === "number" ? t : psSince ?? since)).filter((t) => typeof t === "number"));
  return { room: a.room ?? entity, on: s.state === "on", faces, since,
    peopleSince: Number.isFinite(peopleSince) ? peopleSince : null,
    emptySince: ps?.state === "off" ? psSince : null,   // since the last person left, pets or not
    mode: a.mode || null };
}

/** A short how-long: "12m", "1h 28m", "3d". */
export function fmtFor(seconds) {
  const m = Math.max(0, Math.floor(seconds / 60));
  return m < 60 ? `${m}m` : m < 1440 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${Math.floor(m / 1440)}d`;
}

/** Who was last in a room: the names in the newest recorder row that has any (rows oldest first). */
export function lastOccupants(rows) {
  for (let i = (rows?.length || 0) - 1; i >= 0; i--) {
    const a = rows[i].a || rows[i].attributes || {};
    const names = [...(a.people || []), ...(a.pets || [])];
    if (names.length) return names;
  }
  return [];
}

/** A room's own occupancy sensor (not its people-only twin, a spot's or a thing class's): the one that carries its mode.
 *  ``entities`` (hass.entities, the entity registry) narrows it to Sextant's own when given. */
export function occupancySensorOf(states, room, floor, entities) {
  return Object.keys(states || {}).find((id) => { const a = states[id]?.attributes || {};
    return id.startsWith("binary_sensor.") && (!entities || entities[id]?.platform === "sextant") && a.room === room && a.floor === floor && a.spot == null && a.class == null && !a.people_only; }) || null;
}
