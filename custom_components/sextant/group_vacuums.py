"""The robot vacuums' part of the engine: asking each where it is, and handing that to the core to publish.

The core is reached as _core().name at the moment of use: it rebinds some of its names."""
import asyncio
import logging
import time
from datetime import timedelta
from importlib import import_module

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from shapely.geometry import Point

from . import ecovacs as ecovacs_mod
from . import hooks as hooks_mod
from . import robots as robots_mod
from . import world
from .storage import LAYOUT_LOCK, get_layout, get_layout_for_edit, get_layout_version, save_layout

_LOGGER = logging.getLogger(__name__)


def _core():
    """The integration module (sextant/__init__), imported lazily: it imports us."""
    return import_module(__package__)


# --- Robot vacuums (robots.py) ------------------------------------------------
#
# A robot is configured per vacuum entity in the layout's "robots" map:
# {"floor", "fit" (robots.fit, with the transform), "dock_map" (the dock in
# the robot's map, millimetres), "dock_plan" (where the user marked it)}. It
# is published as a thing of its own, vacuum.rocky -> "vacuum_rocky", with
# the same sensors and Live row as any other; its position is not solved but
# asked of the robot, and put through the fitted transform.

# The vacuum states in which a robot is somewhere other than its dock.
ROBOT_OUT_STATES = frozenset({"cleaning", "returning", "paused", "idle", "error"})
# vacuum entity -> {"inflight", "last_poll", "map" (x, y) mm, "at", "fails" (in a row),
# "reads_ok", "reads_failed" (since start), "last_error"}
_robot_state = {}
_robot_rows_pushed = []   # the robot rows as the timer last saw them
_robot_tick_busy = []   # the running robot pass's task, if any: a slow one is not stacked on, and unload cancels it


def _new_robot_state():
    return {"inflight": False, "last_poll": 0.0, "map": None, "at": None, "fails": 0,
            "reads_ok": 0, "reads_failed": 0, "last_error": None,
            # How much of the robot's reported path has been drawn already, and
            # when: the path is the whole task so far, so a poll that reads it
            # again only draws what is new (see _record_robot_path). trail_frame
            # is the frame trail_d was built in, so a realignment can redraw it.
            "path_n": 0, "path_at": None, "trail_frame": None}


def robot_thing(vacuum_entity_id):
    """The thing a robot is published as: vacuum.rocky -> vacuum_rocky."""
    return str(vacuum_entity_id).replace(".", "_")


def _robots(layout):
    robots = layout.get("robots") if isinstance(layout, dict) else None
    return robots if isinstance(robots, dict) else {}


def robot_vacuums(layout):
    """(thing, vacuum entity id) of every robot that has been lined up with a floor."""
    return [(robot_thing(v), v) for v, cfg in _robots(layout).items()
            if isinstance(cfg, dict) and (cfg.get("fit") or {}).get("transform") and cfg.get("floor")]


def robot_things(layout):
    """The things of every robot that has been lined up with a floor."""
    return [t for t, _v in robot_vacuums(layout)]


def _vacuum_things(layout):
    """Every robot's thing, and whether it is lined up with a floor (hooks.things)."""
    lined_up = set(robot_things(layout))
    return {thing: thing in lined_up for thing in map(robot_thing, _robots(layout))}


@world.reads("registry.robot_map")
def _robot_map_select(hass, vac):
    """The Roborock integration's "selected map" select on this vacuum's device, or None."""
    reg = er.async_get(hass)
    device_id = getattr(reg.async_get(vac), "device_id", None)
    for e in er.async_entries_for_device(reg, device_id) if device_id else ():
        if (e.platform == "roborock" and e.entity_id.startswith("select.")
                and str(e.unique_id or "").startswith("selected_map_")):
            return e.entity_id
    return None


