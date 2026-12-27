"""The table behind the Tuning page (tuning_page.PAGE) and what the panel is sent of it."""
import sextant
from sextant import ws
from sextant.tuning_page import PAGE

ROWS = {key: row for rows in PAGE.values() for key, row in rows.items()}
UNGROUPED = {"median_window_class_secs", "floor_switch_class_secs", "floor_switch_class_margin", "floor_smoothing_class",
             "motion_hold_secs", "habit_margin_gain", "door_let_in_secs"}


def test_every_row_is_a_setting_and_in_one_group():
    assert len(ROWS) == sum(len(rows) for rows in PAGE.values())
    assert not set(ROWS) - set(sextant.TUNING_SPEC)
    for key, row in ROWS.items():
        assert row is None or (len(row) == 2 and all(isinstance(text, str) and text for text in row)), key


def test_a_setting_without_a_group_is_a_known_one():
    assert set(sextant.TUNING_SPEC) - set(ROWS) == UNGROUPED


def test_the_answer_is_in_the_page_order():
    sent = list(ws._tuning_spec_json(sextant.TUNING_SPEC))
    assert sent == list(ROWS) + [key for key in sextant.TUNING_SPEC if key not in ROWS]
    assert set(sent) == set(sextant.TUNING_SPEC)


def test_texts_are_sent_only_where_there_are_any():
    sent = ws._tuning_spec_json(sextant.TUNING_SPEC)
    default, _, low, high = sextant.TUNING_SPEC["zone_switch_secs"]
    assert sent["zone_switch_secs"] == {"default": default, "type": "float", "min": low, "max": high, "group": "Rooms",
                                        "label": "Room switch dwell (s)", "help": "held that long before the room changes"}
    assert sent["room_hold_secs"]["group"] == "Occupancy" and not {"label", "help"} & set(sent["room_hold_secs"])
    assert not {"group", "label", "help"} & set(sent["door_let_in_secs"])


def test_only_these_settings_have_no_text_yet():
    # A second row for a key in one group wins unseen: with None it would take the text away.
    assert {key for rows in PAGE.values() for key, text in rows.items() if text is None} == set("""
        wifi_confirm_secs person_log_hours room_hold_secs room_extended_secs room_sleep_hold_secs
        room_extended_hold_secs room_force_max_secs sleep_start_hour sleep_end_hour door_hold_max_secs
        door_settle_secs door_entry_grace_secs door_arrival_secs door_leave_secs door_floor_margin
        sensor_gone_secs sensor_stuck_secs""".split())
