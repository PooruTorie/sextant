"""Floors, rooms, anchors and proxies from another integration (sextant.import_layout).

Another integration that already has the house drawn (Device Floorplan was the
first) sends it here instead of the user drawing it twice. Everything the
import creates carries a marker, ``"source": {"integration": ..., "id": ...}``,
so the next import updates or removes its own items and never anything drawn
in Sextant.

What is matched to what:

- a floor by its marker, else by HA ``floor_id``, else by name;
- a room by its marker, else by HA ``area_id``;
- a proxy by its MAC on that floor (one proxy may be placed on several);
- a pin (an anchor shared between floors) by its marker, else by name.

An item that matches but is not the importer's own is left alone and reported
as skipped, unless the floor is sent with ``adopt: true``: then it is updated
and becomes the importer's. A floor that exists in Sextant and is not the
importer's is only touched with ``adopt``, since its plan image and every
coordinate on it are in Sextant's frame, not the importer's.

A list that is sent is the importer's whole list for that floor: its own items
missing from it are removed. A list that is not sent is not touched. Floors are
never removed here.

Coordinates are plan pixels at the floor's ``scale`` (pixels per metre), as
everywhere else in the layout. An adopted floor drawn on another picture can
carry a ``transform`` (old pixels to new: a turn, a scale and a shift), and
everything already on it moves with the floor before the sent lists apply.
Pure: no Home Assistant imports.
"""
from __future__ import annotations

import math
import random
import time

# A proxy moved less than this keeps its stored position: rounding on the
# importer's side would otherwise mark its calibration stale on every import.
PROXY_MOVE_M = 0.02
FLOOR_KEYS = ("floor_id", "level", "elevation", "scale")
# Every list on a floor whose items have a place on the plan (layout_check.FLOOR_LISTS).
PLACED_LISTS = ("receivers", "zones", "subzones", "pins", "remarks", "radars", "access_points")
# A transform may stray from a pure turn and scale by this share of its scale
# (the importer's fit rounds); anything more mirrors, shears or squashes the floor.
SIMILAR_TOL = 0.01
# The bias field is a grid along the plan's axes: it moves with a turn this
# small, and past it is dropped for the user to paint again.
GRID_TURN_DEG = 0.5


def _uid(prefix: str) -> str:
    """The editor's id shape (sextant-edit.js uid)."""
    return f"{prefix}_{int(time.time() * 1000)}_{''.join(random.choices('abcdefghijklmnopqrstuvwxyz0123456789', k=6))}"


def _mine(item, source) -> bool:
    marker = item.get("source") if isinstance(item, dict) else None
    return isinstance(marker, dict) and marker.get("integration") == source


def _marker(item, source):
    return item.get("source", {}).get("id") if _mine(item, source) else None


def _mac(value) -> str:
    return str(value or "").strip().lower()


def _list(floor, key) -> list:
    """A floor's list, made one if the stored floor has it null or missing."""
    if not isinstance(floor.get(key), list):
        floor[key] = []
    return floor[key]


def _fallback(items, ok, source, wanted, claimed):
    """The first item `ok` accepts that no other incoming item has: not
    claimed this call, and not one of the source's own with an id being sent."""
    return next((x for x in items if ok(x) and id(x) not in claimed
                 and not (_mine(x, source) and _marker(x, source) in wanted)), None)


def check(floors) -> str | None:
    """Why an import cannot be applied as sent, or None. Ids must be unique
    so each incoming item claims at most one stored one."""
    def dupes(values):
        seen, out = set(), set()
        for v in values:
            (out if v in seen else seen).add(v)
        return out
    if d := dupes(f["id"] for f in floors):
        return f"floor id {sorted(d)[0]!r} is sent twice"
    if d := dupes(f["floor_id"] for f in floors if f.get("floor_id")):
        return f"HA floor {sorted(d)[0]!r} is on two floors"
    for f in floors:
        if d := dupes(_mac(p["address"]) for p in f.get("proxies") or []):
            return f"proxy {sorted(d)[0]} is sent twice on floor {f['id']!r}"
        for kind in ("rooms", "pins"):
            if d := dupes(x["id"] for x in f.get(kind) or []):
                return f"{kind[:-1]} id {sorted(d)[0]!r} is sent twice on floor {f['id']!r}"
        if d := dupes(r["name"] for r in f.get("rooms") or []):
            return f"room name {sorted(d)[0]!r} is used twice on floor {f['id']!r}"
        if d := dupes(r["area_id"] for r in f.get("rooms") or [] if r.get("area_id")):
            return f"area {sorted(d)[0]!r} is on two rooms of floor {f['id']!r}"
        if d := dupes(x["name"].strip() for x in f.get("pins") or []):
            return f"pin name {sorted(d)[0]!r} is used twice on floor {f['id']!r}"
        if any(c in str(f.get("name") or "") for c in "/\\"):
            return f"floor name {f['name']!r} cannot contain a slash (it names the plan's file)"
        if f.get("transform") is not None:
            if not f.get("adopt"):
                return f"floor {f['id']!r}: a transform moves what Sextant has on the floor, so it needs adopt: true"
            if (problem := transform_problem(f["transform"])) is not None:
                return f"floor {f['id']!r}: {problem}"
    return None