def _robot_other_map(hass, vac, cfg):
    """The map a Roborock has selected when it is not the one it was lined up
    on (robots.other_map), else None. Read from the Roborock integration's
    "selected map" select on the vacuum's device; a robot without one is
    placed as before."""
    try:
        select = _robot_map_select(hass, vac)
        st = world.state(hass, select) if select else None
        return robots_mod.other_map(cfg, st.state, st.attributes.get("options")) if st is not None else None
    except Exception as e:  # noqa: BLE001 - not knowing the map must never stop the placing
        _LOGGER.debug("Robot %s: selected map not read: %s", vac, e)
        return None


async def _robot_cycle(hass, layout):
    """Place every lined-up robot: at its dock while docked, else where it last
    said it was, asking again every robot_poll_secs (in the background, so a
    slow map fetch never holds up the cycle)."""
    if not isinstance(layout, dict):
        return
    now = time.time()
    for vac, cfg in _robots(layout).items():
        if isinstance(cfg, dict) and cfg.get("provider") == "ecovacs" and cfg.get("floor"):
            # Before the fit check: a robot saved without a fit realigns here.
            await _ecovacs_robot_cycle(hass, layout, vac, cfg)
            continue
        if not isinstance(cfg, dict) or not (cfg.get("fit") or {}).get("transform") or not cfg.get("floor"):
            continue
        st = world.state(hass, vac)
        vac_state = st.state if st is not None else None
        rs = _robot_state.setdefault(vac, _new_robot_state())
        rs["other_map"] = _robot_other_map(hass, vac, cfg)
        if rs["other_map"]:
            # Its millimetres, and its dock, are another floor's now: nothing
            # is placed, what was read before is not shown again on return, and
            # the row it had goes now instead of at the position timeout.
            rs.update(map=None, at=None)
            await _core().drop_thing(hass, robot_thing(vac))
            continue
        if vac_state == "docked" and cfg.get("dock_map"):
            await _publish_robot(hass, layout, vac, cfg, cfg["dock_map"], now, vac_state)
            continue
        if vac_state not in ROBOT_OUT_STATES:
            continue  # unavailable or unknown: publish nothing, and it goes quiet
        if not rs["inflight"] and now - rs["last_poll"] >= _core()._tuning(layout, "robot_poll_secs"):
            rs["inflight"], rs["last_poll"] = True, now
            rs["task"] = hass.async_create_background_task(_robot_poll(hass, vac), f"sextant robot poll {vac}")
        # A fix older than the position timeout is not published again as fresh.
        if rs["map"] is not None and rs["at"] is not None and now - rs["at"] <= _core()._robot_timeout(layout):
            await _publish_robot(hass, layout, vac, cfg, rs["map"], rs["at"], vac_state)


@world.tick("robot")
async def _robot_once(hass):
    """One pass of the robot tick."""
    await _robot_cycle(hass, get_layout(hass))


