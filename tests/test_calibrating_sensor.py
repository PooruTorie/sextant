"""binary_sensor.sextant_calibrating: on while a calibration samples, which the light proxies follow."""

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
