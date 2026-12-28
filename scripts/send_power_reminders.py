#!/usr/bin/env python3
"""Send grouped Telegram reminders before scheduled power transitions."""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Kyiv")
GROUPS = [f"{number}.1" for number in range(1, 19)]
DAY_KEYS = ("today", "tomorrow")
VALID_STATUSES = {"ScheduleApplies", "NoOutages", "EmergencyShutdowns"}
LEAD_WINDOW_MINUTES = 20


def read_json(path: str | Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def group_days(group_data):
    """Return validated available days as {date: slots}, sorted chronologically."""
    days = {}
    for day_key in DAY_KEYS:
        entry = group_data.get(day_key) if isinstance(group_data, dict) else None
        if not isinstance(entry, dict) or entry.get("status") not in VALID_STATUSES:
            continue
        try:
            day = date.fromisoformat(str(entry.get("date", ""))[:10])
        except ValueError:
            continue
        slots = entry.get("slots")
        if isinstance(slots, list) and slots:
            days[day] = slots
    return dict(sorted(days.items()))


def collect_group_transitions(schedule, group):
    """Return all known transitions for one group, including the next event."""
    transitions = []
    previous_kind = None
    previous_day = None

    for day, slots in group_days(schedule.get(group, {})).items():
        if previous_day is None or day - previous_day != timedelta(days=1):
            previous_kind = None

        valid_slots = []
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            kind = slot.get("type")
            minute = slot.get("start")
            if (
                kind not in {"Definite", "NotPlanned"}
                or isinstance(minute, bool)
                or not isinstance(minute, int)
                or not 0 <= minute <= 1440
            ):
                continue
            valid_slots.append((minute, kind))

        for minute, kind in sorted(valid_slots, key=lambda item: item[0]):
            if previous_kind is not None and kind != previous_kind:
                at = datetime.combine(day, datetime.min.time(), TZ) + timedelta(minutes=minute)
                transitions.append((at, "off" if kind == "Definite" else "on"))
            previous_kind = kind

        previous_day = day

    return transitions


def collect_events(schedule, now, window_minutes=LEAD_WINDOW_MINUTES):
    """Group transitions by their exact scheduled time and state."""
    end = now + timedelta(minutes=window_minutes)
    events = defaultdict(lambda: {"off": [], "on": []})

    for group in GROUPS:
        for at, transition in collect_group_transitions(schedule, group):
            # Telegram channel: keep only upcoming power-restoration notices.
            # Scheduled power-off reminders are intentionally disabled.
            if transition == "on" and now < at <= end:
                events[at]["on"].append(group)

    return events


def next_transition(schedule, group, after):
    """Return the next known transition for a group after the current event."""
    for at, transition in collect_group_transitions(schedule, group):
        if at > after:
            return at, transition
    return None


def sorted_groups(groups):
    return sorted(set(groups), key=lambda group: int(group.split(".")[0]))


def transition_label(transition):
    return "відключення" if transition == "off" else "включення"


def is_quiet_hours(now):
    """Return whether Telegram notifications should be silent in Kyiv time."""
    return now.hour >= 22 or now.hour < 7


def build_messages(events, now, sent, schedule=None):
    """Build Telegram reminders with shutdown queues and grouped restoration times."""
    schedule = schedule or {}
    pending = []

    for at, sets in sorted(events.items()):
        off = sorted_groups(sets["off"])
        on = sorted_groups(sets["on"])
        # Never publish an upcoming shutdown notice to the Telegram channel.
        if not on:
            continue
        identity = (
            at.strftime("%Y-%m-%dT%H:%M")
            + "|"
            + ",".join(off)
            + "|"
            + ",".join(on)
        )
        if identity in sent:
            continue

        event_groups = off + on
        left = max(1, round((at - now).total_seconds() / 60))

        if off and not on:
            heading = f"🔴 О {at:%H:%M} вимикають світло (через ~{left} хв)"
            queues = off
        elif on and not off:
            heading = f"🟢 О {at:%H:%M} вмикають світло (через ~{left} хв)"
            queues = on
        else:
            heading = f"⚡ О {at:%H:%M} змінюється графік (через ~{left} хв)"
            queues = sorted_groups(event_groups)

        message_lines = [heading, "Черги: " + ", ".join(queues)]

        next_by_transition = defaultdict(list)
        for group in event_groups:
            following = next_transition(schedule, group, at)
            if following is None:
                continue
            next_at, next_kind = following
            next_by_transition[(next_at, next_kind)].append(group)

        next_events = [
            (next_at, kind, sorted_groups(groups))
            for (next_at, kind), groups in sorted(next_by_transition.items())
        ]

        if next_events:
            message_lines.extend(["", "🟢 Коли увімкнуть:" if any(
                kind == "on" for _, kind, _ in next_events
            ) else "🔴 Коли вимкнуть:"])
            for next_at, next_kind, groups in next_events:
                icon = "🟢" if next_kind == "on" else "🔴"
                queue_word = "черга" if len(groups) == 1 else "черги"
                message_lines.append(
                    f"• о {next_at:%H:%M} — {queue_word} {', '.join(groups)}"
                )

        pending.append((identity, "\n".join(message_lines)))

    return pending

def send(token, chat, message):
    body = urllib.parse.urlencode(
        {
            "chat_id": chat,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
            "disable_notification": "true" if is_quiet_hours(datetime.now(TZ)) else "false",
        }
    ).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=body
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram API error: " + str(result.get("description")))
    return result["result"]["message_id"]


def save_state(sent):
    Path(".runtime-state").mkdir(parents=True, exist_ok=True)
    Path(".runtime-state/power-reminder-state.json").write_text(
        json.dumps({"sent": sorted(sent)[-1000:]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main():
    now = datetime.now(TZ).replace(second=0, microsecond=0)
    schedule = read_json("schedule.json", {})
    state = read_json(".runtime-state/power-reminder-state.json", {"sent": []})
    sent = set(state.get("sent", []))
    events = collect_events(schedule, now)
    pending = build_messages(events, now, sent, schedule)

    if not pending:
        print("No upcoming transitions in the reminder window.")
        return 0

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        raise RuntimeError("Telegram token or chat ID is missing.")

    try:
        for identity, message in pending:
            message_id = send(token, chat, message)
            sent.add(identity)
            print(f"Sent {identity}; message_id={message_id}")
    finally:
        save_state(sent)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
