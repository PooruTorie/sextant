"""Wi-Fi association (wifi.py): candidates, footprints, matching, the floor hint."""
import asyncio
import json

import sextant  # noqa: F401
from sextant import group_wifi, heat, persons, storage, wifi

from conftest import make_hass


def _states():
    return [
        ("device_tracker.iphone", "home", {"source_type": "router", "mac": "aa:bb:cc:00:04:91", "ap_mac": "aa:bb:cc:00:01:01", "friendly_name": "iPhone"}),
        ("device_tracker.alex_s_phone", "home", {"source_type": "router", "mac": "AA:BB:CC:00:04:91", "ap_mac": None, "friendly_name": "Alex's Phone"}),
        ("device_tracker.watch", "not_home", {"source_type": "router", "mac": "aa:bb:cc:00:05:b4", "ap_mac": None, "friendly_name": "Watch"}),
        ("device_tracker.kitchen_e7", "home", {"source_type": "router", "mac": "aa:bb:cc:00:01:01", "ap_mac": None, "friendly_name": "Kitchen E7"}),
        ("device_tracker.alex_phone", "home", {"source_type": "gps", "latitude": 51.5, "longitude": -0.1}),
        ("device_tracker.alex_smith_sextant", "home", {"source_type": "bluetooth_le"}),
        ("sensor.not_a_tracker", "home", {"source_type": "router", "ap_mac": "x"}),
    ]


def test_candidates_are_router_trackers_with_an_access_point_minus_the_access_points_themselves():
    c = wifi.candidates(_states(), ap_macs=["AA:BB:CC:00:01:01"])
    assert set(c) == {"device_tracker.iphone", "device_tracker.watch"}
    # The stale duplicate's better name is kept with the live tracker.
    assert c["device_tracker.iphone"] == {"name": "Alex's Phone", "home": True, "ap": "aa:bb:cc:00:01:01", "mac": "aa:bb:cc:00:04:91", "ssid": None}
    assert wifi.better_name("iPhone iPhone", "iPhone") == "iPhone" and wifi.tidy({"name": "Watch Watch"})["name"] == "Watch"
    assert c["device_tracker.watch"]["home"] is False and c["device_tracker.watch"]["ap"] is None


def test_a_client_once_seen_on_an_access_point_stays_a_candidate_when_away():
    """UniFi drops ap_mac from a client that is away; the store remembers the client."""
    known = {}
    home = [("device_tracker.iphone", "home", {"source_type": "router", "mac": "aa:bb:cc:00:04:91", "ap_mac": "8c:ed", "friendly_name": "iPhone"})]
    assert set(wifi.candidates(home, known=known)) == {"device_tracker.iphone"} and known == {"device_tracker.iphone": {"mac": "aa:bb:cc:00:04:91"}}
    away = [("device_tracker.iphone", "not_home", {"source_type": "router", "mac": "aa:bb:cc:00:04:91", "friendly_name": "iPhone"}),
            ("device_tracker.never", "not_home", {"source_type": "router", "mac": "aa:bb", "friendly_name": "Something"})]
    c = wifi.candidates(away, known=known)
    assert set(c) == {"device_tracker.iphone"} and c["device_tracker.iphone"]["home"] is False and c["device_tracker.iphone"]["ap"] is None
    assert wifi.candidates(away) == {}                       # without the memory, nothing


def test_nobody_eligible_means_no_owner():
    store = wifi.new_store()
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.x", "person.meg", 1.0)
    assert wifi.suggest(store, "device_tracker.x", {}) == (None, 0.0, "nobody")


def test_the_footprint_learns_and_is_trusted_only_with_enough_cycles():
    store = wifi.new_store()
    ap = "aa:bb:cc:00:07:5b"
    assert wifi.floor_odds(store, ap, "Ground Floor") == {"Ground Floor": 1.0}      # the access point's own floor stands in
    assert wifi.best_place(store, ap, ("Ground Floor", "Sewing Room")) == ("Ground Floor", "Sewing Room")
    for _ in range(30):
        wifi.footprint_update(store, ap, "Ground Floor", "Sewing Room")
    for _ in range(20):
        wifi.footprint_update(store, ap, "Second Floor", "Robin Room")
    odds = wifi.floor_odds(store, ap, "Ground Floor")
    assert odds == {"Ground Floor": 0.6, "Second Floor": 0.4}
    assert wifi.best_place(store, ap) == ("Ground Floor", "Sewing Room")
    # The hint: the floor it most means keeps its score, the other loses in proportion.
    assert wifi.floor_factor(odds, "Ground Floor", 0.25) == 1.0
    assert abs(wifi.floor_factor(odds, "Second Floor", 0.25) - (1 - 0.25 * (1 - 0.4 / 0.6))) < 1e-9
    assert wifi.floor_factor(odds, "Basement", 0.25) == 0.75
    assert wifi.floor_factor(None, "Basement", 0.25) == 1.0 and wifi.floor_factor(odds, "Basement", 0.0) == 1.0