async def _ecovacs_robot_cycle(hass, layout, vac, cfg):
    """Align from geometry and publish the latest live Ecovacs position."""
    source = world.state(hass, cfg.get("map_entity"))
    if source is None or source.state in ("unknown", "unavailable"):
        return False
    data = ecovacs_mod.geometry(source.attributes)
    if data is None:
        return False
    charger = data["positions"].get("charger")
    map_changed = (
        cfg.get("map_id") != data["map_id"]
        or cfg.get("map_rotation") != data["rotation"]
        or cfg.get("dock_map") != (list(charger) if charger else None)
    )
    if map_changed or cfg.get("map_rooms") != data["rooms"]:
        async with LAYOUT_LOCK:
            current = get_layout_for_edit(hass)
            if not isinstance(current, dict):
                return False
            current_cfg = (current.get("robots") or {}).get(vac)
            if not isinstance(current_cfg, dict) or current_cfg.get("map_entity") != cfg.get("map_entity"):
                return False
            floor = next((f for f in current.get("floor", [])
                          if f.get("name") == current_cfg.get("floor")), None)
            if floor is None:
                return False
            aligned = ecovacs_mod.alignment(
                data, floor, current_cfg.get("dock_plan"),
                ecovacs_mod.scoped_overrides(current_cfg, data["map_id"]), ecovacs_mod.saved_overrides(current_cfg),
            )
            current_cfg.update(aligned)
            await save_layout(hass, current)
        layout, cfg = current, current_cfg
    if not (cfg.get("fit") or {}).get("transform"):
        return False
    state_obj = world.state(hass, vac)
    state = state_obj.state if state_obj is not None else None
    if state != "docked" and state not in ROBOT_OUT_STATES:
        return False

    rs = _robot_state.setdefault(vac, _new_robot_state())
    rotation, map_id = data["rotation"], data["map_id"]
    position_context_changed = rs.get("map_id") != map_id or rs.get("map_rotation") != rotation
    poll_context_changed = rs.get("poll_map_id") != map_id or rs.get("poll_rotation") != rotation
    if position_context_changed and rs.get("map") is not None:
        rs.update(map=None, map_id=None, map_rotation=None, at=None)

    if state == "docked":
        if not rs.get("was_docked"):
            rs["epoch"] = rs.get("epoch", 0) + 1  # a read begun before docking must not land after it
        rs.update(last_poll=0.0, map=None, map_id=None, map_rotation=None, at=None, was_docked=True)
        dock_map = cfg.get("dock_map")
        if not isinstance(dock_map, (list, tuple)) or len(dock_map) != 2:
            return False
        map_xy = tuple(dock_map)
    else:
        if rs.pop("was_docked", False):
            rs.update(last_poll=0.0, map=None, map_id=None, map_rotation=None, at=None)
            rs["epoch"] = rs.get("epoch", 0) + 1
        now = time.time()
        if (not rs["inflight"]
                and (poll_context_changed
                     or now - rs["last_poll"] >= _core()._tuning(layout, "robot_poll_secs"))):
            rs["inflight"], rs["last_poll"] = True, now
            rs.update(poll_map_id=map_id, poll_rotation=rotation)
            rs["task"] = hass.async_create_background_task(
                _ecovacs_robot_poll(hass, vac, map_id, rotation, rs.get("epoch", 0)),
                f"sextant Ecovacs position poll {vac}",
            )
        if (rs.get("map") is None or rs.get("map_id") != map_id
                or rs.get("map_rotation") != rotation):
            return False
        map_xy = tuple(rs["map"])

    transform = cfg["fit"]["transform"]
    row_exists = any(r.get("ent") == robot_thing(vac) for r in _core().apitricords)
    if rs.get("publishing"):
        return False
    # When the robot was last heard: now at its dock, else when the last read came back.
    # A fix older than the position timeout is not shown again as if it were fresh.
    seen_at = time.time() if state == "docked" else rs.get("at")
    if not isinstance(seen_at, (int, float)) or time.time() - seen_at > _core()._robot_timeout(layout):
        return False
    layout_version = get_layout_version(hass)
    if (rs.get("published_map") == map_xy and rs.get("published_map_id") == map_id
            and rs.get("published_rotation") == rotation
            and rs.get("published_state") == state
            and rs.get("published_transform") == transform
            and rs.get("published_layout") == layout_version
            and rs.get("published_floor") == cfg["floor"] and row_exists):
        # Nothing moved, but the robot is still heard: keep it fresh so presence
        # and the stale-row sweep do not take a parked robot for gone.
        _core().touch_thing(robot_thing(vac), seen_at)
        return False
    thing = robot_thing(vac)
    before = next((r for r in _core().apitricords if r.get("ent") == thing), None)
    before_position = _robot_position_signature(before)
    rs["publishing"] = True
    try:
        await _publish_robot(hass, layout, vac, cfg, map_xy, seen_at, state)
        after = next((r for r in _core().apitricords if r.get("ent") == thing), None)
        rs.update(published_map=map_xy, published_map_id=map_id, published_rotation=rotation,
                  published_state=state, published_transform=transform,
                  published_layout=layout_version, published_floor=cfg["floor"])
        return before_position != _robot_position_signature(after)
    finally:
        rs["publishing"] = False


def _robot_position_signature(row):
    """Fields whose change should push a source-driven robot position update."""
    if row is None:
        return None
    fields = ("cords", "raw", "zone", "sub_zone", "floor", "robot_state")
    return tuple(row.get(key) for key in fields)


