"""The orphan sweep: a slug Bermuda no longer tracks stops haunting the list.

A device whose slug changed (a rename, an IRK swap, a Tile whose ID rotated)
lived on as an "away" row on the Live page for ever, held only by its entries
in the layout's thing_* maps - which the Live page lists - while the Things
page shows only what Bermuda tracks now, so nothing in the UI could even see
it. The sensors of such an orphan were already reconciled away
(prune_sensors_for_untracked); sweep_untracked_things finishes the job the
Forget button does by hand, once the orphan has been one for an hour.
"""
import asyncio
import time

import sextant
from sextant import bermuda_source
from sextant import storage as st
from conftest import make_hass
from test_sensor_cleanup import _entries_of, _house


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _hass(tmp_path, monkeypatch, hass=None):
    hass = hass or make_hass(tmp_path)
    layout = {
        "floor": [{"name": "F", "scale": 100.0, "receivers": [], "zones": [], "subzones": []}],
        "robots": {"vacuum.rocky": {"floor": "F", "fit": {"transform": [[1, 0], [0, 1]]}}},
        "thing_names": {"old_irk": "Alex", "phone": "Alex"},
        "thing_classes": {"old_irk": "phone", "phone": "phone"},
        "thing_owners": {"old_irk": "person.alex", "phone": "person.alex"},
    }
    run(st.save_layout(hass, layout))

    async def _noop(h):
        return None
    monkeypatch.setattr(sextant, "_save_runtime", _noop)
    # Bermuda answers, and has no FindMy accessory waiting to be heard.
    monkeypatch.setattr(bermuda_source, "async_get_findmy_accessories", lambda h: [])
    monkeypatch.setattr(bermuda_source, "async_get_tracked_devices", lambda h: {})
    for table, ents in ((sextant._last_seen, ("old_irk", "phone", "vacuum_rocky")),
                        (sextant._engine.zone_state, ("old_irk",))):
        for ent in ents:
            table[ent] = {"zone": "Office", "updated": 1.0}
    return hass


def _stamp(hass, ent, age_s):
    hass.data.setdefault(sextant.DOMAIN, {})["orphan_since"] = {ent: time.time() - age_s}


def test_an_orphan_within_its_grace_keeps_everything(tmp_path, monkeypatch):
    hass = _hass(tmp_path, monkeypatch)
    assert run(sextant.sweep_untracked_things(hass, {"phone"})) == []
    lay = st.get_layout(hass)
    assert lay["thing_names"]["old_irk"] == "Alex"
    assert lay["thing_owners"]["old_irk"] == "person.alex"
    assert "old_irk" in sextant._last_seen, "the sweep waits, it does not act"
    # The wait started: the stamp is this cycle's.
    since = hass.data[sextant.DOMAIN]["orphan_since"]
    assert time.time() - since["old_irk"] < sextant.ORPHAN_GRACE_S


def test_an_orphan_past_its_grace_is_forgotten(tmp_path, monkeypatch):
    hass = _hass(tmp_path, monkeypatch)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S + 5)
    assert run(sextant.sweep_untracked_things(hass, {"phone"})) == ["old_irk"]
    lay = st.get_layout(hass)
    assert "old_irk" not in lay["thing_names"] and "old_irk" not in lay["thing_classes"]
    assert "old_irk" not in lay["thing_owners"], "a ghost pinned to its owner goes from owners too"
    assert lay["thing_names"]["phone"] == "Alex", "the live slug keeps its settings"
    assert "old_irk" not in sextant._last_seen and "old_irk" not in sextant._engine.zone_state
    assert "old_irk" not in hass.data[sextant.DOMAIN]["orphan_since"]


def test_an_empty_tracked_set_sweeps_nothing(tmp_path, monkeypatch):
    # A Bermuda reload reports nothing for a moment; that must not read as
    # "everything is an orphan".
    hass = _hass(tmp_path, monkeypatch)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S * 10)
    assert run(sextant.sweep_untracked_things(hass, set())) == []
    assert "old_irk" in st.get_layout(hass)["thing_names"]