def test_footprint_counts_are_capped_not_unbounded():
    store = wifi.new_store()
    for _ in range(int(wifi.FOOTPRINT_CAP) + 10):
        wifi.footprint_update(store, "ap", "F", "R")
    assert sum(store["aps"]["ap"]["floors"].values()) < wifi.FOOTPRINT_CAP


def test_a_tracker_is_matched_by_name_or_by_who_it_agrees_with():
    store = wifi.new_store()
    store["names"] = {"device_tracker.alex_s_phone": "Alex's Phone", "device_tracker.iphone_2": "iPhone"}
    names = {"person.alex_smith": "Alex Smith", "person.robin_smith": "Robin Smith"}
    assert wifi.suggest(store, "device_tracker.alex_s_phone", names) == ("person.alex_smith", 1.0, "name")
    # Whole words only, and one person only.
    store["names"].update({"device_tracker.brian": "Brian's iPad", "device_tracker.two": "Alex Phone"})
    assert wifi.suggest(store, "device_tracker.brian", {"person.ian": "Ian Smith"})[2] == "learning"
    assert wifi.suggest(store, "device_tracker.two", {"person.a": "Alex A", "person.b": "Alex B"})[2] == "learning"
    assert wifi.suggest(store, "device_tracker.iphone_2", names) == (None, 0.0, "learning")
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.iphone_2", "person.robin_smith", 1.0)
        wifi.match_update(store, "device_tracker.iphone_2", "person.alex_smith", 0.0)
    person, conf, why = wifi.suggest(store, "device_tracker.iphone_2", names)
    assert person == "person.robin_smith" and why == "co-location" and conf == 1.0
    # A score kept for someone who is not a candidate owner (a pet) is not in the ranking.
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.iphone_2", "person.meg", 0.9)
    assert wifi.suggest(store, "device_tracker.iphone_2", names)[0] == "person.robin_smith"
    # Two people it agrees with about equally stay ambiguous.
    for _ in range(wifi.MATCH_MIN_CYCLES):
        wifi.match_update(store, "device_tracker.iphone_2", "person.alex_smith", 1.0)
        wifi.match_update(store, "device_tracker.iphone_2", "person.robin_smith", 0.0)
    assert wifi.suggest(store, "device_tracker.iphone_2", names)[2] == "ambiguous"


def test_agreement_tells_people_apart_by_who_is_home():
    assert wifi.agreement(True, True, True) == 1.0          # both home, same floor
    assert wifi.agreement(True, True, False) == 0.5         # both home, the access point's floor is not theirs (a wall unit under a bedroom)
    assert wifi.agreement(True, True, None) == 1.0          # no floor known for the access point yet
    assert wifi.agreement(False, False, None) == 1.0        # both away
    assert wifi.agreement(True, False, None) == 0.0 and wifi.agreement(False, True, True) == 0.0


def test_wifi_keeps_a_person_home_between_ble_and_gps():
    gps_away = {"entity": "device_tracker.t", "zone": "Hill College Dorm", "latitude": 51.6, "longitude": 0.0}
    w = {"entity": "device_tracker.iphone", "home": True, "ap": "aa:bb:cc:00:01:01", "ap_name": "Kitchen E7", "floor": "Ground Floor", "room": "Kitchen", "area_id": "kitchen", "floor_id": "ground"}
    assert persons.home_via("away", gps_away, w) == "wifi"
    assert persons.home_via("away", gps_away, {**w, "home": False}) is None
    assert persons.home_via("quiet", None, w) == "ble"                    # BLE first
    fix = persons.tracker_fix("away", gps_away, None, w)
    assert fix["location_name"] == "home" and fix["source_type"] == "router" and fix["source"] == "wifi" and fix["tracker"] == "device_tracker.iphone"
    out = persons.fuse(None, [], "away", None, gps_away, [], None, w)
    state, attrs = out["sextant_person_location"]
    assert state == "home" and attrs["source"] == "wifi" and attrs["kind"] == "room" and attrs["access_point"] == "Kitchen E7"
    assert attrs["zone"] == "Hill College Dorm"                              # the GPS side still rides along
    assert out["sextant_person_room"][0] == "unknown" and out["sextant_person_floor"][0] == "Ground Floor"
    # Not home on Wi-Fi: GPS as before.
    assert persons.fuse(None, [], "away", None, gps_away, [], None, {**w, "home": False})["sextant_person_location"][0] == "Hill College Dorm"


