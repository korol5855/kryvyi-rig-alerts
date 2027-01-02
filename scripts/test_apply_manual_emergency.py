#!/usr/bin/env python3
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from apply_manual_emergency import apply_manual_emergency

TZ = ZoneInfo("Europe/Kyiv")


class ManualEmergencyTests(unittest.TestCase):
    def test_manual_activation_marks_status_and_timestamp(self):
        requested = datetime(2027, 1, 2, 12, 30, tzinfo=TZ)
        schedule = {"1.1": {}}
        result = apply_manual_emergency(schedule, "activate", requested, "req-activate")
        status = result["emergencyStatus"]
        self.assertTrue(status["active"])
        self.assertTrue(status["manual"])
        self.assertEqual(status["manualAction"], "activate")
        self.assertEqual(status["manualRequestId"], "req-activate")
        self.assertEqual(status["updatedOn"], requested.isoformat())
        self.assertEqual(status["date"], "2027-01-02")

    def test_manual_cancellation_retains_emergency_date_and_marks_control(self):
        requested = datetime(2027, 1, 2, 13, 0, tzinfo=TZ)
        schedule = {
            "emergencyStatus": {
                "active": True,
                "date": "2027-01-01",
                "updatedOn": "2027-01-01T23:00:00+02:00",
                "source": "DTEK",
            }
        }
        result = apply_manual_emergency(schedule, "deactivate", requested, "req-deactivate")
        status = result["emergencyStatus"]
        self.assertFalse(status["active"])
        self.assertTrue(status["manual"])
        self.assertEqual(status["date"], "2027-01-01")
        self.assertEqual(status["cancelledOn"], requested.isoformat())
        self.assertEqual(status["manualRequestId"], "req-deactivate")

    def test_invalid_action_is_rejected(self):
        with self.assertRaises(ValueError):
            apply_manual_emergency({}, "toggle", datetime.now(TZ))


if __name__ == "__main__":
    unittest.main()
