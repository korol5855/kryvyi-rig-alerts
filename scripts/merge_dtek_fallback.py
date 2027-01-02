#!/usr/bin/env python3
"""Fetch complete Dnipro schedules in the upstream provider order and merge safely."""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo


TZ = ZoneInfo("Europe/Kyiv")
PATH = Path("schedule.json")
GROUPS = [f"{number}.1" for number in range(1, 19)]
PUBLISHED_STATUSES = {"ScheduleApplies", "NoOutages", "EmergencyShutdowns"}

KR_ALERTS_USER_AGENT = "KR-Alerts/1.0 (+https://github.com/korol5855/kryvyi-rig-alerts)"


def configure_source_user_agent(http, source):
    """Identify the official DTEK DnEM request as KR Alerts, not as the parser library."""
    if getattr(source, "name", None) == "DTEK DNEM":
        http.set_user_agent(KR_ALERTS_USER_AGENT)
        return True
    return False


def validate_local_provider_proxy_url(value, env_name):
    """Validate a provider proxy like power-outage-bot's ProviderProxy endpoint."""
    from urllib.parse import urlsplit

    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{env_name} is invalid.") from exc
    if (
        any(character.isspace() for character in raw)
        or "\\" in raw
        or "?" in raw
        or "#" in raw
        or parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or port is None
        or not 1 <= port <= 65535
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            f"{env_name} must be a credentialless HTTP IPv4 loopback endpoint "
            "such as http://127.0.0.1:18890."
        )
    return f"http://127.0.0.1:{port}"


def validate_provider_proxy_required(value, env_name):
    """Parse the fail-closed provider-proxy switch used by power-outage-bot."""
    raw = str(value or "").strip().casefold()
    if not raw:
        return False
    if raw == "true":
        return True
    if raw == "false":
        return False
    raise ValueError(f"{env_name} must be either true or false.")


def validate_dtek_local_proxy_url(value):
    """Backward-compatible DTEK URL validator."""
    return validate_local_provider_proxy_url(value, "DTEK_PROVIDER_PROXY_URL")


def validate_remote_provider_proxy_url(value, env_name):
    """Validate an external HTTP CONNECT proxy without embedding credentials."""
    from urllib.parse import urlsplit

    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{env_name} is invalid.") from exc
    if (
        any(character.isspace() for character in raw)
        or "\\" in raw
        or "?" in raw
        or "#" in raw
        or parsed.scheme != "http"
        or not parsed.hostname
        or port is None
        or not 1 <= port <= 65535
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            f"{env_name} must be an unauthenticated HTTP proxy endpoint "
            "such as http://proxy.example.net:3128."
        )
    return f"http://{parsed.netloc}"


class ProviderProxySession:
    """Route only one provider's declared hosts through a primary/backup proxy pair."""

    def __init__(self, session, proxy_url, allowed_hosts, source_name):
        self._session = session
        if isinstance(proxy_url, str):
            proxy_urls = (proxy_url,)
        else:
            proxy_urls = tuple(proxy_url or ())
        self._proxy_urls = tuple(url for url in proxy_urls if url)
        self._proxy_url = self._proxy_urls[0] if self._proxy_urls else None
        self._allowed_hosts = frozenset(
            str(host).strip().casefold().rstrip(".")
            for host in (allowed_hosts or ())
            if str(host).strip()
        )
        self._source_name = source_name
        if not self._allowed_hosts:
            raise ValueError(f"{source_name}: proxy configured but source hosts are empty.")
        if not self._proxy_urls:
            raise ValueError(f"{source_name}: no proxy endpoints were configured.")

    async def request(self, method, url, **kwargs):
        from urllib.parse import urlsplit

        host = (urlsplit(str(url)).hostname or "").casefold().rstrip(".")
        if host not in self._allowed_hosts:
            return await self._session.request(method, url, **kwargs)

        last_response = None
        last_error = None
        for index, proxy_url in enumerate(self._proxy_urls):
            attempt_label = "primary" if index == 0 else f"backup {index}"
            try:
                response = await self._session.request(
                    method, url, **{**kwargs, "proxy": proxy_url}
                )
                status = getattr(response, "status", 200)
                if isinstance(status, int) and status >= 400:
                    last_response = response
                    if index < len(self._proxy_urls) - 1:
                        print(
                            f"{self._source_name}: {attempt_label} proxy returned HTTP "
                            f"{status}; testing the next DTEK route."
                        )
                        release = getattr(response, "release", None)
                        if callable(release):
                            release()
                        continue
                print(
                    f"{self._source_name}: {attempt_label} proxy "
                    f"{'passed' if not isinstance(status, int) or status < 400 else 'returned HTTP ' + str(status)} "
                    "for the live DTEK endpoint check."
                )
                return response
            except Exception as exc:
                last_error = exc
                if index < len(self._proxy_urls) - 1:
                    print(
                        f"{self._source_name}: {attempt_label} proxy unavailable "
                        f"({type(exc).__name__}); testing the next DTEK route."
                    )

        if last_response is not None:
            return last_response
        if last_error is not None:
            raise last_error
        raise RuntimeError(f"{self._source_name}: no working provider proxy was available.")


class DtekLocalProxySession(ProviderProxySession):
    """Backward-compatible DTEK-only wrapper retained for regression coverage."""

    def __init__(self, session, proxy_url):
        super().__init__(
            session,
            proxy_url,
            {"www.dtek-dnem.com.ua"},
            "DTEK DNEM",
        )


