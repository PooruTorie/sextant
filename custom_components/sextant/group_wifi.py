"""The Wi-Fi part of the engine: collecting what the router knows of the phones (wifi.py), whose each is, and the Wi-Fi signal map (heat.py).

The core is reached as _core().name at the moment of use: it rebinds some of its names. _wifi_now, _wifi_heat and _wifi_heat_tick are
rebound here and nowhere else: read them as group_wifi.name at the moment of use."""
import json
import logging
import math
import time
from importlib import import_module

from . import heat as heat_mod
from . import hooks as hooks_mod
from . import rooms as rooms_mod
from . import wifi as wifi_mod
from . import world
from .storage import get_layout_version, load_wifi_heat, save_wifi_heat

_LOGGER = logging.getLogger(__name__)


def _core():
    """The integration module (sextant/__init__), imported lazily: it imports us."""
    return import_module(__package__)


# What Wi-Fi association has taught (wifi.py): access-point footprints and
# tracker-to-person scores; saved with the runtime. _wifi_now is this cycle's
# view: {"candidates", "aps": {mac: {"name", "floor", "room", "area_id", "floor_id"}},
# "assigned": {person: {"entity", "how", "confidence"}}, "people": {person: wifi dict}}.
_wifi_store = wifi_mod.new_store()
# The Wi-Fi signal map (heat.py): samples pooled per metre cell, saved on its own.
_wifi_heat = heat_mod.new_store()
_wifi_heat_tick = 0.0
_wifi_now = {}


def _unifi_access_points(hass):
    """Every access point the UniFi Network integration's controller knows
    (wifi.access_points), for the Edit page to place: all of them, not only
    the ones some client is on now. None while no UniFi hub is set up (no
    integration, or Home Assistant still starting): the list is not known,
    which is not the same as a controller that lists none."""
    registry = {}
    try:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        for device in _core()._iter_registry_devices(dr.async_get(hass)):
            if not str(getattr(device, "manufacturer", "") or "").startswith("Ubiquiti"):
                continue
            for kind, value in getattr(device, "connections", None) or ():
                mac = wifi_mod.norm_mac(value) if kind == "mac" else None
                if mac:
                    registry[mac] = {"name": getattr(device, "name_by_user", None) or getattr(device, "name", None),
                                     "area_id": getattr(device, "area_id", None)}
    except Exception:  # noqa: BLE001 - no registry: the controller's names stand
        registry = {}
    raws, loaded = [], False
    for entry in hass.config_entries.async_entries("unifi"):
        devices = getattr(getattr(getattr(entry, "runtime_data", None), "api", None), "devices", None)
        try:
            raws.extend(getattr(d, "raw", None) for d in devices.values())
        except Exception:  # noqa: BLE001 - an entry not set up (yet): nothing from it
            continue
        loaded = True
    return wifi_mod.access_points(raws, registry) if loaded else None


def _fritzmesh_snapshot(hass):
    """The loaded FRITZ! Mesh node/client snapshot, or empty values if absent."""
    nodes, clients, loaded = {}, {}, False
    integrations = (getattr(hass, "data", {}) or {}).get("fritzmesh") or {}
    for coordinator in integrations.values() if isinstance(integrations, dict) else ():
        data = getattr(coordinator, "data", None)
        mesh_nodes = getattr(data, "mesh_nodes_by_mac", None)
        mesh_clients = getattr(data, "clients_by_mac", None)
        if not isinstance(mesh_nodes, dict) or not isinstance(mesh_clients, dict):
            continue
        loaded = True
        nodes.update(mesh_nodes)
        clients.update(mesh_clients)
    return nodes, wifi_mod.fritzmesh_client_aps(clients), loaded


def _fritzmesh_access_points(hass):
    """Every FRITZ!Box/repeater in the loaded FRITZ! Mesh topology."""
    nodes, _clients, loaded = _fritzmesh_snapshot(hass)
    if not loaded:
        return None
    registry = {}
    try:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        for device in _core()._iter_registry_devices(dr.async_get(hass)):
            for domain, identifier in getattr(device, "identifiers", None) or ():
                mac = wifi_mod.norm_mac(identifier) if domain == "fritzmesh" else None
                if mac:
                    registry[mac] = {
                        "name": getattr(device, "name_by_user", None) or getattr(device, "name", None),
                        "area_id": getattr(device, "area_id", None),
                    }
    except Exception:  # noqa: BLE001 - the topology's names stand without a registry
        registry = {}
    return wifi_mod.fritzmesh_access_points(nodes.values(), registry)


