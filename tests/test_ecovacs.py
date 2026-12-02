import asyncio
import types

import sextant
from sextant import ecovacs, robots, storage as st
from conftest import make_hass


ROTATED = {
    0: (11.0, -17.0),
    90: (17.0, 11.0),
    180: (-11.0, 17.0),
    270: (-17.0, -11.0),
}
ROOM_ROTATED = {
    0: (10.0, -10.0),
    90: (10.0, 10.0),
    180: (-10.0, 10.0),
    270: (-10.0, -10.0),
}


def _attributes(rotation=0):
    return {
        "schema_version": 2,
        "active_map_id": "map-1",
        "maps": [{"id": "map-1", "name": "Main floor", "active": True, "rotation": rotation}],
        "rotation": rotation,
        "rooms": [{"id": 5, "name": "Kitchen", "coordinates": [[10, 10], [20, 10], [20, 20], [10, 20]]}],
        "positions": [
            {"type": "deebot", "x": 11, "y": 17, "angle": 0},
            {"type": "charger", "x": 40, "y": 50, "angle": 0},
        ],
    }


def test_all_supported_rotations_apply_to_positions_and_polygons():
    for rotation, expected in ROTATED.items():
        data = ecovacs.geometry(_attributes(rotation))
        assert data["positions"]["deebot"] == expected
        x0, y0 = data["rooms"][0]["coordinates"][0]
        assert (x0, y0) == ROOM_ROTATED[rotation]
        assert data["rooms"][0]["id"] == 5


def test_missing_active_map_and_position_do_not_produce_a_fix():
    attrs = _attributes()
    attrs["active_map_id"] = None
    assert ecovacs.geometry(attrs) is None

    attrs = _attributes()
    attrs["positions"] = [{"type": "charger", "x": 11, "y": 17}]
    data = ecovacs.geometry(attrs)
    assert data is not None and "deebot" not in data["positions"]


def test_ecovacs_rooms_align_positions_at_floor_scale_for_each_rotation():
    for rotation in ROTATED:
        attrs = _attributes(rotation)
        attrs["rooms"] = [
            {"id": 1, "name": "A", "coordinates": [[0, 0], [2000, 0], [2000, 2000], [0, 2000]]},
            {"id": 2, "name": "B", "coordinates": [[5000, 0], [7000, 0], [7000, 2000], [5000, 2000]]},
            {"id": 3, "name": "C", "coordinates": [[0, 5000], [2000, 5000], [2000, 7000], [0, 7000]]},
        ]
        data = ecovacs.geometry(attrs)
        floor = {"scale": 100.0, "zones": []}
        for room in data["rooms"]:
            cx, cy = (room["x0"] + room["x1"]) / 2, (room["y0"] + room["y1"]) / 2
            x, y = cx / 10, cy / 10
            floor["zones"].append({
                "entity_id": room["name"],
                "cords": [
                    {"x": x - 10, "y": y - 10}, {"x": x + 10, "y": y - 10},
                    {"x": x + 10, "y": y + 10}, {"x": x - 10, "y": y + 10},
                ],
            })
        result = ecovacs.alignment(data, floor)
        assert result["fit"] is not None and result["fit"]["rms_m"] < 1e-6
        point = robots.apply(result["fit"]["transform"], data["positions"]["deebot"])
        expected = [v / 10 for v in ROTATED[rotation]]
        assert abs(point[0] - expected[0]) < 1e-6
        assert abs(point[1] - expected[1]) < 1e-6


def test_room_id_override_matches_the_selected_plan_room():
    floor = {"zones": [
        {"entity_id": "Kitchen", "cords": [
            {"x": 0, "y": 0}, {"x": 100, "y": 0},
            {"x": 100, "y": 100}, {"x": 0, "y": 100},
        ]},
    ]}
    rooms = [{"id": 5, "name": "Food room", "x0": 0, "y0": 0, "x1": 1000, "y1": 1000}]
    assert robots.match_rooms(rooms, floor, {"5": "Kitchen"})[0][1] == "Kitchen"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _runtime_setup(tmp_path):
    attrs = _attributes()
    attrs["rooms"] = [
        {"id": 1, "name": "A", "coordinates": [[0, 0], [2000, 0], [2000, 2000], [0, 2000]]},
        {"id": 2, "name": "B", "coordinates": [[5000, 0], [7000, 0], [7000, 2000], [5000, 2000]]},
        {"id": 3, "name": "C", "coordinates": [[0, 5000], [2000, 5000], [2000, 7000], [0, 7000]]},
    ]
    attrs["positions"] = [
        {"type": "deebot", "x": 1000, "y": 1000, "angle": 0},
        {"type": "charger", "x": 1500, "y": 1500, "angle": 0},
    ]
    data = ecovacs.geometry(attrs)
    floor = {"name": "F", "scale": 100.0, "receivers": [], "subzones": [], "zones": []}
    for room in data["rooms"]:
        floor["zones"].append({
            "entity_id": room["name"],
            "cords": [
                {"x": room["x0"] / 10, "y": room["y0"] / 10},
                {"x": room["x1"] / 10, "y": room["y0"] / 10},
                {"x": room["x1"] / 10, "y": room["y1"] / 10},
                {"x": room["x0"] / 10, "y": room["y1"] / 10},
            ],
        })
    cfg = ecovacs.alignment(data, floor)
    cfg.update({"floor": "F", "map_entity": "sensor.eco_map_geometry"})
    layout = {"floor": [floor], "robots": {"vacuum.eco": cfg}}
    hass = make_hass(tmp_path)
    states = {
        "vacuum.eco": types.SimpleNamespace(state="cleaning", attributes={"friendly_name": "Eco"}),
        "sensor.eco_map_geometry": types.SimpleNamespace(state="1", attributes=attrs),
    }
    hass.states = types.SimpleNamespace(get=lambda entity_id: states.get(entity_id))
    hass.services = types.SimpleNamespace(has_service=lambda *_: True)
    hass.async_create_background_task = lambda *_a, **_kw: None
    _run(st.save_layout(hass, layout))
    sextant._robot_state.clear()
    sextant.apitricords = []
    return hass, states, attrs, layout


