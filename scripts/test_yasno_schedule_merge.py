#!/usr/bin/env python3
"""Regression tests ensuring YASNO updates cannot erase a complete other day."""
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from merge_yasno_schedule import GROUPS, merge_day

TZ = ZoneInfo("Europe/Kyiv")
TODAY = datetime.now(TZ).date().isoformat()
TOMORROW = (datetime.now(TZ).date() + timedelta(days=1)).isoformat()

def make_day(updated="2026-12-09T22:15:00+02:00"):
    entry = {"date": TODAY, "status": "ScheduleApplies", "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}]}
    tomorrow = {"date": TOMORROW, "status": "ScheduleApplies", "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}]}
    return {g: {"today": dict(entry), "tomorrow": dict(tomorrow), "updatedOn": updated} for g in GROUPS}

class YasnoMergeTests(unittest.TestCase):
    def test_missing_tomorrow_does_not_erase_existing_complete_tomorrow(self):
        current, incoming = make_day(), make_day("2026-12-10T18:00:00+02:00")
        for g in GROUPS:
            incoming[g]["tomorrow"] = {"date": TOMORROW, "status": "WaitingForSchedule", "slots": []}
        changed, _ = merge_day(current, incoming, "today")
        self.assertTrue(changed)
        self.assertEqual(current["1.1"]["tomorrow"]["status"], "ScheduleApplies")

    def test_complete_tomorrow_is_accepted_when_current_is_waiting(self):
        current, incoming = make_day(), make_day("2026-12-10T18:00:00+02:00")
        for g in GROUPS:
            current[g]["tomorrow"] = {"date": TOMORROW, "status": "WaitingForSchedule", "slots": []}
        changed, _ = merge_day(current, incoming, "tomorrow")
        self.assertTrue(changed)
        self.assertEqual(current["18.1"]["tomorrow"]["status"], "ScheduleApplies")

    def test_older_candidate_does_not_replace_current_complete_day(self):
        current = make_day("2026-12-10T19:00:00+02:00")
        incoming = make_day("2026-12-10T18:00:00+02:00")
        changed, _ = merge_day(current, incoming, "today")
        self.assertFalse(changed)

    def test_emergency_status_is_not_overwritten(self):
        current, incoming = make_day(), make_day("2026-12-10T20:00:00+02:00")
        current["7.1"]["tomorrow"]["status"] = "EmergencyShutdowns"
        current["7.1"]["tomorrow"]["slots"] = []
        changed, _ = merge_day(current, incoming, "tomorrow")
        self.assertFalse(changed)


    def test_newer_yasno_can_fallback_when_no_dtek_snapshot_arrived_this_run(self):
        current, incoming = make_day("2026-12-10T19:00:00+02:00"), make_day("2026-12-10T20:00:00+02:00")
        for group in GROUPS:
            current[group]["today"]["source"] = "dtek-official"
        changed, _ = merge_day(current, incoming, "today")
        self.assertTrue(changed)
        self.assertEqual(current["1.1"]["today"]["source"], "dtek-official")

    def test_yasno_is_skipped_when_dtek_primary_marker_exists(self):
        from pathlib import Path
        marker = Path("dtek-primary-days.txt")
        try:
            marker.write_text("today\\n", encoding="utf-8")
            current, incoming = make_day(), make_day("2026-12-10T20:00:00+02:00")
            changed, reason = merge_day(current, incoming, "today")
            self.assertFalse(changed)
            self.assertIn("primary DTEK", reason)
        finally:
            marker.unlink(missing_ok=True)

    def test_partial_incoming_day_is_rejected(self):
        current, incoming = make_day(), make_day()
        incoming["18.1"]["tomorrow"] = {"date": TOMORROW, "status": "WaitingForSchedule", "slots": []}
        changed, _ = merge_day(current, incoming, "tomorrow")
        self.assertFalse(changed)

if __name__ == "__main__":
    unittest.main()