def _network_access_points(hass):
    """AP inventory from every supported network integration."""
    by_mac = {}
    unifi = _unifi_access_points(hass)
    fritzmesh = _fritzmesh_access_points(hass)
    if unifi is None and fritzmesh is None:
        return None
    for ap in unifi or ():
        by_mac[ap["mac"]] = ap
    for ap in fritzmesh or ():
        by_mac.setdefault(ap["mac"], ap)
    return sorted(by_mac.values(), key=lambda a: (a["name"].lower(), a["mac"]))


_wifi_ap_cache = {"key": None, "at": 0.0, "out": None}
# A device moved to another HA area changes neither the layout version nor
# the registry size, so a cached answer is also dropped after this long.
WIFI_AP_CACHE_S = 60.0


@world.reads("registry.device_count", default=0)
def _device_count(hass):
    """How many devices the registry has, or None without one."""
    try:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        return len(dr.async_get(hass).devices)
    except Exception:  # noqa: BLE001 - tests without registries
        return None


def _wifi_access_points(hass, layout, macs):
    """_wifi_access_points_uncached, remembered while nothing it reads moved:
    the layout version, the wanted MACs and the device-registry size (plus a
    short age bound for an area edit). Callers get their own copy."""
    wanted = frozenset({wifi_mod._mac_key(m) for m in macs if m} - {None})
    if not wanted:
        return {}
    try:
        version = get_layout_version(hass)
    except Exception:  # noqa: BLE001 - no layout bucket: do not cache
        version = None
    now = time.monotonic()
    key = (version, wanted, _device_count(hass))
    cache = _wifi_ap_cache
    if version is not None and cache["key"] == key and 0 <= now - cache["at"] < WIFI_AP_CACHE_S:
        return {m: dict(v) for m, v in cache["out"].items()}
    out = _wifi_access_points_uncached(hass, layout, macs)
    cache.update(key=key, at=now, out={m: dict(v) for m, v in out.items()} if version is not None else None)
    return out


@world.reads("registry.access_points")
def _access_point_devices(hass, macs):
    """{mac: {"name", "area_id", "floor_id"}} from the device and area registries, or None without them."""
    try:
        from homeassistant.helpers import area_registry as ar, device_registry as dr  # noqa: PLC0415
        dev_reg, area_reg = dr.async_get(hass), ar.async_get(hass)
    except Exception:  # noqa: BLE001 - tests without registries: only the plan places them
        return None
    if dev_reg is None:
        return None
    out = {}
    for device in _core()._iter_registry_devices(dev_reg):
        found = [k for k in (wifi_mod._mac_key(c[1]) for c in (getattr(device, "connections", None) or ()) if c[0] == "mac") if k in macs]
        found.extend(
            k for k in (
                wifi_mod._mac_key(identifier)
                for domain, identifier in (getattr(device, "identifiers", None) or ())
                if domain == "fritzmesh"
            ) if k in macs
        )
        if not found:
            continue
        area_id = getattr(device, "area_id", None)
        area = area_reg.async_get_area(area_id) if area_id else None
        for mac in found:
            out[mac] = {"name": getattr(device, "name_by_user", None) or getattr(device, "name", None),
                        "area_id": area_id, "floor_id": getattr(area, "floor_id", None)}
    return out


