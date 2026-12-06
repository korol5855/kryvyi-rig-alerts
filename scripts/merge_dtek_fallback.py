#!/usr/bin/env python3
"""Use DTEK's own schedule page, then its maintained mirror, if YASNO is stale."""
import asyncio
import json
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ua_outages import Fetcher, now_kyiv, operator
from ua_outages.http import new_session

TZ = ZoneInfo("Europe/Kyiv")
PATH = Path("schedule.json")
GROUPS = [f"{n}.1" for n in range(1, 19)]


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
    for i in range(1, 49):
        if i == 48 or cells[i] != cells[start]:
            slots.append({"start": start * 30, "end": i * 30, "type": cells[start]})
            start = i
    return {
        "slots": slots,
        "date": datetime.combine(day, time.min, TZ).isoformat(),
        "status": "ScheduleApplies",
        "source": "dtek-fallback",
    }


async def fetch_fallback():
    op = operator("dtek-dnem")
    if not op or len(op.sources) < 2:
        return {}
    async with new_session() as session:
        for source in op.sources[1:]:
            try:
                http = Fetcher(session, source.hosts, timeout=25)
                result = await source.fetch(http, now_kyiv())
                today = now_kyiv().date()
                wanted = {today, today + timedelta(days=1)}
                result = {d: value for d, value in result.items() if d in wanted}
                if not result:
                    print(f"{source.name}: no current/tomorrow schedule published")
                    continue
                for day, data in result.items():
                    if len(set(data.mentioned_groups()) & set(GROUPS)) >= 18:
                        print(f"Fallback source selected: {source.name}, {day}, 18 groups")
                        return {day.isoformat(): data}
                print(f"{source.name}: incomplete group set; trying next source")
            except Exception as exc:
                print(f"{source.name}: {type(exc).__name__}: {exc}")
    return {}


def main():
    schedule = json.loads(PATH.read_text(encoding="utf-8"))
    fallback = asyncio.run(fetch_fallback())
    if not fallback:
        print("No valid fallback schedule; keeping primary data unchanged.")
        return

    today = now_kyiv().date()
    wanted = {today: "today", today + timedelta(days=1): "tomorrow"}
    changed = 0
    stamp = now_kyiv().isoformat()
    for date_text, day_schedule in fallback.items():
        from datetime import date
        day = date.fromisoformat(date_text)
        key = wanted.get(day)
        if not key:
            continue
        for group in GROUPS:
            if group not in day_schedule.mentioned_groups():
                continue
            current = schedule.setdefault(group, {}).get(key, {})
            current_date = str(current.get("date", ""))[:10]
            current_slots = current.get("slots") or []
            current_valid = current_date == date_text and current.get("status") in ("ScheduleApplies", "NoOutages") and bool(current_slots)
            # YASNO remains primary whenever it has a complete schedule for the right date.
            if current_valid:
                continue
            entry = day_entry(day_schedule, group)
            entry["sourceUpdatedOn"] = day_schedule.updated_at.isoformat() if day_schedule.updated_at else None
            schedule[group][key] = entry
            schedule[group]["updatedOn"] = stamp
            changed += 1

    if changed:
        PATH.write_text(json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"Applied DTEK fallback to {changed} group/day entries.")
    else:
        print("Primary YASNO schedule already has valid dates; fallback not needed.")


if __name__ == "__main__":
    main()
