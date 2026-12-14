import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from send_power_reminders import TZ, build_messages, collect_events


def entry(day, slots, status="ScheduleApplies"):
    return {
        "date": day + "T00:00:00+02:00",
        "status": status,
        "slots": [{"start": start, "end": end, "type": kind} for start, end, kind in slots],
    }


def schedule_with(group, today=None, tomorrow=None):
    days = {}
    if today:
        days["today"] = today
    if tomorrow:
        days["tomorrow"] = tomorrow
    return {group: days}


class ReminderTests(unittest.TestCase):
    def now(self, hour, minute, day=11):
        return datetime(2026, 12, day, hour, minute, tzinfo=TZ)

    def test_late_run_catches_transition_and_includes_next_state_change(self):
        schedule = schedule_with(
            "1.1",
            today=entry("2026-12-11", [
                (0, 600, "NotPlanned"),
                (600, 780, "Definite"),
                (780, 990, "NotPlanned"),
                (990, 1440, "Definite"),
            ]),
        )
        events = collect_events(schedule, self.now(16, 25))
        messages = build_messages(events, self.now(16, 25), set(), schedule)
        self.assertEqual(len(messages), 1)
        self.assertIn("ВІДКЛЮЧЕННЯ ЕЛЕКТРОЕНЕРГІЇ", messages[0][1])
        self.assertIn("Час:</b> 16:30", messages[0][1])
        self.assertIn("Наступне включення", messages[0][1])
        self.assertIn("16:30", messages[0][1])
        self.assertIn("23:00", messages[0][1])

    def test_groups_with_same_transition_are_combined(self):
        schedule = {
            **schedule_with("1.1", today=entry("2026-12-11", [
                (0, 600, "NotPlanned"), (600, 1440, "Definite")
            ])),
            **schedule_with("2.1", today=entry("2026-12-11", [
                (0, 600, "NotPlanned"), (600, 1440, "Definite")
            ])),
        }
        events = collect_events(schedule, self.now(9, 45))
        messages = build_messages(events, self.now(9, 45), set(), schedule)
        self.assertEqual(len(messages), 1)
        self.assertIn("• 1.1", messages[0][1])
        self.assertIn("• 2.1", messages[0][1])

    def test_different_transition_times_produce_separate_messages(self):
        schedule = {
            **schedule_with("1.1", today=entry("2026-12-11", [
                (0, 600, "NotPlanned"), (600, 1440, "Definite")
            ])),
            **schedule_with("2.1", today=entry("2026-12-11", [
                (0, 615, "NotPlanned"), (615, 1440, "Definite")
            ])),
        }
        events = collect_events(schedule, self.now(9, 45))
        messages = build_messages(events, self.now(9, 45), set(), schedule)
        self.assertEqual(len(messages), 2)
        self.assertIn("10:00", messages[0][1])
        self.assertIn("10:15", messages[1][1])

    def test_restore_reminder_has_next_shutdown(self):
        schedule = schedule_with(
            "3.1",
            today=entry("2026-12-11", [
                (0, 600, "Definite"),
                (600, 780, "NotPlanned"),
                (780, 1440, "Definite"),
            ]),
        )
        events = collect_events(schedule, self.now(9, 45))
        messages = build_messages(events, self.now(9, 45), set(), schedule)
        self.assertEqual(len(messages), 1)
        self.assertIn("ВІДНОВЛЕННЯ ЕЛЕКТРОПОСТАЧАННЯ", messages[0][1])
        self.assertIn("Наступне відключення", messages[0][1])
        self.assertIn("13:00", messages[0][1])

    def test_midnight_transition_is_found_and_next_transition_is_displayed(self):
        schedule = schedule_with(
            "4.1",
            today=entry("2026-12-11", [
                (0, 1380, "NotPlanned"), (1380, 1440, "Definite")
            ]),
            tomorrow=entry("2026-12-12", [
                (0, 120, "Definite"), (120, 1440, "NotPlanned")
            ]),
        )
        now = self.now(23, 45)
        messages = build_messages(collect_events(schedule, now), now, set(), schedule)
        self.assertEqual(len(messages), 1)
        self.assertIn("Наступне включення", messages[0][1])
        self.assertIn("02:00", messages[0][1])

    def test_outside_window_past_and_duplicate_are_ignored(self):
        schedule = schedule_with(
            "5.1",
            today=entry("2026-12-11", [
                (0, 1080, "NotPlanned"), (1080, 1440, "Definite")
            ]),
        )
        self.assertFalse(collect_events(schedule, self.now(17, 30)))
        self.assertFalse(collect_events(schedule, self.now(18, 0)))
        now = self.now(17, 46)
        pending = build_messages(collect_events(schedule, now), now, set(), schedule)
        self.assertEqual(len(pending), 1)
        self.assertEqual(build_messages(collect_events(schedule, now), now, {pending[0][0]}, schedule), [])

    def test_no_transition_for_unknown_status(self):
        schedule = schedule_with(
            "6.1",
            today=entry("2026-12-11", [
                (0, 600, "NotPlanned"), (600, 1440, "Definite")
            ], status="Unknown"),
        )
        self.assertFalse(collect_events(schedule, self.now(9, 45)))


if __name__ == "__main__":
    unittest.main()
