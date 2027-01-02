#!/usr/bin/env python3
import unittest

from schedule_commit_needed import has_meaningful_change, schedule_signature


def make_schedule():
    return {
        f"{n}.1": {
            "today": {
                "date": "2026-12-08",
                "status": "ScheduleApplies",
                "updatedOn": "2026-12-08T10:00:00+02:00",
                "slots": [
                    {"start": 0, "end": 120, "type": "NotPlanned"},
                    {"start": 120, "end": 240, "type": "Definite"},
                    {"start": 240, "end": 1440, "type": "NotPlanned"},
                ],
            },
            "tomorrow": {"date": "2026-12-09", "status": "WaitingForSchedule", "slots": []},
            "updatedOn": "2026-12-08T10:00:00+02:00",
        }
        for n in range(1, 19)
    }


class ScheduleCommitNeededTests(unittest.TestCase):
    def test_source_timestamp_only_change_does_not_commit(self):
        old = make_schedule()
        new = make_schedule()
        for group in new.values():
            group["updatedOn"] = "2026-12-08T10:05:00+02:00"
            group["today"]["updatedOn"] = "2026-12-08T10:05:00+02:00"
        self.assertFalse(has_meaningful_change(old, new))

    def test_emergency_activation_and_cancellation_require_commit(self):
        old = make_schedule()
        new = make_schedule()
        new["emergencyStatus"] = {"active": True, "date": "2026-12-08"}
        self.assertTrue(has_meaningful_change(old, new))
        old = new
        new = make_schedule()
        new["emergencyStatus"] = {"active": False, "date": "2026-12-08"}
        self.assertTrue(has_meaningful_change(old, new))

    def test_manual_emergency_control_metadata_requires_commit(self):
        old = make_schedule()
        new = make_schedule()
        old["emergencyStatus"] = {"active": True, "date": "2026-12-08"}
        new["emergencyStatus"] = {
            "active": True,
            "date": "2026-12-08",
            "manual": True,
            "manualAction": "activate",
            "manualRequestedAt": "2026-12-08T10:05:00+02:00",
        }
        self.assertTrue(has_meaningful_change(old, new))

    def test_changed_outage_interval_requires_commit(self):
        old = make_schedule()
        new = make_schedule()
        new["3.1"]["today"]["slots"][1]["end"] = 300
        new["3.1"]["today"]["slots"][2]["start"] = 300
        self.assertTrue(has_meaningful_change(old, new))

    def test_status_or_date_change_requires_commit(self):
        old = make_schedule()
        new = make_schedule()
        new["7.1"]["tomorrow"]["status"] = "NoOutages"
        self.assertTrue(has_meaningful_change(old, new))

    def test_previous_schedule_semantic_change_requires_commit(self):
        old = make_schedule()
        new = make_schedule()
        old_previous = make_schedule()
        new_previous = make_schedule()
        new_previous["2.1"]["today"]["slots"][1]["start"] = 150
        self.assertTrue(has_meaningful_change(old, new, old_previous, new_previous))

    def test_previous_schedule_timestamp_only_change_does_not_commit(self):
        old = make_schedule()
        new = make_schedule()
        old_previous = make_schedule()
        new_previous = make_schedule()
        new_previous["2.1"]["updatedOn"] = "2026-12-08T23:59:00+02:00"
        self.assertFalse(has_meaningful_change(old, new, old_previous, new_previous))

    def test_missing_and_empty_metadata_have_stable_signature(self):
        old = make_schedule()
        new = make_schedule()
        old["1.1"].pop("updatedOn")
        new["1.1"]["updatedOn"] = "2026-12-08T23:59:00+02:00"
        self.assertEqual(schedule_signature(old), schedule_signature(new))


if __name__ == "__main__":
    unittest.main()
