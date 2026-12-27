"""The mmWave radars' part of the engine: reading them on their own clock, following what they see, and pairing it with the things.

The core is reached as _core().name at the moment of use: it rebinds some of its names."""
import asyncio
import functools
import logging
import math
import time
from importlib import import_module

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from shapely.geometry import Point

from . import hooks as hooks_mod
from . import radars as radars_mod
from . import rooms as rooms_mod
from . import truth as truth_mod
from . import world
from .const import UNTRACKED_ENTITY_ID
from .storage import get_layout, load_truth, save_truth

_LOGGER = logging.getLogger(__name__)


def _core():
    """The integration module (sextant/__init__), imported lazily: it imports us."""
    return import_module(__package__)


# --- mmWave radars (radars.py) ---------------------------------------------------
#
# A floor's "radars" are placed on the Edit page: {"radar_id", "device_id",
# "cords", "heading", "flip", "height_m", "room", "mount", "z_ref"}. On its
# own clock (_radar_loop, every mmwave_tick_s), Sextant reads every placed
# radar's targets, puts them on the plan, drops the ones in a no-go area,
# merges the ones two radars see of one person, follows them as tracks
# (radars.Tracker: smoothed, verified, held), and pairs them with the
# things whose Bluetooth fix (last cycle's "raw") is nearest. A paired
# thing is placed on its track; an unpaired track is someone Sextant has
# no device for. A room with a track in it is occupied (_publish_rooms).

RADAR_SPECS_TTL_S = 60.0
RADAR_IDLE_S = 5.0            # between looks for a placed radar when there is none
RADAR_FRESH_S = 30.0          # a thing's last fix older than this cannot claim a target
AUTO_PIN_STILL_S = 60.0       # both still this long before a pin is taken
AUTO_PIN_EVERY_S = 1800.0     # at most one automatic pin per thing per half hour
AUTO_PIN_MIN_GAP_M = 1.0      # nor one within a metre of that thing's last
AUTO_PIN_KEEP = 30            # automatic pins kept per thing, newest first
AUTO_PIN_SOURCE = "mmwave"
_radar_specs_cache = {"at": 0.0, "specs": {}}
# The last reading's tracks and claims: {"t", "targets": [...], "claims": {thing: track}}
_radar_frame = {"t": 0.0, "targets": [], "claims": {}}
_radar_tracker = radars_mod.Tracker()
_radar_pushed = None          # what the subscribers were last sent, to send only changes
# thing -> {"radar", "cords", "since"} while one target and that thing stay still
_radar_still = {}
_radar_last_pin = {}
# Thing -> where the pin file had its last automatic pins when one was declined for being too near them, though the
# pins in memory had none that near. Emptied when the pins change.
_auto_pin_declined = {}


def _radar_specs(hass, now=None):
    """Every device that reports mmWave target coordinates: {device_id: spec}.

    Found from the registries (no configuration): any device with
    target_N_x / target_N_y entities, cached for a minute.
    """
    now = time.time() if now is None else now
    if now - _radar_specs_cache["at"] < RADAR_SPECS_TTL_S and _radar_specs_cache["specs"]:
        return _radar_specs_cache["specs"]
    specs = _find_radars(hass)
    _radar_specs_cache.update(at=now, specs=specs)
    return specs


@world.reads("registry.radars", default={})
def _find_radars(hass):
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    by_device = {}
    for entry in ent_reg.entities.values():
        if entry.device_id and not entry.disabled_by:
            by_device.setdefault(entry.device_id, []).append(entry.entity_id)
    specs = {}
    for device_id, ids in by_device.items():
        spec = radars_mod.device_spec(ids)
        if spec is None:
            continue
        dev = dev_reg.async_get(device_id)
        spec["name"] = (dev.name_by_user or dev.name or device_id) if dev else device_id
        spec["model"] = dev.model if dev else None
        spec["area_id"] = dev.area_id if dev else None
        # For the Edit page's Find box: names often carry only the MAC's tail.
        spec["macs"] = sorted(v for kind, v in getattr(dev, "connections", ()) if kind in ("mac", "bluetooth")) if dev else []
        specs[device_id] = spec
    return specs


def _radar_claim(entity, floor_name, layout):
    """The target this thing claimed this cycle, if fusion is on and it is fresh."""
    if not _core()._tuning(layout, "mmwave_fusion"):
        return None
    t = (_radar_frame.get("claims") or {}).get(entity)
    if not t or t.get("floor") != floor_name or time.time() - _radar_frame.get("t", 0) > RADAR_FRESH_S:
        return None
    return t