def transform_problem(t) -> str | None:
    """Why ``t`` ({a, b, c, d, tx, ty}: x' = a x + b y + tx, y' = c x + d y + ty)
    is not a turn, a scale and a shift, or None."""
    if not all(_num(t.get(k)) for k in ("a", "b", "c", "d", "tx", "ty")):
        return "the transform needs six finite numbers: a, b, c, d, tx, ty"
    s = math.hypot(t["a"], t["c"])
    if not s or abs(t["a"] - t["d"]) > SIMILAR_TOL * s or abs(t["b"] + t["c"]) > SIMILAR_TOL * s:
        return "the transform may only turn, scale and shift (no mirror, shear or squash)"
    if not 0.1 <= s <= 10:
        return "the transform's scale must be between 0.1 and 10"
    return None


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def move_floor(layout: dict, floor: dict, t: dict) -> dict:
    """Move everything on ``floor`` (and the robots lined up with it) by ``t``,
    in place. Returns how many of each moved, and whether the bias field was
    dropped. Points take the matrix as sent; lengths and headings take its
    turn and scale (turn_and_scale)."""
    s, turn = turn_and_scale(t)

    def move(p) -> bool:
        if not isinstance(p, dict) or not _num(p.get("x")) or not _num(p.get("y")):
            return False
        p["x"], p["y"] = move_point(t, p["x"], p["y"])
        if _num(p.get("r")):
            p["r"] = round(p["r"] * s, 3)   # a rounded corner's radius, in pixels
        return True

    moved = {}
    for key in PLACED_LISTS:
        for item in floor.get(key) or []:
            if not isinstance(item, dict):
                continue
            cords = item.get("cords")
            hit = any([move(p) for p in cords]) if isinstance(cords, list) else move(cords)
            if key == "radars" and (_num(item.get("heading")) or item.get("heading") is None):
                # Clockwise, as the plan's y points down; unset is 0 (radars.to_plan).
                item["heading"] = round(((item.get("heading") or 0.0) + math.degrees(turn)) % 360, 3)
            if hit:
                moved[key] = moved.get(key, 0) + 1
    field = floor.get("bias_field")
    if isinstance(field, dict):
        corner = {"x": field.get("x0"), "y": field.get("y0")}
        if not (_num(field.get("cell_px")) and field["cell_px"] > 0) and _num(field.get("cell_m")) and _num(floor.get("scale")):
            field["cell_px"] = field["cell_m"] * floor["scale"]   # laid before cell_px was kept (floor_field); the old scale
        if abs(math.degrees(turn)) <= GRID_TURN_DEG and _num(field.get("cell_px")) and move(corner):
            field["x0"], field["y0"], field["cell_px"] = corner["x"], corner["y"], round(field["cell_px"] * s, 4)
        else:
            floor.pop("bias_field")
            moved["bias_field_dropped"] = True
    robots = layout.get("robots")
    for robot in robots.values() if isinstance(robots, dict) else ():
        if not isinstance(robot, dict) or robot.get("floor") != floor.get("name"):
            continue
        dock = robot.get("dock_plan")   # the dock the user marked, refitted from on the next map change
        if isinstance(dock, list) and len(dock) == 2 and all(_num(v) for v in dock):
            robot["dock_plan"] = list(move_point(t, *dock))
        fit = (robot.get("fit") or {}).get("transform") if isinstance(robot.get("fit"), dict) else None
        if isinstance(fit, dict) and all(_num(fit.get(k)) for k in ("scale", "theta", "tx", "ty")):
            origin = {"x": fit["tx"], "y": fit["ty"]}
            move(origin)
            fit.update(scale=fit["scale"] * s, theta=fit["theta"] + turn, tx=origin["x"], ty=origin["y"])
            moved["robots"] = moved.get("robots", 0) + 1
    return moved


