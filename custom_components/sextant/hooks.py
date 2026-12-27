"""What the groups of rules in this package attach to an engine (EngineState.hooks), and how the core asks them.

For code inside this repository only: a hook may be handed the layout, which holds the Bermuda device ids."""
import asyncio
from collections.abc import Callable, Mapping

from . import api

KINDS = ("things",)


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