def _wifi_access_points_uncached(hass, layout, macs):
    """{ap mac: {"name", "floor", "room", "area_id", "floor_id", "placed"}} for
    the access points in ``macs`` (the ones some client is on).

    One placed on the plan (the Edit page's Wi-Fi tool) is on that floor, in
    the room it was placed in. Otherwise it is placed by the HA area its
    device is in: the Sextant room linked to that area when there is one,
    else the Sextant floor linked to the area's HA floor."""
    out = {}
    wanted = {wifi_mod._mac_key(m) for m in macs if m} - {None}
    if not wanted:
        return out
    placed = {m: p for m, p in wifi_mod.placed_access_points(layout).items() if m in wanted}
    rooms = _core()._selftest_rooms(layout) if placed else {}
    names = {}
    for floor in layout.get("floor") or []:
        for ap in floor.get("access_points") or [] if isinstance(floor, dict) else []:
            mac = wifi_mod.norm_mac(ap.get("mac")) if isinstance(ap, dict) else None
            if mac and mac in placed and ap.get("name"):
                names.setdefault(mac, str(ap["name"]))

    def where(mac, info):
        p = placed.get(mac)
        if p is None:
            return {**info, "placed": False}
        return {**info, "floor": p["floor"], "room": _core()._room_at(rooms.get(p["floor"]), p["x"], p["y"]), "placed": True}

    devices = _access_point_devices(hass, tuple(sorted(wanted)))
    if devices is not None:
        rooms_by_area, floors_by_id = {}, {}
        for floor in layout.get("floor") or []:
            if isinstance(floor.get("floor_id"), str):
                floors_by_id[floor["floor_id"]] = floor["name"]
            for z in floor.get("zones") or []:
                if isinstance(z.get("area_id"), str) and z["area_id"] and not z.get("no_go"):
                    rooms_by_area.setdefault(z["area_id"], (floor["name"], z["entity_id"]))
        for mac, device in devices.items():
            area_id, floor_id = device["area_id"], device["floor_id"]
            floor_name, room = rooms_by_area.get(area_id, (None, None))
            if floor_name is None and floor_id:
                floor_name = floors_by_id.get(floor_id)
            out[mac] = where(mac, {"name": device["name"], "floor": floor_name, "room": room, "area_id": area_id, "floor_id": floor_id})
    for mac in placed:
        if mac not in out:
            out[mac] = where(mac, {"name": names.get(mac), "floor": None, "room": None, "area_id": None, "floor_id": None})
    return out


# How fresh a thing's BLE fix must be to place its Wi-Fi reading, and the
# controller's reading itself; and how often the map is sampled at all.
WIFI_HEAT_FIX_S = 15.0
WIFI_HEAT_SEEN_S = 120.0
WIFI_HEAT_EVERY_S = 10.0


# All the engine reads of a client: _wifi_reading, and wifi.heard_at and seen_for_gps.
UNIFI_CLIENT_FIELDS = ("ap_mac", "signal", "last_seen", "radio", "channel", "idletime", "uptime")


def _assigned_macs(view):
    """The MACs of the trackers matched to people in this Wi-Fi view."""
    candidates = view.get("candidates") or {}
    macs = {(candidates.get(a.get("entity")) or {}).get("mac") for picks in (view.get("assigned") or {}).values() for a in picks or []}
    return macs - {None, ""}


def _unifi_clients(hass, macs=None):
    """_unifi_records of these MACs, or of the trackers matched to people this cycle."""
    return _unifi_records(hass, tuple(sorted(_assigned_macs(_wifi_now) if macs is None else macs)))


@world.reads("entries.unifi")
def _unifi_records(hass, macs):
    """{mac: its UNIFI_CLIENT_FIELDS} for those of ``macs`` that are wireless
    clients of the UniFi controller, whether or not Home Assistant tracks them
    (it does not track the proxies), or None while no UniFi hub is set up."""
    out, loaded, wanted = {}, False, set(macs)
    for entry in hass.config_entries.async_entries("unifi"):
        clients = getattr(getattr(getattr(entry, "runtime_data", None), "api", None), "clients", None)
        try:
            raws = [getattr(c, "raw", None) for c in clients.values()]
        except Exception:  # noqa: BLE001 - an entry not set up (yet)
            continue
        loaded = True
        for raw in raws:
            if isinstance(raw, dict) and not raw.get("is_wired"):
                mac = wifi_mod.norm_mac(raw.get("mac"))
                if mac in wanted:
                    out[mac] = {key: raw[key] for key in UNIFI_CLIENT_FIELDS if key in raw}
    return out if loaded else None


