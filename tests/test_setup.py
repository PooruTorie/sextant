"""Setup and unload round trip (sextant.async_setup_entry / async_unload_entry).

Everything the integration wires at start is asserted from the outside: the
HTTP views, the services in services.yaml, every websocket command, the panel
at its per-release URL, the tracking task and the stop hook; then that unload
takes it all down and a second setup works on the same hass.
"""
import asyncio
import re
import types
from pathlib import Path

import pytest

import sextant
from homeassistant.core import CoreState
from sextant import group_radar, group_vacuums, ws
from sextant import storage as st
from sextant.const import ADDON_SERVICES

from conftest import make_hass


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class _Task:
    def __init__(self, coro):
        self.coro, self.cancelled = coro, False

    def cancel(self):
        self.cancelled = True
        self.coro.close()


class _Entry:
    entry_id = "entry-1"
    options = {}

    def __init__(self):
        self.forwarded, self.unloaded, self.on_unload = [], [], []

    def add_update_listener(self, fn):
        return lambda: None

    def async_on_unload(self, fn):
        self.on_unload.append(fn)

    def async_create_background_task(self, hass, coro, name):
        """Started at once, as Home Assistant does, and dropped at its first real wait."""
        try:
            coro.send(None)
        except StopIteration:
            return
        coro.close()


def _full_hass(tmp_path, entry):
    hass = make_hass(tmp_path)
    hass.is_running = True
    hass.state = CoreState.running
    hass.states = types.SimpleNamespace(async_all=lambda domain=None: [], async_remove=lambda eid: None, get=lambda eid: None)
    hass.http = types.SimpleNamespace(views=[], register_view=lambda v: hass.http.views.append(v))
    hass.services = types.SimpleNamespace(registered=[], async_register=lambda domain, name, *a, **k: hass.services.registered.append((domain, name)),
                                          has_service=lambda domain, name: False)
    hass.bus = types.SimpleNamespace(listeners=[], async_listen_once=lambda event, cb: hass.bus.listeners.append(event),
                                     async_listen=lambda event, cb: (hass.bus.listeners.append(event) or (lambda: None)),
                                     async_fire=lambda event, data=None: None)
    hass.tasks = []
    hass.async_create_task = lambda coro: (hass.tasks.append(_Task(coro)) or hass.tasks[-1])

    async def forward(e, platforms):
        entry.forwarded.append(list(platforms))

    async def unload_platforms(e, platforms):
        entry.unloaded.append(list(platforms))
        return True

    hass.config_entries = types.SimpleNamespace(async_entries=lambda domain: [entry] if domain == "sextant" else [], async_forward_entry_setups=forward,
                                                async_unload_platforms=unload_platforms)
    return hass


def _service_names():
    text = (Path(__file__).resolve().parents[1] / "custom_components" / "sextant" / "services.yaml").read_text()
    return sorted(re.findall(r"^([a-z_]+):", text, re.M))


