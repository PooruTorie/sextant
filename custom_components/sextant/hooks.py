"""What the groups of rules in this package attach to an engine (EngineState.hooks), and how the core asks them.

For code inside this repository only: a hook may be handed the layout, which holds the Bermuda device ids."""
import asyncio
import math
from collections.abc import Callable, Mapping

from . import api

KINDS = ("things", "adjust_fix", "forget", "floor_moved")


def new() -> dict[str, dict[str, Callable]]:
    """{kind: {owner: function}}, nothing attached."""
    return {kind: {} for kind in KINDS}


def add(hooks: dict, kind: str, owner: str, function: Callable) -> None:
    if kind not in KINDS or owner in hooks[kind]:
        raise ValueError(f"no such hook, or {owner} has it already: {kind}")
    hooks[kind][owner] = function


def things(hooks: dict, layout) -> dict[str, bool] | None:
    """Every thing the groups place themselves, and whether it may have sensors now.

    None when a source failed: its things are then unknown, not gone, and nothing may be deleted on this answer."""
    found, failed = {}, False
    for owner, function in hooks["things"].items():
        key = ("things", owner)
        try:
            own = function(layout)
            if not isinstance(own, Mapping) or not all(
                    isinstance(thing, str) and thing and isinstance(placeable, bool) for thing, placeable in own.items()):
                raise TypeError("not a mapping of names to bools")
            for thing, placeable in own.items():
                found[thing] = found.get(thing, False) or placeable
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            api._say_failed(key, function, "source of things")
            failed = True
    return None if failed else found


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def adjusted_fix(hooks: dict, entity: str, floor: str, layout) -> dict | None:
    """Where a group places a thing instead of its own fix: {"cords": (x, y), "conf", "by": who says so}, or None.

    The first answer wins, in the order attached; one that fails, or answers no usable point, is as if it had none."""
    for owner, function in hooks["adjust_fix"].items():
        key = ("adjust_fix", owner)
        try:
            answer = function(entity, floor, layout)
            if answer is not None:
                cords, conf, by = answer["cords"], answer["conf"], answer["by"]
                if not isinstance(cords, (tuple, list)):
                    raise TypeError("cords is no tuple or list")
                x, y = cords
                if not (_number(x) and _number(y) and _number(conf) and 0 <= conf <= 1 and isinstance(by, str) and by):
                    raise TypeError("not a finite point, a confidence from 0 to 1 and a name")
                answer = {"cords": (x, y), "conf": conf, "by": by}
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            api._say_failed(key, function, "fix adjuster")
            continue
        if answer is not None:
            return answer
    return None


def _tell(hooks: dict, kind: str, what: str) -> None:
    """Call every function of a kind, also after one that fails."""
    for owner, function in hooks[kind].items():
        key = (kind, owner)
        try:
            function(what)
            api._failing.discard(key)
        except (Exception, asyncio.CancelledError):  # noqa: BLE001 - as in api.run_after_cycle
            api._say_failed(key, function, f"{kind} hook")


def forget(hooks: dict, entity: str) -> None:
    """A thing is forgotten on purpose: its last sighting goes too."""
    _tell(hooks, "forget", entity)


def floor_moved(hooks: dict, floor: str) -> None:
    """A floor has a new plan frame: what was held in the old one is no use. Called under the frame lock."""
    _tell(hooks, "floor_moved", floor)
