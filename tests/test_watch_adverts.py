"""Apple manufacturer data split into messages (sextant.watch_adverts)."""
import sextant  # noqa: F401
from sextant import watch_adverts as wa


def test_nearby_info_is_found_among_other_messages():
    data = bytes.fromhex("0c0e" + "11" * 14 + "1005" + "3b1c" + "aabbcc")
    assert [k for k, _ in wa.messages(data)] == [0x0C, 0x10]
    assert wa.nearby_info(data) == [3, 0xB, 0x1C]


def test_cut_short_or_missing_messages_give_nothing():
    assert wa.messages(bytes.fromhex("1005aa")) == []
    assert wa.nearby_info(bytes.fromhex("0c0100")) is None
    assert wa.nearby_info(b"") is None


def test_a_new_address_is_logged_once_private_ble_names_it(monkeypatch):
    """The first advert from a new address arrives before the tracker names it, and identical ones
    are never passed on again, so the address change itself fetches and logs the latest advert."""
    from types import SimpleNamespace as NS
    import sys
    import homeassistant.components as comps
    bluetooth = NS(BluetoothCallbackMatcher=dict, BluetoothScanningMode=NS(PASSIVE="passive"))
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", bluetooth)
    monkeypatch.setattr(comps, "bluetooth", bluetooth, raising=False)
    adverts, listeners, jobs = [], [], []
    info = NS(address="69:8F:F9:24:7D:BD", source="proxy", rssi=-60,
              manufacturer_data={wa.APPLE: bytes.fromhex("10053b1caabbcc")})
    monkeypatch.setattr(bluetooth, "async_register_callback", lambda h, cb, m, mode: adverts.append(cb) or (lambda: None), raising=False)
    monkeypatch.setattr(bluetooth, "async_last_service_info", lambda h, a, c: info if a == info.address else None, raising=False)
    tracker = NS(entity_id="device_tracker.private_ble_device_david_s_watch", attributes={"current_address": "11:22:33:44:55:66"})
    hass = NS(states=NS(async_all=lambda d: [tracker]), config=NS(path=lambda n: n),
              bus=NS(async_listen=lambda ev, cb, event_filter: listeners.append((event_filter, cb)) or (lambda: None)),
              loop=NS(call_later=lambda s, cb: NS(cancel=lambda: None)),
              async_add_executor_job=lambda fn, *a: jobs.append(a[1]))
    stop = wa.setup(hass)
    adverts[0](info, None)          # before the tracker knows the address: a miss
    assert not jobs
    old = NS(attributes=dict(tracker.attributes))
    tracker.attributes = {"current_address": info.address}
    keep, moved = listeners[0]
    data = {"entity_id": tracker.entity_id, "old_state": old, "new_state": tracker}
    assert not keep({**data, "old_state": tracker}) and not keep({**data, "entity_id": "sensor.watch"})
    assert keep({**data, "entity_id": "device_tracker.private_ble_jack_phone"})   # phones are logged too
    assert not keep({**data, "entity_id": "device_tracker.private_ble_keys"})
    assert keep(data)
    moved(NS(data=data))
    stop()
    (row,) = jobs[0]
    assert row["e"] == "private_ble_device_david_s_watch" and row["ni"] == [3, 0xB, 0x1C]


def test_worn_reads_the_unlocked_bit_from_the_latest_fresh_advert(monkeypatch):
    import sys
    import time
    from types import SimpleNamespace as NS
    import homeassistant.components as comps
    # David's watch, 2026-11-25: 0x98 on his wrist, 0x18 off it or on the charger.
    assert wa.worn(bytes.fromhex("10052998be4007")) is True
    assert wa.worn(bytes.fromhex("10052918be4007")) is False
    assert wa.worn(bytes.fromhex("0c0100")) is None
    info = NS(time=time.monotonic(), manufacturer_data={wa.APPLE: bytes.fromhex("10052998be4007")})
    bluetooth = NS(async_last_service_info=lambda h, a, c: info if a == "AA" else None)
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", bluetooth)
    monkeypatch.setattr(comps, "bluetooth", bluetooth, raising=False)
    states = {"device_tracker.w": NS(attributes={"current_address": "AA"}), "device_tracker.x": NS(attributes={})}
    hass = NS(states=NS(get=states.get))
    assert wa.worn_now(hass, "w", 60) is True
    assert wa.worn_now(hass, "x", 60) is None and wa.worn_now(hass, "gone", 60) is None
    info.time -= 120   # nothing heard for two minutes: unknown, not worn
    assert wa.worn_now(hass, "w", 60) is None


