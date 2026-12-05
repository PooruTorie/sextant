"""replay.resolve: a logged cycle re-solved from the election log's replay inputs."""
import copy
import math

import sextant
from sextant import election_log, replay
from sextant import fingerprint as fp
from conftest import make_hass
from test_fingerprint import ADDR, _ranging
from test_positioning import _Sensor, _reset_thing_state, _square_layout, run

SLAB_M = 3.0


def _layout():
    """Two floors of the 10 m square: F with fingerprint references, one
    corrected receiver and a reading-quality cut; U above with ceiling-height
    receivers, one that does not vote and one kept out of the solve."""
    layout = _square_layout({"position_estimator": "fused", "election_log_hours": 24.0, "zone_hysteresis": False,
                             "floor_switch_secs": 20.0})
    ground = layout["floor"][0]
    for i, rx in enumerate(ground["receivers"]):
        rx["address"] = list(ADDR.values())[i]
    ground["receivers"][1]["correction"] = 0.9
    up = copy.deepcopy(ground)
    up["name"] = "U"
    for i, rx in enumerate(up["receivers"]):
        rx.update(entity_id=f"u{i}", address=f"bb:00:00:00:00:0{i}", height=2.4)
        rx.pop("correction", None)
    up["receivers"][2]["floor_vote"] = False
    up["receivers"].append({"entity_id": "u_off", "address": "bb:00:00:00:00:09", "solve": False, "cords": {"x": 500.0, "y": 500.0}})
    for z in up["zones"]:
        z["entity_id"] += " Up"
        z["zone_id"] += "u"
    layout["floor"].append(up)
    return layout


def _cycle(hass, layout, x_m, y_m, on, k):
    """One cycle with readings as update_receiver_radii leaves them: a raw range
    with some noise, then correction, the mount height's leg, the radius."""
    data = copy.deepcopy(layout)
    thing_h = sextant._thing_height(data, "e")
    for floor in data["floor"]:
        for i, rx in enumerate(floor["receivers"]):
            d = math.hypot(rx["cords"]["x"] / 100.0 - x_m, rx["cords"]["y"] / 100.0 - y_m)
            if floor["name"] != on:
                d = math.hypot(d, SLAB_M)
            raw = max(0.3, d * (1.0 + 0.08 * math.sin(3 * k + 7 * i + len(floor["name"]))))
            dist = raw * sextant._close_range_correction(float(rx.get("correction") or 1.0), raw, data)
            horizontal = dist
            if "height" in rx:
                dz = rx["height"] - thing_h
                horizontal = math.sqrt(max(dist * dist - dz * dz, min(dist * dist, sextant.MIN_WEIGHT_RADIUS_M ** 2)))
            rx["cords"]["r"] = floor["scale"] * horizontal
            rx.update(distance=dist, raw_distance=raw, quality=0.8 if i == 3 else 1.0)
    run(sextant.update_trilateration_and_zone(hass, [{"entity": "e", "data": data}], "e"))


def _logged(tmp_path, monkeypatch):
    """A walk from the ground floor up to U, through the election log and back."""
    _reset_thing_state()
    hass = make_hass(tmp_path)
    hass.data["sextant_sensors"] = {f"sensor.e_sextant_{k}": _Sensor() for k in ("zone", "nearest_zone", "floor", "sub_zone")}
    monkeypatch.setattr(sextant, "_fingerprint_db", fp.ReferenceDB())
    sextant._fingerprint_db.ingest(_ranging())
    sextant._election_log_settings.__dict__.pop("fp", None)
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(sextant.time, "time", lambda: clock["t"])
    layout = _layout()
    log = election_log.get(hass)
    path = [(2.0 + 0.3 * k, 5.0, "F") for k in range(8)] + [(4.5, 5.0 + 0.2 * k, "U") for k in range(10)]
    for k, (x, y, on) in enumerate(path):
        clock["t"] += 5.0
        _cycle(hass, layout, x, y, on, k)
        run(log.flush(24.0, now=clock["t"], settings=sextant._election_log_settings(hass, layout)))
    return layout, list(election_log.iter_rows(log.dirpath))


def test_every_logged_cycle_replays_to_its_published_floor_and_fixes(tmp_path, monkeypatch):
    layout, rows = _logged(tmp_path, monkeypatch)
    assert "settings" in rows[0] and "fp" in rows[1] and rows[0]["settings"]["layout"]["floor"][1]["name"] == "U"
    things = [r for r in rows if r.get("ent")]
    assert len(things) == 18 and {r["floor"] for r in things} == {"F", "U"}
    for rematch in (False, True):
        got = list(replay.resolve_rows(sextant, rows, rematch=rematch))
        assert len(got) == len(things)
        for row, out in got:
            assert out["floor"] == row["floor"]
            assert set(out["floors"]) == set(row["floor_cands"])
            for f, cand in row["floor_cands"].items():
                assert abs(out["floors"][f]["conf"] - cand["conf"]) < 2e-3, (row["t"], f, rematch)
                assert math.dist(out["floors"][f]["fix"], cand["fix"]) < 1.0   # px: 1 cm
                assert abs(out["floors"][f]["score"] - cand["score"]) < 2e-3
            assert all(abs(out["probs"][f] - p) < 2e-3 for f, p in row["floors"].items())
    # Both halves really ran: fused on F, and the elector moved floors from logged state.
    assert any(r["rp"]["f"].get("F", {}).get("fpm") for r in things)
    assert any(r["rp"]["el"]["inc"] == "F" and r["floor"] == "U" for r in things)


def test_a_changed_correction_or_vote_changes_the_replay(tmp_path, monkeypatch):
    _layout_, rows = _logged(tmp_path, monkeypatch)

    def stretch(lay):
        for rx in lay["floor"][0]["receivers"]:
            rx["correction"] = 1.6
        return lay

    def no_votes(lay):
        for rx in lay["floor"][1]["receivers"]:
            rx["floor_vote"] = False
        return lay

    base = {r["t"]: out for r, out in replay.resolve_rows(sextant, rows, rematch=True)}
    stretched = {r["t"]: out for r, out in replay.resolve_rows(sextant, rows, edit=stretch, rematch=True)}
    t = next(t for t, out in base.items() if "F" in out["floors"])
    assert math.dist(base[t]["floors"]["F"]["fix"], stretched[t]["floors"]["F"]["fix"]) > 5.0
    unvoted = {r["t"]: out for r, out in replay.resolve_rows(sextant, rows, edit=no_votes)}
    assert any(unvoted[t]["floors"].get("U", {}).get("prox") != out["floors"].get("U", {}).get("prox") for t, out in base.items())


def test_rows_without_replay_inputs_or_settings_are_skipped():
    assert replay.resolve(sextant, {"floor": []}, {"ent": "e"}) is None
    assert list(replay.resolve_rows(sextant, [{"t": 1.0, "ent": "e", "rp": {"raw": {}, "f": {}}}])) == []