def test_stale_match_pairs_are_forgotten_and_the_table_is_bounded():
    store = wifi.new_store()
    wifi.match_update(store, "device_tracker.old", "person.gone", 1.0, now=0.0)
    wifi.match_update(store, "device_tracker.new", "person.here", 1.0, now=40 * 86400.0)
    assert wifi.prune_matches(store, 40 * 86400.0) == 1
    assert set(store["matches"]) == {"device_tracker.new"}
    for i in range(wifi.MATCH_MAX_PAIRS + 5):
        wifi.match_update(store, f"device_tracker.t{i}", "person.p", 1.0, now=1000.0 + i)
    wifi.prune_matches(store, 2000.0)
    assert sum(len(v) for v in store["matches"].values()) == wifi.MATCH_MAX_PAIRS
    assert "device_tracker.t0" not in store["matches"] and f"device_tracker.t{wifi.MATCH_MAX_PAIRS + 4}" in store["matches"]


# --- access points on the plan -------------------------------------------------

def test_norm_mac_accepts_dashes_and_case_and_rejects_the_rest():
    assert wifi.norm_mac("AA-BB-CC-00-07-5B") == "aa:bb:cc:00:07:5b"
    assert wifi.norm_mac(" aa:bb:cc:00:08:c6 ") == "aa:bb:cc:00:08:c6"
    assert wifi.norm_mac("8c:ed") is None and wifi.norm_mac(None) is None and wifi.norm_mac(42) is None


def test_access_points_are_the_hubs_uap_devices_named_as_home_assistant_names_them():
    raws = [
        {"type": "uap", "mac": "AA:BB:CC:00:01:01", "name": "Kitchen E7 ctrl", "model": "UAPA697", "num_sta": 12, "state": 1},
        {"type": "usw", "mac": "aa:bb:cc:00:09:72", "name": "Desk USW Flex Mini", "num_sta": 3, "state": 1},
        {"type": "uap", "mac": "aa:bb:cc:00:01:02", "name": "Garage U7-Pro", "num_sta": True, "state": 0},
        {"type": "uap", "mac": "aa:bb:cc:00:01:01", "name": "duplicate"},
        {"type": "uap", "mac": "not a mac", "name": "broken"},
        None, "junk",
    ]
    registry = {"aa:bb:cc:00:01:01": {"name": "Kitchen E7", "area_id": "kitchen"}, "aa:bb:cc:00:01:02": "junk"}
    aps = wifi.access_points(raws, registry)
    assert [a["mac"] for a in aps] == ["aa:bb:cc:00:01:02", "aa:bb:cc:00:01:01"]   # by name; switches left out
    garage, kitchen = aps
    assert kitchen == {"mac": "aa:bb:cc:00:01:01", "name": "Kitchen E7", "model": "UAPA697", "clients": 12, "online": True, "area_id": "kitchen"}
    # A bool is not a client count, and a disconnected device is offline.
    assert garage["clients"] is None and garage["online"] is False and garage["area_id"] is None and garage["name"] == "Garage U7-Pro"
    assert wifi.access_points(None) == [] and wifi.access_points([{"type": "uap", "mac": "aa:bb:cc:dd:ee:ff"}], None)[0]["name"] == "aa:bb:cc:dd:ee:ff"


