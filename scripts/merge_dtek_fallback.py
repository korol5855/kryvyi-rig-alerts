#!/usr/bin/env python3
"""Fetch and select complete primary DTEK schedules for today and tomorrow."""
import asyncio
import json
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
import os
import re
import tempfile
from zoneinfo import ZoneInfo


TZ = ZoneInfo("Europe/Kyiv")
PATH = Path("schedule.json")
GROUPS = [f"{number}.1" for number in range(1, 19)]
PUBLISHED_STATUSES = {"ScheduleApplies", "NoOutages"}
PROTECTED_STATUSES = {"EmergencyShutdowns"}


def preferred_curl_browser_target(browser_types):
    """Pick a Chrome profile supported by the installed curl_cffi version."""
    supported = {
        str(browser.value)
        for browser in browser_types
        if re.fullmatch(r"chrome\\d+", str(browser.value))
    }
    return next(
        (target for target in ("chrome136", "chrome131", "chrome124", "chrome120") if target in supported),
        "chrome120",
    )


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
    """Use a successful mirror snapshot timestamp; the file's age is not a freshness test."""
    if not isinstance(payload, dict):
        return None
    status = payload.get("lastUpdateStatus")
    if not isinstance(status, dict) or status.get("ok") is not True or status.get("code") != 200:
        return None
    return parse_source_time(status.get("at")) or parse_source_time(payload.get("lastUpdated"))


def mirror_attention_text(payload):
    """Return an operator attention banner even when upstream cannot classify its wording."""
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


def should_replace_day(schedule, day_key, date_text, candidate_updated_at):
    """Only replace the whole day when a complete DTEK snapshot is provably newer."""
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
        if status in PROTECTED_STATUSES:
            return False, f"{group} reports emergency outages; keeping the emergency state"
        if status in PUBLISHED_STATUSES:
            published.append((group, group_data, entry))

    if not published:
        return True, "no complete published schedule exists"

    # DTEK is authoritative. It replaces a published YASNO/legacy snapshot even
    # when the providers' timestamps are not directly comparable. Once DTEK data
    # is present, only a newer complete DTEK snapshot may replace it.
    existing_dtek_times = []
    for group, group_data, entry in published:
        source = str(entry.get("source") or "").strip().lower()
        if source.startswith("dtek"):
            source_time = current_source_time(group_data, entry)
            if source_time is None:
                return False, f"{group} has DTEK data but no comparable source timestamp"
            existing_dtek_times.append(source_time)

    if existing_dtek_times:
        newest_dtek = max(existing_dtek_times)
        if candidate_time <= newest_dtek:
            return False, (
                f"DTEK candidate {candidate_time.isoformat()} is not newer than "
                f"the current DTEK snapshot {newest_dtek.isoformat()}"
            )
        return True, (
            f"new DTEK snapshot {candidate_time.isoformat()} supersedes "
            f"the current DTEK snapshot {newest_dtek.isoformat()}"
        )

    return True, "DTEK primary snapshot replaces the existing fallback/legacy schedule"


def day_is_complete(day_schedule):
    """Require all 18 fully parsed groups and no uncertain outage intervals."""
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
    return True, "all 18 groups are complete and confirmed"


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
        "source": source_name,
        "sourceUpdatedOn": source_time,
    }