def move_point(t: dict, x: float, y: float) -> tuple:
    """One plan point moved by ``t``, the matrix as sent."""
    return (round(t["a"] * x + t["b"] * y + t["tx"], 3), round(t["c"] * x + t["d"] * y + t["ty"], 3))


def turn_and_scale(t: dict) -> tuple:
    """(scale, turn in radians) of ``t``: what lengths and headings follow.
    shortcut: read off a and c alone; check() keeps b and d within SIMILAR_TOL of them."""
    return math.hypot(t["a"], t["c"]), math.atan2(t["c"], t["a"])


def _unique(names, kind, floor):
    """Refuse a result with two items of one name (occupancy and pin pairing go by name)."""
    seen = set()
    for n in names:
        if n in seen:
            raise ValueError(f"{kind} on {floor.get('name')!r} would have two named {n!r}; rename one first")
        seen.add(n)


def _section(report, kind):
    return report.setdefault(kind, {"created": [], "updated": [], "removed": [], "skipped": []})


def _find_floor(floors, source, incoming):
    by_marker = [f for f in floors if _marker(f, source) == incoming["id"]]
    if by_marker:
        return by_marker[0]
    if incoming.get("floor_id"):
        hit = next((f for f in floors if f.get("floor_id") == incoming["floor_id"]), None)
        if hit is not None:
            return hit
    name = str(incoming.get("name") or "").strip().lower()
    return next((f for f in floors if name and str(f.get("name", "")).strip().lower() == name), None)


def _rooms(floor, rooms, source, adopt, report):
    out = _section(report, "rooms")
    zones = _list(floor, "zones")
    wanted, claimed = {r["id"] for r in rooms}, set()
    # Occupancy knows a room by floor and name: never two rooms of one name.
    theirs = {z.get("entity_id") for z in zones if not _mine(z, source) and not z.get("no_go")}
    their_areas = {z.get("area_id"): z for z in zones if not _mine(z, source) and not z.get("no_go") and z.get("area_id")}
    for room in rooms:
        hit = next((z for z in zones if _marker(z, source) == room["id"]), None)
        if hit is None and room.get("area_id"):
            hit = _fallback(zones, lambda z: not z.get("no_go") and z.get("area_id") == room["area_id"],
                            source, wanted, claimed)
            if hit is not None and not _mine(hit, source) and not adopt:
                out["skipped"].append({"id": room["id"], "name": room["name"],
                                       "reason": f"room {hit.get('entity_id')!r} has this area in Sextant"})
                continue
        if room.get("area_id") and their_areas.get(room["area_id"], hit) is not hit:
            out["skipped"].append({"id": room["id"], "name": room["name"], "reason": "a Sextant room has this area"})
            continue
        if room["name"] in theirs and (hit is None or hit.get("entity_id") != room["name"]):
            out["skipped"].append({"id": room["id"], "name": room["name"], "reason": "a Sextant room has this name"})
            continue
        cords = [{"x": float(p["x"]), "y": float(p["y"])} for p in room["cords"]]
        if hit is not None:
            claimed.add(id(hit))
        if hit is None:
            zones.append({"zone_id": _uid("zone"), "entity_id": room["name"], "poly": True, "cords": cords,
                          "type": "zone", **({"area_id": room["area_id"]} if room.get("area_id") else {}),
                          "source": {"integration": source, "id": room["id"]}})
            out["created"].append(room["name"])
            continue
        new = {"entity_id": room["name"], "cords": cords, "poly": True,
               "source": {"integration": source, "id": room["id"]}}
        if room.get("area_id"):
            new["area_id"] = room["area_id"]
        unlinked = not room.get("area_id") and "area_id" in hit   # a room's fields are sent whole
        if unlinked or any(hit.get(k) != v for k, v in new.items()):
            hit.pop("area_id", None)
            hit.update(new)
            out["updated"].append(room["name"])
    gone = [z for z in zones if _mine(z, source) and _marker(z, source) not in wanted]
    for z in gone:
        zones.remove(z)
        out["removed"].append(z.get("entity_id"))
    _unique([z.get("entity_id") for z in zones if not z.get("no_go")], "rooms", floor)
    _unique([z.get("area_id") for z in zones if not z.get("no_go") and z.get("area_id")], "HA areas of rooms", floor)
    return {z.get("zone_id") for z in gone}