def test_fritzmesh_nodes_are_access_points_and_only_connected_wifi_clients_map_to_them():
    from types import SimpleNamespace

    router = SimpleNamespace(mac="AA-BB-CC-00-01-01", name="FRITZ!Box", model="7590",
                             role="master", is_meshed=True, clients=[])
    repeater = SimpleNamespace(mac="aa:bb:cc:00:01:02", name="Repeater", model="1200",
                               role="slave", parent_link_state="CONNECTED", is_meshed=True, clients=[])
    offline = SimpleNamespace(mac="aa:bb:cc:00:01:04", name="Offline", role="slave",
                              parent_link_state="DISCONNECTED", is_meshed=True, clients=[])
    switch = SimpleNamespace(mac="aa:bb:cc:00:01:03", name="Switch", is_meshed=False, clients=[])
    aps = wifi.fritzmesh_access_points(
        [router, repeater, offline, switch],
        {"aa:bb:cc:00:01:01": {"name": "Hall FRITZ!Box", "area_id": "hall"}},
    )
    by_mac = {a["mac"]: a for a in aps}
    assert set(by_mac) == {"aa:bb:cc:00:01:01", "aa:bb:cc:00:01:02", "aa:bb:cc:00:01:04"}
    assert by_mac["aa:bb:cc:00:01:01"]["name"] == "Hall FRITZ!Box"
    assert by_mac["aa:bb:cc:00:01:01"]["area_id"] == "hall" and by_mac["aa:bb:cc:00:01:01"]["online"]
    assert by_mac["aa:bb:cc:00:01:02"]["online"] and not by_mac["aa:bb:cc:00:01:04"]["online"]

    phone = SimpleNamespace(mac="AA:BB:CC:00:04:91", connection_type="WLAN", connection_state="CONNECTED")
    wired = SimpleNamespace(mac="aa:bb:cc:00:04:92", connection_type="LAN", connection_state="CONNECTED")
    away = SimpleNamespace(mac="aa:bb:cc:00:04:93", connection_type="WLAN", connection_state="DISCONNECTED")
    assert wifi.fritzmesh_client_aps({
        phone.mac: (phone, router), wired.mac: (wired, router), away.mac: (away, repeater),
    }) == {"aa:bb:cc:00:04:91": "aa:bb:cc:00:01:01"}
    assert wifi.fritzmesh_access_points(None) == [] and wifi.fritzmesh_client_aps(None) == {}


def test_fritzmesh_mesh_node_sensor_state_maps_to_a_unique_access_point():
    from types import SimpleNamespace

    nodes = [
        SimpleNamespace(mac="aa:bb:cc:00:01:01", name="Hall", is_meshed=True),
        SimpleNamespace(mac="aa:bb:cc:00:01:02", name="Bedroom", is_meshed=True),
        SimpleNamespace(mac="aa:bb:cc:00:01:03", name="Hall", is_meshed=True),
    ]
    assert wifi.fritzmesh_sensor_aps({
        "phone": "Hall", "watch": "Bedroom", "away": "unknown", "bad": "Missing",
    }, nodes) == {"watch": "aa:bb:cc:00:01:02"}


def test_network_access_point_inventory_merges_sources_and_keeps_unifi_details(monkeypatch):
    unifi = {"mac": "aa:bb:cc:00:01:01", "name": "UniFi", "model": "U7",
             "clients": 4, "online": False, "area_id": "office"}
    fritz_duplicate = {"mac": unifi["mac"], "name": "FRITZ duplicate", "model": None,
                       "clients": 0, "online": True, "area_id": None}
    fritz = {"mac": "aa:bb:cc:00:01:02", "name": "FRITZ repeater", "model": "1200",
             "clients": 2, "online": True, "area_id": None}
    monkeypatch.setattr(group_wifi, "_unifi_access_points", lambda _h: [unifi])
    monkeypatch.setattr(group_wifi, "_fritzmesh_access_points", lambda _h: [fritz_duplicate, fritz])
    aps = group_wifi._network_access_points(None)
    assert [a["mac"] for a in aps] == [fritz["mac"], unifi["mac"]]
    assert aps[1] == unifi


def test_network_access_point_inventory_is_unknown_when_no_source_is_loaded():
    class Hass:
        config_entries = type("Entries", (), {"async_entries": lambda _self, _domain: []})()

    assert group_wifi._network_access_points(Hass()) is None