def _wifi_reading(raw, now):
    """(access point, dBm, band) from a client's raw record when it is a
    current association, else None. The band is None when the record does
    not say (heat.band_of)."""
    if not isinstance(raw, dict):
        return None
    ap, signal, seen = wifi_mod.norm_mac(raw.get("ap_mac")), raw.get("signal"), raw.get("last_seen")
    if ap is None or not isinstance(signal, (int, float)) or isinstance(signal, bool) or not math.isfinite(signal):
        return None
    if isinstance(seen, (int, float)) and not isinstance(seen, bool) and now - seen > WIFI_HEAT_SEEN_S:
        return None
    return ap, float(signal), heat_mod.band_of(raw.get("radio"), raw.get("channel"))


@world.reads("registry.fritzmesh_sensor_devices", default={})
def _fritzmesh_sensor_devices(hass, mesh_entities):
    """{thing: {mac, signal_entity}} for selected Mesh Node sensors whose
    FRITZ! Mesh device has one unambiguous dBm sensor."""
    try:
        from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
        ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    except Exception:  # noqa: BLE001 - registry unavailable during startup or replay
        return {}
    out = {}
    for thing, entity_id in (mesh_entities or {}).items():
        entry = ent_reg.async_get(entity_id)
        device = dev_reg.async_get(entry.device_id) if entry and entry.platform == "fritzmesh" and entry.device_id else None
        if device is None:
            continue
        mac = next((wifi_mod.norm_mac(value) for kind, value in getattr(device, "connections", ()) or ()
                    if kind == "mac" and wifi_mod.norm_mac(value)), None)
        if not mac:
            continue
        signals = []
        for candidate in er.async_entries_for_device(ent_reg, device.id):
            if candidate.platform != "fritzmesh" or candidate.domain != "sensor":
                continue
            state = world.state(hass, candidate.entity_id)
            unit = str((getattr(state, "attributes", {}) or {}).get("unit_of_measurement") or "").lower()
            if unit == "dbm":
                signals.append(candidate.entity_id)
        if len(signals) == 1:
            out[thing] = {"mac": mac, "signal_entity": signals[0]}
    return out