def test_in_use_reads_the_iphone_status_bit(monkeypatch):
    import sys
    import time
    from types import SimpleNamespace as NS
    import homeassistant.components as comps
    # David's phone, 2026-11-29: status 7 unlocked and in use, 3 locked; the action nibble is noise.
    assert wa.in_use(bytes.fromhex("10057b1caabbcc")) is True
    assert wa.in_use(bytes.fromhex("10053b1caabbcc")) is False
    assert wa.in_use(bytes.fromhex("0c0100")) is None
    # A MacBook: status 4 in use, 0 locked (David's, 2026-11-30).
    assert wa.in_use(bytes.fromhex("1005481daabbcc")) is True
    assert wa.in_use(bytes.fromhex("10050e1daabbcc")) is False
    info = NS(time=time.monotonic(), manufacturer_data={wa.APPLE: bytes.fromhex("10057b1caabbcc")})
    bluetooth = NS(async_last_service_info=lambda h, a, c: info if a == "AA" else None)
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", bluetooth)
    monkeypatch.setattr(comps, "bluetooth", bluetooth, raising=False)
    hass = NS(states=NS(get={"device_tracker.p": NS(attributes={"current_address": "AA"})}.get))
    assert wa.in_use_now(hass, "p", 60) is True
    info.time -= 120
    assert wa.in_use_now(hass, "p", 60) is None


def test_every_scanners_adverts_keep_the_reading_fresh(monkeypatch):
    """HA's latest advert stays the loud proxy's old one while weaker proxies hear repeats: the
    per-address feed keeps the newest, and drops it once the address goes."""
    import sys
    import time
    from types import SimpleNamespace as NS
    import homeassistant.components as comps
    feeds, dropped = {}, []
    stale = NS(address="CC:DD", source="p", rssi=-70, time=time.monotonic() - 300, manufacturer_data={wa.APPLE: bytes.fromhex("10053b1caabbcc")})
    bluetooth = NS(BluetoothCallbackMatcher=dict, BluetoothScanningMode=NS(PASSIVE="passive"),
                   async_last_service_info=lambda h, a, c: stale,
                   async_register_callback=lambda h, cb, m, mode: lambda: None,
                   async_register_advertisement_callback=lambda h, cb, a: feeds.setdefault(a, cb) and (lambda: dropped.append(a)))
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", bluetooth)
    monkeypatch.setattr(comps, "bluetooth", bluetooth, raising=False)
    tracker = NS(entity_id="device_tracker.private_ble_device_david_phone", attributes={"current_address": "aa:bb"})
    listeners = []
    hass = NS(states=NS(async_all=lambda d: [tracker], get={tracker.entity_id: tracker}.get), config=NS(path=lambda n: n),
              bus=NS(async_listen=lambda ev, cb, event_filter: listeners.append(cb) or (lambda: None)),
              loop=NS(call_later=lambda s, cb: NS(cancel=lambda: None)), async_add_executor_job=lambda fn, *a: None)
    stop = wa.setup(hass)
    assert wa.in_use_now(hass, "private_ble_device_david_phone", 120) is None          # HA's copy is 5 minutes old
    feeds["AA:BB"](NS(address="AA:BB", manufacturer_data={wa.APPLE: bytes.fromhex("10057b1caabbcc")}))
    assert wa.in_use_now(hass, "private_ble_device_david_phone", 120) is True
    wa._heard["AA:BB"] = (bytes.fromhex("10057b1caabbcc"), time.monotonic() - 300)
    feeds["AA:BB"](NS(address="AA:BB", raw=b"\x02\x01\x06", manufacturer_data={wa.APPLE: bytes.fromhex("10057b1caabbcc")}))
    assert wa.in_use_now(hass, "private_ble_device_david_phone", 120) is None   # merged, not in this packet
    old = NS(attributes=dict(tracker.attributes))
    tracker.attributes = {"current_address": "CC:DD"}
    listeners[0](NS(data={"entity_id": tracker.entity_id, "old_state": old, "new_state": tracker}))
    assert dropped == ["AA:BB"] and "CC:DD" in feeds and "AA:BB" not in wa._heard
    stop()
    assert dropped == ["AA:BB", "CC:DD"]


