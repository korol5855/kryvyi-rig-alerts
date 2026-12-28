import unittest
from datetime import datetime

from send_power_reminders import TZ, build_messages, collect_events, is_quiet_hours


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

    def test_quiet_hours_use_kyiv_time_and_respect_boundaries(self):
        self.assertTrue(is_quiet_hours(self.now(22, 0)))
        self.assertTrue(is_quiet_hours(self.now(23, 59)))
        self.assertTrue(is_quiet_hours(self.now(0, 0)))
        self.assertTrue(is_quiet_hours(self.now(6, 59)))
        self.assertFalse(is_quiet_hours(self.now(7, 0)))
        self.assertFalse(is_quiet_hours(self.now(21, 59)))

    def test_upcoming_shutdown_reminders_are_disabled(self):
        schedule = {}
        groups = ["5.1", "6.1", "7.1", "8.1", "15.1", "16.1"]
        for group in groups:
            restore_minute = 810 if group == "8.1" else 990
            schedule.update(schedule_with(
                group,
                today=entry("2026-12-11", [
                    (0, 600, "NotPlanned"),
                    (600, restore_minute, "Definite"),
                    (restore_minute, 1440, "NotPlanned"),
                ]),
            ))

        now = self.now(9, 42)
        messages = build_messages(collect_events(schedule, now), now, set(), schedule)
        self.assertEqual(messages, [])

    def test_late_run_catches_transition_and_includes_next_state_change(self):
        schedule = schedule_with(
            "1.1",
            today=entry("2026-12-11", [
                (0, 600, "NotPlanned"),
                (600, 780, "Definite"),
                (780, 990, "NotPlanned"),
                (990, 1380, "Definite"),
                (1380, 1440, "NotPlanned"),
            ]),
        )
        messages = build_messages(
            collect_events(schedule, self.now(16, 25)),
            self.now(16, 25),
            set(),
            schedule,
        )
        self.assertEqual(messages, [])

    def test_groups_with_same_transition_are_combined(self):
        schedule = {
            **schedule_with("1.1", today=entry("2026-12-11", [
                (0, 600, "Definite"), (600, 1440, "NotPlanned")
            ])),
            **schedule_with("2.1", today=entry("2026-12-11", [
                (0, 600, "Definite"), (600, 1440, "NotPlanned")
            ])),
        }
        messages = build_messages(
            collect_events(schedule, self.now(9, 45)),
            self.now(9, 45),
            set(),
            schedule,
        )
        self.assertEqual(len(messages), 1)
        self.assertIn("Черги: 1.1, 2.1", messages[0][1])

    def test_different_transition_times_produce_separate_messages(self):
        schedule = {
            **schedule_with("1.1", today=entry("2026-12-11", [
                (0, 600, "Definite"), (600, 1440, "NotPlanned")
            ])),
            **schedule_with("2.1", today=entry("2026-12-11", [
                (0, 615, "Definite"), (615, 1440, "NotPlanned")
            ])),
        }
        # Both transitions must be inside the configured 20-minute window.
        now = self.now(9, 55)
        messages = build_messages(
            collect_events(schedule, now),
            now,
            set(),
            schedule,
        )
        self.assertEqual(len(messages), 2)
        self.assertIn("10:00", messages[0][1])
        self.assertIn("10:15", messages[1][1])

    def test_mixed_same_time_transition_only_notifies_restoration_groups(self):
        schedule = {
            **schedule_with("1.1", today=entry("2026-12-11", [
                (0, 600, "NotPlanned"), (600, 1440, "Definite")
            ])),
            **schedule_with("2.1", today=entry("2026-12-11", [
                (0, 600, "Definite"), (600, 1440, "NotPlanned")
            ])),
        }
        now = self.now(9, 45)
        messages = build_messages(collect_events(schedule, now), now, set(), schedule)
        self.assertEqual(len(messages), 1)
        self.assertIn("🟢 О 10:00 вмикають світло", messages[0][1])
        self.assertIn("Черги: 2.1", messages[0][1])
        self.assertNotIn("1.1", messages[0][1])
        self.assertNotIn("вимикають світло", messages[0][1])

    def test_restore_reminder_does_not_include_next_shutdown(self):
        schedule = schedule_with(
            "3.1",
            today=entry("2026-12-11", [
                (0, 600, "Definite"),
                (600, 780, "NotPlanned"),
                (780, 1440, "Definite"),
            ]),
        )
        messages = build_messages(
            collect_events(schedule, self.now(9, 45)),
            self.now(9, 45),
            set(),
            schedule,
        )
        self.assertEqual(len(messages), 1)
        self.assertIn("🟢 О 10:00 вмикають світло", messages[0][1])
        self.assertNotIn("Коли вимкнуть", messages[0][1])
        self.assertNotIn("13:00", messages[0][1])

    def test_midnight_restoration_notice_has_no_following_schedule(self):
        schedule = schedule_with(
            "4.1",
            today=entry("2026-12-11", [
                (0, 1380, "NotPlanned"), (1380, 1440, "NotPlanned")
            ]),
            tomorrow=entry("2026-12-12", [
                (0, 120, "Definite"), (120, 1440, "NotPlanned")
            ]),
        )
        now = self.now(23, 45)
        messages = build_messages(collect_events(schedule, now), now, set(), schedule)
        self.assertEqual(len(messages), 1)
        self.assertIn("🟢 О 00:00 вмикають світло", messages[0][1])
        self.assertNotIn("Коли увімкнуть", messages[0][1])
        self.assertNotIn("02:00", messages[0][1])

    def test_outside_window_past_and_duplicate_are_ignored(self):
        schedule = schedule_with(
            "5.1",
            today=entry("2026-12-11", [
                (0, 1080, "Definite"), (1080, 1440, "NotPlanned")
            ]),
        )
        self.assertFalse(collect_events(schedule, self.now(17, 30)))
        self.assertFalse(collect_events(schedule, self.now(18, 0)))
        now = self.now(17, 46)
        pending = build_messages(collect_events(schedule, now), now, set(), schedule)
        self.assertEqual(len(pending), 1)
        self.assertEqual(
            build_messages(collect_events(schedule, now), now, {pending[0][0]}, schedule),
            [],
        )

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