def _wifi_heat_cycle(hass, layout, view, by_person, rows, classes, now):
    """Samples for the Wi-Fi signal map (heat.py): every placed proxy on the
    Wi-Fi, where it is (the reference), each person's phone and watch, and
    each selected FRITZ! Mesh client's signal at its current BLE fix."""
    global _wifi_heat_tick
    if 0 <= now - _wifi_heat_tick < WIFI_HEAT_EVERY_S:
        return
    _wifi_heat_tick = now
    floors = {f.get("name"): f for f in layout.get("floor") or [] if isinstance(f, dict) and f.get("name")}
    proxies = {mac for floor in floors.values() for rc in floor.get("receivers") or []
               if isinstance(rc, dict) and isinstance(rc.get("cords"), dict) for mac in heat_mod.wifi_macs_of_proxy(rc.get("address"))}
    clients = _unifi_clients(hass, proxies | _assigned_macs(view)) or {}
    macs = set(clients)
    for name, floor in floors.items():
        scale = floor.get("scale")
        for rc in floor.get("receivers") or []:
            cords = rc.get("cords") if isinstance(rc, dict) else None
            mac = heat_mod.wifi_mac_for_proxy(rc.get("address"), macs) if isinstance(cords, dict) else None
            if mac is None or not heat_mod.due(_wifi_heat, mac, now):
                continue
            got = _wifi_reading(clients[mac], now)
            if got:
                heat_mod.add(_wifi_heat, name, cords.get("x"), cords.get("y"), scale, got[0], got[1], mac, now, reference=True, band=got[2])
    for person, things in by_person.items():
        for a in (view.get("assigned") or {}).get(person) or []:
            c = (view.get("candidates") or {}).get(a.get("entity")) or {}
            mac = c.get("mac")
            if not c.get("home") or not mac or mac not in clients or not heat_mod.due(_wifi_heat, mac, now):
                continue
            # Which of their things it is: a tracker called a watch is the
            # watch, anything else the phone. Only when exactly one such
            # thing has a fix this cycle - two phones, and the reading could
            # belong to either spot.
            kind = "watch" if "watch" in f"{c.get('name')} {a.get('entity')}".lower() else "phone"
            mine = [e for e in things if classes.get(e) == kind and isinstance((rows.get(e) or {}).get("updated"), (int, float))
                    and 0 <= now - rows[e]["updated"] <= WIFI_HEAT_FIX_S
                    and rows[e]["updated"] > _core()._frame_moved_at.get(rows[e].get("floor"), 0.0)]
            if len(mine) != 1:
                continue
            row = rows[mine[0]]
            floor, cords = floors.get(row.get("floor")), row.get("cords")
            got = _wifi_reading(clients[mac], now)
            if floor and got and isinstance(cords, (list, tuple)) and len(cords) >= 2:
                heat_mod.add(_wifi_heat, row["floor"], cords[0], cords[1], floor.get("scale"), got[0], got[1], mac, now, band=got[2])
    for thing, info in (view.get("mesh_sensor_devices") or {}).items():
        mac, ap = info.get("mac"), (view.get("thing_aps") or {}).get(thing)
        row = rows.get(thing) or {}
        floor, cords = floors.get(row.get("floor")), row.get("cords")
        updated = row.get("updated")
        if (not mac or not ap or not floor or not isinstance(cords, (list, tuple)) or len(cords) < 2
                or not isinstance(updated, (int, float)) or not 0 <= now - updated <= WIFI_HEAT_FIX_S
                or updated <= _core()._frame_moved_at.get(row.get("floor"), 0.0)
                or not heat_mod.due(_wifi_heat, mac, now)):
            continue
        state = world.state(hass, info.get("signal_entity"))
        if state is None:
            continue
        last_updated = getattr(state, "last_updated", None)
        if last_updated is not None and now - last_updated.timestamp() > WIFI_HEAT_SEEN_S:
            continue
        try:
            dbm = float(state.state)
        except (TypeError, ValueError):
            continue
        heat_mod.add(_wifi_heat, row["floor"], cords[0], cords[1], floor.get("scale"), ap, dbm, mac, now)


def wifi_heat_report(hass, layout, floor=None, band=None):
    """The signal map for the page: the cells of ``floor`` (none without
    one), every floor's rooms weakest first, and the access points' names."""
    rooms_by_floor = _core()._selftest_rooms(layout)
    out = {"cell_m": heat_mod.CELL_M, "cells": [], "rooms": [], "aps": {}, "bias": {},
           "band": band, "bands": heat_mod.bands_present(_wifi_heat)}
    for a in _network_access_points(hass) or []:
        out["aps"][a["mac"]] = a["name"]
    for f in layout.get("floor") or []:
        if not isinstance(f, dict) or not f.get("name"):
            continue
        cells = heat_mod.view(_wifi_heat, f["name"], f.get("scale"), band=band)
        if f["name"] == floor:
            out["cells"] = cells
        for r in heat_mod.rooms(cells, lambda x, y, fl=f["name"]: _core()._room_at(rooms_by_floor.get(fl), x, y)):
            out["rooms"].append({"floor": f["name"], **r})
    out["rooms"].sort(key=lambda r: r["dbm"])
    # Offsets by whose device it is ("Sam's Watch"): the trackers' own
    # names are "iPhone" and "Watch" three times over.
    owner = {a.get("entity"): person for person, picks in (_wifi_now.get("assigned") or {}).items() for a in picks or []}
    names = {}
    for entity, c in (_wifi_now.get("candidates") or {}).items():
        if not c.get("mac"):
            continue
        person = owner.get(entity)
        st = world.state(hass, person) if person and getattr(hass, "states", None) is not None else None
        who = str((getattr(st, "attributes", None) or {}).get("friendly_name") or "").split(" ")[0]
        names[c["mac"]] = f"{who}'s {c.get('name')}" if who else c.get("name")
    bias = {}
    for key, v in (_wifi_heat.get("bias") or {}).items():
        mac, band = heat_mod.split_row(key)
        if mac in names:
            bias[f"{names[mac]}{f' {band} GHz' if band else ''}"] = round(v, 1)
    out["bias"] = bias
    out["samples"] = int(sum(row[0] for cell in (_wifi_heat.get("cells") or {}).values() for row in cell["aps"].values()))
    return out