# What an mmWave target can be: a person or an animal - the radar sees bodies,
# not objects. So only a thing that goes with one can claim a target: a phone
# or a watch, a person, a pet (and an unclassified thing, which is usually a
# phone nobody classed). An AirPods case or a Tile on the office desk sits a
# metre from whoever is at the desk, and used to be the nearest fix to them:
# it would claim the person, be moved onto them, and could become a pin.
RADAR_CLAIM_CLASSES = frozenset({"", "phone", "watch", "person", "man", "woman", "child", "paw", "dog", "cat"})

# A sensor this close to a room (it is usually on the wall) is in that room;
# a target this far outside its room still counts, since the walls are drawn
# by hand and the radar's fixes jitter.
RADAR_ROOM_AUTO_M = 0.5
RADAR_ROOM_MARGIN_M = 0.3


def _radar_room(hass, layout, floor, radar):
    """The room a radar's targets are kept to: (name, polygon), or (None, None)
    for no limit.

    The radar's ``room`` is "*" for no limit, a room's name, or unset for the
    room the sensor is in. This radar model sees through drywall: without the
    limit, someone on the couch behind the office wall is a target too.
    """
    want = radar.get("room")
    if want == "*":
        return None, None
    if want == "auto":
        want = None
    scale = floor.get("scale")
    polys = [(name, poly) for name, poly, _b, no_go in _core()._floor_zone_polygons(
        hass, [{"entity": "_radar", "data": layout}], "_radar", floor.get("name")) if not no_go]
    if want:
        for name, poly in polys:
            if name == want:
                return name, poly
    if not polys or not isinstance(scale, (int, float)) or scale <= 0:
        return None, None
    at = Point(float(radar["cords"]["x"]), float(radar["cords"]["y"]))
    dist, name, poly = min(((poly.distance(at), name, poly) for name, poly in polys), key=lambda t: t[0])
    return (name, poly) if dist <= RADAR_ROOM_AUTO_M * scale else (None, None)


def _radar_targets(hass, layout, floor, radar, spec):
    """One radar's targets on the plan, each marked ``outside`` when it is
    beyond the radar's room (see _radar_room)."""
    scale = floor["scale"]
    room, poly = _radar_room(hass, layout, floor, radar)
    margin = RADAR_ROOM_MARGIN_M * scale
    out = []
    for index, x, y, speed, z in radars_mod.read_targets(spec, functools.partial(world.state, hass)):
        px, py = radars_mod.to_plan(radar, x, y, scale, z, three_d=bool(spec.get("has_z")))
        outside = poly is not None and poly.distance(Point(px, py)) > margin
        height = radars_mod.target_height_m(radar, z)
        out.append({"index": index, "cords": [round(px, 1), round(py, 1)], "x_m": round(x, 2), "y_m": round(y, 2),
                    "z_m": None if z is None else round(z, 2),
                    "height_m": None if height is None else round(height, 2), "posture": radars_mod.posture(height),
                    "speed": speed, "outside": outside, "limit": room})
    return out


def _radar_names(target):
    """Display names, with stable IDs for unnamed radar members."""
    members = target.get("radars") or [target.get("radar")]
    names = target.get("radar_names") or [target.get("radar_name")]
    return [str(name or (members[i] if i < len(members) else None) or "radar")
            for i, name in enumerate(names)]


def _merge_radar_targets(layout, targets):
    """One target per person: the targets two or more radars on a floor see
    within mmwave_merge_m of each other become one - unless the radars are
    kept to different rooms - at their mean, with every
    radar that saw it in ``radars`` (and ``radar_names``). Its speed is the
    fastest of theirs (still only if all agree), its height their mean."""
    radius_m = _core()._tuning(layout, "mmwave_merge_m")
    out = []
    for floor in dict.fromkeys(t["floor"] for t in targets):
        scale = next((f.get("scale") for f in layout["floor"] if f.get("name") == floor), None) or 1.0
        mine = [(i, t["radar"], tuple(t["cords"]), t.get("limit")) for i, t in enumerate(targets) if t["floor"] == floor]
        for keys in radars_mod.merge(mine, radius_m * scale):
            group = [targets[i] for i in keys]
            first = group[0]
            speeds = [t["speed"] for t in group if t["speed"] is not None]
            heights = [t["height_m"] for t in group if t.get("height_m") is not None]
            height = round(sum(heights) / len(heights), 2) if heights else None
            out.append({**first,
                        "cords": [round(sum(t["cords"][0] for t in group) / len(group), 1),
                                  round(sum(t["cords"][1] for t in group) / len(group), 1)],
                        "speed": max(speeds) if speeds else None,
                        "height_m": height, "posture": radars_mod.posture(height),
                        "radars": [t["radar"] for t in group], "radar_names": [_radar_names(t)[0] for t in group]})
    return out


