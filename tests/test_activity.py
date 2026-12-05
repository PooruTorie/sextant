"""The cat leaderboard's points (activity.py) and how they survive a restart."""
import json
from types import SimpleNamespace

from sextant import activity, runtime
import sextant


def test_points_are_moving_minutes_with_fast_counting_four():
    store = {}
    activity.add(store, "willow", None, 0.0, True, False)        # first framed cycle: nothing to credit yet
    activity.add(store, "willow", 0.0, 30.0, True, False)        # 30 s moving
    activity.add(store, "willow", 30.0, 60.0, False, True)       # 30 s fast: 4x
    activity.add(store, "willow", 60.0, 90.0, False, False)      # still earns nothing
    activity.add(store, "willow", 90.0, 990.0, True, False)      # out of earshot 15 min: 30 s at most
    assert activity.points(store, "willow", 1000.0, activity.DAY_S) == 0.5 + 2.0 + 0.5
    names = {"willow": "Willow", "fry": "Fry"}
    assert [r["name"] for r in activity.board(store, names, 1000.0, activity.DAY_S)] == ["Willow", "Fry"]
    assert activity.points(store, "willow", 1000.0 + 2 * activity.DAY_S, activity.DAY_S) == 0
    assert activity.points(store, "willow", 1000.0 + 2 * activity.DAY_S, activity.WEEK_S) == 3.0


def test_old_buckets_are_dropped_after_a_week():
    store = {}
    activity.add(store, "leela", 0.0, 30.0, True, False)
    later = activity.KEEP_S + 2 * activity.BUCKET_S
    activity.add(store, "leela", later, later + 30.0, True, False)
    assert list(store["leela"]) == [str(int((later + 30.0) // 3600 * 3600))]


def test_the_points_come_back_whatever_the_gap():
    snap = runtime.snapshot(1000.0, activity={"leela": {"0": 2.5}, "fry": {}})
    assert snap["activity"] == {"leela": {"0": 2.5}}
    back = runtime.restore(json.loads(json.dumps(snap)), 1000.0 + 5 * 86400)
    assert back["activity"] == {"leela": {"0": 2.5}}
    damaged = {"leela": {"0": "lots", "3600": 1.5, "7200": "inf"}, "fry": [1]}
    assert runtime.restore({**snap, "activity": damaged}, 1000.0)["activity"] == {"leela": {"3600": 1.5}}


def test_the_ranking_uses_the_points_before_rounding():
    store = {"zed": {"0": 1.04}, "abe": {"0": 1.01}}
    assert [r["entity"] for r in activity.board(store, {"zed": "Zed", "abe": "Abe"}, 100.0, activity.DAY_S)] == ["zed", "abe"]


def test_the_board_ranks_cats_by_their_persons_names(monkeypatch):
    monkeypatch.setattr(sextant, "_cat_activity", {"willow_tag": {"0": 3.0}, "leela_tag": {"0": 5.0}, "primrose_tag": {"0": 9.0}})
    people = {"person.willow": "Willow", "person.leela": "Leela"}
    hass = SimpleNamespace(states=SimpleNamespace(get=lambda e: SimpleNamespace(attributes={"friendly_name": people[e]}) if e in people else None))
    layout = {"thing_classes": {"willow_tag": "cat", "leela_tag": "cat", "primrose_tag": "dog", "fry_tag": "cat"},
              "thing_owners": {"willow_tag": "person.willow", "leela_tag": "person.leela"}}
    leader, attrs = sextant._cat_board(hass, layout, 1000.0)
    assert leader == "Leela"
    assert [(r["name"], r["points"]) for r in attrs["day"]] == [("Leela", 5.0), ("Willow", 3.0), ("fry_tag", 0)]
    assert [r["person"] for r in attrs["week"]] == ["person.leela", "person.willow", None]
    monkeypatch.setattr(sextant, "_cat_activity", {})
    assert sextant._cat_board(hass, layout, 1000.0)[0] == "none"


def test_the_holiday_sensor_names_new_year_and_christmas():
    from datetime import date
    assert [sextant.holiday(date(y, m, d)) for y, m, d in ((2026, 12, 23), (2026, 12, 24), (2026, 12, 26), (2026, 12, 27),
                                                            (2026, 12, 31), (2027, 1, 1), (2027, 1, 2))] == \
        ["none", "christmas", "christmas", "none", "new_year", "new_year", "none"]