def test_placed_access_points_first_placement_wins_and_bad_entries_are_skipped():
    layout = {"floor": [
        {"name": "Ground", "access_points": [
            {"mac": "AA:BB:CC:00:01:01", "cords": {"x": 100, "y": 200.5}},
            {"mac": "aa:bb:cc:00:01:02", "cords": {"x": float("nan"), "y": 1}},
            {"mac": "aa:bb:cc:00:07:5b", "cords": {"x": True, "y": 1}},
            {"mac": None, "cords": {"x": 1, "y": 1}},
            "junk",
        ]},
        {"name": "Upstairs", "access_points": [{"mac": "aa:bb:cc:00:01:01", "cords": {"x": 5, "y": 5}}, {"mac": "aa:bb:cc:00:06:c6", "cords": {"x": 7, "y": 8}}]},
        {"access_points": [{"mac": "aa:bb:cc:00:08:c6", "cords": {"x": 1, "y": 1}}]},   # a floor without a name
    ]}
    assert wifi.placed_access_points(layout) == {
        "aa:bb:cc:00:01:01": {"floor": "Ground", "x": 100.0, "y": 200.5},
        "aa:bb:cc:00:06:c6": {"floor": "Upstairs", "x": 7.0, "y": 8.0},
    }
    assert wifi.placed_access_points(None) == {} and wifi.placed_access_points({"floor": None}) == {}


def _ap_layout():
    room = [{"x": 0, "y": 0}, {"x": 100, "y": 0}, {"x": 100, "y": 100}, {"x": 0, "y": 100}]
    return {"floor": [{"name": "Ground", "zones": [{"entity_id": "Kitchen", "cords": room, "poly": True}],
                       "access_points": [{"mac": "aa:bb:cc:00:01:01", "name": "Kitchen E7", "cords": {"x": 50, "y": 50}},
                                         {"mac": "aa:bb:cc:00:01:02", "name": "Garage U7-Pro", "cords": {"x": 500, "y": 50}}]}]}


def test_a_placed_access_point_is_on_the_floor_and_in_the_room_it_was_placed_in():
    class Hass:   # no registries: the plan alone places them
        pass
    aps = group_wifi._wifi_access_points(Hass(), _ap_layout(), ["AA:BB:CC:00:01:01", "aa:bb:cc:00:01:02", "aa:bb:cc:00:07:5b"])
    assert aps["aa:bb:cc:00:01:01"] == {"name": "Kitchen E7", "floor": "Ground", "room": "Kitchen", "area_id": None, "floor_id": None, "placed": True}
    # Outside every room: the floor still counts.
    assert aps["aa:bb:cc:00:01:02"]["floor"] == "Ground" and aps["aa:bb:cc:00:01:02"]["room"] is None
    assert "aa:bb:cc:00:07:5b" not in aps   # not placed, and no registry to place it by
    assert group_wifi._wifi_access_points(Hass(), _ap_layout(), []) == {}


def test_unifi_access_points_reads_every_hub_and_survives_one_not_set_up():
    import types

    dev = lambda raw: types.SimpleNamespace(raw=raw)   # noqa: E731
    hub = types.SimpleNamespace(api=types.SimpleNamespace(devices={"a": dev({"type": "uap", "mac": "aa:bb:cc:00:01:01", "name": "Kitchen E7", "num_sta": 4, "state": 1}),
                                                                   "b": dev({"type": "usw", "mac": "aa:bb:cc:00:09:72", "name": "Switch"})}))
    entries = [types.SimpleNamespace(runtime_data=hub), types.SimpleNamespace(runtime_data=None), types.SimpleNamespace()]

    class Hass:
        config_entries = types.SimpleNamespace(async_entries=lambda domain: entries if domain == "unifi" else [])
    aps = group_wifi._unifi_access_points(Hass())
    assert [(a["mac"], a["name"], a["clients"]) for a in aps] == [("aa:bb:cc:00:01:01", "Kitchen E7", 4)]

    # No hub set up (no integration, or still starting): not known, rather
    # than a controller with no access points.
    entries[:] = [types.SimpleNamespace(runtime_data=None)]
    assert group_wifi._unifi_access_points(Hass()) is None
    entries[:] = [types.SimpleNamespace(runtime_data=types.SimpleNamespace(api=types.SimpleNamespace(devices={})))]
    assert group_wifi._unifi_access_points(Hass()) == []