def test_runtime_uses_deebot_position_and_updates_on_sensor_change(tmp_path):
    hass, states, attrs, layout = _runtime_setup(tmp_path)
    _run(sextant._robot_cycle(hass, layout))
    row = next(r for r in sextant.apitricords if r["ent"] == "vacuum_eco")
    assert row["cords"] == [100.0, -100.0]
    assert row["cords"] != [150.0, -150.0]

    published = []
    real_publish = sextant._publish_robot

    async def record_publish(*args):
        published.append(args)

    sextant._publish_robot = record_publish
    try:
        _run(sextant._ecovacs_source_changed(
            hass, types.SimpleNamespace(data={"entity_id": "sensor.eco_map_geometry"}),
        ))
    finally:
        sextant._publish_robot = real_publish
    assert not published

    attrs["positions"][0]["x"] = 1200
    _run(sextant._ecovacs_source_changed(
        hass, types.SimpleNamespace(data={"entity_id": "sensor.eco_map_geometry"}),
    ))
    row = next(r for r in sextant.apitricords if r["ent"] == "vacuum_eco")
    assert row["cords"] == [120.0, -100.0]

    attrs["active_map_id"] = "map-2"
    attrs["maps"] = [
        {"id": "map-1", "name": "Old", "active": False, "rotation": 0},
        {"id": "map-2", "name": "New", "active": True, "rotation": 90},
    ]
    attrs["rotation"] = 90
    _run(sextant._ecovacs_source_changed(
        hass, types.SimpleNamespace(data={"entity_id": "sensor.eco_map_geometry"}),
    ))
    saved = st.get_layout(hass)["robots"]["vacuum.eco"]
    assert saved["map_id"] == "map-2" and saved["map_rotation"] == 90
    cords = next(r for r in sextant.apitricords if r["ent"] == "vacuum_eco")["cords"]
    assert abs(cords[0] - 120.0) < 1e-3 and abs(cords[1] + 100.0) < 1e-3


def test_unavailable_geometry_sensor_publishes_nothing(tmp_path):
    hass, states, _attrs, layout = _runtime_setup(tmp_path)
    states["sensor.eco_map_geometry"].state = "unavailable"
    _run(sextant._robot_cycle(hass, layout))
    assert not any(r.get("ent") == "vacuum_eco" for r in sextant.apitricords)


def test_config_flow_discovers_sensor_and_aligns_ecovacs(tmp_path):
    from homeassistant.helpers import entity_registry as er
    from sextant import ws

    hass, _states, _attrs, _layout = _runtime_setup(tmp_path)
    registry = er.async_get(hass)
    registry.add("vacuum.eco", platform="ecovacs", device_id="deebot")
    registry.add("sensor.eco_map_geometry", platform="ecovacs_map_data", device_id="deebot")
    hass.services.has_service = lambda *_: False

    class Conn:
        def send_result(self, _msg_id, result=None):
            self.result = result

        def send_error(self, _msg_id, _code, message):
            raise AssertionError(message)

    conn = Conn()
    _run(ws.ws_robot_list(hass, conn, {"id": 1}))
    assert conn.result["robots"][0]["map_entity"] == "sensor.eco_map_geometry"
    conn = Conn()
    _run(ws.ws_robot_align(hass, conn, {
        "id": 2, "vacuum": "vacuum.eco", "floor": "F",
        "map_entity": "sensor.eco_map_geometry",
    }))
    assert conn.result["provider"] == "ecovacs"
    assert conn.result["fit"]["rms_m"] < 1e-6