# The fitted field (field.py) is cached: a fit every page load is waste, the
# samples change slowly. Refitted after this long, or when the plan changes.
WIFI_FIELD_EVERY_S = 300.0
_wifi_field_cache = {"at": 0.0, "key": None, "model": None}


def wifi_field_squares(layout):
    """Every floor's measured squares as field.fit_bands takes them: (floor,
    centre x px, centre y px, access point, mean dBm, samples, band or None),
    one per access point and band. Built on the event loop, where the store
    is written; the fit then runs in the executor."""
    out = []
    for f in layout.get("floor") or []:
        if not isinstance(f, dict) or not f.get("name"):
            continue
        for c in heat_mod.view(_wifi_heat, f["name"], f.get("scale")):
            half = c["size"] / 2.0
            for key, (dbm, n) in c["rows"].items():
                ap, band = heat_mod.split_row(key)
                out.append((f["name"], c["x"] + half, c["y"] + half, ap, dbm, n, band))
    return out


def wifi_field(layout, floor, squares, now=None, band=None):
    """{"grid": field.grid_bands for ``floor`` (one band, or all), "models":
    {band: the fit}} - in the executor. The fits are reused for
    WIFI_FIELD_EVERY_S unless the plan changed."""
    from . import field as field_mod  # noqa: PLC0415 - numpy, and only when the field is asked for

    now = time.time() if now is None else now
    key = json.dumps([[f.get("name"), f.get("scale"), f.get("elevation"), f.get("level"), f.get("pins"),
                       f.get("access_points"), f.get("zones")] for f in layout.get("floor") or [] if isinstance(f, dict)],
                     sort_keys=True, default=str)
    cache = _wifi_field_cache
    if cache["key"] != key or not 0 <= now - cache["at"] < WIFI_FIELD_EVERY_S:
        cache.update(at=now, key=key, model=field_mod.fit_bands(layout, squares))
    models = cache["model"] or {}
    return {"grid": field_mod.grid_bands(layout, models, floor, squares, band) if models and floor else None, "models": models}


@world.reads("registry.wifi", default={})
def _unifi_trackers(asked):
    """{tracker: whether its device is Ubiquiti's own} for the UniFi router trackers among these states."""
    hass, states = asked   # the states are recorded already: no part of the key
    out = {}
    try:
        from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
        ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
        for entity_id, _state, attrs in states:
            if attrs.get("source_type") != wifi_mod.ROUTER:
                continue
            entry = ent_reg.async_get(entity_id)
            device = dev_reg.async_get(entry.device_id) if entry and entry.device_id else None
            if entry is None or entry.platform != "unifi" or device is None:
                continue
            out[entity_id] = str(getattr(device, "manufacturer", "") or "").startswith("Ubiquiti")
    except Exception:  # noqa: BLE001 - no registries: the referenced access points still rule themselves out
        pass
    return out