@world.tick("radar")
async def _radar_once(hass):
    """One pass of the radar loop."""
    return await _radar_cycle(hass, get_layout(hass))


async def _radar_loop(hass):
    """Read the radars on their own clock, every mmwave_tick_s: a person
    crossing a room is a different thing to watch than a phone's Bluetooth
    fix, and the 15 s cycle would show every third step. Idles while no
    radar is placed."""
    while True:
        layout = get_layout(hass)
        tick = _core()._tuning(layout, "mmwave_tick_s")
        try:
            placed = await _radar_once(hass)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - a radar must never stop the loop
            _LOGGER.debug("Radars not read: %s", e)
            placed = True
        await asyncio.sleep(tick if placed else max(tick, RADAR_IDLE_S))


def _radar_push(hass, tracks):
    """Send the subscribers the tracks alone, when they changed since the
    last send: the rows go with the cycle, and a walk is a dozen readings
    between cycles."""
    global _radar_pushed
    shape = tuple((t["id"], t["state"], t["cords"][0], t["cords"][1], t.get("thing"), t.get("room")) for t in tracks)
    if shape == _radar_pushed:
        return
    _radar_pushed = shape
    try:
        async_dispatcher_send(hass, _core().SIGNAL_BPS_UPDATE, {"stamp": time.time(), "radar": True, "radar_targets": tracks})
    except Exception as e:  # noqa: BLE001 - the picture is never the point
        _LOGGER.debug("Radar tracks not pushed: %s", e)


# (floor, room) -> when the room's presence sensor last read on (radars.presence_rooms).
_room_presence_on = {}
# Track id -> the pet tag that claimed it: a held track keeps it, so a cat walking out of
# reach does not leave a person behind for the hold.
_radar_pet_claims = {}


def _room_holds(layout):
    """(floor, room) -> the room's own Hold, where it has one."""
    return {(f.get("name"), z.get("entity_id")): float(z["hold_s"]) for f in layout["floor"] for z in (f.get("zones") or [])
            if isinstance(z, dict) and not z.get("no_go") and isinstance(z.get("hold_s"), (int, float)) and z["hold_s"] >= 0}


def _presence_sensors(hass, layout):
    """(floor, room) -> is the room's presence sensor on."""
    return {(f.get("name"), z.get("entity_id")): getattr(world.state(hass, z["presence_entity"]), "state", None) == "on"
            for f in layout["floor"] for z in (f.get("zones") or [])
            if isinstance(z, dict) and not z.get("no_go") and isinstance(z.get("presence_entity"), str) and z["presence_entity"]}


