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


def _hooks(**sources):
    made = hooks.new()
    for owner, function in sources.items():
        hooks.add(made, "things", owner, function)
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