def _pins(floor, pins, source, adopt, report):
    out = _section(report, "pins")
    have = _list(floor, "pins")
    wanted, claimed = {p["id"] for p in pins}, set()
    # Pins pair up between floors by name (registration.floor_pins, stripped):
    # an imported pin must never share one with a pin drawn in Sextant.
    theirs = {str(p.get("name") or "").strip() for p in have if not _mine(p, source)}
    for pin in pins:
        name = pin["name"].strip()
        hit = next((p for p in have if _marker(p, source) == pin["id"]), None)
        if name in theirs:
            if not adopt or hit is not None:   # adopt takes the Sextant pin, never renames another onto it
                out["skipped"].append({"id": pin["id"], "name": name, "reason": "a Sextant pin has this name"})
                continue
            if hit is None:
                hit = _fallback(have, lambda p: str(p.get("name") or "").strip() == name, source, wanted, claimed)
        new = {"name": name, "cords": {"x": float(pin["x"]), "y": float(pin["y"])},
               "source": {"integration": source, "id": pin["id"]}}
        if hit is not None:
            claimed.add(id(hit))
        if hit is None:
            have.append({"pin_id": _uid("pin"), **new})
            out["created"].append(pin["name"])
        elif any(hit.get(k) != v for k, v in new.items()):
            hit.update(new)
            out["updated"].append(pin["name"])
    for p in [p for p in have if _mine(p, source) and _marker(p, source) not in wanted]:
        have.remove(p)
        out["removed"].append(p.get("name"))
    _unique([str(p.get("name") or "").strip() for p in have], "pins", floor)


def _proxies(floor, proxies, source, adopt, scanners, report):
    """One placement per floor: a proxy may be placed on several floors (a
    stairwell proxy heard upstairs and down), so a MAC is matched on this
    floor only. A proxy that moves floors is removed from the old floor's list
    and created on the new one, without the old floor's correction."""
    out = _section(report, "proxies")
    receivers = _list(floor, "receivers")
    scale = float(floor.get("scale") or 0) or None
    here = {_mac(r.get("address")): r for r in receivers if isinstance(r, dict) and r.get("address")}
    # Placed before proxies carried their MAC: known only by the scanner's slug.
    bare = {r.get("entity_id"): r for r in receivers if isinstance(r, dict) and not r.get("address")}
    sent = set()
    for proxy in proxies:
        mac = _mac(proxy["address"])
        sent.add(mac)
        slug = (scanners or {}).get(mac, {}).get("slug") or mac.replace(":", "_")
        hit = here.get(mac) or bare.get(slug)
        if hit is not None and not _mine(hit, source) and not adopt:
            out["skipped"].append({"address": mac, "reason": "placed on this floor in Sextant"})
            continue
        cords = {"x": float(proxy["x"]), "y": float(proxy["y"])}
        if hit is None:
            hit = here[mac] = {"entity_id": slug, "cords": cords, "type": "receiver", "address": mac}
            receivers.append(hit)
            out["created"].append(mac)
        else:
            old = hit.get("cords") or {}
            moved = not isinstance(old.get("x"), (int, float)) or not isinstance(old.get("y"), (int, float)) \
                or scale is None or math.hypot(old["x"] - cords["x"], old["y"] - cords["y"]) / scale >= PROXY_MOVE_M
            if moved:
                hit["cords"] = cords
                out["updated"].append(mac)
        if proxy.get("height") is not None and hit.get("height") != proxy["height"]:
            hit["height"] = float(proxy["height"])
            if mac not in out["updated"] and mac not in out["created"]:
                out["updated"].append(mac)
        if hit.get("source") != {"integration": source, "id": mac}:
            hit["address"] = mac
            hit["source"] = {"integration": source, "id": mac}
            if mac not in out["updated"] and mac not in out["created"]:
                out["updated"].append(mac)
    for r in [r for r in receivers if _mine(r, source) and _mac(r.get("address")) not in sent]:
        receivers.remove(r)
        out["removed"].append(_mac(r.get("address")))


