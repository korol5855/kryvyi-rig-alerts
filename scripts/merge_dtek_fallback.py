#!/usr/bin/env python3
"""Use complete DTEK-maintained fallback sources when YASNO lacks valid data."""
import asyncio
import json
from datetime import datetime, time, timedelta, date
from pathlib import Path
from zoneinfo import ZoneInfo

from ua_outages import Fetcher, now_kyiv, operator
from ua_outages.http import new_session

TZ = ZoneInfo("Europe/Kyiv")
PATH = Path("schedule.json")
GROUPS = [f"{number}.1" for number in range(1, 19)]
VALID_PRIMARY_STATUSES = {"ScheduleApplies", "NoOutages", "EmergencyShutdowns"}


def day_entry(day_schedule, group):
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

    return {
        "slots": slots,
        "date": datetime.combine(day, time.min, TZ).isoformat(),
        "status": "ScheduleApplies",
        "source": "dtek-fallback",
    }


async def fetch_fallback():
    op = operator("dtek-dnem")
    if not op or len(op.sources) < 2:
        print("No independent DTEK fallback sources are configured.")
        return {}

    now = now_kyiv()
    today = now.date()
    wanted = {today, today + timedelta(days=1)}
    selected = {}

    async with new_session() as session:
        for source in op.sources[1:]:
            try:
                http = Fetcher(session, source.hosts, timeout=25)
                result = await source.fetch(http, now)
                if not isinstance(result, dict):
                    print(f"{source.name}: unexpected response type")
                    continue

                for day in sorted(result):
                    if day not in wanted or day in selected:
                        continue
                    day_schedule = result[day]
                    available_groups = set(getattr(day_schedule, "groups", []))
                    if not set(GROUPS).issubset(available_groups):
                        print(f"{source.name}: {day} has incomplete groups; trying next source")
                        continue
                    possible_groups = [
                        group for group in GROUPS
                        if any(getattr(outage, "possible", False) for outage in day_schedule.outages(group))
                    ]
                    if possible_groups:
                        print(f"{source.name}: {day} contains uncertain outages for {possible_groups}; refusing to mark them as confirmed power or outage")
                        continue
                    selected[day] = day_schedule
                    print(f"Fallback source accepted: {source.name}, {day}, all 18 groups")

                if len(selected) == len(wanted):
                    break
            except Exception as exc:
                print(f"{source.name}: {type(exc).__name__}: {exc}")

    return {day.isoformat(): value for day, value in selected.items()}


def main():
    schedule = json.loads(PATH.read_text(encoding="utf-8"))
    fallback = asyncio.run(fetch_fallback())
    if not fallback:
        print("No complete fallback schedule; keeping trusted data unchanged.")
        return

    today = now_kyiv().date()
    wanted = {today: "today", today + timedelta(days=1): "tomorrow"}
    changed = 0
    stamp = now_kyiv().isoformat()

    for date_text, day_schedule in fallback.items():
        day = date.fromisoformat(date_text)
        day_key = wanted.get(day)
        if not day_key:
            continue

        for group in GROUPS:
            current = schedule.setdefault(group, {}).get(day_key, {})
            current_date = str(current.get("date", ""))[:10]
            status = current.get("status")
            current_slots = current.get("slots") or []

            # A correctly dated published schedule (including an explicit no-outage
            # or emergency status) is authoritative and must never be overwritten.
            current_valid = (
                current_date == date_text
                and status in VALID_PRIMARY_STATUSES
                and (status in {"NoOutages", "EmergencyShutdowns"} or bool(current_slots))
            )
            if current_valid:
                continue

            entry = day_entry(day_schedule, group)
            entry["sourceUpdatedOn"] = (
                day_schedule.updated_at.isoformat() if day_schedule.updated_at else None
            )
            schedule[group][day_key] = entry
            schedule[group]["updatedOn"] = stamp
            changed += 1

    if changed:
        PATH.write_text(
            json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        print(f"Applied complete DTEK fallback data to {changed} group/day entries.")
    else:
        print("YASNO already has valid published data; DTEK fallback was not applied.")


if __name__ == "__main__":
    main()
