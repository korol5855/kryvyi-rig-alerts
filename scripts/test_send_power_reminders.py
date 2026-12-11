import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from send_power_reminders import TZ, build_messages, collect_events


def entry(date, slots, status="ScheduleApplies"):
    return {"date": date + "T00:00:00+02:00", "status": status,
            "slots": [{"start": a, "end": b, "type": t} for a, b, t in slots]}


def schedule_with(group, today=None, tomorrow=None):
    data = {}
    if today:
        data["today"] = today
    if tomorrow:
        data["tomorrow"] = tomorrow
    return {group: data}


class ReminderTests(unittest.TestCase):
    def now(self, hour, minute):
        return datetime(2026, 12, 11, hour, minute, tzinfo=TZ)

    def test_late_run_still_catches_transition(self):
        # Off at 18:00. Run at 17:42 (cron was delayed) must still report it.
        s = schedule_with("1.1", today=entry("2026-12-11", [(0, 1080, "NotPlanned"), (1080, 1440, "Definite")]))
        events = collect_events(s, self.now(17, 42))
        self.assertEqual([e["off"] for e in events.values()], [["1.1"]])

    def test_outside_window_and_past_are_ignored(self):
        s = schedule_with("1.1", today=entry("2026-12-11", [(0, 1080, "NotPlanned"), (1080, 1440, "Definite")]))
        self.assertFalse(collect_events(s, self.now(17, 30)))   # 30 min away
        self.assertFalse(collect_events(s, self.now(18, 0)))    # already happening
        self.assertFalse(collect_events(s, self.now(18, 10)))   # past

    def test_midnight_transition_between_days(self):
        s = schedule_with(
            "2.1",
            today=entry("2026-12-11", [(0, 1380, "NotPlanned"), (1380, 1440, "Definite")]),
            tomorrow=entry("2026-12-12", [(0, 120, "Definite"), (120, 1440, "NotPlanned")]),
        )
        # 00:00 has no state change (off -> off); the 02:00 restore must be found.
        events = collect_events(s, self.now(23, 50))
        self.assertFalse(events)
        events = collect_events(s, datetime(2026, 12, 12, 1, 45, tzinfo=TZ))
        self.assertEqual([e["on"] for e in events.values()], [["2.1"]])

    def test_midnight_state_flip_is_detected(self):
        s = schedule_with(
            "3.1",
            today=entry("2026-12-11", [(0, 1440, "NotPlanned")]),
            tomorrow=entry("2026-12-12", [(0, 300, "Definite"), (300, 1440, "NotPlanned")]),
        )
        events = collect_events(s, self.now(23, 45))
        self.assertEqual([e["off"] for e in events.values()], [["3.1"]])

    def test_non_consecutive_days_do_not_link(self):
        s = schedule_with(
            "4.1",
            today=entry("2026-12-11", [(0, 1440, "NotPlanned")]),
            tomorrow=entry("2026-12-14", [(0, 300, "Definite"), (300, 1440, "NotPlanned")]),
        )
        self.assertFalse(collect_events(s, self.now(23, 50)))

    def test_dedup_and_real_minutes(self):
        s = schedule_with("1.1", today=entry("2026-12-11", [(0, 1080, "NotPlanned"), (1080, 1440, "Definite")]))
        now = self.now(17, 46)
        events = collect_events(s, now)
        pending = build_messages(events, now, set())
        self.assertEqual(len(pending), 1)
        self.assertIn("близько 14 хв", pending[0][1])
        self.assertEqual(build_messages(events, now, {pending[0][0]}), [])


if __name__ == "__main__":
    unittest.main()