def test_a_hyphenated_ap_mac_matches_the_access_point_placed_on_the_plan():
    states = [("device_tracker.iphone", "home", {"source_type": "router", "mac": "AA-BB-CC-00-04-91", "ap_mac": "AA-BB-CC-00-01-01", "friendly_name": "iPhone"})]
    c = wifi.candidates(states, ap_macs=["aa:bb:cc:00:01:01"])
    assert c["device_tracker.iphone"]["ap"] == "aa:bb:cc:00:01:01" and c["device_tracker.iphone"]["mac"] == "aa:bb:cc:00:04:91"

    class Hass:
        pass
    aps = group_wifi._wifi_access_points(Hass(), _ap_layout(), [c["device_tracker.iphone"]["ap"], "AA-BB-CC-00-01-02"])
    assert aps["aa:bb:cc:00:01:01"]["room"] == "Kitchen" and aps["aa:bb:cc:00:01:02"]["placed"] is True


def test_wifi_cycle_candidates_match_a_second_pass_with_the_access_points_ruled_out():
    import types

    states = _states() + [("device_tracker.e7_switch", "home", {"source_type": "router", "mac": "aa:bb:cc:00:01:01", "ap_mac": "aa:bb:cc:00:01:02", "friendly_name": "E7"})]
    st = [types.SimpleNamespace(entity_id=e, state=s, attributes=a) for e, s, a in states]

    class Hass:
        class states:  # noqa: N801
            @staticmethod
            def async_all(domain):
                return st

            @staticmethod
            def get(_entity):
                return None
    store = group_wifi._wifi_store
    store["clients"] = {}
    view = group_wifi._wifi_cycle(Hass(), _ap_layout(), {})
    infra = {c["ap"] for c in wifi.candidates(states, known={}).values() if c.get("ap")}
    assert view["candidates"] == wifi.candidates(states, infra, {})
    assert "device_tracker.e7_switch" not in view["candidates"] and "device_tracker.iphone" in view["candidates"]

    # Issue 429: a tracker matched by its name, then removed on the People card, is nobody's.
    st.append(types.SimpleNamespace(entity_id="person.alex", state="home", attributes={"friendly_name": "Alex Smith"}))
    Hass.states.get = staticmethod(lambda e: next((x for x in st if x.entity_id == e), None))
    states[0][2]["friendly_name"] = "Alex's iPhone"
    assert group_wifi._wifi_cycle(Hass(), _ap_layout(), {"person.alex": []})["assigned"]["person.alex"][0]["how"] == "name"
    assert group_wifi._wifi_cycle(Hass(), {**_ap_layout(), "wifi_ignored": ["device_tracker.iphone"]}, {"person.alex": []})["assigned"] == {}


def test_fritzmesh_supplies_access_points_and_client_associations_to_the_wifi_cycle(monkeypatch):
    import types

    import sextant as core

    ap = types.SimpleNamespace(mac="aa:bb:cc:00:01:01", name="FRITZ!Box", model="7590",
                               is_meshed=True, clients=[])
    client = types.SimpleNamespace(mac="aa:bb:cc:00:04:91", connection_type="WLAN", connection_state="CONNECTED")
    data = types.SimpleNamespace(mesh_nodes_by_mac={ap.mac: ap}, clients_by_mac={client.mac: (client, ap)})
    tracker = types.SimpleNamespace(
        entity_id="device_tracker.phone", state="home",
        attributes={"source_type": "router", "mac": client.mac, "friendly_name": "Phone"},
    )
    mesh_sensor = types.SimpleNamespace(entity_id="sensor.phone_mesh_node", state=ap.name, attributes={})

    class Hass:
        config_entries = types.SimpleNamespace(async_entries=lambda _domain: [])

        class states:  # noqa: N801
            @staticmethod
            def async_all(_domain):
                return [tracker]

            @staticmethod
            def get(entity):
                return mesh_sensor if entity == mesh_sensor.entity_id else None

    hass = Hass()
    hass.data = {"fritzmesh": {"entry": types.SimpleNamespace(data=data)}}
    group_wifi._wifi_store["clients"] = {}
    view = group_wifi._wifi_cycle(hass, {**_ap_layout(), "thing_mesh_node_entity": {"phone": mesh_sensor.entity_id}}, {})
    assert view["candidates"]["device_tracker.phone"]["ap"] == ap.mac
    assert view["aps"][ap.mac]["floor"] == "Ground"
    assert view["thing_aps"] == {"phone": ap.mac}
    assert view["thing_mesh_entities"] == {"phone": mesh_sensor.entity_id}
    monkeypatch.setattr(group_wifi, "_wifi_now", view)
    monkeypatch.setattr(core, "get_layout_version", lambda _h: 1)
    monkeypatch.setattr(core, "interval_info", lambda: {})
    hass.data["sextant"] = {}
    assert core._push_payload(hass)["wifi_aps"][mesh_sensor.entity_id] == ap.mac
    assert [entry["mac"] for entry in group_wifi._network_access_points(hass)] == [ap.mac]