def apply(layout: dict, source: str, floors: list, scanners: dict | None = None) -> dict:
    """Apply an import to `layout` in place. Returns the report.

    ``report["floors"]`` has, per floor sent, what was created, updated,
    removed and skipped (with why); ``report["orphaned_spots"]`` names the
    spots (the objects) whose room the import removed; ``report["images"]`` lists
    ``(floor name, image path)`` for the caller to copy, which is file work
    this module does not do; ``report["rooms_changed"]`` names the floors
    whose rooms were sent, the only ones whose spots need clipping;
    ``report["transforms"]`` lists ``(floor name, transform)`` for what is
    kept outside the layout (truth marks, the Wi-Fi map).
    """
    have = layout.setdefault("floor", [])
    report = {"floors": [], "orphaned_spots": [], "images": [], "rooms_changed": [], "transforms": []}
    accepted, claimed = [], set()
    for incoming in floors:
        adopt = bool(incoming.get("adopt"))
        entry = {"id": incoming["id"]}
        report["floors"].append(entry)
        floor = _find_floor(have, source, incoming)
        if floor is None:
            if not incoming.get("name") or not incoming.get("scale"):
                entry["skipped"] = "a new floor needs a name and a scale"
                continue
            floor = {"name": incoming["name"], "receivers": [], "zones": [], "subzones": [], "pins": [],
                     **({"floor_id": incoming["floor_id"]} if incoming.get("floor_id") else {})}
            have.append(floor)
            entry["created"] = True
        elif id(floor) in claimed:
            raise ValueError(f"two floors sent match {floor['name']!r}")
        elif not _mine(floor, source) and not adopt:
            entry["floor"] = floor["name"]
            entry["skipped"] = "this floor was drawn in Sextant; send adopt: true to take it over"
            continue
        if incoming.get("floor_id") and any(f is not floor and f.get("floor_id") == incoming["floor_id"] for f in have):
            raise ValueError(f"HA floor {incoming['floor_id']!r} is already linked to another Sextant floor")
        claimed.add(id(floor))
        accepted.append((incoming, floor, entry, adopt))
    for incoming, floor, entry, adopt in accepted:
        floor["source"] = {"integration": source, "id": incoming["id"]}
        entry["floor"] = floor["name"]
        if incoming.get("transform") is not None and not entry.get("created"):
            # First, so the sent lists then land on a floor already in the new frame.
            entry["moved"] = move_floor(layout, floor, incoming["transform"])
            report["transforms"].append((floor["name"], incoming["transform"]))
            if incoming.get("scale") is None and _num(floor.get("scale")):
                # Resized, the plan has that many more pixels to the metre (a sent scale wins below).
                floor["scale"] = round(floor["scale"] * turn_and_scale(incoming["transform"])[0], 6)
        if incoming.get("name") and incoming["name"] != floor["name"]:
            entry["name_kept"] = floor["name"]   # renaming would orphan its map and every place named by it
        for key in FLOOR_KEYS:
            if incoming.get(key) is not None:
                floor[key] = incoming[key]
        if incoming.get("image"):
            report["images"].append((floor["name"], incoming["image"]))
        if incoming.get("rooms") is not None:
            removed = _rooms(floor, incoming["rooms"], source, adopt, entry)
            report["rooms_changed"].append(floor["name"])
            for spot in floor.get("subzones") or []:
                if isinstance(spot, dict) and spot.get("parent") in removed:
                    spot["parent"] = None   # confinement may give it a room; else it is parentless, not dangling
                    report["orphaned_spots"].append(spot)
        if incoming.get("pins") is not None:
            _pins(floor, incoming["pins"], source, adopt, entry)
        if incoming.get("proxies") is not None:
            _proxies(floor, incoming["proxies"], source, adopt, scanners, entry)
    return report


def changed_floors(before, after) -> list:
    """Names of the floors that differ, ignoring what calibration writes.

    What ``sextant_layout_changed`` reports: a floor added, removed or edited.
    Corrections and calibration state change on their own every few minutes
    and say nothing about the drawing, so they do not count.
    """
    def drawn(layout):
        out = {}
        for f in (layout.get("floor") or []) if isinstance(layout, dict) else []:
            if not isinstance(f, dict):
                continue
            g = {k: v for k, v in f.items() if k != "calibration"}
            g["receivers"] = [{k: v for k, v in r.items() if k not in ("correction", "calibration")}
                              if isinstance(r, dict) else r for r in f.get("receivers") or []]
            out[str(f.get("name"))] = g
        return out
    a, b = drawn(before), drawn(after)
    return sorted(n for n in set(a) | set(b) if a.get(n) != b.get(n))