def test_a_thing_whose_sensors_were_renamed_reads_the_tracker_on_their_device(monkeypatch):
    """Michelle's phone: Sextant knows it as private_ble_michelle_phone, the name of Private BLE
    Device's sensors, but the device's tracker kept device_tracker.private_ble_device_michelle_new_iphone."""
    import sys
    import time
    from types import SimpleNamespace as NS
    import homeassistant.components as comps
    from homeassistant.helpers import entity_registry as er
    from conftest import FakeEntityRegistry
    info = NS(time=time.monotonic(), manufacturer_data={wa.APPLE: bytes.fromhex("10057b1caabbcc")})
    bluetooth = NS(async_last_service_info=lambda h, a, c: info if a == "AA" else None)
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", bluetooth)
    monkeypatch.setattr(comps, "bluetooth", bluetooth, raising=False)
    reg = FakeEntityRegistry()
    reg.add("sensor.m_phone_estimated_distance", platform="private_ble_device", device_id="d1")
    reg.add("sensor.other_phone_estimated_distance", platform="bermuda", device_id="d2")
    for eid, dev, platform in (("device_tracker.m_new_iphone_bermuda_tracker", "d1", "bermuda"),
                               ("device_tracker.m_new_iphone", "d1", "private_ble_device"),
                               ("device_tracker.other", "d2", "private_ble_device")):
        reg.add(eid, platform=platform, device_id=dev)
    monkeypatch.setattr(er, "async_get", lambda hass: reg)
    monkeypatch.setattr(er, "async_entries_for_device",
                        lambda r, dev: [e for e in r.entities.values() if e.device_id == dev], raising=False)
    states = {"device_tracker.m_new_iphone": NS(attributes={"current_address": "AA"}),
              "device_tracker.other": NS(attributes={"current_address": "AA"})}
    hass = NS(states=NS(get=states.get))
    assert wa.in_use_now(hass, "m_phone", 60) is True
    states["device_tracker.m_phone"] = NS(attributes={})   # a tracker by the thing's name, with no address
    assert wa.in_use_now(hass, "m_phone", 60) is True
    assert wa.in_use_now(hass, "other_phone", 60) is None   # a distance sensor not Private BLE Device's
    assert wa.in_use_now(hass, "nobody", 60) is None
    # David's MacBook: Sextant knows it by its Bermuda name; its id is the Private BLE Device entry's irk.
    hass.config_entries = NS(async_entries=lambda domain: [NS(entry_id="c1", data={"irk": "abc"})] if domain == "private_ble_device" else [])
    monkeypatch.setattr(er, "async_entries_for_config_entry", lambda r, c: [NS(entity_id="sensor.x"), NS(entity_id="device_tracker.m_new_iphone")] if c == "c1" else [], raising=False)
    assert wa.in_use_now(hass, "david_macbook", 60, "abc") is True
    assert wa.in_use_now(hass, "david_macbook", 60, "other") is None
    assert wa.in_use_now(hass, "david_macbook", 60) is None


