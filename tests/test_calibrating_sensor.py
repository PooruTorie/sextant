"""binary_sensor.sextant_calibrating: on while a calibration samples, which the light proxies follow."""

import asyncio

from sextant import binary_sensor as platform
from sextant import calibration as cal_mod
from conftest import make_hass


def test_calibrating_follows_the_calibration_state():
    hass = make_hass()
    sensor = platform.SextantCalibrating(hass)
    assert sensor.entity_id == "binary_sensor.sextant_calibrating"
    assert sensor.is_on is False
    cal = cal_mod.get_calibration_state(hass)
    for state, on in (("sampling", True), ("done", False), ("error", False), ("idle", False)):
        cal["state"] = state
        assert sensor.is_on is on, state


def test_calibrating_pushes_changes_on_its_own_timer(monkeypatch):
    # Its own timer, not HA polling, which a config entry can switch off.
    hass = make_hass()
    sensor = platform.SextantCalibrating(hass)
    assert sensor._attr_should_poll is False
    timers, writes, removers = [], [], []
    monkeypatch.setattr(platform, "async_track_time_interval", lambda h, cb, every: timers.append(cb) or (lambda: None))
    monkeypatch.setattr(sensor, "async_write_ha_state", lambda: writes.append(sensor.is_on), raising=False)
    monkeypatch.setattr(sensor, "async_on_remove", removers.append, raising=False)

    async def noop(*_a):
        return None
    monkeypatch.setattr(platform.BinarySensorEntity, "async_added_to_hass", noop, raising=False)
    asyncio.new_event_loop().run_until_complete(sensor.async_added_to_hass())
    assert len(timers) == 1 and len(removers) == 1
    cal = cal_mod.get_calibration_state(hass)
    timers[0](None)
    assert writes == []                       # nothing changed, nothing written
    cal["state"] = "sampling"
    timers[0](None)
    timers[0](None)
    cal["state"] = "done"
    timers[0](None)
    assert writes == [True, False]