def create_provider_proxy_session(session, source, environ=None):
    """Create an isolated DTEK or YASNO proxy session; leave all other feeds untouched."""
    env = os.environ if environ is None else environ
    source_name = str(getattr(source, "name", ""))
    if source_name == "DTEK DNEM":
        prefix = "DTEK"
    elif source_name.startswith("YASNO"):
        prefix = "YASNO"
    else:
        return session

    required_name = f"{prefix}_PROVIDER_PROXY_REQUIRED"
    required = validate_provider_proxy_required(env.get(required_name, ""), required_name)

    if prefix == "DTEK":
        primary_name = "DTEK_PROVIDER_PROXY_URL"
        backup_name = "DTEK_PROVIDER_PROXY_BACKUP_URL"
        proxy_urls = tuple(
            url for url in (
                validate_remote_provider_proxy_url(env.get(primary_name, ""), primary_name),
                validate_remote_provider_proxy_url(env.get(backup_name, ""), backup_name),
            ) if url
        )
        if required and not proxy_urls:
            raise ValueError(
                "DTEK_PROVIDER_PROXY_URL and DTEK_PROVIDER_PROXY_BACKUP_URL are required "
                "but neither is configured; refusing a direct provider request."
            )
        if not proxy_urls:
            print(
                f"{source_name}: no DTEK egress proxy configured; "
                "using the standard network path."
            )
            return session
        hosts = getattr(source, "hosts", ()) or ()
        if isinstance(hosts, str):
            hosts = (hosts,)
        print(
            f"{source_name}: isolated DTEK egress enabled "
            f"(primary + {len(proxy_urls) - 1} backup route(s)); live endpoint checks "
            "will trigger automatic failover."
        )
        return ProviderProxySession(session, proxy_urls, hosts, source_name)

    url_name = f"{prefix}_PROVIDER_PROXY_URL"
    proxy_url = validate_local_provider_proxy_url(env.get(url_name, ""), url_name)
    if required and not proxy_url:
        raise ValueError(
            f"{url_name} is required but not configured; refusing a direct provider request."
        )
    if not proxy_url:
        print(
            f"{source_name}: no local provider proxy configured; "
            "using the standard network path."
        )
        return session

    hosts = getattr(source, "hosts", ()) or ()
    if isinstance(hosts, str):
        hosts = (hosts,)
    print(f"{source_name}: using its explicitly configured local provider proxy.")
    return ProviderProxySession(session, proxy_url, hosts, source_name)



def dtek_response_diagnostics(response):
    """Summarize a blocked response without logging cookies or its full body."""
    headers = getattr(response, "headers", {}) or {}
    body = response.text()[:250_000].casefold()
    markers = (
        ("imperva", ("incapsula", "_incapsula_resource", "imperva")),
        ("cloudflare", ("cf-chl-", "challenge-platform", "cloudflare")),
        ("captcha", ("captcha", "verify you are human", "robot check")),
        ("access-denied", ("access denied", "request rejected", "forbidden")),
    )
    found = [name for name, phrases in markers if any(phrase in body for phrase in phrases)]
    parts = [
        f"status={getattr(response, 'status', 'unknown')}",
        f"url={str(getattr(response, 'url', '')).split('?')[0]}",
        f"body_bytes={len(getattr(response, 'body', b''))}",
        f"body_markers={','.join(found) if found else 'none'}",
    ]
    for name in ("Server", "Via", "CF-Ray", "CF-Mitigated", "X-Iinfo", "X-CDN", "Content-Type"):
        value = headers.get(name)
        if value:
            parts.append(f"{name.lower()}={str(value)[:160]}")
    return "; ".join(parts)


def source_emergency_is_newer_than_manual(current_emergency, candidate_time):
    """Only a genuinely newer provider publication may supersede a manual decision."""
    if not isinstance(current_emergency, dict) or current_emergency.get("manual") is not True:
        return True
    manual_time = parse_source_time(current_emergency.get("manualRequestedAt"))
    if manual_time is None or candidate_time is None:
        return False
    return candidate_time > manual_time


def parse_source_time(value):
    """Return an aware timestamp, or None when the source did not provide one."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def mirror_source_timestamp(payload):
    """Use a successful mirror snapshot timestamp when fact.update is absent."""
    if not isinstance(payload, dict):
        return None
    status = payload.get("lastUpdateStatus")
    if not isinstance(status, dict) or status.get("ok") is not True or status.get("code") != 200:
        return None
    return parse_source_time(status.get("at")) or parse_source_time(payload.get("lastUpdated"))


def mirror_attention_text(payload):
    """Return the operator attention banner for diagnostics and emergency classification."""
    if not isinstance(payload, dict):
        return ""
    attention = payload.get("attention")
    if isinstance(attention, dict):
        attention = attention.get("text")
    if not isinstance(attention, str):
        return ""
    return " ".join(attention.split())[:500]


def current_source_time(group_data, entry):
    """YASNO stores its update timestamp on the group; DTEK stores it on the day entry."""
    return parse_source_time(entry.get("sourceUpdatedOn") or group_data.get("updatedOn"))


def source_poll_interval(source):
    """Poll YASNO every minute and cap all other provider intervals at two minutes."""
    if str(getattr(source, "name", "")).startswith("YASNO"):
        return 60
    try:
        minimum = int(getattr(source, "min_interval", 60))
    except (TypeError, ValueError, OverflowError):
        minimum = 60
    return min(120, max(60, minimum))


def source_poll_due(event_name, scheduled_at, interval_seconds):
    """Run each provider on its own cadence, aligned to the scheduler's minute tick."""
    if event_name != "repository_dispatch":
        return True
    scheduled = parse_source_time(scheduled_at)
    if scheduled is None or interval_seconds <= 0:
        return False
    # The dispatch arrives a few seconds after the scheduled minute (for example,
    # 01:24:38). All configured provider intervals are whole minutes, so align the
    # timestamp to that minute before checking the cadence boundary.
    scheduled_minute = int(scheduled.timestamp()) - scheduled.second - scheduled.microsecond
    return scheduled_minute % interval_seconds == 0