async def _radar_cycle(hass, layout, now=None):
    """One reading: every placed radar's targets, followed as tracks and
    paired with things; the untracked count, the rooms and the subscribers
    told; automatic pins taken. True when a radar is placed."""
    global _radar_frame
    now = time.time() if now is None else now
    if not isinstance(layout, dict):
        return False
    placed = [(f, r) for f in layout.get("floor", []) for r in (f.get("radars") or [])
              if isinstance(r, dict) and r.get("device_id") and isinstance(r.get("cords"), dict)]
    if not placed:
        sensors = _presence_sensors(hass, layout) if _core()._tuning(layout, "mmwave_rooms") else {}
        if sensors:
            # No radar on the plan: the rooms' presence sensors alone, on the radar's clock.
            if _radar_frame["targets"] or _radar_tracker.tracks:   # a radar just taken off
                _radar_frame = {"t": now, "targets": [], "claims": {}}
                _radar_tracker.clear()
                _core().update_sextant_sensor_state(hass, UNTRACKED_ENTITY_ID, 0, {"rooms": [], "targets": []})
                _radar_push(hass, [])
            _core().radar_rooms(hass, radars_mod.presence_rooms(
                {}, sensors, _room_presence_on, now, _room_holds(layout), _core()._tuning(layout, "mmwave_hold_s")))
            return True
        _room_presence_on.clear()
        if _radar_frame["targets"] or _radar_tracker.tracks or hass.data.get("sextant_radar_rooms"):
            _radar_frame = {"t": now, "targets": [], "claims": {}}
            _radar_tracker.clear()
            _core().update_sextant_sensor_state(hass, UNTRACKED_ENTITY_ID, 0, {"rooms": [], "targets": []})
            _core().radar_rooms(hass, {})
            _radar_push(hass, [])
        return False
    specs = _radar_specs(hass, now)
    plan = [{"entity": "_radar", "data": layout}]
    targets = []
    # How many targets each radar sees - through the wall too, and before two
    # radars' views of one person become one: an automatic pin needs a
    # sensor that sees only them (a thing beside its owner on the other side
    # of the wall could otherwise claim the one inside).
    seen_by = {}
    for floor, radar in placed:
        scale = floor.get("scale")
        spec = specs.get(radar["device_id"])
        if spec is None or not isinstance(scale, (int, float)) or scale <= 0:
            continue
        zone_polys = _core()._floor_zone_polygons(hass, plan, "_radar", floor.get("name"))
        for t in _radar_targets(hass, layout, floor, radar, spec):
            seen_by[radar.get("radar_id")] = seen_by.get(radar.get("radar_id"), 0) + 1
            if t["outside"]:
                continue                     # behind a wall: someone else's room
            if _core()._point_in_no_go(t["cords"], zone_polys):
                continue                     # the stairwell, or the garden through the window
            targets.append({"floor": floor["name"], "radar": radar.get("radar_id"), "radar_name": spec.get("name") or radar["device_id"],
                            "index": t["index"], "cords": t["cords"], "speed": t["speed"],
                            "height_m": t["height_m"], "posture": t["posture"], "limit": t["limit"], "thing": None})
    targets = _merge_radar_targets(layout, targets)
    for t in targets:
        t["room"] = _core().find_zone_for_point(hass, plan, "_radar", t["floor"], Point(*t["cords"]))
    # Follow them as tracks; a room's own Hold keeps a lost track longer.
    _radar_tracker.verify_s = _core()._tuning(layout, "mmwave_verify_s")
    _radar_tracker.hold_s = _core()._tuning(layout, "mmwave_hold_s")
    scales = {f.get("name"): f["scale"] for f in layout["floor"] if isinstance(f.get("scale"), (int, float)) and f["scale"] > 0}
    holds = _room_holds(layout)
    tracks = _radar_tracker.update(targets, now, scales, holds)
    # Pair per floor, against each thing's Bluetooth fix from the last cycle.
    rows = [r for r in _core().apitricords if isinstance(r, dict) and now - (r.get("updated") or 0) <= RADAR_FRESH_S
            and (r.get("updated") or 0) > _core()._frame_moved_at.get(r.get("floor"), 0.0)]   # not a fix from before its floor moved
    radius_m = _core()._tuning(layout, "mmwave_pair_m")
    for floor in {t["floor"] for t in tracks}:
        scale = scales.get(floor) or 1.0
        mine = [(i, tuple(t["cords"])) for i, t in enumerate(tracks) if t["floor"] == floor]
        things = [(r["ent"], tuple(r.get("raw") or r.get("cords"))) for r in rows
                  if r.get("floor") == floor and (r.get("raw") or r.get("cords"))
                  and (r.get("robot") or _core().thing_class(layout, r["ent"]) in RADAR_CLAIM_CLASSES)]
        pairs, _free = radars_mod.pair(mine, things, radius_m * scale)
        for i, ent in pairs.items():
            tracks[i]["thing"] = ent
    robots = {r["ent"] for r in rows if r.get("robot")}
    claims = {t["thing"]: t for t in tracks if t["thing"] and t["thing"] not in robots}
    _radar_frame = {"t": now, "targets": tracks, "claims": claims}
    # Counted: the verified tracks, held ones included. A new one may yet be
    # a reflection, so it is drawn but not counted.
    pets = {t["id"]: t["thing"] for t in tracks if t["thing"] and _core().thing_class(layout, t["thing"]) in rooms_mod.PET_CLASSES}
    pets.update({t["id"]: _radar_pet_claims[t["id"]] for t in tracks
                 if t["state"] == "held" and not t["thing"] and t["id"] in _radar_pet_claims})
    _radar_pet_claims.clear()
    _radar_pet_claims.update(pets)
    counted = [t for t in tracks if t["state"] != "new"]
    untracked = [t for t in counted if not t["thing"] and t["id"] not in pets]
    _core().update_sextant_sensor_state(hass, UNTRACKED_ENTITY_ID, len(untracked), {
        "rooms": sorted(set(t["room"] for t in untracked if t.get("room") and t["room"] != "unknown")),
        "targets": [{"room": t.get("room"), "floor": t["floor"], "radar": ", ".join(_radar_names(t)),
                     **({"posture": t["posture"]} if t.get("posture") else {}),
                     **({"held": True} if t["state"] == "held" else {})} for t in untracked],
    })
    by_room = {}
    if _core()._tuning(layout, "mmwave_rooms"):
        for t in counted:
            if t.get("room") and t["room"] != "unknown":
                seen = by_room.setdefault((t["floor"], t["room"]), {"count": 0, "held": 0, "unknown": 0, "pets": 0})
                seen["count"] += 1
                seen["held"] += t["state"] == "held"
                seen["unknown"] += not t["thing"] and t["id"] not in pets   # no phone, watch, pet tag or robot accounts for it
                seen["pets"] += t["id"] in pets
        by_room = radars_mod.presence_rooms(by_room, _presence_sensors(hass, layout), _room_presence_on, now, holds, _radar_tracker.hold_s)
    _core().radar_rooms(hass, by_room)       # every reading: a hold or "extended" runs out with nothing else changing
    _radar_push(hass, tracks)
    if _core()._tuning(layout, "mmwave_auto_pins"):
        await _radar_auto_pins(hass, layout, tracks, rows, now, seen_by)
    return True