def test_a_slug_back_in_the_tracked_set_gets_a_fresh_grace(tmp_path, monkeypatch):
    # Bermuda's answer wobbles (a reload, a rename undone): an orphan that
    # comes back is no orphan, and if it leaves again the hour starts again.
    hass = _hass(tmp_path, monkeypatch)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S * 10)
    assert run(sextant.sweep_untracked_things(hass, {"old_irk", "phone"})) == []
    assert "old_irk" not in hass.data[sextant.DOMAIN]["orphan_since"]
    _stamp(hass, "phone", sextant.ORPHAN_GRACE_S + 5)   # no longer tracked, and stale-stamped
    assert run(sextant.sweep_untracked_things(hass, {"old_irk"})) == ["phone"]


def test_a_robot_thing_is_never_an_orphan(tmp_path, monkeypatch):
    # The cycle adds the placeable things to Bermuda's set; a vacuum lined up
    # with a floor is Sextant's own thing and Bermuda will never name it.
    hass = _hass(tmp_path, monkeypatch)
    _stamp(hass, "vacuum_rocky", sextant.ORPHAN_GRACE_S * 10)
    assert run(sextant.sweep_untracked_things(hass, {"phone", "vacuum_rocky"})) == []
    assert "vacuum_rocky" in sextant._last_seen


def test_a_tracked_thing_away_from_home_is_never_swept(tmp_path, monkeypatch):
    # "Tracked" is Bermuda's configuration, not its ears: a phone away from
    # home for a month is still in the tracked set, so the sweep - like the
    # sensors reconcile before it, whose docstring says exactly this - never
    # touches it. Away is stale_after/away_after business, not the sweep's.
    hass = _hass(tmp_path, monkeypatch)
    _stamp(hass, "phone", sextant.ORPHAN_GRACE_S * 1000)   # a stamp old beyond any grace
    sextant._last_seen["phone"] = {"zone": "Office", "updated": time.time() - 30 * 86400}
    assert run(sextant.sweep_untracked_things(hass, {"phone"})) == []
    lay = st.get_layout(hass)
    assert lay["thing_names"]["phone"] == "Alex"
    assert lay["thing_owners"]["phone"] == "person.alex"
    assert "phone" in sextant._last_seen, "even its month-old sighting stays"


def test_nothing_is_swept_while_a_findmy_accessory_is_unheard(tmp_path, monkeypatch):
    # Bermuda tracks a FindMy accessory only once it has heard it: after a
    # restart an AirTag that is away is configured but outside the tracked
    # set, exactly like a ghost. Until every accessory is in, hold.
    hass = _hass(tmp_path, monkeypatch)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S + 5)
    monkeypatch.setattr(bermuda_source, "async_get_findmy_accessories", lambda h: [{"address": "findmy_AB"}])
    assert run(sextant.sweep_untracked_things(hass, {"phone"})) == []
    monkeypatch.setattr(bermuda_source, "async_get_findmy_accessories", lambda h: None)   # cannot say
    assert run(sextant.sweep_untracked_things(hass, {"phone"})) == []
    assert "old_irk" in st.get_layout(hass)["thing_names"]
    monkeypatch.setattr(bermuda_source, "async_get_findmy_accessories", lambda h: [{"address": "findmy_AB"}])
    monkeypatch.setattr(bermuda_source, "async_get_tracked_devices", lambda h: {"findmy_ab": {"slug": "keys"}})
    assert run(sextant.sweep_untracked_things(hass, {"phone", "keys"})) == ["old_irk"]


def test_a_robot_not_lined_up_yet_keeps_its_settings(tmp_path, monkeypatch):
    hass = _hass(tmp_path, monkeypatch)
    layout = st.get_layout_for_edit(hass)
    layout["robots"]["vacuum.rocky"]["fit"] = None
    run(st.save_layout(hass, layout))
    _stamp(hass, "vacuum_rocky", sextant.ORPHAN_GRACE_S * 10)
    assert run(sextant.sweep_untracked_things(hass, {"phone"})) == []
    assert "vacuum_rocky" in sextant._last_seen