def _wifi_cycle(hass, layout, by_person):
    """This cycle's Wi-Fi view: client trackers and selected mesh sensors,
    the access points, and which tracker is whose."""
    states = world.device_trackers(hass)
    fritz_nodes, fritz_clients, _ = _fritzmesh_snapshot(hass)
    mesh_entities = layout.get("thing_mesh_node_entity") if isinstance(layout.get("thing_mesh_node_entity"), dict) else {}
    mesh_entities = {thing: entity for thing, entity in mesh_entities.items()
                     if isinstance(thing, str) and isinstance(entity, str)}
    mesh_states = {}
    for thing, entity in mesh_entities.items():
        state = world.state(hass, entity)
        mesh_states[thing] = getattr(state, "state", None)
    thing_aps = wifi_mod.fritzmesh_sensor_aps(mesh_states, fritz_nodes.values())
    mesh_sensor_devices = _fritzmesh_sensor_devices(hass, mesh_entities)
    # The access points are whatever some client is on, plus any router
    # tracker that is a Ubiquiti device itself (UniFi tracks its own access
    # points and switches as clients of nothing): neither is a phone.
    known = _wifi_store.setdefault("clients", {})
    infra = set()
    # The registry says which router trackers are clients before any has
    # shown an access point: a UniFi tracker whose device is not a
    # Ubiquiti device is a client; one whose device is, is the network.
    ubiquiti = _unifi_trackers((hass, states))
    try:
        for entity_id, _state, attrs in states:
            if entity_id not in ubiquiti:
                continue
            mac = wifi_mod._mac_key(attrs.get("mac"))
            if not ubiquiti[entity_id]:
                known.setdefault(entity_id, {"mac": mac})
            elif mac:
                infra.add(mac)
    except Exception:  # noqa: BLE001 - an unreadable MAC: the referenced access points still rule themselves out
        pass
    for node in fritz_nodes.values():
        mac = wifi_mod.norm_mac(getattr(node, "mac", None))
        if mac and getattr(node, "is_meshed", False):
            infra.add(mac)
    infra.update(thing_aps.values())
    enriched = []
    for entity_id, state, attrs in states:
        if isinstance(attrs, dict) and attrs.get("source_type") == wifi_mod.ROUTER:
            try:
                mac = wifi_mod.norm_mac(attrs.get("mac"))
            except Exception:  # noqa: BLE001 - a malformed tracker MAC is not a Wi-Fi association
                mac = None
            ap = fritz_clients.get(mac) if mac else None
            if ap and not attrs.get("ap_mac"):
                attrs = {**attrs, "ap_mac": ap}
        enriched.append((entity_id, state, attrs))
    first = wifi_mod.candidates(enriched, known=known)
    infra |= {c["ap"] for c in first.values() if c.get("ap")}
    aps = _wifi_access_points(hass, layout, infra)
    # The second pass candidates(states, infra, known) is the first minus the
    # trackers whose MAC is an access point: those share a MAC, so the
    # duplicate-merge inside candidates() never mixes them with the others.
    ap_keys = {wifi_mod._mac_key(m) for m in infra if m} - {None}
    cands = {e: c for e, c in first.items() if not (c["mac"] and c["mac"] in ap_keys)}
    wifi_mod.prune_matches(_wifi_store, time.time())
    _wifi_store["names"] = {e: c["name"] for e, c in cands.items()}
    # A pet is a person to Home Assistant but carries no phone: never a Wi-Fi owner.
    classes = layout.get("thing_classes") or {}
    people = [p for p, things in by_person.items() if not (things and all(classes.get(t) in rooms_mod.PET_CLASSES for t in things))]
    names = {p: (getattr(world.state(hass, p), "attributes", {}) or {}).get("friendly_name") or p.split(".", 1)[1] for p in people}
    manual = layout.get("person_wifi") if isinstance(layout.get("person_wifi"), dict) else {}
    # Several trackers per person (a phone and a watch): the table holds lists.
    assigned = {}
    for person, entities in manual.items():
        for e in (entities if isinstance(entities, list) else [entities]):
            if isinstance(e, str) and e:
                assigned.setdefault(person, []).append({"entity": e, "how": "manual", "confidence": 1.0})
    taken = {a["entity"] for lst in assigned.values() for a in lst}
    # Removed on the People card (a laptop that is online says nothing about
    # its owner): never matched to anyone until it is picked by hand again.
    ignored = layout.get("wifi_ignored") if isinstance(layout.get("wifi_ignored"), list) else []
    taken |= {e for e in ignored if isinstance(e, str)}
    for tracker in cands:
        if tracker in taken:
            continue
        person, conf, why = wifi_mod.suggest(_wifi_store, tracker, names)
        if person is not None:
            assigned.setdefault(person, []).append({"entity": tracker, "how": why, "confidence": conf})
    return {"candidates": cands, "aps": aps, "assigned": assigned, "names": names, "people": set(people),
            "thing_aps": thing_aps, "thing_mesh_entities": mesh_entities,
            "mesh_sensor_devices": mesh_sensor_devices}


