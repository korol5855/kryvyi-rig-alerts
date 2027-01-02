#!/usr/bin/env python3
"""Regression tests for ordered, timestamp-aware DTEK/YASNO source selection."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from merge_dtek_fallback import (
    GROUPS,
    KR_ALERTS_USER_AGENT,
    configure_source_user_agent,
    dtek_response_diagnostics,
    day_is_complete,
    is_global_emergency,
    mirror_attention_text,
    mirror_source_timestamp,
    parse_source_time,
    should_replace_day,
    source_poll_due,
    source_poll_interval,
    validate_dtek_local_proxy_url,
    validate_local_provider_proxy_url,
    validate_provider_proxy_required,
    create_provider_proxy_session,
    ProviderProxySession,
    svitlo_proxy_group_slots,
    svitlo_proxy_timestamp,
    select_latest_candidates,
    source_emergency_is_newer_than_manual,
    is_global_emergency_notice,
    dtek_data_api_candidates,
    dtek_railway_bridge_candidates,
    validate_dtek_data_api_base_url,
    validate_dtek_data_api_service_token,
)

TZ = ZoneInfo("Europe/Kyiv")
DATE = "2026-12-08"


def sample_schedule(timestamp="2026-12-07T10:00:00+02:00", status="ScheduleApplies", date_text=DATE):
    return {
        group: {
            "updatedOn": timestamp,
            "tomorrow": {
                "date": date_text + "T00:00:00+02:00",
                "status": status,
                "source": "yasno",
                "sourceUpdatedOn": timestamp,
                "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}]
                if status == "ScheduleApplies" else [],
            },
        }
        for group in GROUPS
    }


class FakeDay:
    def __init__(self, notes=(), unknown=None, possible_groups=(), updated_at=None):
        self.groups = {group: () for group in GROUPS}
        self.unknown = unknown or {}
        self.notes = tuple(notes)
        self.updated_at = updated_at or datetime(2026, 12, 7, 10, tzinfo=TZ)
        self._possible_groups = set(possible_groups)

    def outages(self, group):
        return (SimpleNamespace(possible=True),) if group in self._possible_groups else ()


class RailwayDtekBridgeTests(unittest.TestCase):
    def _payload(self):
        timestamp = "2026-12-07T10:00:00+02:00"
        groups = {}
        for group in GROUPS:
            if group == "1.1":
                intervals = [
                    {"start": 0, "end": 570, "type": "NotPlanned"},
                    {"start": 570, "end": 600, "type": "Definite"},
                    {"start": 600, "end": 1440, "type": "NotPlanned"},
                ]
            else:
                intervals = [{"start": 0, "end": 1440, "type": "NotPlanned"}]
            groups[group] = {
                "slots": intervals,
                "date": DATE + "T00:00:00+02:00",
                "status": "ScheduleApplies",
                "source": "svitlo-dtek-proxy",
                "sourceUpdatedOn": timestamp,
            }
        return {
            "regionId": "dnipropetrovsk",
            "source": "svitlo-dtek-proxy",
            "slotMinutes": 30,
            "lastUpdated": timestamp,
            "today": "2026-12-07",
            "schedule": {DATE: groups},
        }

    def test_bridge_parser_preserves_a_half_hour_boundary(self):
        payload = self._payload()
        now = datetime(2026, 12, 7, 10, 1, tzinfo=TZ)
        day = datetime.strptime(DATE, "%Y-%m-%d").date()

        candidates = dtek_railway_bridge_candidates(payload, now, {day})

        self.assertIn(day, candidates)
        schedule, source_name, emergency = candidates[day]
        self.assertEqual(source_name, "DTEK Railway bridge")
        self.assertFalse(emergency)
        outages = schedule.outages("1.1")
        self.assertEqual(
            [
                (outage.start.hour * 60 + outage.start.minute,
                 outage.end.hour * 60 + outage.end.minute)
                for outage in outages
            ],
            [(570, 600)],
        )
        self.assertEqual(schedule.outages("2.1"), ())

    def test_bridge_parser_keeps_schedule_and_emergency_flag_together(self):
        payload = self._payload()
        payload["emergency"] = True
        payload["lastUpdated"] = "2026-12-08T10:00:00+02:00"
        for group in GROUPS:
            payload["schedule"][DATE][group]["sourceUpdatedOn"] = payload["lastUpdated"]
        now = datetime(2026, 12, 8, 10, 1, tzinfo=TZ)
        day = datetime.strptime(DATE, "%Y-%m-%d").date()
        candidates = dtek_railway_bridge_candidates(payload, now, {day})
        self.assertIn(day, candidates)
        schedule, _, emergency = candidates[day]
        self.assertTrue(emergency)
        self.assertTrue(schedule.emergency_status)
        self.assertEqual(set(schedule.groups), set(GROUPS))
        self.assertEqual(schedule.outages("1.1")[0].start.hour * 60 + schedule.outages("1.1")[0].start.minute, 570)

    def test_bridge_parser_keeps_emergency_notice_when_no_schedule_is_published(self):
        payload = self._payload()
        payload["emergency"] = True
        payload["lastUpdated"] = "2026-12-08T10:00:00+02:00"
        payload["schedule"] = {}
        now = datetime(2026, 12, 8, 10, 1, tzinfo=TZ)
        day = datetime.strptime(DATE, "%Y-%m-%d").date()
        candidates = dtek_railway_bridge_candidates(payload, now, {day})
        self.assertIn(day, candidates)
        schedule, _, emergency = candidates[day]
        self.assertTrue(emergency)
        self.assertEqual(schedule.groups, {})

    def test_bridge_parser_rejects_incomplete_interval_coverage(self):
        payload = self._payload()
        payload["schedule"][DATE]["18.1"]["slots"] = [
            {"start": 30, "end": 1440, "type": "NotPlanned"}
        ]
        now = datetime(2026, 12, 7, 10, 1, tzinfo=TZ)
        day = datetime.strptime(DATE, "%Y-%m-%d").date()

        self.assertEqual(dtek_railway_bridge_candidates(payload, now, {day}), {})

    def test_bridge_parser_rejects_stale_snapshots(self):
        payload = self._payload()
        payload["lastUpdated"] = "2026-12-07T09:00:00+02:00"
        now = datetime(2026, 12, 7, 10, 1, tzinfo=TZ)
        day = datetime.strptime(DATE, "%Y-%m-%d").date()

        self.assertEqual(dtek_railway_bridge_candidates(payload, now, {day}), {})


class SourceUserAgentTests(unittest.TestCase):
    def test_official_dtek_request_uses_kr_alerts_identity(self):
        http = SimpleNamespace(user_agent=None)
        http.set_user_agent = lambda value: setattr(http, "user_agent", value)
        source = SimpleNamespace(name="DTEK DNEM")

        configured = configure_source_user_agent(http, source)

        self.assertTrue(configured)
        self.assertEqual(http.user_agent, KR_ALERTS_USER_AGENT)
        self.assertIn("korol5855/kryvyi-rig-alerts", http.user_agent)

    def test_yasno_keeps_the_library_default_user_agent(self):
        http = SimpleNamespace(user_agent=None)
        http.set_user_agent = lambda value: setattr(http, "user_agent", value)
        source = SimpleNamespace(name="YASNO")

        configured = configure_source_user_agent(http, source)

        self.assertFalse(configured)
        self.assertIsNone(http.user_agent)

    def test_mirror_keeps_the_library_default_user_agent(self):
        http = SimpleNamespace(user_agent=None)
        http.set_user_agent = lambda value: setattr(http, "user_agent", value)
        source = SimpleNamespace(name="outage-data-ua dnipro")

        configured = configure_source_user_agent(http, source)

        self.assertFalse(configured)
        self.assertIsNone(http.user_agent)

    def test_dtek_403_diagnostics_identify_imperva_without_logging_cookies(self):
        class FakeResponse:
            status = 403
            url = "https://www.dtek-dnem.com.ua/ua/shutdowns"
            body = b"<html>Request unsuccessful. Incapsula incident ID</html>"
            headers = {
                "Server": "Imperva",
                "Content-Type": "text/html",
                "Set-Cookie": "private-session=do-not-log",
            }

            def text(self):
                return self.body.decode("utf-8")

        summary = dtek_response_diagnostics(FakeResponse())

        self.assertIn("status=403", summary)
        self.assertIn("body_markers=imperva", summary)
        self.assertIn("server=Imperva", summary)
        self.assertNotIn("Set-Cookie", summary)
        self.assertNotIn("private-session", summary)

    def test_dtek_403_diagnostics_do_not_guess_a_blocking_vendor(self):
        class FakeResponse:
            status = 403
            url = "https://www.dtek-dnem.com.ua/ua/shutdowns"
            body = b"<html>Forbidden</html>"
            headers = {"Content-Type": "text/html"}

            def text(self):
                return self.body.decode("utf-8")

        summary = dtek_response_diagnostics(FakeResponse())

        self.assertIn("body_markers=access-denied", summary)
        self.assertNotIn("imperva", summary)
        self.assertNotIn("cloudflare", summary)


class MultiSourceSelectionTests(unittest.TestCase):
    def test_newest_provider_snapshot_wins_even_when_it_is_not_first_in_registry(self):
        earlier_day = DATE
        yasno = FakeDay(updated_at=parse_source_time("2026-12-07T10:00:00+02:00"))
        dtek_page = FakeDay(updated_at=parse_source_time("2026-12-07T10:02:00+02:00"))
        dtek_mirror = FakeDay(updated_at=parse_source_time("2026-12-07T10:04:00+02:00"))

        selected = select_latest_candidates([
            (SimpleNamespace(name="YASNO 3/301"), {
                earlier_day: (yasno, "YASNO 3/301", False),
            }),
            (SimpleNamespace(name="DTEK DNEM"), {
                earlier_day: (dtek_page, "DTEK DNEM", False),
            }),
            (SimpleNamespace(name="outage-data-ua dnipro"), {
                earlier_day: (dtek_mirror, "outage-data-ua dnipro", False),
            }),
        ])

        self.assertEqual(selected[earlier_day][1], "multi-source")
        self.assertIs(selected[earlier_day][0], dtek_mirror)

    def test_dtek_official_wins_timestamp_tie_over_mirror_and_yasno(self):
        stamp = "2026-12-07T10:04:00+02:00"
        selected = select_latest_candidates([
            (SimpleNamespace(name="outage-data-ua dnipro"), {
                DATE: (FakeDay(updated_at=parse_source_time(stamp)), "outage-data-ua dnipro", False),
            }),
            (SimpleNamespace(name="YASNO 3/301"), {
                DATE: (FakeDay(updated_at=parse_source_time(stamp)), "YASNO 3/301", False),
            }),
            (SimpleNamespace(name="DTEK DNEM"), {
                DATE: (FakeDay(updated_at=parse_source_time(stamp)), "DTEK DNEM", False),
            }),
        ])

        self.assertEqual(selected[DATE][1], "multi-source")

    def test_today_and_tomorrow_choose_sources_independently(self):
        today = "2026-12-07"
        tomorrow = "2026-12-08"
        selected = select_latest_candidates([
            (SimpleNamespace(name="YASNO 3/301"), {
                today: (
                    FakeDay(updated_at=parse_source_time("2026-12-07T10:05:00+02:00")),
                    "YASNO 3/301", False,
                ),
                tomorrow: (
                    FakeDay(updated_at=parse_source_time("2026-12-07T10:01:00+02:00")),
                    "YASNO 3/301", False,
                ),
            }),
            (SimpleNamespace(name="DTEK DNEM"), {
                today: (
                    FakeDay(updated_at=parse_source_time("2026-12-07T10:02:00+02:00")),
                    "DTEK DNEM", False,
                ),
                tomorrow: (
                    FakeDay(updated_at=parse_source_time("2026-12-07T10:04:00+02:00")),
                    "DTEK DNEM", False,
                ),
            }),
        ])

        self.assertEqual(selected[today][1], "multi-source")
        self.assertEqual(selected[tomorrow][1], "multi-source")
        self.assertEqual(
            selected[today][0].updated_at,
            parse_source_time("2026-12-07T10:05:00+02:00"),
        )
        self.assertEqual(
            selected[tomorrow][0].updated_at,
            parse_source_time("2026-12-07T10:04:00+02:00"),
        )

    def test_identical_schedule_from_two_sources_is_coalesced(self):
        stamp = "2026-12-07T10:04:00+02:00"
        a = FakeDay(updated_at=parse_source_time(stamp))
        b = FakeDay(updated_at=parse_source_time(stamp))
        selected = select_latest_candidates([
            (SimpleNamespace(name="YASNO 3/301"), {
                DATE: (a, "YASNO 3/301", False),
            }),
            (SimpleNamespace(name="DTEK DNEM"), {
                DATE: (b, "DTEK DNEM", False),
            }),
        ])
        self.assertEqual(selected[DATE][1], "multi-source")
        self.assertEqual(selected[DATE][0].updated_at, parse_source_time(stamp))

    def test_identical_schedule_is_coalesced_even_when_transport_timestamps_differ(self):
        earlier = FakeDay(updated_at=parse_source_time("2026-12-07T10:03:00+02:00"))
        later = FakeDay(updated_at=parse_source_time("2026-12-07T10:04:00+02:00"))
        selected = select_latest_candidates([
            (SimpleNamespace(name="YASNO 3/301"), {
                DATE: (earlier, "YASNO 3/301", False),
            }),
            (SimpleNamespace(name="Svitlo DTEK proxy"), {
                DATE: (later, "Svitlo DTEK proxy", False),
            }),
        ])
        self.assertEqual(selected[DATE][1], "multi-source")
        self.assertIs(selected[DATE][0], later)

    def test_identical_schedule_from_three_sources_is_coalesced_once(self):
        stamp = "2026-12-07T10:04:00+02:00"
        sources = ("YASNO 3/301", "DTEK DNEM", "Svitlo DTEK proxy")
        results = [
            (SimpleNamespace(name=name), {
                DATE: (FakeDay(updated_at=parse_source_time(stamp)), name, False),
            })
            for name in sources
        ]
        selected = select_latest_candidates(results)
        self.assertEqual(selected[DATE][1], "multi-source")
        self.assertEqual(len(selected), 1)

    def test_newest_timestamp_wins_when_sources_have_different_publications(self):
        older = FakeDay(updated_at=parse_source_time("2026-12-07T10:03:00+02:00"))
        newer = FakeDay(
            updated_at=parse_source_time("2026-12-07T10:04:00+02:00"),
            possible_groups={"8.1"},
        )
        selected = select_latest_candidates([
            (SimpleNamespace(name="YASNO 3/301"), {
                DATE: (older, "YASNO 3/301", False),
            }),
            (SimpleNamespace(name="DTEK DNEM"), {
                DATE: (newer, "DTEK DNEM", False),
            }),
        ])
        self.assertEqual(selected[DATE][1], "DTEK DNEM")
        self.assertIs(selected[DATE][0], newer)

    def test_conflicting_newest_content_with_same_timestamp_is_rejected(self):
        stamp = "2026-12-07T10:04:00+02:00"
        a = FakeDay(updated_at=parse_source_time(stamp))
        b = FakeDay(
            updated_at=parse_source_time(stamp),
            possible_groups={"8.1"},
        )
        selected = select_latest_candidates([
            (SimpleNamespace(name="YASNO 3/301"), {
                DATE: (a, "YASNO 3/301", False),
            }),
            (SimpleNamespace(name="DTEK DNEM"), {
                DATE: (b, "DTEK DNEM", False),
            }),
        ])
        self.assertNotIn(DATE, selected)

    def test_newer_confirmed_source_replaces_current_snapshot(self):
        schedule = sample_schedule()
        replace, _ = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00"
        )
        self.assertTrue(replace)

    def test_older_source_does_not_replace_current_snapshot(self):
        schedule = sample_schedule()
        replace, _ = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T09:59:00+02:00"
        )
        self.assertFalse(replace)

    def test_equal_timestamp_does_not_rewrite_current_snapshot(self):
        schedule = sample_schedule()
        replace, _ = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T10:00:00+02:00"
        )
        self.assertFalse(replace)

    def test_newer_schedule_can_refresh_while_global_emergency_is_active(self):
        schedule = sample_schedule(timestamp="2026-12-07T10:00:00+02:00")
        schedule["emergencyStatus"] = {
            "active": True, "date": DATE,
            "updatedOn": "2026-12-07T10:05:00+02:00",
        }
        replace, _ = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T10:03:00+02:00"
        )
        self.assertTrue(replace)

    def test_manual_emergency_decision_ignores_older_provider_signal(self):
        manual = {
            "active": False,
            "manual": True,
            "manualRequestedAt": "2026-12-08T10:05:00+02:00",
        }
        candidate = parse_source_time("2026-12-08T10:04:00+02:00")
        self.assertFalse(source_emergency_is_newer_than_manual(manual, candidate))

    def test_manual_emergency_decision_ignores_equal_timestamp_provider_signal(self):
        manual = {
            "active": True,
            "manual": True,
            "manualRequestedAt": "2026-12-08T10:05:00+02:00",
        }
        candidate = parse_source_time("2026-12-08T10:05:00+02:00")
        self.assertFalse(source_emergency_is_newer_than_manual(manual, candidate))

    def test_newer_provider_signal_releases_manual_emergency_decision(self):
        manual = {
            "active": False,
            "manual": True,
            "manualRequestedAt": "2026-12-08T10:05:00+02:00",
        }
        candidate = parse_source_time("2026-12-08T10:06:00+02:00")
        self.assertTrue(source_emergency_is_newer_than_manual(manual, candidate))

    def test_unknown_provider_timestamp_cannot_override_manual_emergency_decision(self):
        manual = {
            "active": True,
            "manual": True,
            "manualRequestedAt": "2026-12-08T10:05:00+02:00",
        }
        self.assertFalse(source_emergency_is_newer_than_manual(manual, None))

    def test_newer_confirmed_schedule_can_clear_an_old_emergency_state(self):
        schedule = sample_schedule(
            timestamp="2026-12-07T10:00:00+02:00",
            status="EmergencyShutdowns",
        )
        replace, _ = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00"
        )
        self.assertTrue(replace)

    def test_confirmed_schedule_can_clear_legacy_emergency_without_timestamp(self):
        schedule = sample_schedule(status="EmergencyShutdowns")
        for group in GROUPS:
            schedule[group]["tomorrow"].pop("sourceUpdatedOn")
            schedule[group].pop("updatedOn")
        replace, _ = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00"
        )
        self.assertTrue(replace)

    def test_stale_calendar_entry_does_not_block_current_date_candidate(self):
        schedule = sample_schedule(date_text="2026-12-07")
        replace, reason = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T08:00:00+02:00"
        )
        self.assertTrue(replace)
        self.assertIn("no current published snapshot", reason)

    def test_missing_current_timestamp_does_not_allow_blind_override(self):
        schedule = sample_schedule(timestamp=None)
        for group in GROUPS:
            schedule[group]["tomorrow"].pop("sourceUpdatedOn")
            schedule[group].pop("updatedOn")
        replace, _ = should_replace_day(
            schedule, "tomorrow", DATE, "2026-12-07T11:00:00+02:00"
        )
        self.assertFalse(replace)

    def test_candidate_timestamp_must_include_timezone(self):
        self.assertIsNone(parse_source_time("2026-12-07T10:00:00"))
        self.assertIsNotNone(parse_source_time("2026-12-07T10:00:00+02:00"))

    def test_provider_poll_intervals_respect_the_source_registry(self):
        sources = [
            SimpleNamespace(name="YASNO 3/301", min_interval=180),
            SimpleNamespace(name="DTEK DNEM", min_interval=300),
            SimpleNamespace(name="outage-data-ua dnipro", min_interval=300),
            SimpleNamespace(name="Svitlo DTEK proxy", min_interval=60),
            SimpleNamespace(name="future fifth source", min_interval=900),
        ]
        self.assertEqual(
            [source_poll_interval(source) for source in sources],
            [180, 300, 300, 60, 900],
        )

    def test_dtek_and_mirror_are_polled_on_their_five_minute_boundary(self):
        dtek = SimpleNamespace(name="DTEK DNEM", min_interval=300)
        mirror = SimpleNamespace(name="outage-data-ua dnipro", min_interval=300)
        one_minute = "1970-01-01T00:01:00+00:00"
        five_minutes = "1970-01-01T00:05:00+00:00"
        for source in (dtek, mirror):
            interval = source_poll_interval(source)
            self.assertFalse(source_poll_due("repository_dispatch", one_minute, interval))
            self.assertTrue(source_poll_due("repository_dispatch", five_minutes, interval))

    def test_yasno_is_polled_on_its_three_minute_boundary(self):
        source = SimpleNamespace(name="YASNO 3/301", min_interval=180)
        interval = source_poll_interval(source)
        self.assertEqual(interval, 180)
        self.assertTrue(source_poll_due(
            "repository_dispatch", "1970-01-01T00:03:00+00:00", interval
        ))
        self.assertFalse(source_poll_due(
            "repository_dispatch", "1970-01-01T00:04:00+00:00", interval
        ))

    def test_svitlo_dtek_proxy_is_polled_every_minute(self):
        source = SimpleNamespace(name="Svitlo DTEK proxy", min_interval=60)
        self.assertEqual(source_poll_interval(source), 60)
        self.assertTrue(source_poll_due(
            "repository_dispatch",
            "2026-12-31T01:41:38+00:00",
            source_poll_interval(source),
        ))

    def test_sources_without_a_valid_interval_keep_the_one_minute_floor(self):
        self.assertEqual(source_poll_interval(SimpleNamespace(name="unknown")), 60)
        self.assertEqual(source_poll_interval(SimpleNamespace(min_interval="invalid")), 60)
        self.assertEqual(source_poll_interval(SimpleNamespace(min_interval=0)), 60)

    def test_svitlo_proxy_timestamp_uses_worker_generation_time(self):
        timestamp = svitlo_proxy_timestamp({"timestamp": 1798677600000})
        self.assertEqual(
            timestamp,
            datetime.fromtimestamp(1798677600, TZ),
        )
        self.assertIsNone(svitlo_proxy_timestamp({"timestamp": None}))
        self.assertIsNone(svitlo_proxy_timestamp({}))

    def test_svitlo_proxy_requires_all_48_half_hour_cells(self):
        slots = {
            f"{hour:02d}:{minute:02d}": 1
            for hour in range(24)
            for minute in (0, 30)
        }
        self.assertEqual(svitlo_proxy_group_slots({"2026-12-08": slots}, DATE), [1] * 48)
        incomplete = dict(slots)
        incomplete.pop("23:30")
        self.assertIsNone(svitlo_proxy_group_slots({"2026-12-08": incomplete}, DATE))
        invalid = dict(slots)
        invalid["12:00"] = 0
        self.assertIsNone(svitlo_proxy_group_slots({"2026-12-08": invalid}, DATE))

    def test_dtek_official_html_wins_timestamp_tie_over_svitlo_proxy_and_mirror(self):
        stamp = "2026-12-07T10:04:00+02:00"
        selected = select_latest_candidates([
            (SimpleNamespace(name="Svitlo DTEK proxy"), {
                DATE: (FakeDay(updated_at=parse_source_time(stamp)), "Svitlo DTEK proxy", False),
            }),
            (SimpleNamespace(name="outage-data-ua dnipro"), {
                DATE: (FakeDay(updated_at=parse_source_time(stamp)), "outage-data-ua dnipro", False),
            }),
            (SimpleNamespace(name="DTEK DNEM"), {
                DATE: (FakeDay(updated_at=parse_source_time(stamp)), "DTEK DNEM", False),
            }),
        ])
        self.assertEqual(selected[DATE][1], "multi-source")

    def test_yasno_dtek_mirror_and_proxy_poll_on_declared_intervals(self):
        sources = [
            (
                SimpleNamespace(name="YASNO 3/301", min_interval=180),
                "1970-01-01T00:03:38+00:00",
                "1970-01-01T00:02:38+00:00",
            ),
            (
                SimpleNamespace(name="DTEK DNEM", min_interval=300),
                "1970-01-01T00:05:38+00:00",
                "1970-01-01T00:04:38+00:00",
            ),
            (
                SimpleNamespace(name="outage-data-ua dnipro", min_interval=300),
                "1970-01-01T00:05:38+00:00",
                "1970-01-01T00:04:38+00:00",
            ),
            (
                SimpleNamespace(name="Svitlo DTEK proxy", min_interval=60),
                "1970-01-01T00:01:38+00:00",
                "1970-01-01T00:00:38+00:00",
            ),
        ]
        for source, scheduled_at, before_boundary in sources:
            interval = source_poll_interval(source)
            self.assertEqual(interval, source.min_interval)
            self.assertTrue(source_poll_due("repository_dispatch", scheduled_at, interval))
            # A one-minute source is due on every minute boundary by definition.
            if interval > 60:
                self.assertFalse(source_poll_due(
                    "repository_dispatch", before_boundary, interval
                ))

    def test_dispatch_seconds_do_not_prevent_minute_boundary_polling(self):
        three_minutes_plus_38s = "1970-01-01T00:03:38+00:00"
        five_minutes_plus_38s = "1970-01-01T00:05:38+00:00"
        four_minutes_plus_38s = "1970-01-01T00:04:38+00:00"

        self.assertTrue(source_poll_due("repository_dispatch", three_minutes_plus_38s, 180))
        self.assertFalse(source_poll_due("repository_dispatch", three_minutes_plus_38s, 300))
        self.assertFalse(source_poll_due("repository_dispatch", five_minutes_plus_38s, 180))
        self.assertTrue(source_poll_due("repository_dispatch", five_minutes_plus_38s, 300))
        self.assertFalse(source_poll_due("repository_dispatch", four_minutes_plus_38s, 180))
        self.assertFalse(source_poll_due("repository_dispatch", four_minutes_plus_38s, 300))

    def test_manual_and_push_runs_can_poll_immediately(self):
        self.assertTrue(source_poll_due("push", "", 300))
        self.assertTrue(source_poll_due("workflow_dispatch", "", 300))

    def test_repository_dispatch_without_timestamp_fails_closed(self):
        self.assertFalse(source_poll_due("repository_dispatch", "", 300))
        self.assertFalse(source_poll_due("repository_dispatch", "not-a-date", 300))

    def test_mirror_uses_successful_status_timestamp_when_fact_update_is_null(self):
        payload = {
            "lastUpdated": "2026-12-30T09:11:18.360Z",
            "lastUpdateStatus": {
                "ok": True,
                "code": 200,
                "at": "2026-12-30T09:11:18.360Z",
            },
            "fact": {"update": None},
        }
        timestamp = mirror_source_timestamp(payload)
        self.assertEqual(
            timestamp,
            datetime(2026, 12, 30, 9, 11, 18, 360000, tzinfo=timezone.utc),
        )
        self.assertTrue(day_is_complete(FakeDay(updated_at=timestamp))[0])

    def test_mirror_rejects_failed_or_unverified_update_status(self):
        self.assertIsNone(mirror_source_timestamp({
            "lastUpdated": "2026-12-30T09:11:18Z",
            "lastUpdateStatus": {"ok": False, "code": 403},
        }))
        self.assertIsNone(mirror_source_timestamp({
            "lastUpdated": "2026-12-30T09:11:18Z",
            "lastUpdateStatus": {"ok": True, "code": 503},
        }))
        self.assertIsNone(mirror_source_timestamp({
            "lastUpdated": "2026-12-30T09:11:18Z",
        }))

    def test_mirror_attention_banner_is_preserved_for_logs(self):
        message = "Повідомлено про аварію або масові відключення. Графік може не діяти."
        self.assertEqual(
            mirror_attention_text({"attention": {"text": message}}),
            message,
        )
        self.assertEqual(mirror_attention_text({"attention": message}), message)
        self.assertEqual(mirror_attention_text({"attention": None}), "")

    def test_incomplete_groups_are_rejected(self):
        candidate = FakeDay()
        candidate.groups.pop("18.1")
        self.assertFalse(day_is_complete(candidate)[0])

    def test_unknown_groups_are_rejected(self):
        candidate = FakeDay(unknown={"18.1": "Нерозпізнаний графік"})
        self.assertFalse(day_is_complete(candidate)[0])

    def test_possible_outages_are_rejected(self):
        candidate = FakeDay(possible_groups={"8.1"})
        self.assertFalse(day_is_complete(candidate)[0])

    def test_operator_attention_notice_is_not_treated_as_confirmed_schedule(self):
        candidate = FakeDay(notes=("Екстрені відключення. Плановий графік не діє.",))
        complete, reason = day_is_complete(candidate)
        self.assertFalse(complete)
        self.assertIn("attention notice", reason)

    def test_global_emergency_banner_is_detected(self):
        candidate = FakeDay(
            notes=("Екстрені відключення. Плановий графік не діє.",)
        )
        self.assertTrue(is_global_emergency(candidate))

    def test_emergency_status_for_all_groups_is_detected(self):
        candidate = FakeDay(
            unknown={group: "Екстрені відключення" for group in GROUPS}
        )
        self.assertTrue(is_global_emergency(candidate))

    def test_partial_emergency_notice_is_not_mistaken_for_network_wide_emergency(self):
        candidate = FakeDay(
            notes=("У м. Дніпро введені екстрені відключення.",)
        )
        self.assertFalse(is_global_emergency(candidate))

    def test_raw_global_emergency_banner_with_split_sentences_is_detected(self):
        self.assertTrue(is_global_emergency_notice(
            "Екстрені відключення. Плановий графік не діє."
        ))

    def test_raw_city_specific_emergency_banner_is_not_global(self):
        self.assertFalse(is_global_emergency_notice(
            "У м. Дніпро введені екстрені відключення. Плановий графік не діє."
        ))

    def test_raw_regional_emergency_banner_is_not_global(self):
        self.assertFalse(is_global_emergency_notice(
            "У Дніпровському районі введені екстрені відключення. Плановий графік не діє."
        ))



class DtekDataApiTests(unittest.TestCase):
    def setUp(self):
        self.day = datetime(2026, 12, 8, tzinfo=TZ).date()
        self.updated = "2026-12-08T08:15:00+02:00"

    def public_payload(self):
        groups = {
            f"GPV{number}.1": {
                "hours": {
                    str(hour): ("no" if hour in (7, 8, 19, 20) else "yes")
                    for hour in range(1, 25)
                }
            }
            for number in range(1, 19)
        }
        timestamp = int(datetime(2026, 12, 8, tzinfo=TZ).timestamp())
        return {
            "source_update": self.updated,
            "slot_minutes": 60,
            "schedule_source": {
                "kind": "primary",
                "name": "ДТЕК",
                "updated_at": self.updated,
                "confirmed": True,
            },
            "days": {
                str(timestamp): {
                    "date": "2026-12-08",
                    "groups": groups,
                }
            },
        }

    def test_public_today_payload_becomes_complete_18_group_candidate(self):
        candidates = dtek_data_api_candidates(self.public_payload(), {self.day})
        self.assertIn(self.day, candidates)
        schedule, source, emergency = candidates[self.day]
        self.assertEqual(source, "DTEK Data API")
        self.assertFalse(emergency)
        self.assertEqual(set(schedule.groups), set(GROUPS))
        self.assertEqual(schedule.updated_at, parse_source_time(self.updated))

    def test_public_payload_rejects_missing_group(self):
        payload = self.public_payload()
        day = next(iter(payload["days"].values()))
        day["groups"].pop("GPV18.1")
        self.assertEqual(dtek_data_api_candidates(payload, {self.day}), {})

    def test_public_payload_rejects_uncertain_hour(self):
        payload = self.public_payload()
        day = next(iter(payload["days"].values()))
        day["groups"]["GPV8.1"]["hours"]["7"] = "maybe"
        self.assertEqual(dtek_data_api_candidates(payload, {self.day}), {})

    def test_public_payload_rejects_unconfirmed_source(self):
        payload = self.public_payload()
        payload["schedule_source"]["confirmed"] = False
        self.assertEqual(dtek_data_api_candidates(payload, {self.day}), {})

    def test_public_payload_requires_publication_timestamp(self):
        payload = self.public_payload()
        payload.pop("source_update")
        payload["schedule_source"].pop("updated_at")
        self.assertEqual(dtek_data_api_candidates(payload, {self.day}), {})

    def test_private_bot_contract_is_supported(self):
        public = self.public_payload()
        public_day = next(iter(public["days"].values()))
        timestamp = next(iter(public["days"]))
        payload = {
            "source_id": "dtek-dnipro",
            "snapshot_id": 42,
            "observed_at": "2026-12-08T08:16:00+02:00",
            "is_stale": False,
            "schedule_source": public["schedule_source"],
            "fact": {"data": {timestamp: {
                group: record["hours"] for group, record in public_day["groups"].items()
            }}},
            "preset": {"slot_minutes": 60},
        }
        candidates = dtek_data_api_candidates(payload, {self.day})
        self.assertIn(self.day, candidates)
        self.assertEqual(candidates[self.day][1], "DTEK Data API")

    def test_private_bot_contract_rejects_stale_snapshot(self):
        public = self.public_payload()
        public_day = next(iter(public["days"].values()))
        timestamp = next(iter(public["days"]))
        payload = {
            "source_id": "dtek-dnipro",
            "snapshot_id": 42,
            "is_stale": True,
            "schedule_source": public["schedule_source"],
            "fact": {"data": {timestamp: {
                group: record["hours"] for group, record in public_day["groups"].items()
            }}},
            "preset": {"slot_minutes": 60},
        }
        self.assertEqual(dtek_data_api_candidates(payload, {self.day}), {})

    def test_base_url_must_be_https_or_local_test_endpoint(self):
        self.assertEqual(
            validate_dtek_data_api_base_url("https://api.example.com/power"),
            "https://api.example.com/power/",
        )
        self.assertEqual(
            validate_dtek_data_api_base_url("http://127.0.0.1:8080"),
            "http://127.0.0.1:8080/",
        )
        for value in ("http://api.example.com", "https://user:pass@example.com", "https://example.com?q=1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_dtek_data_api_base_url(value)

    def test_service_token_uses_power_outage_bot_format(self):
        token = "dtek_service_" + ("a" * 43)
        self.assertEqual(validate_dtek_data_api_service_token(token), token)
        with self.assertRaises(ValueError):
            validate_dtek_data_api_service_token("wrong-token")


if __name__ == "__main__":
    unittest.main()



class ProviderProxyTests(unittest.TestCase):
    def test_accepts_loopback_proxy_like_upstream_provider_proxy(self):
        for env_name in ("DTEK_PROVIDER_PROXY_URL", "YASNO_PROVIDER_PROXY_URL"):
            self.assertEqual(
                validate_local_provider_proxy_url("http://127.0.0.1:18890", env_name),
                "http://127.0.0.1:18890",
            )
            self.assertEqual(
                validate_local_provider_proxy_url("http://127.0.0.1:18890/", env_name),
                "http://127.0.0.1:18890",
            )

    def test_empty_proxy_configuration_keeps_existing_direct_path(self):
        self.assertIsNone(validate_dtek_local_proxy_url(""))
        self.assertIsNone(validate_local_provider_proxy_url(None, "YASNO_PROVIDER_PROXY_URL"))

    def test_rejects_non_loopback_or_credentialed_proxy_urls(self):
        for env_name in ("DTEK_PROVIDER_PROXY_URL", "YASNO_PROVIDER_PROXY_URL"):
            for value in (
                "http://proxy.example.com:18890",
                "https://127.0.0.1:18890",
                "http://192.168.1.10:18890",
                "http://user:pass@127.0.0.1:18890",
                "http://127.0.0.1:0",
                "http://127.0.0.1:18890/path",
                "http://127.0.0.1:18890/?x=1",
                "http://127.0.0.1:18890/#fragment",
            ):
                with self.subTest(value=value, env_name=env_name):
                    with self.assertRaises(ValueError):
                        validate_local_provider_proxy_url(value, env_name)

    def test_required_proxy_flag_matches_upstream_fail_closed_behavior(self):
        self.assertTrue(validate_provider_proxy_required("true", "DTEK_PROVIDER_PROXY_REQUIRED"))
        self.assertTrue(validate_provider_proxy_required(" TRUE ", "YASNO_PROVIDER_PROXY_REQUIRED"))
        self.assertFalse(validate_provider_proxy_required("false", "DTEK_PROVIDER_PROXY_REQUIRED"))
        self.assertFalse(validate_provider_proxy_required("", "YASNO_PROVIDER_PROXY_REQUIRED"))
        with self.assertRaises(ValueError):
            validate_provider_proxy_required("sometimes", "DTEK_PROVIDER_PROXY_REQUIRED")

    def test_required_proxy_without_endpoint_refuses_direct_request(self):
        source = SimpleNamespace(name="DTEK DNEM", hosts={"www.dtek-dnem.com.ua"})
        with self.assertRaisesRegex(ValueError, "refusing a direct provider request"):
            create_provider_proxy_session(
                object(),
                source,
                {"DTEK_PROVIDER_PROXY_REQUIRED": "true"},
            )

    def test_unconfigured_provider_keeps_the_original_session(self):
        base = object()
        dtek = SimpleNamespace(name="DTEK DNEM", hosts={"www.dtek-dnem.com.ua"})
        yasno = SimpleNamespace(name="YASNO 3/301", hosts={"api.yasno.ua"})
        self.assertIs(create_provider_proxy_session(base, dtek, {}), base)
        self.assertIs(create_provider_proxy_session(base, yasno, {}), base)

    def test_dtek_and_yasno_proxy_configuration_is_independent(self):
        base = object()
        dtek = SimpleNamespace(name="DTEK DNEM", hosts={"www.dtek-dnem.com.ua"})
        yasno = SimpleNamespace(name="YASNO 3/301", hosts={"api.yasno.ua"})
        dtek_session = create_provider_proxy_session(
            base, dtek, {"DTEK_PROVIDER_PROXY_URL": "http://127.0.0.1:18890"}
        )
        yasno_session = create_provider_proxy_session(
            base, yasno, {"YASNO_PROVIDER_PROXY_URL": "http://127.0.0.1:18891"}
        )
        self.assertIsInstance(dtek_session, ProviderProxySession)
        self.assertIsInstance(yasno_session, ProviderProxySession)
        self.assertEqual(dtek_session._proxy_url, "http://127.0.0.1:18890")
        self.assertEqual(yasno_session._proxy_url, "http://127.0.0.1:18891")

    def test_proxy_session_routes_only_hosts_declared_for_that_provider(self):
        import asyncio

        class FakeSession:
            def __init__(self):
                self.calls = []

            async def request(self, method, url, **kwargs):
                self.calls.append((method, url, kwargs))
                return "ok"

        async def run():
            base = FakeSession()
            wrapped = ProviderProxySession(
                base,
                "http://127.0.0.1:18890",
                {"www.dtek-dnem.com.ua"},
                "DTEK DNEM",
            )
            await wrapped.request("GET", "https://www.dtek-dnem.com.ua/ua/shutdowns")
            await wrapped.request("GET", "https://api.yasno.ua/")
            await wrapped.request("GET", "https://dtek-api.svitlo-proxy.workers.dev/")
            self.assertEqual(base.calls[0][2]["proxy"], "http://127.0.0.1:18890")
            self.assertNotIn("proxy", base.calls[1][2])
            self.assertNotIn("proxy", base.calls[2][2])

        asyncio.run(run())

    def test_non_provider_sources_are_never_wrapped(self):
        base = object()
        mirror = SimpleNamespace(name="Svitlo DTEK proxy", hosts={"dtek-api.svitlo-proxy.workers.dev"})
        reserve = SimpleNamespace(name="outage-data-ua dnipro", hosts={"outage-data-ua.example"})
        env = {
            "DTEK_PROVIDER_PROXY_URL": "http://127.0.0.1:18890",
            "YASNO_PROVIDER_PROXY_URL": "http://127.0.0.1:18891",
        }
        self.assertIs(create_provider_proxy_session(base, mirror, env), base)
        self.assertIs(create_provider_proxy_session(base, reserve, env), base)
