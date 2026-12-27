"""What the groups attach to the engine (hooks.py), and what the core makes of their answers."""
import asyncio
import logging

import pytest

from sextant import api, hooks


@pytest.fixture(autouse=True)
def _nothing_failing(monkeypatch):
    monkeypatch.setattr(api, "_failing", set())


def _raise(error):
    raise error


def _hooks(kind="things", **functions):
    made = hooks.new()
    for owner, function in functions.items():
        hooks.add(made, kind, owner, function)
    return made


def test_an_unknown_kind_or_a_second_registration_of_an_owner_is_refused():
    made = _hooks(a=lambda layout: {"first": True})
    with pytest.raises(ValueError):
        hooks.add(made, "nothing", "a", dict)
    with pytest.raises(ValueError):
        hooks.add(made, "things", "a", lambda layout: {"second": True})
    assert list(made) == list(hooks.KINDS)
    assert hooks.things(made, {}) == {"first": True}


def test_things_are_the_union_of_the_sources():
    made = _hooks(a=lambda layout: {layout["name"]: True, "y": False}, b=lambda layout: {"z": True})
    assert hooks.things(made, {"name": "x"}) == {"x": True, "y": False, "z": True}


def test_a_thing_any_source_calls_placeable_is_placeable():
    yes, no = (lambda layout: {"x": True}), (lambda layout: {"x": False})
    assert hooks.things(_hooks(a=yes, b=no), {}) == hooks.things(_hooks(a=no, b=yes), {}) == {"x": True}


def test_no_source_is_an_empty_answer_not_a_failed_one():
    assert hooks.things(hooks.new(), {}) == {}


@pytest.mark.parametrize("failed", [lambda layout: _raise(RuntimeError()), lambda layout: _raise(asyncio.CancelledError()), lambda layout: None,
                                    lambda layout: [], lambda layout: {"y": None}, lambda layout: {"y": 1}, lambda layout: {"": True},
                                    lambda layout: {None: True}],
                         ids=["raises", "cancelled", "none", "list", "value none", "value int", "key empty", "key none"])
def test_one_failed_source_makes_the_answer_none(failed):
    works = lambda layout: {"x": True}  # noqa: E731
    assert hooks.things(_hooks(a=failed, b=works), {}) is None
    assert hooks.things(_hooks(a=works, b=failed), {}) is None


def test_a_failing_hook_is_warned_about_once_and_never_quoted(caplog):
    fails = [True]
    made = _hooks(a=lambda layout: _raise(RuntimeError("the secret")) if fails[0] else {})
    caplog.set_level(logging.WARNING)
    assert [hooks.things(made, {}) for _ in range(2)] == [None, None]
    assert len(caplog.records) == 1 and "the secret" not in caplog.text
    fails[0] = False
    assert hooks.things(made, {}) == {}
    fails[0] = True
    assert hooks.things(made, {}) is None
    assert len(caplog.records) == 2


FIX = {"cords": (1.0, 2.0), "conf": 0.9, "by": "the radar"}


def test_the_first_adjuster_with_an_answer_wins():
    asked = []
    def answers(name, answer):  # noqa: E306
        return lambda *args: asked.append((name, args)) or answer
    made = _hooks("adjust_fix", a=answers("a", None), b=answers("b", FIX), c=answers("c", {**FIX, "by": "another"}))
    assert hooks.adjusted_fix(made, "x", "F", {"tuning": {}}) == FIX
    assert asked == [(name, ("x", "F", {"tuning": {}})) for name in "ab"]
    assert hooks.adjusted_fix(hooks.new(), "x", "F", {}) is None
    for usable in ({**FIX, "cords": [1.0, 2.0], "conf": 0}, {**FIX, "conf": 1}):
        assert hooks.adjusted_fix(_hooks("adjust_fix", a=lambda *args: usable), "x", "F", {}) == {**usable, "cords": (1.0, 2.0)}
    assert hooks.adjusted_fix(_hooks("adjust_fix", a=lambda *args: None), "x", "F", {}) is None and api._failing == set()


@pytest.mark.parametrize("failed", [
    lambda *args: _raise(RuntimeError()), lambda *args: _raise(asyncio.CancelledError()), lambda *args: (1.0, 2.0), lambda *args: {},
    *(lambda *args, changed=changed: {**FIX, **changed} for changed in (
        {"cords": None}, {"cords": (1.0,)}, {"cords": (1.0, 2.0, 3.0)}, {"cords": (float("nan"), 2.0)}, {"cords": (1.0, float("inf"))},
        {"cords": (True, 2.0)}, {"cords": ("1", 2.0)}, {"cords": (10 ** 400, 2.0)}, {"conf": None}, {"conf": True}, {"conf": float("nan")},
        {"cords": {1.0: 0, 2.0: 0}}, {"cords": {1.0, 2.0}}, {"cords": b"ab"}, {"conf": -0.1}, {"conf": 1.1},
        {"by": None}, {"by": ""}, {"by": 7}))])
def test_an_adjuster_that_fails_or_answers_no_usable_fix_changes_nothing(failed):
    assert hooks.adjusted_fix(_hooks("adjust_fix", a=failed), "x", "F", {}) is None
    assert api._failing == {("adjust_fix", "a")}
    assert hooks.adjusted_fix(_hooks("adjust_fix", a=failed, b=lambda *args: FIX), "x", "F", {}) == FIX, "and the next is asked"


@pytest.mark.parametrize("kind", ["forget", "floor_moved"])
@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
def test_every_owner_is_told_to_forget_though_one_fails(kind, error):
    told, fails = [], [True]
    made = _hooks(kind, a=lambda what: _raise(error()) if fails[0] else told.append(("a", what)), b=lambda what: told.append(("b", what)))
    tell = getattr(hooks, kind)
    assert tell(made, "x") is None
    assert told == [("b", "x")] and api._failing == {(kind, "a")}
    fails[0] = False
    tell(made, "y")
    assert told[1:] == [("a", "y"), ("b", "y")] and api._failing == set()