def test_fritzmesh_selected_sensor_device_exposes_client_mac_and_unique_dbm_entity(monkeypatch):
    import types

    import sextant as core

    mesh = types.SimpleNamespace(entity_id="sensor.phone_mesh_node", platform="fritzmesh",
                                 device_id="client", domain="sensor")
    signal = types.SimpleNamespace(entity_id="sensor.phone_signal", platform="fritzmesh",
                                   device_id="client", domain="sensor")
    device = types.SimpleNamespace(id="client", connections={("mac", "AA-BB-CC-00-04-91")})
    ent_reg = types.SimpleNamespace(
        async_get=lambda entity: mesh if entity == mesh.entity_id else None,
    )
    monkeypatch.setattr(core.er, "async_get", lambda _h: ent_reg)
    monkeypatch.setattr(core.er, "async_entries_for_device", lambda _r, _id: [mesh, signal])
    monkeypatch.setattr(core.dr, "async_get", lambda _h: types.SimpleNamespace(async_get=lambda _id: device))
    monkeypatch.setattr(core.world, "state", lambda _h, entity:
                        types.SimpleNamespace(attributes={"unit_of_measurement": "dBm"}) if entity == signal.entity_id else None)
    assert group_wifi._fritzmesh_sensor_devices(None, {"phone": mesh.entity_id}) == {
        "phone": {"mac": "aa:bb:cc:00:04:91", "signal_entity": signal.entity_id},
    }
    monkeypatch.setattr(core.er, "async_entries_for_device", lambda _r, _id: [mesh, signal, types.SimpleNamespace(
        entity_id="sensor.phone_signal_2", platform="fritzmesh", device_id="client", domain="sensor")])
    monkeypatch.setattr(core.world, "state", lambda _h, _entity:
                        types.SimpleNamespace(attributes={"unit_of_measurement": "dBm"}))
    assert group_wifi._fritzmesh_sensor_devices(None, {"phone": mesh.entity_id}) == {}


def test_wifi_access_points_are_remembered_until_the_layout_version_moves(monkeypatch):
    class Hass:
        pass
    calls = []
    real = group_wifi._wifi_access_points_uncached
    monkeypatch.setattr(group_wifi, "_wifi_access_points_uncached", lambda *a: calls.append(1) or real(*a))
    version = [1]
    monkeypatch.setattr(group_wifi, "get_layout_version", lambda _h: version[0])
    group_wifi._wifi_ap_cache.update(key=None, at=0.0, out=None)
    macs = ["aa:bb:cc:00:01:01"]
    first = group_wifi._wifi_access_points(Hass(), _ap_layout(), macs)
    first["aa:bb:cc:00:01:01"]["name"] = "mutated"
    again = group_wifi._wifi_access_points(Hass(), _ap_layout(), macs)
    assert len(calls) == 1 and again["aa:bb:cc:00:01:01"]["name"] == "Kitchen E7"
    group_wifi._wifi_access_points(Hass(), _ap_layout(), macs + ["aa:bb:cc:00:01:02"])
    version[0] = 2
    group_wifi._wifi_access_points(Hass(), _ap_layout(), macs)
    assert len(calls) == 3


def test_a_watch_gives_no_floor_hint_only_a_phone_does(monkeypatch):
    layout = {"tuning": {"wifi_floor_weight": 0.5}, "thing_owners": {"w": "person.m"}, "thing_classes": {"w": "watch"}}
    odds = {"Ground": 1.0}
    for entity, name, want in (("device_tracker.watch_2", "Watch", 1.0), ("device_tracker.iphone_3", "iPhone", 0.5)):
        monkeypatch.setattr(group_wifi, "_wifi_now", {"by_person": {"person.m": {"entity": entity, "odds": odds}},
                                             "candidates": {entity: {"name": name}}})
        assert group_wifi._wifi_floor_factor("w", layout, "Upstairs") == want
    assert wifi.is_watch("device_tracker.x", "Michelle's Apple Watch") and not wifi.is_watch("device_tracker.iphone")


