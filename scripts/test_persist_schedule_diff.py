import unittest

from persist_schedule_diff import persist_baselines


def entry(date="2026-12-08", start=120, end=240):
    return {
        "date": date,
        "status": "ScheduleApplies",
        "slots": [
            {"start": 0, "end": start, "type": "NotPlanned"},
            {"start": start, "end": end, "type": "Definite"},
            {"start": end, "end": 1440, "type": "NotPlanned"},
        ],
    }


class PersistentDiffBaselineTests(unittest.TestCase):
    def test_routine_poll_keeps_existing_highlight(self):
        old = {"1.1": {"today": entry(start=180)}}
        current = {"1.1": {"today": entry(start=180)}}
        previous = {"1.1": {"today": entry(start=120)}}
        result = persist_baselines(old, current, previous)
        self.assertEqual(result["1.1"]["today"], entry(start=120))

    def test_new_change_clears_previous_highlight_in_other_group(self):
        old = {
            "3.1": {"today": entry(start=180)},
            "5.1": {"today": entry(start=120)},
        }
        current = {
            "3.1": {"today": entry(start=180)},
            "5.1": {"today": entry(start=240)},
        }
        previous = {
            "3.1": {"today": entry(start=120)},
            "5.1": {"today": entry(start=120)},
        }
        result = persist_baselines(old, current, previous)
        # Group 3's old diff is cleared: baseline catches up to its current data.
        self.assertEqual(result["3.1"]["today"], entry(start=180))
        # Group 5 shows only the newly arrived change.
        self.assertEqual(result["5.1"]["today"], entry(start=120))

    def test_second_change_in_same_group_replaces_previous_diff(self):
        old = {"3.1": {"today": entry(start=180)}}
        current = {"3.1": {"today": entry(start=300)}}
        previous = {"3.1": {"today": entry(start=120)}}
        result = persist_baselines(old, current, previous)
        self.assertEqual(result["3.1"]["today"], entry(start=180))

    def test_new_calendar_day_clears_old_marks(self):
        old = {"1.1": {"today": entry(date="2026-12-08", start=120)}}
        current = {"1.1": {"today": entry(date="2026-12-09", start=180)}}
        previous = {"1.1": {"today": entry(date="2026-12-08", start=60)}}
        result = persist_baselines(old, current, previous)
        self.assertEqual(result["1.1"]["today"], entry(date="2026-12-09", start=180))

    def test_today_change_does_not_clear_tomorrow_highlight(self):
        old = {
            "1.1": {"today": entry(start=120), "tomorrow": entry(start=180)},
            "2.1": {"today": entry(start=120), "tomorrow": entry(start=180)},
        }
        current = {
            "1.1": {"today": entry(start=120), "tomorrow": entry(start=180)},
            "2.1": {"today": entry(start=240), "tomorrow": entry(start=180)},
        }
        previous = {
            "1.1": {"today": entry(start=120), "tomorrow": entry(start=120)},
            "2.1": {"today": entry(start=120), "tomorrow": entry(start=120)},
        }
        result = persist_baselines(old, current, previous)
        self.assertEqual(result["1.1"]["tomorrow"], entry(start=120))
        self.assertEqual(result["2.1"]["tomorrow"], entry(start=120))


if __name__ == "__main__":
    unittest.main()