def _ecovacs_robots_of(layout, entity_id):
    """(vacuum, its settings) of each Ecovacs robot this entity is the vacuum or the map of."""
    if not isinstance(layout, dict):
        return
    for vac, cfg in _robots(layout).items():
        if isinstance(cfg, dict) and cfg.get("provider") == "ecovacs" and entity_id in (vac, cfg.get("map_entity")):
            yield vac, cfg


async def _ecovacs_source_changed(hass, event):
    # Every state change in the house comes here: only a robot's own is a push.
    entity_id = (event.data or {}).get("entity_id")
    if any(_ecovacs_robots_of(get_layout(hass), entity_id)):
        await _ecovacs_entity_changed(hass, entity_id)


@world.pushes("ecovacs")
async def _ecovacs_entity_changed(hass, entity_id):
    layout = get_layout(hass)
    changed = False
    for vac, cfg in _ecovacs_robots_of(layout, entity_id):
        changed = await _ecovacs_robot_cycle(hass, layout, vac, cfg) or changed
    if changed:
        async_dispatcher_send(hass, _core().SIGNAL_BPS_UPDATE, _core()._push_payload(hass))


# These two answer (position, why it failed) rather than raise, so a failed read is recorded too.
@world.reads("service.ecovacs.raw_get_positions", default=(None, None))
async def _ecovacs_position(hass, vac, map_id, rotation):
    try:
        response = await hass.services.async_call(
            "ecovacs", "raw_get_positions", {"entity_id": vac},
            blocking=True, return_response=True,
        )
        return ecovacs_mod.raw_position(response, vac, map_id, rotation), None
    except Exception as e:  # noqa: BLE001 - the poll handles it
        return None, str(e)


@world.reads("service.roborock.get_vacuum_current_position", default=(None, None))
async def _roborock_position(hass, vac):
    try:
        resp = await hass.services.async_call(
            "roborock", "get_vacuum_current_position", {"entity_id": vac},
            blocking=True, return_response=True,
        )
        return (resp or {}).get(vac) if isinstance(resp, dict) else None, None
    except Exception as e:  # noqa: BLE001 - the poll handles it
        return None, str(e)


async def _ecovacs_robot_poll(hass, vac, map_id, rotation, epoch=0):
    """Fetch one live position through Home Assistant's Ecovacs action."""
    rs = _robot_state.setdefault(vac, _new_robot_state())
    try:
        try:
            position, error = await _ecovacs_position(hass, vac, map_id, rotation)
            if error is not None:
                raise world.OutsideReadError(error)
            if rs.get("epoch", 0) != epoch:
                return  # the robot docked or undocked while this read was out
            if position is None:
                rs["reads_failed"] = rs.get("reads_failed", 0) + 1
                rs["last_error"] = "no valid Deebot position in the action response"
                return
            rs.update(map=position, map_id=map_id, map_rotation=rotation,
                      at=time.time(), fails=0, last_error=None)
            rs["reads_ok"] = rs.get("reads_ok", 0) + 1
        except Exception as e:  # noqa: BLE001 - a failed read keeps the last good fix
            rs["fails"] = rs.get("fails", 0) + 1
            rs["reads_failed"] = rs.get("reads_failed", 0) + 1
            rs["last_error"] = str(e)[:200]
            if rs["fails"] in (1, 10) or rs["fails"] % 100 == 0:
                _LOGGER.info("Ecovacs robot %s: position not read (%d in a row): %s", vac, rs["fails"], e)
            return
        # Publish the read now (inflight still holds off a new poll), not on the next timer pass: a short
        # position_timeout could have expired it by then.
        try:
            layout = get_layout(hass)
            cfg = _robots(layout).get(vac)
            if isinstance(cfg, dict) and cfg.get("provider") == "ecovacs" and await _ecovacs_robot_cycle(hass, layout, vac, cfg):
                async_dispatcher_send(hass, _core().SIGNAL_BPS_UPDATE, _core()._push_payload(hass))
        except Exception as e:  # noqa: BLE001 - the timer retries it
            _LOGGER.debug("Ecovacs robot %s: read not published: %s", vac, e)
    finally:
        rs["inflight"] = False