async def fetch_fallback():
    """Fetch configured DTEK sources; select the newest complete snapshot per day."""
    # The optional DTEK parser is isolated so its failure can trigger the YASNO fallback.
    # Missing/broken parser dependencies must never block a valid primary schedule.
    from ua_outages import Fetcher, now_kyiv, operator
    from ua_outages.http import new_session
    from ua_outages.providers.dtek import DtekPage, MIRROR_URL, OutageDataUa, parse_mirror, parse_page

    op = operator("dtek-dnem")
    if not op:
        print("No DTEK operator configuration is available.")
        return {}
    # Do not rely on a positional assumption that YASNO is always sources[0].
    # This fallback intentionally runs only DTEK's official page and its DTEK mirror.
    dtek_sources = [
        source for source in op.sources
        if isinstance(source, (DtekPage, OutageDataUa))
    ]
    if not dtek_sources:
        print("No independent DTEK fallback sources are configured.")
        return {}

    now = now_kyiv()
    wanted = {now.date(), now.date() + timedelta(days=1)}
    candidates = {day: [] for day in wanted}

    async def query_anchor(session, source, anchor):
        """Ask a provider explicitly for one calendar day; some parsers only return the anchor day."""
        try:
            http = Fetcher(session, source.hosts, timeout=25)
            result = await source.fetch(http, anchor)
            if not isinstance(result, dict):
                print(f"{source.name} ({anchor.date()}): unexpected response type")
                return []
            found = []
            for day, day_schedule in result.items():
                if day not in wanted:
                    continue
                complete, reason = day_is_complete(day_schedule)
                if not complete:
                    print(f"{source.name}: {day} rejected — {reason}")
                    continue
                # Guard against providers returning a schedule under the wrong dictionary key.
                if getattr(day_schedule, "day", day) != day:
                    print(f"{source.name}: {day} rejected — payload date does not match its key")
                    continue
                found.append((day, day_schedule))
                print(
                    f"{source.name}: complete candidate for {day}, "
                    f"updated {day_schedule.updated_at.isoformat()}"
                )
            return found
        except Exception as exc:
            print(f"{source.name} ({anchor.date()}): {type(exc).__name__}: {exc}")
            return []

    async def query_mirror(session, source):
        """Fetch the DTEK mirror once and retain its schedule-version timestamp."""
        try:
            http = Fetcher(session, source.hosts, timeout=25)
            response = await http.get(MIRROR_URL.format(region=source.region))
            payload = response.json()
            mirror_timestamp = mirror_source_timestamp(payload)
            if mirror_timestamp is None:
                print(
                    f"{source.name}: rejected — mirror update status/timestamp "
                    "is missing or unsuccessful"
                )
                return []

            # v0.7.16 validates the mirror by fact.today rollover (not by file age)
            # and classifies known DTEK banners. Also log the raw operator warning:
            # some current wording ("аварію або масові відключення; графік може не діяти")
            # is deliberately not promoted to a confirmed network-wide emergency.
            notice = mirror_attention_text(payload)
            if notice:
                print(f"{source.name}: operator attention: {notice}")
            schedules = parse_mirror(payload, now, source.groups)
            found = []
            for day, day_schedule in schedules.items():
                if day not in wanted:
                    continue
                # fact.update is the schedule's own timestamp when present. The mirror's
                # successful lastUpdateStatus/lastUpdated is the fallback for fact.update=null.
                source_timestamp = (
                    parse_source_time(getattr(day_schedule, "updated_at", None))
                    or mirror_timestamp
                )
                day_schedule = replace(day_schedule, updated_at=source_timestamp)

                if day_schedule.notes:
                    print(
                        f"{source.name}: notice for {day}: "
                        + " | ".join(day_schedule.notes)
                    )
                complete, reason = day_is_complete(day_schedule)
                if not complete:
                    print(f"{source.name}: {day} rejected — {reason}")
                    continue
                if day_schedule.day != day:
                    print(f"{source.name}: {day} rejected — payload date does not match its key")
                    continue
                found.append((day, day_schedule))
                print(
                    f"{source.name}: complete candidate for {day}, "
                    f"updated {source_timestamp.isoformat()}"
                )
            return found
        except Exception as exc:
            print(f"{source.name}: {type(exc).__name__}: {exc}")
            return []

    async def query_dtek_page(session, source):
        """Fetch the official DTEK page with a Chrome-matched TLS/client fingerprint."""
        try:
            from curl_cffi.requests import AsyncSession
            try:
                from curl_cffi import BrowserType
            except ImportError:
                from curl_cffi.requests import BrowserType

            target = preferred_curl_browser_target(BrowserType)
            http = AsyncSession(impersonate=target)
        except Exception as exc:
            print(
                f"{source.name}: Chrome-impersonating transport unavailable — "
                f"{type(exc).__name__}: {exc}"
            )
            return []

        try:
            delays = (0, 2, 8)
            last_reason = "unknown response"
            for attempt, delay in enumerate(delays, start=1):
                if delay:
                    await asyncio.sleep(delay)
                try:
                    response = await http.get(
                        source.url,
                        headers={
                            "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7",
                            **({"Referer": source.url, "Sec-Fetch-Site": "same-origin"} if attempt > 1 else {}),
                        },
                        timeout=15,
                        allow_redirects=True,
                    )
                    html = response.text or ""
                    status = response.status_code
                    # A real DTEK page can include _Incapsula_Resource. The decisive
                    # signal is whether the expected schedule object is present.
                    if status == 200 and "DisconSchedule.fact" in html:
                        result = await asyncio.to_thread(parse_page, html, source.groups)
                        print(
                            f"{source.name}: official page fetched with {target} "
                            f"(attempt {attempt}/{len(delays)})"
                        )
                        found = []
                        for day, day_schedule in result.items():
                            if day not in wanted:
                                continue
                            complete, reason = day_is_complete(day_schedule)
                            if not complete:
                                print(f"{source.name}: {day} rejected — {reason}")
                                continue
                            if getattr(day_schedule, "day", day) != day:
                                print(f"{source.name}: {day} rejected — payload date does not match its key")
                                continue
                            found.append((day, day_schedule))
                            print(
                                f"{source.name}: complete candidate for {day}, "
                                f"updated {day_schedule.updated_at.isoformat()}"
                            )
                        return found

                    if status in (200, 403):
                        last_reason = (
                            f"HTTP {status} without DisconSchedule.fact "
                            f"(HTML length {len(html)})"
                        )
                        print(
                            f"{source.name}: DTEK protection/interstitial on "
                            f"{target}, attempt {attempt}/{len(delays)}; "
                            "retrying same browser session"
                        )
                        continue

                    last_reason = f"HTTP {status} (HTML length {len(html)})"
                    if status == 429 or status >= 500:
                        print(f"{source.name}: temporary official-page response {last_reason}")
                        continue
                    print(f"{source.name}: official page rejected — {last_reason}")
                    return []
                except Exception as exc:
                    last_reason = f"{type(exc).__name__}: {exc}"
                    print(
                        f"{source.name}: Chrome transport attempt "
                        f"{attempt}/{len(delays)} failed — {last_reason}"
                    )

            print(
                f"{source.name}: official DTEK page unavailable after "
                f"{len(delays)} Chrome-matched attempts — {last_reason}"
            )
            return []
        finally:
            await http.close()

    async def query(session, priority, source):
        """Fetch DTEK providers; one official-page request covers both calendar days."""
        if isinstance(source, OutageDataUa):
            found = await query_mirror(session, source)
        elif isinstance(source, DtekPage):
            found = await query_dtek_page(session, source)
        else:
            # Keep any future non-mirror source isolated to its own day requests.
            anchors = [
                datetime.combine(day, time.min, TZ) if day != now.date() else now
                for day in sorted(wanted)
            ]
            results = await asyncio.gather(
                *(query_anchor(session, source, anchor) for anchor in anchors)
            )
            newest = {}
            for result in results:
                for day, day_schedule in result:
                    previous = newest.get(day)
                    if previous is None or day_schedule.updated_at > previous.updated_at:
                        newest[day] = day_schedule
            found = list(newest.items())

        return [
            (day, (day_schedule.updated_at, -priority, source.name, day_schedule))
            for day, day_schedule in found
        ]

    async with new_session() as session:
        # The first provider is the DTEK official page. Query every DTEK alternative for both calendar
        # days concurrently. Passing tomorrow's date explicitly is essential for parsers
        # whose default fetch window contains only the current day.
        results = await asyncio.gather(
            *(query(session, priority, source) for priority, source in enumerate(dtek_sources))
        )
    for found in results:
        for day, candidate in found:
            candidates[day].append(candidate)

    selected = {}
    for day, values in candidates.items():
        if not values:
            continue
        # Newest source timestamp wins; official DTEK page wins an exact timestamp tie
        # because it appears before the independent mirror in the provider registry.
        updated_at, _, source_name, day_schedule = max(values, key=lambda item: (item[0], item[1]))
        selected[day.isoformat()] = (day_schedule, source_name)
        print(f"Selected {source_name} for {day}: {updated_at.isoformat()}")
    return selected