def _cycle_house(tmp_path, monkeypatch, tracked=("phone",), **robot):
    """_hass with sensors too, and a cycle to run whose Bermuda tracks `tracked`; `robot` changes the vacuum's settings."""
    hass = _hass(tmp_path, monkeypatch, _house(tmp_path, ("phone", "old_irk", "vacuum_rocky")))
    layout = st.get_layout_for_edit(hass)
    layout["thing_names"]["vacuum_rocky"] = "Rocky"
    layout["robots"]["vacuum.rocky"].update(robot)
    run(st.save_layout(hass, layout))

    async def _nothing(*_args, **_kw):
        return None
    for clock in ("last_liveness", "last_selftest", "last_history_flush"):
        monkeypatch.setattr(sextant.update_tracked_entities, clock, time.time(), raising=False)
    monkeypatch.setattr(sextant, "prune_stale_positions", _nothing)
    monkeypatch.setattr(sextant, "_update_people", lambda h: None)
    monkeypatch.setattr(sextant.api_mod, "_failing", set())
    monkeypatch.setattr(bermuda_source, "async_get_tracked_device_prefixes", lambda h: set(tracked))
    monkeypatch.setattr(bermuda_source, "async_get_tracked_unique_ids", lambda h, d=None: {})
    monkeypatch.setattr(bermuda_source, "async_get_readings", lambda h, **_kw: {})

    def cycle():
        with monkeypatch.context() as quiet:
            quiet.setattr(sextant.asyncio, "sleep", _nothing)
            assert run(sextant._cycle_once(hass)) is True, "to its end: a cycle that raised answers None"
    return hass, cycle


def _broken(_layout):
    raise RuntimeError


def _kept(hass):
    """The things that have settings, and those that have sensors."""
    return set(st.get_layout(hass)["thing_names"]), {ent for ent in ("phone", "old_irk", "vacuum_rocky") if _entries_of(hass, ent)}


def test_a_failed_thing_source_prunes_and_sweeps_nothing(tmp_path, monkeypatch):
    hass, cycle = _cycle_house(tmp_path, monkeypatch)
    old = time.time() - sextant.ORPHAN_GRACE_S - 5
    hass.data.setdefault(sextant.DOMAIN, {})["orphan_since"] = {"old_irk": old, "vacuum_rocky": old}
    hass.data["sextant_prune_candidate"] = frozenset({"phone"})   # so the prune would act on that set at once
    everything = {"phone", "old_irk", "vacuum_rocky"}
    with monkeypatch.context() as failing:
        failing.setitem(sextant._engine.hooks["things"], "vacuums", _broken)
        cycle()
    assert _kept(hass) == (everything, everything)
    cycle()
    assert _kept(hass) == ({"phone", "vacuum_rocky"}, {"phone", "vacuum_rocky"})


def test_a_failed_thing_source_moves_no_settings(tmp_path, monkeypatch):
    # The tracked device "new" was once called what the robot is called now: with the robot
    # unknown, its settings would read as that old name's, to be carried over.
    hass, cycle = _cycle_house(tmp_path, monkeypatch, tracked=("phone", "new"))
    layout = st.get_layout_for_edit(hass)
    layout["thing_ids"] = {"vacuum_rocky": "irk_1"}
    run(st.save_layout(hass, layout))
    monkeypatch.setattr(bermuda_source, "async_get_tracked_unique_ids", lambda h, d=None: {"new": "irk_1"})
    with monkeypatch.context() as failing:
        failing.setitem(sextant._engine.hooks["things"], "vacuums", _broken)
        cycle()
    assert st.get_layout(hass)["thing_names"]["vacuum_rocky"] == "Rocky"
    cycle()
    assert st.get_layout(hass)["thing_names"]["vacuum_rocky"] == "Rocky"


def test_a_source_that_fails_only_before_the_carry_does_not_let_the_sweep_past_it(tmp_path, monkeypatch):
    hass, cycle = _cycle_house(tmp_path, monkeypatch, tracked=("phone", "new_irk"))
    layout = st.get_layout_for_edit(hass)
    layout["thing_ids"] = {"old_irk": "irk_1"}
    run(st.save_layout(hass, layout))
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S * 10)
    monkeypatch.setattr(bermuda_source, "async_get_tracked_unique_ids", lambda h, d=None: {"new_irk": "irk_1"})
    things, asked = sextant._engine.hooks["things"], []
    works = things["vacuums"]

    def fails_first(layout):
        asked.append(1)
        return _broken(layout) if len(asked) == 1 else works(layout)
    monkeypatch.setitem(things, "vacuums", fails_first)
    cycle()
    assert st.get_layout(hass)["thing_owners"]["old_irk"] == "person.alex"
    cycle()
    owners = st.get_layout(hass)["thing_owners"]
    assert owners.get("new_irk") == "person.alex" and "old_irk" not in owners