def test_a_watch_listed_first_falls_through_to_the_phone(monkeypatch):
    layout = {"tuning": {"wifi_floor_weight": 0.5}, "thing_owners": {"w": "person.m"}, "thing_classes": {"w": "watch"}}
    view = {"assigned": {"person.m": [{"entity": "device_tracker.watch_2"}, {"entity": "device_tracker.iphone_3"}]},
            "candidates": {"device_tracker.watch_2": {"name": "Watch", "home": True, "ap": "garage"},
                           "device_tracker.iphone_3": {"name": "iPhone", "home": True, "ap": "hall"}},
            "aps": {"garage": {"floor": "Ground"}, "hall": {"floor": "Upstairs"}},
            "by_person": {"person.m": {"entity": "device_tracker.watch_2", "odds": {"Ground": 1.0}}}}
    monkeypatch.setattr(group_wifi, "_wifi_now", view)
    assert group_wifi._wifi_floor_factor("w", layout, "Upstairs") == 1.0   # the phone's hall access point
    assert group_wifi._wifi_floor_factor("w", layout, "Ground") == 0.5


def test_the_runtime_file_keeps_its_wifi_key(tmp_path, monkeypatch):
    old = {"aps": {"aa:bb:cc:00:01:01": {"floors": {"Ground": 12.0}, "rooms": {"Kitchen": 12.0}}},
           "matches": {"device_tracker.iphone": {"person.alex": {"agree": 10.0, "cycles": 12.0}}},
           "clients": {"device_tracker.iphone": {"mac": "aa:bb:cc:00:04:91"}}}
    hass, store = make_hass(tmp_path), group_wifi._wifi_store
    monkeypatch.setattr(sextant, "_wifi_heat_saved_at", 0.0)
    before = dict(store)
    try:
        store.clear()
        hass._store_backing[storage.STORAGE_KEY_RUNTIME] = {"saved_at": 1000.0, "things": {}, "wifi": json.loads(json.dumps(old))}
        for _ in range(2):   # the file as it was, then the one just written
            asyncio.run(sextant._restore_runtime(hass))
            assert group_wifi._wifi_store is store and store == old
            del hass._store_backing[storage.STORAGE_KEY_RUNTIME]   # so that what is read below was written here
            asyncio.run(sextant._save_runtime(hass))
            assert json.dumps(hass._store_backing[storage.STORAGE_KEY_RUNTIME]["wifi"]) == json.dumps(old)
            store.clear()
    finally:
        store.clear()
        store.update(before)


def test_the_signal_map_is_loaded_and_saved_as_it_lies_on_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(group_wifi, "_wifi_heat", {"cells": {"gone": {}}})
    monkeypatch.setattr(sextant, "_wifi_heat_saved_at", 0.0)
    hass, stored = make_hass(tmp_path), heat.new_store()
    assert heat.add(stored, "Ground", 10, 10, 100.0, "aa:bb:cc:00:01:01", -50, "proxy", 0, reference=True)
    stored["last"] = {}   # not kept over a restart
    hass._store_backing[storage.STORAGE_KEY_WIFI_HEAT] = json.loads(json.dumps(stored))
    asyncio.run(sextant._start_engine(hass))
    assert group_wifi._wifi_heat == stored
    hass._store_backing.pop(storage.STORAGE_KEY_WIFI_HEAT)
    asyncio.run(sextant._save_runtime(hass))
    assert hass._store_backing[storage.STORAGE_KEY_WIFI_HEAT] == stored
    asyncio.run(sextant._start_engine(make_hass(tmp_path / "new")))
    assert group_wifi._wifi_heat == heat.new_store()


def test_a_things_selected_mesh_sensor_takes_precedence_for_its_floor_hint(monkeypatch):
    layout = {
        "tuning": {"wifi_floor_weight": 0.5},
        "thing_owners": {"phone": "person.m"},
        "thing_classes": {"phone": "phone"},
    }
    monkeypatch.setattr(group_wifi, "_wifi_now", {
        "thing_aps": {"phone": "mesh"},
        "aps": {"mesh": {"floor": "Ground"}},
        "by_person": {"person.m": {"entity": "device_tracker.iphone", "odds": {"Upstairs": 1.0}}},
        "candidates": {"device_tracker.iphone": {"name": "iPhone"}},
    })
    assert group_wifi._wifi_floor_factor("phone", layout, "Ground") == 1.0
    assert group_wifi._wifi_floor_factor("phone", layout, "Upstairs") == 0.5