async def _radar_auto_pins(hass, layout, targets, rows, now, seen_by=None):
    """A location pin wherever a person is the only target of every radar
    that sees them, one thing has claimed them, and both have been still for
    AUTO_PIN_STILL_S. ``seen_by`` is each radar's target count, through the
    wall included and before merging (without it, the targets given count)."""
    if seen_by is None:
        seen_by = {}
        for t in targets:
            for r in t.get("radars") or [t["radar"]]:
                seen_by[r] = seen_by.get(r, 0) + 1
    still_speed = _core()._tuning(layout, "stationary_speed")
    row_of = {r["ent"]: r for r in rows}
    frames = dict(_core()._frame_epoch)   # the targets' frame: a floor moved meanwhile pins nothing
    seen = set()
    for t in targets:
        members = t.get("radars") or [t["radar"]]
        if any(seen_by.get(r, 0) != 1 for r in members) or not t["thing"] or row_of.get(t["thing"], {}).get("robot"):
            continue
        radar = tuple(sorted(str(r) for r in members))
        ent = t["thing"]
        row = row_of.get(ent) or {}
        scale = next((f.get("scale") for f in layout["floor"] if f.get("name") == t["floor"]), None) or 1.0
        still = (row.get("speed") is not None and row["speed"] < still_speed) and (t["speed"] is None or t["speed"] < 0.15)
        prev = _radar_still.get(ent)
        if not still:
            _radar_still.pop(ent, None)
            continue
        seen.add(ent)
        if not prev or prev["radar"] != radar or math.hypot(prev["cords"][0] - t["cords"][0], prev["cords"][1] - t["cords"][1]) > 0.5 * scale:
            _radar_still[ent] = {"radar": radar, "cords": t["cords"], "since": now}
            continue
        if now - prev["since"] < AUTO_PIN_STILL_S or now - _radar_last_pin.get(ent, 0.0) < AUTO_PIN_EVERY_S:
            continue
        if await _add_auto_pin(hass, ent, t, scale, now, frames.get(t["floor"], 0)):
            _radar_last_pin[ent] = now
    for ent in [e for e in _radar_still if e not in seen]:
        _radar_still.pop(ent, None)


def _auto_pins(marks, ent):
    return [m for m in marks if m.get("entity") == ent and str(m.get("source") or "").startswith(AUTO_PIN_SOURCE)]


def _auto_pin_too_near(pins, target, scale):
    x, y = target["cords"]
    return any(m.get("floor") == target["floor"] and math.hypot(m["x"] - x, m["y"] - y) < AUTO_PIN_MIN_GAP_M * scale for m in pins)