def is_global_emergency_notice(text):
    """Classify an explicit operator-wide emergency banner without mistaking a city-only notice."""
    normalized = " ".join(str(text or "").casefold().split())
    emergency = bool(re.search(r"екстрен|аварійн|emergency", normalized))
    suspended = bool(re.search(
        r"(?:графік|графіки|плановий графік|планові графіки)\s+"
        r"(?:не діє|не діють|не застосовується|не застосовуються)",
        normalized,
    ))
    local_scope = bool(re.search(
        r"(?:у|в|для)\s+(?:м\.|міст[оаі]|район[іа]|громад[аиі]|частин[аиі]|окремій)\s",
        normalized,
    )) or bool(re.search(r"(?:^|\s)м\.\s|район[іа]\b|громад[аиі]\b", normalized))
    return emergency and suspended and not local_scope


def is_global_emergency(day_schedule):
    """Recognize an operator-wide emergency notice that explicitly suspends the schedule."""
    unknown = getattr(day_schedule, "unknown", {}) or {}
    emergency_groups = {
        group for group, reason in unknown.items()
        if re.search(r"екстрен|аварійн|emergency", str(reason), re.IGNORECASE)
    }
    if set(GROUPS).issubset(emergency_groups):
        return True

    notes = getattr(day_schedule, "notes", ()) or ()
    text = " ".join(str(note) for note in notes)
    return is_global_emergency_notice(text)


def day_is_complete(day_schedule):
    """Validate the timetable independently of advisory notes about emergency status.

    Callers classify a confirmed network-wide emergency with is_global_emergency()
    before using this structural check. Partial or ambiguous operator notices are
    warnings, not a reason to throw away 18 otherwise complete hourly schedules.
    """
    available = set(getattr(day_schedule, "groups", {}))
    unknown = set(getattr(day_schedule, "unknown", {}))
    if not set(GROUPS).issubset(available) or set(GROUPS) & unknown:
        return False, "not all 18 groups have fully parsed data"

    possible_groups = [
        group for group in GROUPS
        if any(getattr(outage, "possible", False) for outage in day_schedule.outages(group))
    ]
    if possible_groups:
        return False, f"uncertain outages in {', '.join(possible_groups)}"
    if parse_source_time(getattr(day_schedule, "updated_at", None)) is None:
        return False, "source update timestamp is missing or invalid"

    notes = getattr(day_schedule, "notes", ()) or ()
    if notes:
        return True, "all 18 groups are complete and confirmed; advisory notice retained: " + " | ".join(map(str, notes))
    return True, "all 18 groups are complete and confirmed"


def should_replace_day(schedule, day_key, date_text, candidate_updated_at):
    """Replace a calendar day only with a strictly newer, timestamped whole-day snapshot."""
    candidate_time = parse_source_time(candidate_updated_at)
    if candidate_time is None:
        return False, "candidate has no trustworthy update timestamp"

    published = []
    for group in GROUPS:
        group_data = schedule.get(group)
        if not isinstance(group_data, dict):
            continue
        entry = group_data.get(day_key)
        if not isinstance(entry, dict) or str(entry.get("date", ""))[:10] != date_text:
            continue
        status = entry.get("status")
        if status == "EmergencyShutdowns":
            source_time = current_source_time(group_data, entry)
            # Older emergency placeholders sometimes had no source timestamp. A fresh,
            # fully confirmed provider snapshot is allowed to clear that legacy state.
            if source_time is not None:
                published.append((group, source_time))
        elif status in {"ScheduleApplies", "NoOutages"}:
            source_time = current_source_time(group_data, entry)
            if source_time is None:
                return False, f"{group} has published data but no comparable source timestamp"
            published.append((group, source_time))

    if not published:
        return True, "no current published snapshot exists for this calendar date"

    newest_current = max(source_time for _, source_time in published)
    if candidate_time <= newest_current:
        return False, (
            f"candidate {candidate_time.isoformat()} is not newer than the current "
            f"snapshot {newest_current.isoformat()}"
        )
    return True, (
        f"new snapshot {candidate_time.isoformat()} supersedes "
        f"the current snapshot {newest_current.isoformat()}"
    )


SOURCE_TIE_PRIORITY = {
    # For an identical provider publication timestamp prefer DTEK's own sources.
    "DTEK DNEM": 40,
    "Svitlo DTEK proxy": 35,
    "outage-data-ua dnipro": 20,
    "YASNO 3/301": 10,
}


SVITLO_DTEK_PROXY_URL = "https://dtek-api.svitlo-proxy.workers.dev/"
SVITLO_DTEK_PROXY_MAX_AGE = timedelta(minutes=20)


def svitlo_proxy_timestamp(payload):
    """Read the external scraper's own generation timestamp; never substitute fetch time."""
    if not isinstance(payload, dict):
        return None
    value = payload.get("timestamp")
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            # The Svitlo worker publishes Date.now() in milliseconds.
            seconds = value / 1000 if value > 100_000_000_000 else value
            return datetime.fromtimestamp(seconds, TZ)
        except (OverflowError, OSError, ValueError):
            return None
    return parse_source_time(value)