def test_setup_and_unload_round_trip(tmp_path, monkeypatch):
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    captured = {}

    async def register_panel(_hass, **kw):
        captured.update(kw)

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    # A layout saved before start must be what the loop sees after it.
    hass.data["sextant"] = {}
    run(st.save_layout(hass, {"floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}], "tuning": {}}))

    assert run(sextant.async_setup_entry(hass, entry)) is True
    assert entry.forwarded == [["sensor", "binary_sensor", "switch", "device_tracker", "button"]]
    assert {v.__class__.__name__ for v in hass.http.views} == {
        "SextantFrontendView", "SextantMapImageView", "SextantSaveAPIText", "SextantUploadThingIconAPI",
        "SextantCordsAPI", "SextantSelfTestAPI"}
    # The five calibration services are made when Sextant Calibration answers them (test_core_drops_calibration).
    assert sorted(name for domain, name in hass.services.registered if domain == "sextant") == [
        name for name in _service_names() if name not in ADDON_SERVICES]
    handlers = [n for n in dir(ws) if n.startswith("ws_")]
    assert len(hass.data["_ws_commands"]) == len(handlers) + 1  # + the subscription
    assert captured["frontend_url_path"] == "sextant" and captured["webcomponent_name"] == "sextant-panel"
    # The version on disk, not the one Home Assistant cached at start (the stub says 9.9.9-test).
    assert captured["module_url"] == f"/sextant/v/{sextant._CODE_VERSION}/sextant-panel.js"
    assert ws.RUNNING_VERSION == sextant._CODE_VERSION
    assert st.get_layout(hass)["floor"][0]["name"] == "F"
    assert hass.data["sextant_update_task"] is hass.tasks[-2] and not hass.tasks[-2].cancelled
    assert hass.data["sextant_radar_task"] is hass.tasks[-1] and not hass.tasks[-1].cancelled
    assert hass.tasks[-1].coro.cr_code is group_radar._radar_loop.__code__
    assert "homeassistant_stop" in hass.bus.listeners
    assert "state_changed" in hass.bus.listeners
    assert (tmp_path / "sextant_maps").is_dir() and (tmp_path / "www" / "sextant_icons").is_dir()

    # A second setup on a running instance is a no-op, not a double registration.
    assert run(sextant.async_setup(hass, {})) is True
    assert len(hass.http.views) == 6 and len(hass.data["_ws_commands"]) == len(handlers) + 1

    hass.data["sextant_trackers"], hass.data["sextant_tracker_add"] = {"jack": object()}, object()   # as the tracker platform leaves them
    assert run(sextant.async_unload_entry(hass, entry)) is True
    assert entry.unloaded == [["sensor", "binary_sensor", "switch", "device_tracker", "button"]] and len(entry.on_unload) == 6   # options, config entry changes, Bermuda reload, Home Assistant started, robot (source listener + timer), and Marketplace repair listeners
    assert hass.tasks[-1].cancelled and hass.tasks[-2].cancelled
    for key in ("sextant_initialized", "sextant_sensors", "sextant_add_entities", "sextant_update_task", "sextant_radar_task",
                "sextant_trackers", "sextant_tracker_add"):
        assert key not in hass.data

    # And it comes back after an unload (a reload from the options flow).
    assert run(sextant.async_setup(hass, {})) is True
    assert hass.data["sextant_initialized"] and not hass.tasks[-1].cancelled and not hass.tasks[-2].cancelled
    hass.tasks[-1].cancel(); hass.tasks[-2].cancel()


def test_unloading_stops_the_source_listener_then_cancels_robot_reads(tmp_path, monkeypatch):
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    order = []
    hass.bus.async_listen = lambda event, cb: (lambda: order.append("listener stopped") if event == "state_changed" else None)

    async def register_panel(_hass, **kw):
        pass

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    hass.data["sextant"] = {}
    run(st.save_layout(hass, {"floor": [], "tuning": {}}))
    assert run(sextant.async_setup_entry(hass, entry)) is True

    class _Read:
        def cancel(self):
            order.append("read cancelled")

    group_vacuums._robot_state["vacuum.x"] = {"task": _Read()}
    try:
        run(sextant.async_unload_entry(hass, entry))
        assert order == ["listener stopped", "read cancelled"]
        assert "sextant_robot_tick_stop" not in hass.data
    finally:
        group_vacuums._robot_state.pop("vacuum.x", None)


def test_a_rollback_stops_what_the_failed_setup_started(tmp_path, monkeypatch):
    """Home Assistant never unloads a failed setup, so its loops would publish beside the restored code's."""
    State = sextant.ConfigEntryState
    entry = _Entry()
    entry.title, entry.state = "Sextant", State.NOT_LOADED
    hass = _full_hass(tmp_path, entry)
    unsubs = ("sextant_state_listener_unsub", "sextant_bermuda_listener_unsub", "sextant_bermuda_retry_unsub", "sextant_started_unsub")
    setups, stopped, broken = [], [], []

    async def forward(e, platforms):   # what the sensor platform leaves, and a start event still waited for
        setups.append(len(setups))
        for key in unsubs:
            hass.data[key] = lambda key=key, n=setups[-1]: stopped.append((n, key))

    async def unload_platform(e, platform):
        return True

    async def moved_calibration(_hass):   # the last step of setup, after the loops have started
        if broken:
            raise RuntimeError(broken.pop())

    async def setup(entry_id):   # as Home Assistant does it: the callbacks run after a failure too
        try:
            await sextant.async_setup_entry(hass, entry)
            entry.state = State.LOADED
        except RuntimeError:
            while entry.on_unload:
                entry.on_unload.pop()()
            entry.state = State.SETUP_ERROR

    async def unload(entry_id):   # and the integration is asked only when it was loaded
        if entry.state is State.LOADED:
            assert await sextant.async_unload_entry(hass, entry)
        entry.state = State.NOT_LOADED
        return True

    async def nothing(*_a, **_kw):
        pass

    async def found(_hass):
        return {"sextant": "new"}

    entries = hass.config_entries
    entries.async_entries = lambda domain, **_kw: [entry] if domain == "sextant" else []
    entries.async_loaded_entries = lambda domain: [entry] if domain == "sextant" and entry.state is State.LOADED else []
    entries.async_forward_entry_setups, entries.async_forward_entry_unload = forward, unload_platform
    entries.async_setup, entries.async_unload = setup, unload
    hass.async_add_import_executor_job = nothing
    hass.data.update({"sextant": {}, sextant.DATA_INTEGRATIONS: {"sextant": "old"}})
    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", nothing)
    monkeypatch.setattr(sextant, "_check_moved_calibration", moved_calibration)
    monkeypatch.setattr(sextant, "async_get_custom_components", found)
    monkeypatch.setattr(sextant, "async_invalidate_translations", lambda _hass, domains: None)
    # The module under test stands in for the old and the new code.
    monkeypatch.setattr(sextant, "_forget_code", lambda *a: ["the old code"])
    monkeypatch.setattr(sextant, "_restore_code", lambda *a: None)

    async def scenario():
        await st.save_layout(hass, {"floor": [], "tuning": {}})
        await setup("entry-1")
        broken.append("the new code is broken")
        with pytest.raises(sextant.HomeAssistantError, match="previous code is running again"):
            await sextant._reload_code_once(hass)

    run(scenario())
    try:
        assert entry.state is State.LOADED and setups == [0, 1, 2]
        assert [t.cancelled for t in hass.tasks] == [True, True, True, True, False, False]   # two loops a setup
        assert [hass.data["sextant_update_task"], hass.data["sextant_radar_task"]] == hass.tasks[-2:]
        assert stopped == [(n, key) for n in (0, 1) for key in unsubs]
    finally:
        for task in hass.tasks:
            task.cancel()


@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
@pytest.mark.parametrize("where", ["_start_layout", "_check_moved_calibration", "_clear_restart_if_same_code"])
def test_a_failed_setup_leaves_nothing_behind_and_the_next_try_starts(tmp_path, monkeypatch, where, error):
    """Before the loops start, after them, and after the add-ons' object is there. The flag it left made every
    later try return early, set up but never positioning, with the first try's loops and entities beside it."""
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    panels, unloaded, saves, broken = hass.data.setdefault("frontend_panels", {}), [], [], [error("no luck")]
    listening = hass.bus.listeners

    async def register_panel(_hass, **kw):
        panels["sextant"] = kw

    async def unload_platform(e, platform):
        unloaded.append(platform)
        return True

    real, real_save = getattr(sextant, where), sextant._save_runtime

    async def step(*a, **kw):
        if broken:
            raise broken.pop()
        return await real(*a, **kw)

    async def save(*a, **kw):
        saves.append(a)
        return await real_save(*a, **kw)

    monkeypatch.setattr(sextant.panel_custom, "async_register_panel", register_panel)
    monkeypatch.setattr(sextant, "async_remove_panel", lambda _hass, name: panels.pop(name))
    monkeypatch.setattr(sextant, where, step)
    monkeypatch.setattr(sextant, "_save_runtime", save)
    hass.config_entries.async_forward_entry_unload = unload_platform
    hass.data["sextant"] = {}
    run(st.save_layout(hass, {"floor": [], "tuning": {}}))

    with pytest.raises(error, match="no luck"):
        run(sextant.async_setup_entry(hass, entry))
    assert all(task.cancelled for task in hass.tasks)
    assert unloaded == list(sextant._PLATFORMS) and panels == {} and "api" not in hass.data["sextant"]
    assert not {"sextant_initialized", "sextant_sensors", "sextant_update_task", "sextant_radar_task", "sextant_robot_tick_stop"} & set(hass.data)
    assert saves == []   # it may not have read the saved state yet: writing then would replace it with nothing

    started = len(hass.tasks)
    assert run(sextant.async_setup_entry(hass, entry)) is True
    assert len(hass.tasks) == started + 2 and not any(task.cancelled for task in hass.tasks[started:])
    assert "sextant" in panels and "api" in hass.data["sextant"]
    assert listening.count("homeassistant_stop") == 2   # the save and the loops' stop, once each over both tries
    run(sextant.async_unload_entry(hass, entry))


def test_one_failing_step_does_not_stop_the_rest_of_the_clean_up(tmp_path, caplog):
    entry = _Entry()
    hass = _full_hass(tmp_path, entry)
    cancelled, tried = [], []

    class Loop:
        def cancel(self):
            cancelled.append(True)

    def stop_robots():
        raise RuntimeError("stuck")

    async def unload_platform(e, platform):
        tried.append(platform)
        return False

    hass.config_entries.async_forward_entry_unload = unload_platform
    hass.data.update({"sextant_initialized": True, "sextant_update_task": Loop(), "sextant_radar_task": Loop(),
                      "sextant_robot_tick_stop": stop_robots})
    run(sextant._undo_setup(hass, entry))
    assert len(cancelled) == 2 and tried == list(sextant._PLATFORMS) and "sextant_initialized" not in hass.data
    assert "did not unload" in caplog.text   # entities may be left: the log says to restart
