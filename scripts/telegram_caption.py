#!/usr/bin/env python3
import json, os, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

day_key = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SCHEDULE_DAY", "today")
data = json.loads(Path("schedule.json").read_text(encoding="utf-8"))
date_value = next((item.get(day_key, {}).get("date") for item in data.values() if isinstance(item, dict) and isinstance(item.get(day_key), dict) and item[day_key].get("date")), None)
dt = datetime.fromisoformat(date_value).astimezone(ZoneInfo("Europe/Kyiv")) if date_value else datetime.now(ZoneInfo("Europe/Kyiv"))
if len(sys.argv) > 2 and sys.argv[2] == "--date":
    print(dt.date().isoformat())
else:
    weekdays = ["понеділок", "вівторок", "середа", "четвер", "п’ятниця", "субота", "неділя"]
    day_label = "завтра" if day_key == "tomorrow" else "сьогодні"
    marker = ".telegram-has-published-tomorrow" if day_key == "tomorrow" else ".telegram-has-published"
    published_date = Path(marker).read_text(encoding="utf-8").strip() if Path(marker).exists() else ""
    prefix = f"🔄 Оновлення на {day_label}:" if published_date == dt.date().isoformat() else f"📅 На {day_label}:"
    print(f"{prefix} {dt:%d.%m.%Y} ({weekdays[dt.weekday()]})\\n📊 Дніпропетровська обл., всі групи")