def test_a_robot_not_lined_up_keeps_its_settings_and_gets_no_sensors(tmp_path, monkeypatch):
    hass, cycle = _cycle_house(tmp_path, monkeypatch, fit=None)
    _stamp(hass, "vacuum_rocky", sextant.ORPHAN_GRACE_S * 10)
    cycle()
    cycle()   # the prune acts on a set it has seen twice
    assert _kept(hass) == ({"phone", "old_irk", "vacuum_rocky"}, {"phone"})
    assert "vacuum_rocky" in sextant._last_seen


def test_a_robot_added_while_the_carry_waits_keeps_its_settings(tmp_path, monkeypatch):
    hass, cycle = _cycle_house(tmp_path, monkeypatch)
    layout = st.get_layout_for_edit(hass)
    robots = layout.pop("robots")
    run(st.save_layout(hass, layout))
    _stamp(hass, "vacuum_rocky", sextant.ORPHAN_GRACE_S * 10)
    monkeypatch.setattr(bermuda_source, "async_get_tracked_unique_ids", lambda h, d=None: {"phone": "irk_1"})

    async def carry(h, *_args):
        await st.save_layout(h, {**st.get_layout_for_edit(h), "robots": robots})
    monkeypatch.setattr(sextant, "carry_renamed_thing_settings", carry)
    cycle()
    assert st.get_layout(hass)["robots"] == robots
    assert "vacuum_rocky" in _kept(hass)[0] and "vacuum_rocky" in sextant._last_seen


def test_a_thing_source_that_fails_while_the_carry_waits_sweeps_nothing(tmp_path, monkeypatch):
    hass, cycle = _cycle_house(tmp_path, monkeypatch)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S * 10)
    monkeypatch.setattr(bermuda_source, "async_get_tracked_unique_ids", lambda h, d=None: {"phone": "irk_1"})

    async def carry(*_args):
        monkeypatch.setitem(sextant._engine.hooks["things"], "vacuums", _broken)
    monkeypatch.setattr(sextant, "carry_renamed_thing_settings", carry)
    cycle()
    assert _kept(hass)[0] == {"phone", "old_irk", "vacuum_rocky"}


def test_a_robot_not_lined_up_does_not_make_bermudas_empty_answer_count(tmp_path, monkeypatch):
    # As test_an_empty_tracked_set_sweeps_nothing, with the robot the caller adds.
    hass, cycle = _cycle_house(tmp_path, monkeypatch, tracked=(), fit=None)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S * 10)
    cycle()
    assert _kept(hass)[0] == {"phone", "old_irk", "vacuum_rocky"}


def test_the_learned_range_scale_goes_with_the_ghost(tmp_path, monkeypatch):
    hass = _hass(tmp_path, monkeypatch)
    monkeypatch.setitem(sextant._range_scale, "old_irk", 0.8)
    saved = []

    async def _save(h, snap):
        saved.append(snap)
    monkeypatch.setattr(sextant, "save_fp_gains", _save)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S + 5)
    assert run(sextant.sweep_untracked_things(hass, {"phone"})) == ["old_irk"]
    assert "old_irk" not in sextant._range_scale
    assert saved and "old_irk" not in saved[-1]["range_scale"]


def test_a_thing_back_during_a_hold_still_gets_a_fresh_grace(tmp_path, monkeypatch):
    hass = _hass(tmp_path, monkeypatch)
    _stamp(hass, "old_irk", sextant.ORPHAN_GRACE_S * 10)
    monkeypatch.setattr(bermuda_source, "async_get_findmy_accessories", lambda h: [{"address": "findmy_AB"}])
    assert run(sextant.sweep_untracked_things(hass, {"old_irk", "phone"})) == []
    assert "old_irk" not in hass.data[sextant.DOMAIN]["orphan_since"]
