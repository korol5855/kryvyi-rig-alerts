#!/usr/bin/env python3
"""Regression tests for group-targeted push notification payloads."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from build_push_payload import build_payload
from detect_schedule_changes import GROUPS

TZ = ZoneInfo("Europe/Kyiv")


def entry(day, kind):
    return {
        "date": day,
        "status": "ScheduleApplies",
        "slots": [{"start": 0, "end": 1440, "type": kind}],
    }


def complete_schedule(today, tomorrow, today_slots=None):
    result = {}
    for group in GROUPS:
        result[group] = {
            "today": {
                "date": today.isoformat(),
                "status": "ScheduleApplies",
                "slots": today_slots or [{"start": 0, "end": 1440, "type": "NotPlanned"}],
            },
            "tomorrow": entry(tomorrow.isoformat(), "NotPlanned"),
        }
    return result


class BuildPushPayloadTests(unittest.TestCase):
    def test_only_groups_with_real_changes_are_included(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        old = {
            group: {
                "today": entry(today.isoformat(), "NotPlanned"),
                "tomorrow": entry(tomorrow.isoformat(), "NotPlanned"),
            }
            for group in GROUPS
        }
        new = {
            group: {
                "today": entry(today.isoformat(), "Definite" if group == "1.1" else "NotPlanned"),
                "tomorrow": entry(tomorrow.isoformat(), "NotPlanned"),
            }
            for group in GROUPS
        }
        payload = build_payload(old, new)
        self.assertEqual(len(payload["changes"]), 1)
        self.assertEqual(payload["changes"][0]["kind"], "schedule_changed")
        self.assertEqual(payload["changes"][0]["day"], "today")
        self.assertEqual(payload["changes"][0]["groups"], ["1.1"])
        self.assertEqual(len(payload["changes"][0]["hash"]), 64)

    def test_first_confirmed_tomorrow_schedule_has_its_own_type(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        old = {
            group: {"today": entry(today.isoformat(), "NotPlanned")}
            for group in GROUPS
        }
        new = complete_schedule(today, tomorrow)
        payload = build_payload(old, new)
        tomorrow_changes = [item for item in payload["changes"] if item["day"] == "tomorrow"]
        self.assertEqual(len(tomorrow_changes), 1)
        self.assertEqual(tomorrow_changes[0]["kind"], "tomorrow_schedule")
        self.assertEqual(tomorrow_changes[0]["groups"], list(GROUPS))

    def test_emergency_start_creates_global_notification_without_changing_schedule(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        old = complete_schedule(today, tomorrow)
        new = complete_schedule(today, tomorrow)
        new["emergencyStatus"] = {"active": True, "date": today.isoformat(), "updatedOn": datetime.combine(today, datetime.min.time(), TZ).isoformat()}
        payload = build_payload(old, new)
        emergency = [item for item in payload["changes"] if item["kind"] == "emergency_started"]
        self.assertEqual(len(emergency), 1)
        self.assertEqual(emergency[0]["groups"], list(GROUPS))
        self.assertEqual(new["1.1"]["today"]["status"], "ScheduleApplies")

    def test_manual_metadata_change_does_not_repeat_active_emergency_push(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        old = complete_schedule(today, tomorrow)
        stamp = datetime.combine(today, datetime.min.time(), TZ).isoformat()
        old["emergencyStatus"] = {"active": True, "date": today.isoformat(), "updatedOn": stamp}
        new = complete_schedule(today, tomorrow)
        new["emergencyStatus"] = {
            **old["emergencyStatus"],
            "manual": True,
            "manualAction": "activate",
            "manualRequestedAt": stamp,
        }
        payload = build_payload(old, new)
        self.assertFalse(any(item["kind"].startswith("emergency_") for item in payload["changes"]))

    def test_emergency_cancellation_creates_global_notification(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        old = complete_schedule(today, tomorrow)
        old["emergencyStatus"] = {"active": True, "date": today.isoformat(), "updatedOn": datetime.combine(today, datetime.min.time(), TZ).isoformat()}
        new = complete_schedule(today, tomorrow)
        new["emergencyStatus"] = {**old["emergencyStatus"], "active": False, "cancelledOn": (datetime.combine(today, datetime.min.time(), TZ) + timedelta(minutes=10)).isoformat()}
        payload = build_payload(old, new)
        emergency = [item for item in payload["changes"] if item["kind"] == "emergency_cancelled"]
        self.assertEqual(len(emergency), 1)
        self.assertEqual(emergency[0]["groups"], list(GROUPS))

    def test_unchanged_schedule_does_not_create_change_notifications(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        schedule = complete_schedule(today, tomorrow)
        payload = build_payload(schedule, schedule)
        self.assertEqual(payload["changes"], [])
        self.assertEqual(payload["reminders"], [])

    def test_reminder_for_power_off_30_minutes_ahead(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        now = datetime.combine(today, datetime.min.time(), TZ) + timedelta(minutes=30)
        slots = [
            {"start": 0, "end": 60, "type": "NotPlanned"},
            {"start": 60, "end": 1440, "type": "Definite"},
        ]
        schedule = complete_schedule(today, tomorrow, slots)
        payload = build_payload(schedule, schedule, now)
        reminders = payload["reminders"]
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0]["kind"], "reminder_outage")
        self.assertEqual(reminders[0]["time"], "01:00")
        self.assertEqual(reminders[0]["groups"], list(GROUPS))

    def test_reminder_for_power_return_30_minutes_ahead(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        now = datetime.combine(today, datetime.min.time(), TZ) + timedelta(minutes=30)
        slots = [
            {"start": 0, "end": 60, "type": "Definite"},
            {"start": 60, "end": 1440, "type": "NotPlanned"},
        ]
        schedule = complete_schedule(today, tomorrow, slots)
        payload = build_payload(schedule, schedule, now)
        self.assertEqual(payload["reminders"][0]["kind"], "reminder_power")

    def test_no_reminder_outside_delivery_window(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        now = datetime.combine(today, datetime.min.time(), TZ) + timedelta(minutes=20)
        slots = [
            {"start": 0, "end": 60, "type": "NotPlanned"},
            {"start": 60, "end": 1440, "type": "Definite"},
        ]
        schedule = complete_schedule(today, tomorrow, slots)
        self.assertEqual(build_payload(schedule, schedule, now)["reminders"], [])

    def test_midnight_rollover_does_not_repeat_tomorrows_same_hours(self):
        today = datetime.now(TZ).date()
        yesterday = today - timedelta(days=1)
        tomorrow = today + timedelta(days=1)
        old = {
            group: {
                "today": entry(yesterday.isoformat(), "NotPlanned"),
                "tomorrow": entry(today.isoformat(), "Definite"),
            }
            for group in GROUPS
        }
        new = {
            group: {
                "today": entry(today.isoformat(), "Definite"),
                "tomorrow": {
                    "date": tomorrow.isoformat(),
                    "status": "WaitingForSchedule",
                    "slots": [],
                },
            }
            for group in GROUPS
        }
        self.assertEqual(build_payload(old, new)["changes"], [])


if __name__ == "__main__":
    unittest.main()