def main():
    try:
        schedule = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Cannot load current trusted schedule; refusing DTEK merge: {type(exc).__name__}: {exc}")
    try:
        fallback = asyncio.run(fetch_fallback())
    except Exception as exc:
        print(f"WARNING: optional DTEK fallback unavailable: {type(exc).__name__}: {exc}")
        return
    if not fallback:
        print("No complete, timestamped DTEK schedule; keeping trusted data unchanged.")
        return

    changed = 0
    available_days = []
    for date_text, (day_schedule, source_name) in fallback.items():
        day_key = "today" if date_text == datetime.now(TZ).date().isoformat() else "tomorrow"
        # Availability is enough to reserve this day for DTEK. Even when the
        # candidate is unchanged, YASNO must not replace a valid DTEK snapshot.
        available_days.append(day_key)
        replace, reason = should_replace_day(schedule, day_key, date_text, day_schedule.updated_at)
        print(f"{date_text}: {reason}")
        if not replace:
            continue

        source_label = "dtek-official" if source_name.lower().startswith("dtek ") else "dtek-mirror"
        for group in GROUPS:
            group_data = schedule.setdefault(group, {})
            group_data[day_key] = day_entry(day_schedule, group, source_label)
            group_data["updatedOn"] = day_schedule.updated_at.isoformat()
            changed += 1
    marker = Path("dtek-primary-days.txt")
    if available_days:
        marker.write_text("\n".join(available_days) + "\n", encoding="utf-8")
    else:
        marker.unlink(missing_ok=True)

    if changed:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
            tmp.write(json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n")
            temp_name = tmp.name
        os.replace(temp_name, PATH)
        print(f"Applied the newest complete DTEK snapshot to {changed} group/day entries.")
    else:
        print("No DTEK candidate was newer than the current published schedule.")


if __name__ == "__main__":
    main()