def _robot_trail_duid(hass, vac):
    """The roborock DUID behind this vacuum entity, when the registries can say.

    The position read names an entity, not a map: two robots on one account
    report coordinates in their OWN map, so equal coordinates do not tell the
    two apart. The integration registers each robot's device with its DUID as
    the identifier, so the entity's device is what names the map this read
    came from. None when nothing can be resolved (no registries, a renamed or
    re-created entity), and the caller then falls back to the position.
    """
    try:
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        row = er.async_get(hass).async_get(vac)
        device_id = getattr(row, "device_id", None) if row is not None else None
        device = dr.async_get(hass).async_get(device_id) if device_id else None
        for domain, identifier in getattr(device, "identifiers", None) or ():
            if domain == "roborock" and identifier and not str(identifier).endswith("_dock"):
                return identifier
    except Exception as e:  # noqa: BLE001 - a trail is optional; placing is not
        _LOGGER.debug("Robot %s: device not resolved, trail matched by position: %s", vac, e)
    return None


def _robot_map_path(hass, vac, at_xy):
    """The trail the Roborock integration has already parsed, in map units.

    The map the position read has just refreshed carries the whole path drawn
    since the task began, so this costs no extra request. The library keeps
    that trail as ``map_data.path.path``, a list of subpaths, so the answer is
    a flat list of (x, y) with a None wherever the robot was not drawing (a
    new segment): the caller breaks the line there instead of joining two
    passes with a straight line. Returns that list or None.
    """
    return _roborock_path((hass, at_xy), vac)


# The position stands beside hass, not in the key: it is the position service's own answer, already recorded.
@world.reads("entries.roborock")
def _roborock_path(asked, vac):
    hass, at_xy = asked
    duid = _robot_trail_duid(hass, vac)
    best = None
    try:
        for entry in hass.config_entries.async_entries("roborock"):
            runtime = entry.runtime_data
            coordinators = (runtime.values() if hasattr(runtime, "values")
                            else list(getattr(runtime, "_coordinators", {}).values()))
            for coordinator in coordinators:
                # Once the entity names its robot, its map is the only one
                # this read can have come from: another robot's trail is not a
                # fallback, it is the wrong trail (and a map that has not drawn
                # anything yet simply means there is no trail to show).
                if duid is not None and getattr(coordinator, "duid", None) != duid:
                    continue
                map_data = getattr(getattr(getattr(coordinator, "properties_api", None), "map_content", None), "map_data", None)
                trail = getattr(map_data, "path", None)
                robot = getattr(map_data, "vacuum_position", None)
                if trail is None or robot is None:
                    continue
                # With the map named above, the distance only guards a stale
                # read; it is the whole match when nothing could be named.
                distance = abs(robot.x - at_xy[0]) + abs(robot.y - at_xy[1])
                if best is None or distance < best[0]:
                    best = (distance, trail)
    except Exception as e:  # noqa: BLE001 - a trail is optional; placing is not
        _LOGGER.debug("Robot trail not read: %s", e)
        return None
    if best is None or best[0] > 5000:      # another robot's map, or a stale one
        return None
    points = []
    for subpath in getattr(best[1], "path", None) or []:
        if points:
            points.append(None)             # the line breaks between two subpaths
        for point in subpath:
            x, y = getattr(point, "x", None), getattr(point, "y", None)
            if x is not None and y is not None:
                points.append((float(x), float(y)))
    return points or None


def _trail_frame(transform, floor, scale):
    """What trail_d depends on, as a value rather than a reference.

    The layout dict is mutated in place when a fit is re-run, so a stored
    reference to its transform would follow the change and look unchanged: the
    string would keep the old alignment. Snapshot the numbers apply() reads.
    """
    return (float(transform.get("scale") or 0.0), float(transform.get("theta") or 0.0),
            bool(transform.get("reflect")), float(transform.get("tx") or 0.0),
            float(transform.get("ty") or 0.0), floor, float(scale))


