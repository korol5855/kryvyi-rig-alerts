#!/usr/bin/env python3
"""Send grouped Telegram reminders before scheduled power transitions."""
from __future__ import annotations
import json, os, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Kyiv")
GROUPS = [f"{n}.1" for n in range(1, 19)]
DAY_KEYS = ("today", "tomorrow")
VALID_STATUSES = {"ScheduleApplies", "NoOutages", "EmergencyShutdowns"}
# GitHub-hosted cron is best-effort: runs are often late or skipped. The window is therefore
# wide (not a narrow 15-19 minute slice) and the message states the real time left.
# The sent-set below guarantees one message per transition regardless of window width.
LEAD_WINDOW_MINUTES = 20


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def group_days(group_data):
    """Return {date: slots} for a group's today/tomorrow entries, sorted by date."""
    days = {}
    for day_key in DAY_KEYS:
        entry = group_data.get(day_key) if isinstance(group_data, dict) else None
        if not isinstance(entry, dict) or entry.get("status") not in VALID_STATUSES:
            continue
        try:
            day = datetime.fromisoformat(str(entry.get("date", ""))[:10]).date()
        except ValueError:
            continue
        slots = entry.get("slots")
        if isinstance(slots, list) and slots:
            days[day] = slots
    return dict(sorted(days.items()))


def collect_events(schedule, now, window_minutes=LEAD_WINDOW_MINUTES):
    """Return {transition datetime: {"off": [groups], "on": [groups]}} inside (now, now+window]."""
    end = now + timedelta(minutes=window_minutes)
    events = defaultdict(lambda: {"off": [], "on": []})
    for group in GROUPS:
        previous, previous_day = None, None
        for day, slots in group_days(schedule.get(group, {})).items():
            # Carry the state across midnight only when the two days are consecutive.
            if previous_day is None or day - previous_day != timedelta(days=1):
                previous = None
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                kind, minute = slot.get("type"), slot.get("start")
                if isinstance(minute, bool) or not isinstance(minute, int) or kind not in {"Definite", "NotPlanned"}:
                    continue
                if previous is not None and kind != previous:
                    at = datetime.combine(day, datetime.min.time(), TZ) + timedelta(minutes=minute)
                    if now < at <= end:
                        events[at]["off" if kind == "Definite" else "on"].append(group)
                previous = kind
            previous_day = day
    return events


def minutes_word(minutes):
    return f"близько {max(1, minutes)} хв"


def build_messages(events, now, sent):
    pending = []
    for at, sets in sorted(events.items()):
        off = sorted(set(sets["off"]), key=lambda x: int(x.split(".")[0]))
        on = sorted(set(sets["on"]), key=lambda x: int(x.split(".")[0]))
        identity = at.strftime("%Y-%m-%dT%H:%M") + "|" + ",".join(off) + "|" + ",".join(on)
        if identity in sent:
            continue
        sections = []
        if off:
            sections.append("🔴 <b>ВІДКЛЮЧЕННЯ ЕЛЕКТРОЕНЕРГІЇ</b>\n<b>Групи:</b>\n" + "\n".join("• " + g for g in off))
        if on:
            sections.append("🟢 <b>ВІДНОВЛЕННЯ ЕЛЕКТРОПОСТАЧАННЯ</b>\n<b>Групи:</b>\n" + "\n".join("• " + g for g in on))
        heading = "⚡ <b>ЗМІНИ В ЕЛЕКТРОПОСТАЧАННІ</b>\n\n" if off and on else ""
        left = round((at - now).total_seconds() / 60)
        pending.append((identity, heading + "\n\n".join(sections)
                        + f"\n\n🕒 <b>Час:</b> {at:%H:%M}\n⏳ <b>До зміни:</b> {minutes_word(left)}"))
    return pending


def send(token, chat, message):
    body = urllib.parse.urlencode({"chat_id": chat, "text": message, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body)
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.loads(response.read().decode())
    if not result.get("ok"):
        raise RuntimeError("Telegram API error: " + str(result.get("description")))
    return result["result"]["message_id"]


def save_state(sent):
    Path(".runtime-state").mkdir(parents=True, exist_ok=True)
    # Keep only recent identities (they start with a timestamp), never an unbounded history.
    Path(".runtime-state/power-reminder-state.json").write_text(
        json.dumps({"sent": sorted(sent)[-1000:]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    now = datetime.now(TZ).replace(second=0, microsecond=0)
    schedule = read_json("schedule.json", {})
    state = read_json(".runtime-state/power-reminder-state.json", {"sent": []})
    sent = set(state.get("sent", []))
    pending = build_messages(collect_events(schedule, now), now, sent)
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
        # Persist what was actually delivered even if a later message failed,
        # so a retry never duplicates an already-sent reminder.
        save_state(sent)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
