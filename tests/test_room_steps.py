"""The room election's named steps, and the door rules their order keeps."""
from copy import deepcopy

import numpy as np
import pytest
import sextant
from sextant import engine_state
from shapely.geometry import Point, Polygon

HALL, OFFICE = 250, 450   # a point's x (px) in the middle of each room


def _rooms():
    box = lambda a, b: Polygon([(a, 0), (b, 0), (b, 100), (a, 100)])
    return [("Kitchen", box(0, 100), 5.0, False), ("Hall", box(100, 400), 5.0, False), ("Office", box(400, 500), 5.0, False)]


@pytest.fixture
def state():
    return engine_state.EngineState()


def _elect(state, t, x, entity="x", kind=None, tuning=None, kf=None, **given):
    """The room published for a thing whose fix is at ``x``, with no smoothing or warm-up, and 600 s to a lock, unless ``tuning`` says so."""
    layout = {"thing_classes": {entity: kind} if kind else {},
              "tuning": {"zone_lock_warmup_secs": 0.0, "zone_prob_smoothing": 0.0, "stationary_secs": 600.0, **(tuning or {})}}
    instant = "Kitchen" if x < 100 else "Hall" if x < 400 else "Office"
    return sextant._elect_zone(state, entity, "F", instant, Point(x, 50), kf, _rooms(), 100.0, layout, now=float(t), **given)[0]


def test_the_room_steps_and_their_order():
    assert [step.__name__ for step in sextant.ROOM_STEPS] == [
        "_room_evidence", "_room_shut_in_ends", "_room_pet_out", "_room_phone_out", "_room_shut_in",
        "_room_barred", "_room_let_in", "_room_best", "_room_first_pick", "_room_put_down",
        "_room_anchor", "_room_clear", "_room_agree", "_room_habits", "_room_still", "_room_lock", "_room_parked",
        "_room_unlock", "_room_challenge"]


def test_a_pet_let_out_is_not_shut_in_again_the_same_cycle(state):
    """Its door is still shut on the cycle that lets it out, and it was still published inside until then."""
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    state.tag_activity["x"] = "shake"
    _elect(state, 0, HALL, kind="cat")
    t = 10
    _elect(state, t, HALL, kind="cat", **shut)
    assert state.shut_in["x"] == ("F", "Hall", 5.0)
    while "x" in state.shut_in and t < 1000:
        t += 10
        # Back inside for a cycle now and then, so no lead lasts door_leave_secs.
        got = _elect(state, t, HALL if t % 250 == 0 else OFFICE, kind="cat", **shut)
    assert 600 <= t < 1000 and got == "Office"
    assert "x" not in state.shut_in and state.let_out["x"] == ("F", "Hall", 5.0)
    _elect(state, t + 10, HALL, kind="cat", **shut)
    assert "x" not in state.shut_in   # nor by the same shutting later


def test_a_door_that_opened_and_shut_between_cycles_starts_a_new_shutting(state):
    _elect(state, 0, HALL)
    _elect(state, 10, HALL, closed={"Hall"}, doors_shut={"Hall": 5.0})
    assert state.shut_in["x"] == ("F", "Hall", 5.0)
    state.away_since["x"] = 10.0
    state.door_out["x"] = (state.shut_in["x"], 10.0, [])   # what was seen of the first shutting
    assert _elect(state, 20, HALL, closed={"Hall"}, doors_shut={"Hall": 15.0}) == "Hall"
    assert state.shut_in["x"] == ("F", "Hall", 15.0)
    assert "x" not in state.door_out and "x" not in state.away_since


def test_a_phone_with_no_room_yet_is_let_in_before_the_first_pick(state):
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    got = [_elect(state, t, HALL, kind="phone", new_floor=t == 10, **shut) for t in range(10, 620, 10)]
    assert got == ["unknown"] * 60 + ["Hall"]   # door_let_in_secs (600 s) after the first


def test_the_room_it_is_shut_in_is_never_barred_to_it(state):
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    _elect(state, 0, HALL)
    assert {_elect(state, t, HALL, **shut) for t in range(10, 100, 10)} == {"Hall"}
    # Out on a long clear lead (door_leave_secs), then back: its own room still takes it.
    assert [_elect(state, t, OFFICE, **shut) for t in (100, 390, 400)] == ["Hall", "Hall", "Office"]
    assert [_elect(state, t, HALL, **shut) for t in (410, 420, 430, 440)][-1] == "Hall"
    assert "x" not in state.held_out


def test_a_room_it_was_held_out_of_is_barred_without_the_entry_grace(state):
    _elect(state, 0, OFFICE)
    for t in range(10, 140, 10):   # read inside, held at its shut door
        assert _elect(state, t, HALL, closed={"Hall"}, doors_shut={"Hall": 5.0}) == "Office"
    # Opened and shut again: in the entry grace the caller does not call it closed.
    assert {_elect(state, t, HALL, closed=set(), doors_shut={"Hall": 135.0}) for t in range(140, 300, 10)} == {"Office"}


