"""The border between the core (sextant/__init__) and the groups split out of it (group_*.py): which names cross it, each way."""
import ast
from collections import defaultdict
from pathlib import Path

import pytest

import sextant

PACKAGE = Path(sextant.__file__).parent
GROUPS = sorted(PACKAGE.glob("group_*.py"))

# What each group reads of the core. A name more is a decision to take, not a list to keep up: never an election's table.
CORE_NAMES = {
    "radar": {
        "apitricords", "radar_rooms", "_tuning", "thing_class", "find_zone_for_point", "_floor_zone_polygons", "_point_in_no_go",
        "update_sextant_sensor_state", "SIGNAL_BPS_UPDATE", "ANCHOR_CONF",
        # The automatic pins, and whether the floor has moved since the targets were seen.
        "_frame_epoch", "_frame_moved_at", "_truth_buffer", "_truth_marks", "_replace_truth_marks", "TRUTH_LOCK",
    },
    "vacuums": {
        "apitricords", "place_thing", "touch_thing", "drop_thing", "_robot_timeout", "ROBOT_TICK_SECS", "_tuning", "_push_payload",
        "SIGNAL_BPS_UPDATE", "get_position_history",
        # The trail names the room and the spot of each point it draws, as a placement does.
        "_floor_zone_polygons", "snap_point_into_zones", "NO_GO_SNAP_STICK_M", "find_zone_for_point", "find_sub_zone_for_point",
    },
    "wifi": {
        "_iter_registry_devices",   # the devices of the registry, whose names and areas place an access point
        "_selftest_rooms", "_room_at",   # the room an access point or a signal map square is in
        "_frame_moved_at",   # a fix from before its floor moved is no sample for the signal map
        "_tuning",   # how much Wi-Fi weighs in a floor's vote
    },
}

# What the rest of the package reads of each group, by the file that does.
GROUP_NAMES = {
    "radar": {
        "__init__.py": {"attach", "_radar_loop", "fresh_targets", "pins_changed"},
        "ws.py": {"_radar_specs", "_radar_targets", "_radar_room"},
    },
    "vacuums": {
        "__init__.py": {"attach", "start"},
        "sensor.py": {"_robots", "robot_thing", "robot_vacuums"},
        "ws.py": {"_robot_state", "robot_thing"},
    },
    "wifi": {
        "__init__.py": {
            "attach", "begin", "load_heat", "save_heat", "_unifi_clients", "_wifi_floor_factor", "_wifi_for", "_wifi_heat",
            "_wifi_heat_cycle", "_wifi_now", "_wifi_store",
        },
        "ws.py": {"_unifi_access_points", "_wifi_heat", "_wifi_now", "_wifi_store", "save_heat", "wifi_field", "wifi_field_squares",
                  "wifi_heat_report"},
    },
}

