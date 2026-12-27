"""The floor election's named steps, and the runner both elections use."""
import sextant
from sextant import engine_state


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