def test_the_cycle_that_lets_a_phone_in_does_not_count_as_held_out(state):
    """Being let in is decided before the best room is noted as one it is kept out of."""
    shut = {"closed": {"Hall"}, "doors_shut": {"Hall": 5.0}}
    _elect(state, 0, OFFICE, kind="phone")
    got = [_elect(state, t, HALL, kind="phone", **shut) for t in range(10, 620, 10)]
    assert got == ["Office"] * 60 + ["Hall"]
    assert state.held_out["x"] == ["F", "Hall", 10.0, 600.0]   # not 610, when it was let in


# Rooms 1 m wide leave 0.5 m of inset; no smoothed lead switches within these tests.
CLEAR = {"zone_clear_inset_m": 0.3, "zone_switch_secs": 600.0}


def _put_down(state, t, x, **given):
    """A put-down thing's cycle: not moving (the filter's speed is 0), locked after 30 s, its share smoothed."""
    kf = {"floor": "F", "P": np.diag([1.0] * 4), "x": np.array([x, 50.0, 0.0, 0.0])}
    return _elect(state, t, x, kf=kf, parks=True, tuning={**CLEAR, "stationary_secs": 30.0, "zone_prob_smoothing": 0.9}, **given)


def test_a_thing_locked_this_cycle_is_not_parked_until_the_next(state):
    for t in (10, 20, 30):
        _put_down(state, t, OFFICE)
    st = state.zone_state["x"]
    assert not st["locked"]
    # 1.5 m out of the Office, whose smoothed share still leads: it locks, and only the unlock path sets away_since.
    assert _put_down(state, 40, HALL) == "Office"
    assert st["locked"] and st["away_since"] == 40.0
    # Parked from the next cycle on: the unlock path would have cleared it back inside.
    assert _put_down(state, 50, OFFICE) == "Office"
    assert st["locked"] and st["away_since"] == 40.0


def test_a_tags_own_motion_unparks_before_the_clear_move_is_read(state):
    for t in (10, 20, 30, 40):
        _put_down(state, t, OFFICE)
    st = state.zone_state["x"]
    assert st["locked"]
    _put_down(state, 50, HALL)
    assert st["locked"] and st["clear"] is None   # parked: no clear-move shortcut
    _put_down(state, 60, HALL, slot="shake")
    assert not st["locked"] and st["clear"] == ("Hall", 60.0)
    assert st["park"] is None and st["park_away"] is None


def test_an_anchor_wins_over_a_clear_fix_in_another_room(state):
    got = {}
    for entity, anchor in (("clear", None), ("both", Point(HALL, 50))):
        assert _elect(state, 0, 50, entity=entity, tuning=CLEAR) == "Kitchen"
        assert _elect(state, 10, OFFICE, entity=entity, tuning=CLEAR) == "Kitchen"
        got[entity] = _elect(state, 20, OFFICE, entity=entity, tuning=CLEAR, anchor_point=anchor)
    assert got == {"clear": "Office", "both": "Hall"}


def test_the_room_left_by_an_anchor_learns_nothing(state):
    for t in (0, 10, 20):
        _elect(state, t, HALL)
    assert state.habits_step["x"][0] == 20.0   # the Hall, sure of itself, learns
    learned = deepcopy(state.habits["x"])
    assert _elect(state, 30, HALL, anchor_point=Point(OFFICE, 50)) == "Office"
    assert state.habits_step["x"][0] == 20.0 and state.habits_last["x"] == 30.0
    assert state.habits["x"] == learned


@pytest.mark.parametrize("rule, given", [("zone_clear_secs", {}), ("zone_agree_secs", {"near_point": Point(OFFICE, 50)})])
def test_the_room_left_by_a_clear_or_agreed_move_learns_nothing(state, rule, given):
    """Its smoothed share still says the Hall, for sure, on the cycle that moves it."""
    tuning = {**CLEAR, "zone_prob_smoothing": 0.95, "zone_clear_secs": 0.0, "zone_agree_secs": 0.0, rule: 10.0}
    for t, x in ((0, HALL), (10, HALL), (20, OFFICE)):
        assert _elect(state, t, x, tuning=tuning, **given) == "Hall"
    assert state.habits_step["x"][0] == 20.0
    learned = deepcopy(state.habits["x"])
    assert _elect(state, 30, OFFICE, tuning=tuning, **given) == "Office"
    assert state.habits_step["x"][0] == 20.0 and state.habits_last["x"] == 30.0
    assert state.habits["x"] == learned


def test_a_shake_on_the_cycle_of_the_first_pick_does_not_restart_the_still_clock(state):
    _put_down(state, 10, OFFICE, slot="shake")
    for t in (20, 30):
        _put_down(state, t, OFFICE)
    assert not state.zone_state["x"]["locked"]
    _put_down(state, 40, OFFICE)
    assert state.zone_state["x"]["locked"]   # 30 s after the first pick