async def _add_auto_pin(hass, ent, target, scale, now, frame=None):
    """Record an automatic location pin at a radar target. False when there
    are too few recent cycles to pin, or a recent pin is already that close."""
    # Nothing from before the radar saw them settle here, nor from before they moved.
    since = max(now - truth_mod.DEFAULT_WINDOW_SECS, (_radar_still.get(ent) or {}).get("since", 0.0))
    samples, _moved = truth_mod.pin_samples(_core()._truth_buffer, ent, target["floor"], since)
    if len(samples) < truth_mod.MIN_SAMPLES:
        return False
    x, y = target["cords"]
    async with _core().TRUTH_LOCK:  # the Tune page edits the same file
        if frame is not None and _core()._frame_epoch.get(target["floor"], 0) != frame:
            return False   # an import moved the floor since the target was seen
        # Someone in their usual seat is declined on every radar tick, and the file holds every pin's samples: the pins
        # in memory are the file's, so they decide it without a load. Under the lock: a pin being deleted is gone from them.
        if _auto_pin_too_near(_auto_pin_declined.get(ent) or _auto_pins(_core()._truth_marks, ent)[-5:], target, scale):
            return False
        store = await load_truth(hass)
        marks = store.setdefault("marks", [])
        mine = _auto_pins(marks, ent)
        if _auto_pin_too_near(mine[-5:], target, scale):
            # The file is not what is in memory (a start that could not read it): remembered, or the next tick loads it again.
            _auto_pin_declined[ent] = [{k: m[k] for k in ("floor", "x", "y") if k in m} for m in mine[-5:]]
            return False
        mark = {"id": int(store.get("next_id") or 1), "entity": ent, "floor": target["floor"], "x": round(float(x), 2),
                "y": round(float(y), 2), "t": now, "samples": samples,
                "source": f"{AUTO_PIN_SOURCE}:{'+'.join(_radar_names(target))}"}
        store["next_id"] = mark["id"] + 1
        marks.append(mark)
        loose = [m for m in mine if not m.get("keep")]   # a pin kept fresh is the user's, not the cap's
        extra = len(loose) + 1 - AUTO_PIN_KEEP
        if extra > 0:
            drop = {id(m) for m in loose[:extra]}
            store["marks"] = [m for m in marks if id(m) not in drop]
        await save_truth(hass, store)
        await _core()._replace_truth_marks(hass, store["marks"])
    _LOGGER.info("mmWave pin for %s on %s at (%.0f, %.0f) from %s", ent, target["floor"], x, y,
                 ", ".join(_radar_names(target)))
    return True


def _radar_adjust_fix(entity, floor, layout):
    """The hook: a thing that claimed a target is placed on it."""
    claim = _radar_claim(entity, floor, layout)
    return None if claim is None else {"cords": claim["cords"], "conf": _core().ANCHOR_CONF, "by": claim.get("radar_name")}


def _radar_forget(entity):
    for table in (_radar_still, _radar_last_pin, _auto_pin_declined):
        table.pop(entity, None)


def _radar_floor_moved(floor):
    """Nothing held in the floor's old frame (a track, a claim) is used again."""
    on = lambda v: (v.get("floor") if isinstance(v, dict) else getattr(v, "floor", None)) == floor  # noqa: E731
    _radar_frame["claims"] = {e: v for e, v in (_radar_frame.get("claims") or {}).items() if not on(v)}
    _radar_frame["targets"] = [v for v in _radar_frame.get("targets") or [] if not on(v)]
    _radar_tracker.tracks = [v for v in _radar_tracker.tracks if not on(v)]


def attach(hooks) -> None:
    hooks_mod.add(hooks, "adjust_fix", "radar", _radar_adjust_fix)
    hooks_mod.add(hooks, "forget", "radar", _radar_forget)
    hooks_mod.add(hooks, "floor_moved", "radar", _radar_floor_moved)


def fresh_targets(now) -> list:
    """The last reading's tracks, while they are fresh."""
    return [t for t in (_radar_frame.get("targets") or [])] if now - _radar_frame.get("t", 0) <= RADAR_FRESH_S else []


def pins_changed() -> None:
    """The pins are other ones: whatever was declined for being too near them may be taken now."""
    _auto_pin_declined.clear()
