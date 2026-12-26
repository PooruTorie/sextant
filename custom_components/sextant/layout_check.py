"""Is a layout safe to store? The one check every way in uses.

The positioning cycle reads the layout every few seconds and trusts its
shape: floors are dicts with a name, the lists on them hold dicts, and every
coordinate is a finite number. A layout that breaks that (a hand-edited
upload, a script, ``NaN`` - which Python's JSON parser accepts) used to be
stored as it was and then fail every cycle until someone noticed. This is
asked first, by ``layout/save``, the floor upload and snapshot restore.

Deliberately structural: it says nothing about whether a room makes sense,
only that the cycle can read it. Pure: no Home Assistant imports.
"""
from __future__ import annotations

import math
import re

# The lists a floor may carry, each of dicts.
FLOOR_LISTS = ("receivers", "zones", "subzones", "pins", "remarks", "radars", "access_points")
# Top-level maps keyed by thing: each must be a dict when present, as the
# cycle reads them with .get(). Named one by one: not every thing_* key is a
# map - thing_height is one number for every thing (see _thing_height).
MAP_KEYS = (
    "thing_names", "thing_classes", "thing_colors", "thing_icons", "thing_heights", "thing_estimators",
    "thing_fp_weights", "thing_fp_gains", "thing_ref_offsets", "thing_owners", "thing_pronouns",
    "thing_locates_owner", "thing_always_home", "thing_home_entity", "thing_battery_entity", "thing_charging_entity",
    "thing_mesh_node_entity",
    "thing_ids",
    "class_always_home", "class_habit_gain", "class_habit_floor_weight",
)
# Upper bounds that keep a single save from stalling the loop (see the shapes
# and the spot confinement, which walk every vertex).
MAX_FLOORS = 50
MAX_ITEMS_PER_LIST = 2000
MAX_VERTICES = 2000


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


# Rooms and spots are outlines (a list of corners); everything else on a floor
# sits at one point (an object with x and y, or nothing yet: unplaced).
SHAPE_LISTS = ("zones", "subzones")


def _xy_problem(p, where, required) -> str | None:
    """A point's x and y must be finite numbers: always for a corner; for a
    placed item once either is given (an empty object is "not placed")."""
    if not isinstance(p, dict):
        return f"{where}: a point must be an object with x and y"
    if required or "x" in p or "y" in p:
        for k in ("x", "y"):
            if not _finite(p.get(k)):
                return f"{where}: {k} must be a finite number"
    if p.get("r") is not None and not _finite(p["r"]):
        return f"{where}: r must be a finite number"
    return None


def _cords_problem(cords, where, key) -> str | None:
    """``cords`` as this kind of item needs it: a list of corners for a room
    or spot, a point for anything else. None is always allowed (not drawn,
    not placed)."""
    if cords is None:
        return None
    if key in SHAPE_LISTS:
        if not isinstance(cords, list):
            return f"{where}: an outline must be a list of corners"
        if len(cords) > MAX_VERTICES:
            return f"{where}: more than {MAX_VERTICES} corners"
        for i, p in enumerate(cords):
            if (problem := _xy_problem(p, f"{where} corner {i + 1}", True)) is not None:
                return problem
        return None
    if not isinstance(cords, dict):
        return f"{where}: a position must be an object with x and y"
    return _xy_problem(cords, where, False)