def test_since_tracks_changes_and_restarts():
    track = {}
    # First sight after a restart, the sensor said the same at 100: keep it.
    assert wa.since(track, {"w": True}, 500, {"watches": {"w": True}, "watches_since": {"w": [100, False]}}) == {"w": [100, False]}
    assert wa.since(track, {"w": True}, 600) == {"w": [100, False]}
    assert wa.since(track, {}, 650) == {}                        # unknown: nothing changes
    assert wa.since(track, {"w": False}, 700) == {"w": [700, False]}
    # First sight with no matching sensor reading: now, and partial.
    assert wa.since(track, {"x": False}, 800, {"watches": {"x": True}, "watches_since": {"x": [1, False]}}) == {"x": [800, True]}
    # A first cycle before any advert keeps the restored time for when the watch is heard.
    track = {}
    assert wa.since(track, {}, 900, {"watches": {"w": True}, "watches_since": {"w": [100, False]}}) == {}
    assert wa.since(track, {"w": True}, 950, {"watches": {}, "watches_since": {}}) == {"w": [100, False]}
    # Phones keep their own keys on the sensor; a watch's restored time is not a phone's.
    track = {}
    before = {"phones": {"p": True}, "phones_since": {"p": [200, False]}, "watches": {"p": False}, "watches_since": {"p": [5, False]}}
    assert wa.since(track, {"p": True}, 960, before, key="phones") == {"p": [200, False]}


def test_ipads_and_macbooks_are_logged_beside_phones_and_watches():
    _logged = wa._logged
    assert _logged("device_tracker.private_ble_device_david_ipad")
    assert _logged("device_tracker.private_ble_device_david_macbook")
    assert _logged("device_tracker.private_ble_device_david_phone")
    assert not _logged("device_tracker.private_ble_device_davids_backpack")
    assert not _logged("device_tracker.david_ipad")


def test_an_advert_home_assistant_drops_is_read_from_the_scanners(monkeypatch):
    """An iPhone in use puts Handoff before Nearby Info; Home Assistant's Apple filter drops that advert
    before any callback, but each scanner keeps it."""
    import sys
    import time
    from types import SimpleNamespace as NS
    import homeassistant.components as comps
    now = time.monotonic()
    in_use = bytes.fromhex("0c0100" "10057b1caabbcc")
    near = NS(time=now - 2, raw=b"\x0d\xff\x4c\x00" + in_use, manufacturer_data={wa.APPLE: in_use})
    far = NS(time=now - 60, raw=None, manufacturer_data={wa.APPLE: bytes.fromhex("10053b1caabbcc")})
    merged = NS(time=now - 1, raw=b"\x02\x01\x06", manufacturer_data={wa.APPLE: bytes.fromhex("10053b1caabbcc")})
    scanners = [NS(scanner=NS(_previous_service_info={"AA:BB": i})) for i in (far, near, merged)] + [NS(scanner=NS())]
    bluetooth = NS(async_last_service_info=lambda h, a, c: None,
                   async_scanner_devices_by_address=lambda h, a, c: scanners if a == "AA:BB" else [])
    monkeypatch.setitem(sys.modules, "homeassistant.components.bluetooth", bluetooth)
    monkeypatch.setattr(comps, "bluetooth", bluetooth, raising=False)
    hass = NS(states=NS(get={"device_tracker.p": NS(attributes={"current_address": "aa:bb"})}.get))
    monkeypatch.setattr(wa, "_heard", {"AA:BB": (bytes.fromhex("10053b1caabbcc"), now - 100)})
    assert wa.in_use_now(hass, "p", 120) is True          # the newest packet that carries it wins over the older callback
    near.raw, near.manufacturer_data = b"\x02\x01\x06", {}
    assert wa.in_use_now(hass, "p", 120) is True          # kept: a later packet without it does not undo it
    assert wa.in_use_now(hass, "p", 1) is None            # far has no raw bytes to prove its packet carried it