def svitlo_proxy_group_slots(group_days, date_text):
    """Return 48 confirmed half-hour cells, or reject an incomplete group/day."""
    if not isinstance(group_days, dict):
        return None
    slots_map = group_days.get(date_text)
    if not isinstance(slots_map, dict):
        return None

    slots = []
    for index in range(48):
        hour, half = divmod(index, 2)
        key = f"{hour:02d}:{'30' if half else '00'}"
        value = slots_map.get(key)
        if isinstance(value, bool) or value not in (1, 2):
            return None
        slots.append(value)
    return slots


class EmergencyAwareSchedule:
    """Expose emergency metadata without mutating the provider's dataclass."""

    def __init__(self, schedule, emergency_status, emergency_updated_at=None, emergency_source=None):
        self._schedule = schedule
        self.emergency_status = emergency_status
        self.emergency_updated_at = emergency_updated_at
        self.emergency_source = emergency_source

    def __getattr__(self, name):
        return getattr(self._schedule, name)


async def query_svitlo_dtek_proxy(session, now, wanted):
    """Fetch Dnipro DTEK's schedule from the independent Svitlo Cloudflare proxy."""
    import json

    from ua_outages import EMERGENCY
    from ua_outages.http import Fetcher
    from ua_outages.models import DaySchedule, Slot, outages_from_slots

    host = "dtek-api.svitlo-proxy.workers.dev"
    http = Fetcher(session, {host}, timeout=25)
    response = await http.get(SVITLO_DTEK_PROXY_URL, headers={"Accept": "application/json"})
    outer = response.json()
    if not isinstance(outer, dict):
        raise RuntimeError("Svitlo DTEK proxy returned a non-object response.")

    updated_at = svitlo_proxy_timestamp(outer)
    if updated_at is None:
        raise RuntimeError("Svitlo DTEK proxy has no trustworthy generation timestamp.")
    age = now.astimezone(TZ) - updated_at.astimezone(TZ)
    if age < timedelta(minutes=-2) or age > SVITLO_DTEK_PROXY_MAX_AGE:
        raise RuntimeError(
            f"Svitlo DTEK proxy snapshot is stale or future-dated "
            f"({int(age.total_seconds())} seconds old)."
        )

    body = outer.get("body", outer)
    if isinstance(body, str):
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Svitlo DTEK proxy body is not valid JSON.") from exc
    else:
        data = body
    if not isinstance(data, dict) or not isinstance(data.get("regions"), list):
        raise RuntimeError("Svitlo DTEK proxy response has no regions list.")

    region = next(
        (
            item for item in data["regions"]
            if isinstance(item, dict) and item.get("cpu") == "dnipropetrovska-oblast"
        ),
        None,
    )
    if region is None:
        raise RuntimeError("Svitlo DTEK proxy has no Dnipropetrovsk DTEK region.")

    found = {}
    if region.get("emergency") is True:
        emergency_day = now.astimezone(TZ).date()
        if emergency_day in wanted:
            emergency_schedule = DaySchedule(
                day=emergency_day,
                updated_at=updated_at,
                groups={},
                unknown={group: EMERGENCY for group in GROUPS},
            )
            emergency_schedule = EmergencyAwareSchedule(emergency_schedule, True, updated_at, "Svitlo DTEK proxy")
            found[emergency_day] = (
                emergency_schedule,
                "Svitlo DTEK proxy",
                True,
            )
            print(
                f"Svitlo DTEK proxy: DTEK reports a network-wide emergency for "
                f"{emergency_day}; planned schedule is not applicable."
            )

    raw_schedule = region.get("schedule")
    if not isinstance(raw_schedule, dict):
        raw_schedule = {}

    for day in sorted(wanted):
        date_text = day.isoformat()
        parsed_groups = {}
        missing_groups = []
        for group in GROUPS:
            cells = svitlo_proxy_group_slots(raw_schedule.get(group), date_text)
            if cells is None:
                missing_groups.append(group)
                continue
            states = [Slot.ON if value == 1 else Slot.OFF for value in cells]
            parsed_groups[group] = outages_from_slots(day, states)

        if missing_groups:
            print(
                f"Svitlo DTEK proxy: {day} rejected — incomplete groups "
                f"{', '.join(missing_groups)}."
            )
            continue

        day_schedule = DaySchedule(
            day=day,
            updated_at=updated_at,
            groups=parsed_groups,
        )
        day_schedule = EmergencyAwareSchedule(day_schedule, region.get("emergency") if isinstance(region.get("emergency"), bool) else None, updated_at if region.get("emergency") is True else None, "Svitlo DTEK proxy" if region.get("emergency") is True else None)
        complete, reason = day_is_complete(day_schedule)
        if not complete:
            print(f"Svitlo DTEK proxy: {day} rejected — {reason}")
            continue

        found[day] = (
            day_schedule,
            "Svitlo DTEK proxy",
            region.get("emergency") is True and day == now.astimezone(TZ).date(),
        )
        print(
            f"Svitlo DTEK proxy: complete 18-group candidate for {day}, "
            f"proxy snapshot {updated_at.isoformat()}."
        )

    if not found:
        print("Svitlo DTEK proxy: no complete confirmed DTEK schedule for today/tomorrow.")
    return found


def schedule_signature(day_schedule, emergency):
    """Canonical content signature used to coalesce identical provider snapshots."""
    groups = []
    for group in sorted(getattr(day_schedule, "groups", {})):
        intervals = []
        for outage in day_schedule.outages(group):
            intervals.append((
                getattr(outage, "start", None),
                getattr(outage, "end", None),
                bool(getattr(outage, "possible", False)),
            ))
        groups.append((group, tuple(sorted(intervals, key=lambda item: (
            str(item[0]), str(item[1]), item[2]
        )))))
    return ("emergency" if emergency else "schedule", tuple(groups))