def _record_robot_path(hass, vac, path, at):
    """Draw the robot's real trail on the plan, from the path it reports.

    The path is the whole task so far, so only the points after the last one
    drawn are recorded: polling twice does not draw it twice, and a new task
    (a shorter path) starts over. The fresh points are spread over the time
    since the previous read - that is when they were drawn - so the scrubber
    can still walk the trail.
    """
    rs = _robot_state.setdefault(vac, _new_robot_state())
    if not path:
        return
    layout = get_layout(hass) or {}
    cfg = (layout.get("robots") or {}).get(vac) or {}
    transform = (cfg.get("fit") or {}).get("transform")
    floor = cfg.get("floor")
    scale = next((f.get("scale") for f in layout.get("floor", []) if f.get("name") == floor), None)
    if not transform or not floor or not isinstance(scale, (int, float)) or scale <= 0:
        return
    frame = _trail_frame(transform, floor, scale)
    start = rs.get("path_n", 0)
    # A new task is not only a shorter path: a robot that starts another clean
    # and has already drawn as much as the old one by the next read looks like
    # a continuation by length alone, while the task began somewhere else. What
    # a task keeps is where it starts, so compare the head as well.
    head = tuple(item for item in path[:3] if item is not None)
    drawn_head = tuple(rs.get("path_head") or ())
    # Compare what both know: a task that has not drawn three points yet still
    # agrees on the one it did draw.
    overlap = min(len(head), len(drawn_head))
    restarted = len(path) < start or bool(start and overlap and head[:overlap] != drawn_head[:overlap])
    if restarted:
        start = 0
    fresh = path[start:]
    # The watermark follows EVERY read, not only the ones that brought new
    # points: a batch is drawn over the time since the previous read, and a
    # read that brought nothing must not leave that mark behind - the next
    # batch would be stamped before the fixes already kept, which the history
    # reads as a clock stepping backwards and answers by clearing the track.
    first_read = rs.get("path_at") is None
    since = rs.get("path_at") or (at - 1.0)
    rs["path_at"], rs["path_head"] = at, head
    history = _core().get_position_history(hass)
    thing = robot_thing(vac)
    zones_at = [{"entity": thing, "data": layout}]   # the placement's own room and spot lookups
    if fresh and not first_read:
        # A busy robot draws thousands of points per task; the ring is shared
        # with every other thing's trail, so keep the shape and drop the rest.
        # Sampling evenly keeps the corners (a stride of 2 halves the zigzag's
        # points without straightening it). The breaks are kept whatever the
        # stride.
        real = sum(1 for item in fresh if item is not None)
        stride = max(1, real // 400)
        thinned, seen = [], 0
        for item in fresh:
            if item is None:
                thinned.append(None)
                continue
            if seen % stride == 0:
                thinned.append(item)
            seen += 1
        fresh = thinned
        # A fix published since that read (this cycle's placement, a docked
        # one, a restore) is where the trail has to start, or appending would
        # step back through it.
        anchor = history.last_ts(thing)
        if anchor is not None and anchor > since:
            since = anchor
        # The batch stops one min_interval short of this read. _publish_robot
        # records the placement at `at` WITH its room and spot, and the history
        # only keeps that fix if some time has passed since the last point:
        # ending the trail at `at` itself had every labelled fix rejected, so a
        # cleaning robot's history carried no room at all.
        end = max(since, at - float(history.cfg.get("min_interval") or 0.0))
        span = max(end - since, 0.0)
        if restarted:
            # A new task is not a continuation: without this the line joins the
            # previous task's last point to the new one's first, which trail_d
            # (rebuilt from the whole path) correctly does not draw.
            history.mark_gap(thing)
        drawn, total = 0, max(1, sum(1 for item in fresh if item is not None))
        # The placement snaps a fix out of no-go space (keeping to the room it
        # was in when that is about as near) before naming its room; the trail
        # does the same, or a point the fit puts in a void gets no room while
        # the robot is published in one.
        zone_polys = _core()._floor_zone_polygons(hass, zones_at, thing, floor)
        stick_px = _core().NO_GO_SNAP_STICK_M * scale
        room = next((r.get("zone") for r in _core().apitricords if r.get("ent") == thing), None)
        for item in fresh:
            if item is None:
                history.mark_gap(thing)
                continue
            map_x, map_y = item
            x, y = robots_mod.apply(transform, (map_x, map_y))
            drawn += 1
            try:
                # Where the point is, by the placement's own lookups. A point
                # with no room starts a stay with no room in the timeline, so
                # every poll of a clean became a stay with no room (the batch)
                # followed by a short one in the room (the placement), over and
                # over, even when the robot never left it - and spent the
                # timeline's segment budget doing so.
                at_point = Point(x, y)
                at_point = _core().snap_point_into_zones(zone_polys, at_point, prefer=room, prefer_margin_px=stick_px) or at_point
                room = _core().find_zone_for_point(hass, zones_at, thing, floor, at_point)
                history.record_path(thing, since + span * drawn / total,
                                    x / scale, y / scale, floor, scale, room,
                                    _core().find_sub_zone_for_point(hass, zones_at, thing, floor, at_point)[0])
            except Exception as e:  # noqa: BLE001 - the trail must never break placing
                _LOGGER.debug("Robot %s: trail point not recorded: %s", vac, e)
                return
        rs["path_n"] = len(path)
    elif fresh:
        # The first read after a start (an HA restart, a reload of this file):
        # the restored history already holds this task, so take the length as a
        # baseline and draw from the next read on. Recording it again replays
        # the whole clean inside the second before this read.
        rs["path_n"] = len(path)
    elif not restarted and rs.get("trail_frame") == frame:
        return                              # nothing new, and nothing moved
    # The dashboard's floorplan (ha-floorplan) can only draw a CSS <path>, so
    # the whole trail goes out as path data in metres and the card applies the
    # metres -> SVG matrix itself. A break starts a new subpath: two passes are
    # never joined by a straight line. Rebuilt when the path grows AND when the
    # frame changed: a realignment moves every point, so an unchanged path is
    # still drawn in the wrong place by the old string.
    parts, started = [], False
    for item in path:
        if item is None:
            started = False
            continue
        x, y = robots_mod.apply(transform, item)
        parts.append(("M" if not started else "L") + f" {x / scale:.2f} {y / scale:.2f}")
        started = True
    rs["trail_d"], rs["trail_frame"] = " ".join(parts), frame


async def _robot_poll(hass, vac):
    """Ask one robot where it is (the Roborock integration's
    get_vacuum_current_position) and remember the answer."""
    rs = _robot_state.setdefault(vac, _new_robot_state())
    try:
        pos, error = await _roborock_position(hass, vac)
        if error is not None:
            raise world.OutsideReadError(error)
        if isinstance(pos, dict) and isinstance(pos.get("x"), (int, float)) and isinstance(pos.get("y"), (int, float)):
            if _robot_other_map(hass, vac, _robots(get_layout(hass)).get(vac) or {}):
                return  # the map changed while this read was out: its millimetres and trail may be the other map's
            rs["map"], rs["at"], rs["fails"] = (float(pos["x"]), float(pos["y"])), time.time(), 0
            rs["reads_ok"] = rs.get("reads_ok", 0) + 1
            # The same map carries the path drawn since the task began: draw it
            # too, so the plan shows the robot's real trail and not only the
            # spot it was asked about. Its own errors stay here - an unexpected
            # map shape must not cost this good position fix its placement.
            try:
                _record_robot_path(hass, vac, _robot_map_path(hass, vac, rs["map"]), rs["at"])
            except Exception as e:  # noqa: BLE001 - the trail is optional; placing is not
                _LOGGER.debug("Robot %s: trail not drawn: %s", vac, e)

            # Published now, not on the next timer pass: a short position_timeout could have expired it by then.
            layout = get_layout(hass)
            cfg = _robots(layout).get(vac)
            st = world.state(hass, vac)
            if (isinstance(cfg, dict) and (cfg.get("fit") or {}).get("transform") and cfg.get("floor")
                    and st is not None and st.state in ROBOT_OUT_STATES):
                try:
                    thing = robot_thing(vac)
                    before = _robot_position_signature(next((r for r in _core().apitricords if r.get("ent") == thing), None))
                    await _publish_robot(hass, layout, vac, cfg, rs["map"], rs["at"], st.state)
                    if before != _robot_position_signature(next((r for r in _core().apitricords if r.get("ent") == thing), None)):
                        async_dispatcher_send(hass, _core().SIGNAL_BPS_UPDATE, _core()._push_payload(hass))
                except Exception as e:  # noqa: BLE001 - the read was good; the timer retries the publish
                    _LOGGER.debug("Robot %s: read not published: %s", vac, e)
        else:
            rs["reads_failed"] = rs.get("reads_failed", 0) + 1
            rs["last_error"] = "no position in the answer"
    except Exception as e:  # noqa: BLE001 - a failed map fetch keeps the last position
        rs["fails"] = rs.get("fails", 0) + 1
        rs["reads_failed"] = rs.get("reads_failed", 0) + 1
        rs["last_error"] = str(e)[:200]
        if rs["fails"] in (1, 10) or rs["fails"] % 100 == 0:
            _LOGGER.info("Robot %s: position not read (%d in a row): %s", vac, rs["fails"], e)
    finally:
        rs["inflight"] = False


async def _publish_robot(hass, layout, vac, cfg, map_xy, at, state):
    """A robot's map position on the plan, published like any placed thing."""
    await _core().place_thing(
        hass, layout, robot_thing(vac), cfg["floor"], robots_mod.apply(cfg["fit"]["transform"], map_xy), at,
        estimator="robot", rms_m=(cfg.get("fit") or {}).get("rms_m"),
        # Which vacuum this is, and what it is doing: the Live page offers
        # "mark the dock" on a robot instead of "it's actually here".
        extra={"robot": vac, "robot_state": state},
        # the robot's real trail, for a dashboard that can draw a <path>
        location={"vacuum_state": state, "trail_d": (_robot_state.get(vac) or {}).get("trail_d")})


def attach(hooks) -> None:
    hooks_mod.add(hooks, "things", "vacuums", _vacuum_things)


def start(hass, entry) -> None:
    """Listen to the vacuums and place them, until the entry is unloaded."""
    async def _on_robot_source_change(event):
        await _ecovacs_source_changed(hass, event)

    stop_source = hass.bus.async_listen("state_changed", _on_robot_source_change)

    # On its own clock: the positioning cycle sleeps with fewer than three Bluetooth readings,
    # and a vacuum is placed by asking it, not by those readings.
    from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415

    async def _robot_tick(_now):
        if _robot_tick_busy:
            return
        _robot_tick_busy.append(asyncio.current_task())
        try:
            await _robot_once(hass)
            # Against what the last pass saw, so a row the positioning loop pruned in between is pushed too.
            rows = sorted((r["ent"], _robot_position_signature(r)) for r in _core().apitricords if r.get("robot"))
            if rows != _robot_rows_pushed[:]:
                _robot_rows_pushed[:] = rows
                async_dispatcher_send(hass, _core().SIGNAL_BPS_UPDATE, _core()._push_payload(hass))
        except Exception as e:  # noqa: BLE001 - a vacuum must never stop anything else
            _LOGGER.debug("Robots not placed: %s", e)
        finally:
            _robot_tick_busy.clear()

    def _stop_robot_tick():
        if hass.data.pop("sextant_robot_tick_stop", None) is None:
            return  # already stopped: unload does it first, the entry's callback is the backstop
        stop_source()  # first: a source change must not publish while the reads are being cancelled
        stop_timer()
        for rs in _robot_state.values():  # reads still out must not publish after unload
            if (read := rs.pop("task", None)) is not None:
                read.cancel()
        for task in list(_robot_tick_busy):
            if task is not None:
                task.cancel()  # a pass mid-await must not publish after unload

    stop_timer = async_track_time_interval(hass, _robot_tick, timedelta(seconds=_core().ROBOT_TICK_SECS))
    hass.data["sextant_robot_tick_stop"] = _stop_robot_tick
    entry.async_on_unload(_stop_robot_tick)
