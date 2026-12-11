#!/usr/bin/env python3
"""Compare every complete DTEK source with YASNO and use the freshest confirmed schedule."""
import asyncio
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
import os
import tempfile
from zoneinfo import ZoneInfo


TZ = ZoneInfo("Europe/Kyiv")
PATH = Path("schedule.json")
GROUPS = [f"{number}.1" for number in range(1, 19)]
PUBLISHED_STATUSES = {"ScheduleApplies", "NoOutages"}
PROTECTED_STATUSES = {"EmergencyShutdowns"}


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
        return True, "no complete published YASNO schedule exists"

    timestamps = []
    for group, group_data, entry in published:
        source_time = current_source_time(group_data, entry)
        if source_time is None:
            return False, f"{group} has published data but no comparable source timestamp"
        timestamps.append(source_time)

    newest_primary = max(timestamps)
    if candidate_time <= newest_primary:
        return False, (
            f"DTEK timestamp {candidate_time.isoformat()} is not newer than "
            f"YASNO {newest_primary.isoformat()}"
        )
    return True, (
        f"DTEK {candidate_time.isoformat()} is newer than YASNO "
        f"{newest_primary.isoformat()}"
    )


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
    """Fetch all configured DTEK sources; select the newest complete snapshot per day."""
    # The optional DTEK parser is isolated from the primary YASNO API.
    # Missing/broken parser dependencies must never block a valid primary schedule.
    from ua_outages import Fetcher, now_kyiv, operator
    from ua_outages.http import new_session

    op = operator("dtek-dnem")
    if not op or len(op.sources) < 2:
        print("No independent DTEK fallback sources are configured.")
        return {}

    now = now_kyiv()
    wanted = {now.date(), now.date() + timedelta(days=1)}
    candidates = {day: [] for day in wanted}

    async def query(session, priority, source):
        """Fetch one fallback source; a failure only affects that source."""
        found = []
        try:
            http = Fetcher(session, source.hosts, timeout=25)
            result = await source.fetch(http, now)
            if not isinstance(result, dict):
                print(f"{source.name}: unexpected response type")
                return found
            for day in sorted(result):
                if day not in wanted:
                    continue
                day_schedule = result[day]
                complete, reason = day_is_complete(day_schedule)
                if not complete:
                    print(f"{source.name}: {day} rejected — {reason}")
                    continue
                found.append((day, (day_schedule.updated_at, -priority, source.name, day_schedule)))
                print(
                    f"{source.name}: complete candidate for {day}, "
                    f"updated {day_schedule.updated_at.isoformat()}"
                )
        except Exception as exc:
            print(f"{source.name}: {type(exc).__name__}: {exc}")
        return found

    async with new_session() as session:
        # The first provider is YASNO. Query every DTEK alternative after it concurrently,
        # so one slow source no longer delays the others (priority order is preserved).
        results = await asyncio.gather(
            *(query(session, priority, source) for priority, source in enumerate(op.sources[1:]))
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
    for date_text, (day_schedule, source_name) in fallback.items():
        day_key = "today" if date_text == datetime.now(TZ).date().isoformat() else "tomorrow"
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