def select_latest_candidates(source_results):
    """Coalesce identical feeds and select the newest confirmed content per day.

    A day is accepted from one source or from any number of sources. If several
    sources publish identical content, their provenance is combined. If sources
    publish different content with the same newest timestamp, the day is marked
    ambiguous instead of arbitrarily choosing one provider.
    """
    candidates_by_day = {}
    for _source, found in source_results:
        for day, candidate in found.items():
            schedule, source_name, emergency = candidate
            candidate_time = parse_source_time(getattr(schedule, "updated_at", None))
            if candidate_time is None:
                continue
            candidates_by_day.setdefault(day, []).append(
                (candidate_time, candidate, schedule_signature(schedule, emergency))
            )

    selected = {}
    for day, candidates in candidates_by_day.items():
        newest_time = max(item[0] for item in candidates)
        newest = [item for item in candidates if item[0] == newest_time]
        newest_signatures = {item[2] for item in newest}
        if len(newest_signatures) != 1:
            names = sorted({item[1][1] for item in newest})
            print(
                f"{day}: conflicting newest snapshots at {newest_time.isoformat()} "
                f"from {', '.join(names)}; preserving the existing published schedule."
            )
            continue

        winning_signature = newest[0][2]
        # A matching schedule is one logical publication even if mirrors attach
        # different transport timestamps. Keep all agreeing sources as provenance.
        agreeing = [item for item in candidates if item[2] == winning_signature]
        schedule = max(agreeing, key=lambda item: item[0])[1][0]
        emergency = newest[0][1][2]
        source_names = sorted({item[1][1] for item in agreeing})
        source_name = source_names[0] if len(source_names) == 1 else "multi-source"
        if len(source_names) > 1:
            print(
                f"{day}: {len(source_names)} sources published identical confirmed "
                f"content; coalesced into one schedule ({', '.join(source_names)})."
            )
        selected[day] = (schedule, source_name, emergency)

    return selected


def select_schedule_and_emergency_candidates(source_results):
    """Select timetable hours and emergency status independently for each date.

    An emergency-only notice must never win over a complete timetable as if the
    two results were interchangeable. A newer emergency notice overlays the
    timetable; it does not erase its 18 groups or half-hour intervals.
    """
    schedule_results = []
    emergency_results = []

    for source, found in source_results:
        for day, candidate in found.items():
            day_schedule, source_name, emergency = candidate
            candidate_time = parse_source_time(getattr(day_schedule, "updated_at", None))
            if candidate_time is None:
                continue

            if set(getattr(day_schedule, "groups", {})).issuperset(GROUPS):
                # Normalize the flag only for timetable comparison. The schedule
                # content and timestamp remain unchanged; emergency is evaluated below.
                schedule_results.append((source, {day: (day_schedule, source_name, False)}))

            if emergency:
                # Compare the status signal without letting its empty group map
                # conflict with a full timetable published at the same timestamp.
                signal = SimpleNamespace(
                    day=day,
                    updated_at=candidate_time,
                    groups={},
                    unknown={},
                    notes=(),
                    outages=lambda _group: (),
                )
                emergency_results.append((source, {day: (signal, source_name, True)}))

    schedules = select_latest_candidates(schedule_results)
    emergencies = select_latest_candidates(emergency_results)
    selected = {}

    for day in sorted(set(schedules) | set(emergencies)):
        schedule_candidate = schedules.get(day)
        emergency_candidate = emergencies.get(day)

        if schedule_candidate is None:
            # Keep a genuine emergency status even when no timetable has been
            # published. Existing schedule entries are not overwritten here.
            if emergency_candidate is not None:
                selected[day] = emergency_candidate
            continue

        day_schedule, source_name, _ = schedule_candidate
        own_emergency = getattr(day_schedule, "emergency_status", None) is True
        emergency_time = (
            getattr(day_schedule, "emergency_updated_at", None)
            if own_emergency else None
        )
        emergency_source = (
            getattr(day_schedule, "emergency_source", None)
            if own_emergency else None
        )

        if emergency_candidate is not None:
            signal_time = parse_source_time(emergency_candidate[0].updated_at)
            schedule_time = parse_source_time(day_schedule.updated_at)
            # Only a signal at least as new as the selected timetable may overlay
            # it. An older emergency notice must not suppress a newer schedule.
            if signal_time is not None and schedule_time is not None and signal_time >= schedule_time:
                own_emergency = True
                emergency_time = signal_time
                emergency_source = emergency_candidate[1]

        if own_emergency:
            day_schedule = EmergencyAwareSchedule(
                day_schedule,
                True,
                emergency_time or day_schedule.updated_at,
                emergency_source or source_name,
            )
            selected[day] = (day_schedule, source_name, True)
        else:
            # Preserve an explicit emergency_status=False carried by a newer
            # provider snapshot so main() can clear an older active emergency.
            selected[day] = (day_schedule, source_name, False)

    return selected


def source_label(source_name):
    name = str(source_name).strip().lower()
    if name == "multi-source":
        return "multi-source"
    if name == "dtek railway bridge":
        return "dtek-railway"
    if name.startswith("yasno"):
        return "yasno"
    if name.startswith("dtek"):
        return "dtek-official"
    if name.startswith("outage-data-ua"):
        return "dtek-mirror"
    return name.replace(" ", "-")[:40] or "unknown"


