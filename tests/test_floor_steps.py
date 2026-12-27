"""The floor election's named steps, and the runner both elections use."""
import pytest

from conftest import make_hass

import sextant
from sextant import engine_state

LAYOUT = {"floor": [{"name": name, "scale": 100.0, "receivers": [], "zones": []} for name in ("F", "Up")]}


@pytest.fixture
def clock(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(sextant.time, "time", lambda: clock["t"])
    return clock


def _elect(state, incumbent, replay_in=None, **scores):
    """One floor election for "x", each floor solved with the fit it is given: (the answer, the case)."""
    solved = {f: {"fix": (100.0, 100.0), "conf": conf} for f, conf in scores.items()}
    candidates = [{"name": f, "nearest_m": 3.0} for f in scores]
    case = sextant._FloorCase(state, make_hass(), "x", LAYOUT, candidates, solved, {}, replay_in, incumbent)
    return sextant._run_steps(sextant.FLOOR_STEPS, case), case


def _shut_in(at):
    """A thing on F, in the Kitchen, whose door was seen shutting at ``at``."""
    state = engine_state.EngineState()
    state.last_floor["x"] = "F"
    state.floor_probability["x"] = {"F": 0.6, "Up": 0.4}
    state.zone_state["x"] = {"floor": "F", "zone": "Kitchen"}
    state.shut_in["x"] = ("F", "Kitchen", at)
    return state


def test_steps_run_in_order_until_one_answers():
    ran = []
    steps = (lambda c: ran.append(1), lambda c: ran.append(2) or (None,), lambda c: ran.append(3))
    assert sextant._run_steps(steps, None) == (None,)
    assert ran == [1, 2]


def test_releasing_a_shut_in_thing_remembers_that_shutting():
    state, shutting = engine_state.EngineState(), ("F", "Kitchen", 100.0)
    state.shut_in["x"] = shutting
    sextant._release_shut_in(state, "x")
    assert "x" not in state.shut_in
    assert state.let_out["x"] == shutting


def test_the_floor_steps_and_their_order():
    assert [s.__name__ for s in sextant.FLOOR_STEPS] == [
        "_floor_gone", "_floor_dark", "_floor_scores", "_floor_report", "_floor_odds", "_floor_door", "_floor_holds", "_floor_pick",
        "_floor_landed"]


def test_a_dark_floor_freezes_everything_until_the_grace_ends(clock):
    state = engine_state.EngineState()
    state.last_floor["x"] = "F"
    state.floor_probability["x"] = {"F": 0.9, "Up": 0.1}
    state.behind_since["x"] = ("F", 990.0)
    for t in (1000.0, 1000.0 + sextant.FLOOR_DARK_GRACE_S - 1):
        clock["t"] = t
        assert _elect(state, "F", Up=0.8)[0] == (None,)
        assert state.floor_probability["x"] == {"F": 0.9, "Up": 0.1} and state.last_floor["x"] == "F"
        assert "x" not in state.behind_since, "a blind cycle breaks the lead that lets a thing out"
    clock["t"] = 1000.0 + sextant.FLOOR_DARK_GRACE_S
    assert _elect(state, "F", Up=0.8)[0] == ("Up",)
    assert state.last_floor["x"] == "Up" and "x" not in state.floor_dark_cycles


def test_a_renamed_floor_is_not_held_dark(clock):
    state = engine_state.EngineState()
    state.last_floor["x"] = "Old"
    state.floor_probability["x"] = {"Old": 1.0}
    state.floor_challenge["x"] = {"floor": "F", "since": 900.0}
    state.floor_since["x"] = 900.0
    answer, case = _elect(state, "Old", F=0.8)
    assert answer == ("F",) and case.came_from is None
    assert state.floor_probability["x"] == {"F": 1.0} and state.floor_since["x"] == 1000.0
    assert "x" not in state.floor_challenge and "x" not in state.floor_arrived, "a rename is no arrival"


def test_a_thing_let_out_as_the_door_shut_is_not_held_by_that_door(clock):
    state = _shut_in(at=1000.0)
    clock["t"] = 1005.0   # another floor starts to lead
    assert _elect(state, "F", F=0.4, Up=0.5)[1].shut_in is True
    clock["t"] = 1005.0 + sextant.DOOR_OUT_LEAD_S - 1
    assert _elect(state, "F", F=0.4, Up=0.5)[1].shut_in is True
    clock["t"] = 1005.0 + sextant.DOOR_OUT_LEAD_S
    assert _elect(state, "F", F=0.4, Up=0.5)[1].shut_in is False
    assert "x" not in state.shut_in and state.let_out["x"] == ("F", "Kitchen", 1000.0)


def test_the_log_holds_the_odds_from_before_this_cycle(clock):
    state, replay_in = engine_state.EngineState(), {}
    state.last_floor["x"] = "F"
    state.floor_probability["x"] = {"F": 0.7, "Up": 0.3}
    state.floor_probability_at["x"] = 990.0
    _elect(state, "F", replay_in, F=0.5, Up=0.5)
    assert replay_in["el"]["p"] == {"F": 0.7, "Up": 0.3} and replay_in["el"]["pa"] == 990.0
    assert state.floor_probability["x"] != {"F": 0.7, "Up": 0.3}


def test_a_door_hold_leaves_the_companion_and_collar_unasked(clock, monkeypatch):
    def asked(*args):
        raise AssertionError("asked behind a shut door")

    monkeypatch.setattr(sextant, "_companion_holds_floor", asked)
    monkeypatch.setattr(sextant, "_collar_holds_floor", asked)
    replay_in = {}
    assert _elect(_shut_in(at=900.0), "F", replay_in, F=0.5, Up=0.4)[0] == ("F",)
    assert replay_in["el"]["door"] is True
    assert replay_in["el"]["comp"] is False and replay_in["el"]["collar"] is False


@pytest.mark.parametrize("came_from", ["F", None])
def test_a_new_floor_drops_the_old_floors_spot_and_a_first_one_is_no_arrival(clock, came_from):
    state = engine_state.EngineState()
    of_a_floor = (state.zone_state, state.kf_position_state, state.subzone_state, state.anchor_state)
    for table in of_a_floor:
        table["x"] = {"floor": "F"}
    if came_from is not None:   # Up has led it for long enough
        state.last_floor["x"] = came_from
        state.floor_probability["x"] = {"F": 0.1, "Up": 0.9}
        state.floor_challenge["x"] = {"floor": "Up", "since": 0.0, "led": 0.0}
    answer, case = _elect(state, came_from, F=0.1, Up=0.9)
    assert answer == ("Up",) and case.came_from == came_from
    assert not any("x" in table for table in of_a_floor)
    assert state.last_floor["x"] == "Up" and state.floor_since["x"] == 1000.0
    assert state.floor_arrived == ({} if came_from is None else {"x": 1000.0})
