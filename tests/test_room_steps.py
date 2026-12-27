"""The room election's named steps, and the door rules their order keeps."""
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


def _elect(state, t, x, entity="x", kind=None, **given):
    """The room published for a thing whose fix is at ``x``, with no smoothing, lock or warm-up."""
    layout = {"thing_classes": {entity: kind} if kind else {},
              "tuning": {"zone_lock_warmup_secs": 0.0, "zone_prob_smoothing": 0.0, "stationary_secs": 99999.0}}
    instant = "Kitchen" if x < 100 else "Hall" if x < 400 else "Office"
    return sextant._elect_zone(state, entity, "F", instant, Point(x, 50), None, _rooms(), 100.0, layout, now=float(t), **given)[0]


def test_the_room_steps_and_their_order():
    assert [step.__name__ for step in sextant.ROOM_STEPS] == [
        "_room_evidence", "_room_shut_in_ends", "_room_pet_out", "_room_phone_out", "_room_shut_in",
        "_room_barred", "_room_let_in", "_room_best", "_room_first_pick", "_room_rest"]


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