def _wifi_for(person, view, skip=()):
    """The person's Wi-Fi word this cycle: {"entity", "home", "ap", "ap_name",
    "floor", "room", "area_id", "floor_id", "odds"} from the first of their
    trackers that is home (a phone before a watch is just list order), or None."""
    for a in (view.get("assigned") or {}).get(person) or []:
        c = (view.get("candidates") or {}).get(a["entity"])
        if not c or not c["home"] or a["entity"] in skip:
            continue
        ap = c.get("ap")
        info = (view.get("aps") or {}).get(ap) or {}
        floor, room = wifi_mod.best_place(_wifi_store, ap, (info.get("floor"), info.get("room")))
        return {"entity": a["entity"], "home": True, "ap": ap, "ap_name": info.get("name"), "floor": floor, "room": room,
                "area_id": info.get("area_id") if room == info.get("room") else None,
                "floor_id": info.get("floor_id") if floor == info.get("floor") else None,
                "odds": wifi_mod.floor_odds(_wifi_store, ap, info.get("floor"))}
    return None


def begin(hass, layout, by_person) -> dict:
    """Build this cycle's view (see _wifi_now) and make it the one everybody reads: an empty one when it cannot be built.
    The person cycle adds each person's Wi-Fi word to its "by_person"."""
    global _wifi_now
    try:
        view = _wifi_cycle(hass, layout, by_person)
    except Exception as e:  # noqa: BLE001 - Wi-Fi is a help, never a stop
        _LOGGER.debug("Wi-Fi view not built: %s", e)
        view = {}
    view["by_person"] = {}
    _wifi_now = view
    return view


async def load_heat(hass) -> None:
    global _wifi_heat
    _wifi_heat = heat_mod.clean(await load_wifi_heat(hass))


async def save_heat(hass) -> None:
    await save_wifi_heat(hass, _wifi_heat)


def _wifi_floor_moved(floor):
    """The signal map's cells are squares of the floor's old frame: dropped."""
    cells = _wifi_heat.get("cells") or {}
    for k in [k for k in cells if k.rsplit("|", 2)[0] == floor]:   # "floor|ix|iy"
        del cells[k]


def _wifi_floor_factor(entity, layout, floor_name):
    """The Wi-Fi hint's multiplier on one floor's election score for one thing:
    the access point selected for this thing, or its owner's phone or watch,
    through that access point's footprint (wifi_floor_weight)."""
    weight = _core()._tuning(layout, "wifi_floor_weight")
    if weight <= 0 or not _wifi_now:
        return 1.0
    ap = (_wifi_now.get("thing_aps") or {}).get(entity)
    if ap:
        info = (_wifi_now.get("aps") or {}).get(ap) or {}
        odds = wifi_mod.floor_odds(_wifi_store, ap, info.get("floor"))
        return wifi_mod.floor_factor(odds, floor_name, weight)
    owner = (layout.get("thing_owners") or {}).get(entity)
    cls = (layout.get("thing_classes") or {}).get(entity)
    if not owner or cls not in ("phone", "watch"):
        return 1.0
    wifi = (_wifi_now.get("by_person") or {}).get(owner)
    if not wifi or not wifi.get("odds"):
        return 1.0
    # A watch keeps the access point it joined, however far away: Michelle's
    # stayed on the garage one with her upstairs. Only a phone's says the floor.
    names = {e: c.get("name") for e, c in (_wifi_now.get("candidates") or {}).items()}
    if wifi_mod.is_watch(wifi.get("entity"), names.get(wifi.get("entity"))):
        # The first home tracker was a watch: a phone further down the list still counts.
        watches = {a["entity"] for a in (_wifi_now.get("assigned") or {}).get(owner) or []
                   if wifi_mod.is_watch(a["entity"], names.get(a["entity"]))}
        wifi = _wifi_for(owner, _wifi_now, skip=watches)
        if not wifi or not wifi.get("odds"):
            return 1.0
    return wifi_mod.floor_factor(wifi["odds"], floor_name, weight)


def attach(hooks) -> None:
    hooks_mod.add(hooks, "floor_moved", "wifi", _wifi_floor_moved)