def day_entry(day_schedule, group, source_name):
    outages = day_schedule.outages(group)
    day = day_schedule.day
    cells = []
    for half_hour in range(48):
        start = datetime.combine(day, time.min, TZ) + timedelta(minutes=half_hour * 30)
        end = start + timedelta(minutes=30)
        is_off = any(o.start < end and o.end > start and not o.possible for o in outages)
        cells.append("Definite" if is_off else "NotPlanned")

    slots = []
    start = 0
    for index in range(1, 49):
        if index == 48 or cells[index] != cells[start]:
            slots.append({"start": start * 30, "end": index * 30, "type": cells[start]})
            start = index

    source_time = day_schedule.updated_at.isoformat()
    return {
        "slots": slots,
        "date": datetime.combine(day, time.min, TZ).isoformat(),
        "status": "ScheduleApplies",
        "source": source_label(source_name),
        "sourceUpdatedOn": source_time,
    }


def emergency_day_entry(day_schedule, source_name):
    return {
        "slots": [],
        "date": datetime.combine(day_schedule.day, time.min, TZ).isoformat(),
        "status": "EmergencyShutdowns",
        "source": source_label(source_name),
        "sourceUpdatedOn": day_schedule.updated_at.isoformat(),
    }



async def fetch_fallback():
    """Try YASNO, the official DTEK page, then the DTEK mirror — once per source."""
    from ua_outages import EMERGENCY, Fetcher, now_kyiv, operator
    from ua_outages.http import new_session
    from ua_outages.providers.dtek import OutageDataUa

    op = operator("dtek-dnem")
    if not op:
        raise RuntimeError("No DTEK Dnipro operator configuration is available.")
    if not op.sources:
        raise RuntimeError("DTEK Dnipro has no configured schedule sources.")

    event_name = os.getenv("GITHUB_EVENT_NAME", "")
    scheduled_at = os.getenv("SCHEDULED_AT", "").strip()

    now = now_kyiv()
    wanted = {now.date(), now.date() + timedelta(days=1)}
    selected = {}

    class DtekDiagnosticFetcher(Fetcher):
        """Capture safe response metadata from the existing DTEK request; never retry it."""

        def __init__(self, *args, source_name, **kwargs):
            super().__init__(*args, **kwargs)
            self.source_name = source_name

        async def get(self, url, *, params=None, headers=None, answers=()):
            response = await super().get(url, params=params, headers=headers, answers=answers)
            if response.status == 403:
                print(
                    f"{self.source_name}: HTTP 403 response details: "
                    f"{dtek_response_diagnostics(response)}"
                )
            return response

    async def query_mirror(session, source):
        """Fetch the DTEK mirror once and preserve its successful fetch timestamp."""
        http = Fetcher(session, source.hosts, timeout=25)
        # Use the provider's own read/classification path so its reserve-based
        # emergency handling stays in sync with the maintained upstream parser.
        payload, schedules = await source._read(http, now)
        mirror_timestamp = mirror_source_timestamp(payload)
        if mirror_timestamp is None:
            print(
                f"{source.name}: rejected — mirror update status/timestamp "
                "is missing or unsuccessful"
            )
            return {}

        notice = mirror_attention_text(payload)
        if notice:
            print(f"{source.name}: operator attention: {notice}")
        found = {}
        global_emergency = (
            source._in_emergency(payload, now)
            or is_global_emergency_notice(notice)
        )
        if global_emergency:
            # The mirror banner is the operator's raw warning. Its wording can be split
            # across sentences before the upstream parser classifies it. Preserve that
            # nationwide emergency even when the fact has no 18-group hour grid.
            fact = payload.get("fact") if isinstance(payload, dict) else None
            stamp = fact.get("today") if isinstance(fact, dict) else None
            try:
                banner_day = datetime.fromtimestamp(int(stamp), TZ).date()
            except (TypeError, ValueError, OverflowError, OSError):
                banner_day = now.date()
            emergency_schedule = SimpleNamespace(
                day=banner_day,
                updated_at=mirror_timestamp,
                groups={},
                unknown={group: EMERGENCY for group in GROUPS},
                notes=(notice,),
                outages=lambda _group: (),
            )
            if banner_day in wanted:
                found[banner_day] = (emergency_schedule, source.name, True)
                print(
                    f"{source.name}: network-wide emergency banner for {banner_day}; "
                    f"schedule is not applicable (updated {mirror_timestamp.isoformat()})"
                )
        for day, day_schedule in schedules.items():
            if global_emergency and day in found:
                continue
            if day not in wanted:
                continue
            source_timestamp = (
                parse_source_time(getattr(day_schedule, "updated_at", None))
                or mirror_timestamp
            )
            day_schedule = replace(day_schedule, updated_at=source_timestamp)
            if is_global_emergency(day_schedule):
                if source_timestamp is not None:
                    found[day] = (day_schedule, source.name, True)
                    print(f"{source.name}: global emergency notice for {day}, updated {source_timestamp.isoformat()}")
                continue
            complete, reason = day_is_complete(day_schedule)
            if not complete:
                print(f"{source.name}: {day} rejected — {reason}")
                continue
            if day_schedule.day != day:
                print(f"{source.name}: {day} rejected — payload date does not match its key")
                continue
            found[day] = (day_schedule, source.name, False)
            print(f"{source.name}: complete candidate for {day}, updated {source_timestamp.isoformat()}")
        return found

    async def query_provider(session, source):
        if getattr(source, "name", None) == "DTEK DNEM":
            http = DtekDiagnosticFetcher(session, source.hosts, timeout=25, source_name=source.name)
        else:
            http = Fetcher(session, source.hosts, timeout=25)
        if isinstance(source, OutageDataUa):
            return await query_mirror(session, source)

        if configure_source_user_agent(http, source):
            print(f"{source.name}: using the KR-Alerts HTTP User-Agent")

        result = await source.fetch(http, now)
        if not isinstance(result, dict):
            print(f"{source.name}: unexpected response type")
            return {}
        found = {}
        for day, day_schedule in result.items():
            if day not in wanted:
                continue
            source_timestamp = parse_source_time(getattr(day_schedule, "updated_at", None))
            if is_global_emergency(day_schedule):
                if source_timestamp is not None:
                    found[day] = (day_schedule, source.name, True)
                    print(f"{source.name}: global emergency notice for {day}, updated {source_timestamp.isoformat()}")
                else:
                    print(f"{source.name}: {day} emergency notice has no trustworthy timestamp")
                continue
            complete, reason = day_is_complete(day_schedule)
            if not complete:
                print(f"{source.name}: {day} rejected — {reason}")
                continue
            if getattr(day_schedule, "day", day) != day:
                print(f"{source.name}: {day} rejected — payload date does not match its key")
                continue
            found[day] = (day_schedule, source.name, False)
            print(f"{source.name}: complete candidate for {day}, updated {source_timestamp.isoformat()}")
        return found

    async with new_session() as session:
        # Provider proxies are created inside collect_source, so DTEK and YASNO
        # are isolated and the mirror/reserve sources cannot inherit their settings.
        proxy_source = SimpleNamespace(name="Svitlo DTEK proxy", min_interval=60)

        async def collect_source(source):
            interval_seconds = source_poll_interval(source)
            if not source_poll_due(event_name, scheduled_at, interval_seconds):
                print(
                    f"{source.name}: polling skipped; this source's minimum interval is "
                    f"{interval_seconds // 60} minutes."
                )
                return source, {}
            try:
                # Every channel is isolated: a blocked DTEK page cannot stall the
                # independent proxy, mirror, or YASNO source.
                if source.name == "Svitlo DTEK proxy":
                    # Independent mirror path: never pass through DTEK/YASNO provider proxies.
                    found = await query_svitlo_dtek_proxy(session, now, wanted)
                elif source.name == "DTEK DNEM" or source.name.startswith("YASNO"):
                    provider_session = create_provider_proxy_session(session, source)
                    found = await query_provider(provider_session, source)
                else:
                    # outage-data-ua and any other reserve feeds keep their own direct path.
                    found = await query_provider(session, source)
                if not found:
                    print(f"{source.name}: no complete confirmed candidate for today/tomorrow.")
                return source, found
            except Exception as exc:
                print(f"{source.name}: unavailable — {type(exc).__name__}: {exc}")
                return source, {}

        # Query the external DTEK proxy, the official DTEK page, the DTEK mirror,
        # and YASNO concurrently. Compare timestamps per calendar day.
        source_results = await asyncio.gather(
            *(collect_source(source) for source in (*op.sources, proxy_source))
        )
        selected = select_schedule_and_emergency_candidates(source_results)

        for day, candidate in sorted(selected.items(), key=lambda item: item[0]):
            schedule, source_name, emergency = candidate
            kind = "emergency state" if emergency else "complete schedule"
            print(
                f"Selected newest confirmed source for {day}: {source_name}; "
                f"{kind}; publication timestamp {schedule.updated_at.isoformat()}."
            )

    return {day.isoformat(): value for day, value in selected.items()}