def layout_problem(layout) -> str | None:
    """Why this layout cannot be stored, or None when it can."""
    if not isinstance(layout, dict):
        return "the layout must be an object"
    floors = layout.get("floor")
    if not isinstance(floors, list):
        return "layout.floor must be a list"
    if len(floors) > MAX_FLOORS:
        return f"more than {MAX_FLOORS} floors"
    seen = set()
    for n, floor in enumerate(floors):
        if not isinstance(floor, dict) or not isinstance(floor.get("name"), str) or not floor["name"]:
            return f"floor {n + 1}: every floor needs a name"
        name = floor["name"]
        key = re.sub(r"[\s_-]+", "", re.sub(r"\.[a-z0-9]+$", "", name.lower()))  # as the panel's mapUrlFor matches a floor to its map
        if key in seen:
            return f"two floors are named {name}: floors (and their maps) are told apart by name"
        seen.add(key)
        scale = floor.get("scale")
        if scale is not None and not (_finite(scale) and scale > 0):
            return f"{name}: scale must be a positive number"
        for key in ("level", "elevation", "bias"):
            if floor.get(key) is not None and not _finite(floor[key]):
                return f"{name}: {key} must be a number"
        for key in ("mode_entity", "mode_label"):
            if floor.get(key) is not None and not isinstance(floor[key], str):
                return f"{name}: {key} must be text"
        for key in FLOOR_LISTS:
            items = floor.get(key)
            if items is None:
                continue
            if not isinstance(items, list):
                return f"{name}: {key} must be a list"
            if len(items) > MAX_ITEMS_PER_LIST:
                return f"{name}: more than {MAX_ITEMS_PER_LIST} {key}"
            for i, item in enumerate(items):
                if not isinstance(item, dict):
                    return f"{name}: {key} {i + 1} must be an object"
                label = item.get("entity_id") or item.get("name") or item.get("mac") or f"{key} {i + 1}"
                if (problem := _cords_problem(item.get("cords"), f"{name}: {label}", key)) is not None:
                    return problem
    for key in MAP_KEYS:
        if layout.get(key) is not None and not isinstance(layout[key], dict):
            return f"layout.{key} must be an object"
    if layout.get("tuning") is not None and not isinstance(layout["tuning"], dict):
        return "layout.tuning must be an object"
    return None


# How update_layout finds an item in each floor list: the first key it has.
ITEM_KEYS = {
    "receivers": ("entity_id",),
    "zones": ("zone_id", "entity_id", "name"),
    "subzones": ("sub_zone_id", "entity_id", "name"),
    "pins": ("pin_id", "name"),
    "remarks": ("remark_id",),
    "radars": ("radar_id", "device_id"),
    "access_points": ("ap_id", "mac"),
}
# Written by Sextant itself (calibration, auto-correction): never by hand.
SERVER_KEYS = frozenset({"correction", "calibration", "bias_field"})


def patch_layout(layout, floor, kind, item, changes) -> dict:
    """Set or remove (value None) keys on one floor or one item on it, in place.

    Returns {key: [old, new]} for the keys that changed. Raises ValueError
    naming what was not found or not allowed. Identity keys and the keys
    Sextant writes itself are refused; the caller runs layout_problem after.
    """
    floors = [f for f in (layout or {}).get("floor") or [] if isinstance(f, dict)]
    target = next((f for f in floors if f.get("name") == floor), None)
    if target is None:
        raise ValueError(f"no floor named {floor!r}; floors: {', '.join(str(f.get('name')) for f in floors)}")
    if kind != "floor":
        keys = ITEM_KEYS.get(kind)
        if keys is None:
            raise ValueError(f"kind must be floor or one of {', '.join(ITEM_KEYS)}")
        if not item:
            raise ValueError(f"item is required for {kind}")
        hits = [x for x in target.get(kind) or [] if isinstance(x, dict) and any(x.get(k) is not None and str(x.get(k)) == str(item) for k in keys)]
        if len(hits) != 1:
            raise ValueError(f"{len(hits)} {kind} on {floor} match {item!r} (by {', '.join(keys)})")
        target = hits[0]
        protected = SERVER_KEYS | set(keys)
    else:
        protected = SERVER_KEYS | {"name", *FLOOR_LISTS}
    if not changes:
        raise ValueError("changes is empty")
    if bad := sorted(set(changes) & protected):
        raise ValueError(f"cannot change {', '.join(bad)} here")
    for key, new in changes.items():
        old = target.get(key)
        num = (int, float)
        if new is None or old is None:
            same = new is None or key != "address" or isinstance(new, str)
        else:
            same = type(new) is type(old) or (isinstance(new, num) and isinstance(old, num)
                                                and not isinstance(new, bool) and not isinstance(old, bool))
        if not same:
            raise ValueError(f"{key} must be {type(old).__name__ if old is not None else 'text'}, got {type(new).__name__}")
    changed = {}
    for key, new in changes.items():
        old = target.get(key)
        if new is None:
            if key in target:
                del target[key]
                changed[key] = [old, None]
        elif old != new:
            target[key] = new
            changed[key] = [old, new]
    return changed