MOVED = {
    "radar": {
        "AUTO_PIN_EVERY_S", "AUTO_PIN_KEEP", "AUTO_PIN_MIN_GAP_M", "AUTO_PIN_SOURCE", "AUTO_PIN_STILL_S", "RADAR_CLAIM_CLASSES",
        "RADAR_FRESH_S", "RADAR_IDLE_S", "RADAR_ROOM_AUTO_M", "RADAR_ROOM_MARGIN_M", "RADAR_SPECS_TTL_S", "_add_auto_pin",
        "_auto_pin_declined", "_auto_pin_too_near", "_auto_pins", "_find_radars", "_merge_radar_targets", "_presence_sensors",
        "_radar_adjust_fix", "_radar_auto_pins", "_radar_claim", "_radar_cycle", "_radar_floor_moved", "_radar_forget",
        "_radar_frame", "_radar_last_pin", "_radar_loop", "_radar_names", "_radar_once", "_radar_pet_claims", "_radar_push",
        "_radar_pushed", "_radar_room", "_radar_specs", "_radar_specs_cache", "_radar_still", "_radar_targets",
        "_radar_tracker", "_room_holds", "_room_presence_on",
    },
    "vacuums": {
        "OutsideReadError", "ROBOT_OUT_STATES", "_ecovacs_entity_changed", "_ecovacs_position", "_ecovacs_robot_cycle",
        "_ecovacs_robot_poll", "_ecovacs_robots_of", "_ecovacs_source_changed", "_new_robot_state", "_publish_robot",
        "_record_robot_path", "_roborock_path", "_roborock_position", "_robot_cycle", "_robot_map_path", "_robot_map_select",
        "_robot_once", "_robot_other_map", "_robot_poll", "_robot_position_signature", "_robot_rows_pushed", "_robot_state",
        "_robot_tick_busy", "_robot_trail_duid", "_robots", "_trail_frame", "_vacuum_things", "robot_thing", "robot_things",
        "robot_vacuums",
    },
    "wifi": {
        "UNIFI_CLIENT_FIELDS", "WIFI_AP_CACHE_S", "WIFI_FIELD_EVERY_S", "WIFI_HEAT_EVERY_S", "WIFI_HEAT_FIX_S",
        "WIFI_HEAT_SEEN_S", "_access_point_devices", "_assigned_macs", "_device_count", "_unifi_access_points",
        "_unifi_clients", "_unifi_records", "_unifi_trackers", "_wifi_access_points", "_wifi_access_points_uncached",
        "_wifi_ap_cache", "_wifi_cycle", "_wifi_field_cache", "_wifi_floor_factor", "_wifi_floor_moved", "_wifi_for",
        "_wifi_heat", "_wifi_heat_cycle", "_wifi_heat_tick", "_wifi_now", "_wifi_reading", "_wifi_store", "begin", "load_heat",
        "save_heat", "wifi_field", "wifi_field_squares", "wifi_heat_report",
    },
}


def _name(path):
    return path.stem.removeprefix("group_")


def _read(tree, is_module):
    """The attributes read straight off the nodes ``is_module`` picks, and the lines that use such a node in any other way."""
    direct = {id(node.value): node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    found = [node for node in ast.walk(tree) if is_module(node)]
    return {direct[id(node)] for node in found if id(node) in direct}, [node.lineno for node in found if id(node) not in direct]


def _is_core(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_core"


@pytest.mark.parametrize("path", GROUPS, ids=_name)
def test_a_group_uses_only_the_core_names_listed_for_it(path):
    tree = ast.parse(path.read_text())
    names, otherwise = _read(tree, _is_core)
    assert names == CORE_NAMES[_name(path)]
    assert otherwise == [], "the core is read as _core().name: no getattr, no name kept for it"
    assert [name for name in names if not hasattr(sextant, name)] == []
    # From the package itself only its modules: another name would be the core's, copied at import.
    imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level == 1 and not node.module
                for alias in node.names]
    assert [name for name in imported if not (PACKAGE / f"{name}.py").exists()] == []
    assert [node.lineno for node in ast.walk(tree) if "_engine" in (getattr(node, "id", None), getattr(node, "attr", None))] == []


def test_the_core_uses_only_these_names_of_a_group():
    read = {_name(path): defaultdict(set) for path in GROUPS}
    for path in sorted(set(PACKAGE.glob("*.py")) - set(GROUPS)):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert "group_" not in (node.module or ""), f"{path.name}:{node.lineno} takes a name out of a group"
                assert not [a for a in node.names if a.name.startswith("group_") and a.asname], f"{path.name}:{node.lineno}"
        for group, files in read.items():
            names, otherwise = _read(tree, lambda node, module=f"group_{group}": isinstance(node, ast.Name) and node.id == module)
            assert otherwise == [], path.name
            if names:
                files[path.name] = names
    assert read == GROUP_NAMES


def test_every_group_is_attached_at_import():
    """No setup has run here: a cycle that finds a group missing would sweep the settings of its things."""
    attached = {kind: list(owners) for kind, owners in sextant._engine.hooks.items()}
    assert attached == {"things": ["vacuums"], "adjust_fix": ["radar"], "forget": ["radar"], "floor_moved": ["radar", "wifi"]}
    assert {owner for owners in attached.values() for owner in owners} == {_name(path) for path in GROUPS}


@pytest.mark.parametrize("path", GROUPS, ids=_name)
def test_moved_names_are_gone_from_the_package(path):
    assert sorted(name for name in MOVED[_name(path)] if hasattr(sextant, name)) == []