def main():
    try:
        schedule = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(
            f"Cannot load current trusted schedule; refusing source merge: "
            f"{type(exc).__name__}: {exc}"
        )
    if not isinstance(schedule, dict):
        raise SystemExit("Cannot load current trusted schedule: top-level JSON value is not an object.")

    # Repair legacy files written by the old implementation, which replaced
    # each group's schedule with an EmergencyShutdowns placeholder.
    migration_changed = 0
    active_emergency = schedule.get("emergencyStatus")
    if isinstance(active_emergency, dict) and active_emergency.get("active") is True:
        emergency_date = str(active_emergency.get("date", ""))[:10]
        today = datetime.now(TZ).date()
        day_key = "today" if emergency_date == today.isoformat() else (
            "tomorrow" if emergency_date == (today + timedelta(days=1)).isoformat() else None
        )
        if day_key:
            for group in GROUPS:
                group_data = schedule.setdefault(group, {})
                entry = group_data.get(day_key)
                if (
                    isinstance(entry, dict)
                    and entry.get("status") == "EmergencyShutdowns"
                    and str(entry.get("date", ""))[:10] == emergency_date
                ):
                    group_data[day_key] = {
                        "slots": [],
                        "date": entry.get("date"),
                        "status": "WaitingForSchedule",
                    }
                    migration_changed += 1
            if migration_changed:
                print(
                    f"Migrated {migration_changed} legacy emergency placeholders to "
                    "WaitingForSchedule; the global emergency notice remains active."
                )

    fallback = asyncio.run(fetch_fallback())
    if not fallback:
        if migration_changed:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
                tmp.write(json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n")
                temp_name = tmp.name
            os.replace(temp_name, PATH)
            print("Saved emergency placeholder migration; no new provider snapshot was available.")
        else:
            print("No new complete provider snapshot; keeping current date-matched schedule entries.")
        return

    changed = migration_changed
    emergency_changed = False
    for date_text, (day_schedule, source_name, emergency) in fallback.items():
        today = datetime.now(TZ).date()
        if date_text == today.isoformat():
            day_key = "today"
        elif date_text == (today + timedelta(days=1)).isoformat():
            day_key = "tomorrow"
        else:
            print(f"{date_text}: ignored — not today or tomorrow in Kyiv.")
            continue

        if emergency:
            current = schedule.get("emergencyStatus")
            current_time = (
                parse_source_time(current.get("updatedOn"))
                if isinstance(current, dict) and current.get("active") is True
                else parse_source_time(current.get("cancelledOn") or current.get("updatedOn"))
                if isinstance(current, dict) else None
            )
            emergency_timestamp = getattr(day_schedule, "emergency_updated_at", None) or day_schedule.updated_at
            candidate_time = parse_source_time(emergency_timestamp)
            manual_override_allows_source = source_emergency_is_newer_than_manual(
                current, candidate_time
            )
            if (
                manual_override_allows_source
                and (
                    not isinstance(current, dict)
                    or current_time is None
                    or (candidate_time is not None and candidate_time > current_time)
                )
            ):
                schedule["emergencyStatus"] = {
                    "active": True,
                    "date": date_text,
                    "updatedOn": emergency_timestamp.isoformat(),
                    "source": source_label(getattr(day_schedule, "emergency_source", None) or source_name),
                }
                emergency_changed = True
            elif isinstance(current, dict) and current.get("manual") is True:
                print(
                    f"{date_text}: ignored provider emergency signal at "
                    f"{candidate_time.isoformat() if candidate_time else 'unknown time'}; "
                    "a newer manual decision is in force."
                )

            # Repair legacy placeholders, but never erase a real planned schedule.
            for group in GROUPS:
                group_data = schedule.setdefault(group, {})
                entry = group_data.get(day_key)
                if (
                    isinstance(entry, dict)
                    and entry.get("status") == "EmergencyShutdowns"
                    and str(entry.get("date", ""))[:10] == date_text
                ):
                    group_data[day_key] = {
                        "slots": [],
                        "date": entry.get("date"),
                        "status": "WaitingForSchedule",
                    }
                    changed += 1

            # Some upstreams publish a usable plan while the emergency flag is
            # still active. Store those hours too; the separate emergency banner
            # remains active and does not suppress future schedule refreshes.
            if set(getattr(day_schedule, "groups", {})).issuperset(GROUPS):
                replace_day, reason = should_replace_day(
                    schedule, day_key, date_text, day_schedule.updated_at
                )
                print(f"{date_text}: emergency is active; schedule refresh check: {reason}")
                if replace_day:
                    for group in GROUPS:
                        group_data = schedule.setdefault(group, {})
                        group_data[day_key] = day_entry(day_schedule, group, source_name)
                        group_data["updatedOn"] = day_schedule.updated_at.isoformat()
                        changed += 1
            print(
                f"{date_text}: emergency status stored separately; planned schedule "
                "collection and publication remain enabled."
            )
            continue

        replace_day, reason = should_replace_day(
            schedule, day_key, date_text, day_schedule.updated_at
        )
        print(f"{date_text}: {reason}")
        if replace_day:
            for group in GROUPS:
                group_data = schedule.setdefault(group, {})
                group_data[day_key] = day_entry(day_schedule, group, source_name)
                group_data["updatedOn"] = day_schedule.updated_at.isoformat()
                changed += 1

        current_emergency = schedule.get("emergencyStatus")
        manual_control = (
            isinstance(current_emergency, dict)
            and current_emergency.get("manual") is True
        )
        same_emergency_date = (
            isinstance(current_emergency, dict)
            and str(current_emergency.get("date", ""))[:10] == date_text
        )
        if (
            getattr(day_schedule, "emergency_status", None) is False
            and isinstance(current_emergency, dict)
            and (
                (current_emergency.get("active") is True and same_emergency_date)
                or manual_control
            )
        ):
            emergency_time = parse_source_time(
                current_emergency.get("updatedOn")
                if current_emergency.get("active") is True
                else current_emergency.get("cancelledOn") or current_emergency.get("updatedOn")
            )
            candidate_time = parse_source_time(day_schedule.updated_at)
            if emergency_time is None or (candidate_time is not None and candidate_time > emergency_time):
                # A newer explicit provider signal releases any manual control.
                # Keep the current event metadata, but remove the manual marker
                # so the next source snapshot is handled normally.
                automatic_status = {
                    key: value for key, value in current_emergency.items()
                    if key not in {"manual", "manualAction", "manualRequestedAt", "manualRequestId"}
                }
                automatic_status.update({
                    "active": False,
                    "cancelledOn": day_schedule.updated_at.isoformat(),
                    "cancelledBy": source_label(source_name),
                    "source": source_label(source_name),
                })
                schedule["emergencyStatus"] = automatic_status
                emergency_changed = True
                print(f"{date_text}: newer explicit provider cancellation cleared emergency/manual control.")

    if changed or emergency_changed:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
            tmp.write(json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n")
            temp_name = tmp.name
        os.replace(temp_name, PATH)
        if emergency_changed:
            backup_path = Path("schedule-backup.json")
            if backup_path.is_file():
                try:
                    backup = json.loads(backup_path.read_text(encoding="utf-8"))
                    if isinstance(backup, dict):
                        backup["emergencyStatus"] = schedule.get("emergencyStatus")
                        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
                            tmp.write(json.dumps(backup, ensure_ascii=False, separators=(",", ":")) + "\n")
                            backup_temp_name = tmp.name
                        os.replace(backup_temp_name, backup_path)
                except (OSError, json.JSONDecodeError):
                    print("Warning: trusted backup emergency metadata could not be synchronized.")
        print(f"Saved {changed} group/day schedule entries and {'updated' if emergency_changed else 'no'} emergency-status metadata.")
    else:
        print("No newer confirmed schedule or emergency-status change; preserving current data.")


if __name__ == "__main__":
    main()
