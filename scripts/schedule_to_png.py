#!/usr/bin/env python3
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

TEST_MODE = os.environ.get("TEST_MODE", "false").lower() == "true"
TZ = ZoneInfo("Europe/Kyiv")
now = datetime.now(TZ)
DAY_KEY = os.environ.get('SCHEDULE_DAY', 'today')
if DAY_KEY not in ('today', 'tomorrow'):
    raise SystemExit('SCHEDULE_DAY must be today or tomorrow')
W, pad, gap, cols, start_y = 4500, 90, 115, 3, 880
card_w = (W - pad * 2 - gap * (cols - 1)) // cols

def font(size, bold=False):
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(path, size)

def fmt(minutes):
    minutes = int(minutes)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"

def center_text(draw, xy, text, fnt, fill):
    draw.text(xy, str(text), font=fnt, fill=fill, anchor="mm")

def ukrainian_date(dt):
    weekdays = ["понеділок", "вівторок", "середа", "четвер", "п’ятниця", "субота", "неділя"]
    months = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
    return f"{weekdays[dt.weekday()]} {dt.day} {months[dt.month - 1]} {dt.year}"

def watermark(img, box):
    x, y, w, h = box
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = font(30, True)
    # Similar subtle, diagonal repeating watermark used by the site's PNG export.
    for yy in range(-h, h * 2, 150):
        for xx in range(-h, w + h, 430):
            d.text((xx, yy), "™ Кривий Ріг АЛЕРТС", font=f, fill=(183, 208, 229, 14))
    layer = layer.rotate(15, resample=Image.Resampling.BICUBIC, expand=False)
    img.alpha_composite(layer, (x, y))

if TEST_MODE:
    with open("test_schedule.json", "r", encoding="utf-8") as f:
        schedule = json.load(f)
    try:
        with open("test_previous_schedule.json", "r", encoding="utf-8") as f:
            previous_schedule = json.load(f)
    except (OSError, json.JSONDecodeError):
        previous_schedule = {}
else:
    with open("schedule.json", "r", encoding="utf-8") as f:
        schedule = json.load(f)
    try:
        with open("previous-schedule.json", "r", encoding="utf-8") as f:
            previous_schedule = json.load(f)
    except (OSError, json.JSONDecodeError):
        previous_schedule = {}

keys = sorted((k for k in schedule if __import__("re").fullmatch(r"ТЕСТ [1-6]", k)), key=lambda k: int(k.split()[-1])) if TEST_MODE else sorted((k for k in schedule if __import__("re").fullmatch(r"\d+\.\d+", k)), key=lambda k: int(k.split(".")[0]))
if (TEST_MODE and len(keys) != 6) or (not TEST_MODE and len(keys) != 18):
    raise SystemExit("Expected 6 test groups" if TEST_MODE else f"Expected 18 groups, found {len(keys)}")

prepared = []
for key in keys:
    entry = schedule.get(key, {}).get(DAY_KEY, {})
    slots = entry.get("slots") if isinstance(entry.get("slots"), list) else []
    outages = [v for v in slots if v.get("type") == "Definite"]
    powered = [v for v in slots if v.get("type") == "NotPlanned"]
    off_lines = [f"{fmt(v['start'])}–{fmt(v['end'])}" for v in outages] or [
        "Немає відключень" if entry.get("status") == "NoOutages" else
        "Екстрені відключення" if entry.get("status") == "EmergencyShutdowns" else
        "Графік не опубліковано"
    ]
    on_lines = [f"{fmt(v['start'])}–{fmt(v['end'])}" for v in powered] or [
        "Увесь день" if entry.get("status") == "NoOutages" else "Очікуємо дані"
    ]
    old_entry = previous_schedule.get(key, {}).get(DAY_KEY, {})
    old_slots = old_entry.get("slots") if isinstance(old_entry.get("slots"), list) else []
    old_items = [{"start": int(v["start"]), "end": int(v["end"]), "text": f"{fmt(v['start'])}–{fmt(v['end'])}"} for v in old_slots if v.get("type") == "Definite"]
    new_items = [{"start": int(v["start"]), "end": int(v["end"]), "text": f"{fmt(v['start'])}–{fmt(v['end'])}"} for v in outages]
    valid_statuses = {"ScheduleApplies", "WaitingForSchedule", "NoOutages"}
    diff = None
    if (old_entry.get("date") and entry.get("date")
        and str(old_entry.get("date"))[:10] == str(entry.get("date"))[:10]
        and old_entry.get("status") in valid_statuses and entry.get("status") in valid_statuses
        and [(v["start"], v["end"]) for v in old_items] != [(v["start"], v["end"]) for v in new_items]):
        used, diff = set(), []
        for old in old_items:
            exact = next((i for i, n in enumerate(new_items) if i not in used and n["start"] == old["start"] and n["end"] == old["end"]), None)
            if exact is not None:
                used.add(exact)
                diff.append({"text": old["text"], "color": "#fff0f0", "strike": False, "sort_start": old["start"], "sort_order": 0})
                continue
            best, best_overlap = None, 0
            for i, new in enumerate(new_items):
                if i in used:
                    continue
                overlap = max(0, min(old["end"], new["end"]) - max(old["start"], new["start"]))
                if overlap > best_overlap:
                    best, best_overlap = i, overlap
            diff.append({"text": old["text"], "color": "#d99a9a", "strike": True, "sort_start": old["start"], "sort_order": 0})
            if best is not None:
                used.add(best)
                new = new_items[best]
                diff.append({"text": new["text"], "color": "#55dcff", "strike": False, "sort_start": new["start"], "sort_order": 1})
        for i, new in enumerate(new_items):
            if i not in used:
                diff.append({"text": new["text"], "color": "#55dcff", "strike": False, "sort_start": new["start"], "sort_order": 1})
        if not new_items:
            diff.append({"text": "Немає відключень", "color": "#fff0f0", "strike": False, "sort_start": 0, "sort_order": 0})
        diff.sort(key=lambda v: (v["sort_start"], v["sort_order"]))
    prepared.append({"key": key, "off": off_lines, "on": on_lines, "diff": diff})

card_h = max(300 + (len(v["diff"]) if v["diff"] else len(v["off"])) * 112 for v in prepared)
rows = [prepared[i:i+cols] for i in range(0, len(prepared), cols)]
y = start_y
for row in rows:
    for i, item in enumerate(row):
        item["x"], item["y"] = pad + i * (card_w + gap), y
    y += card_h + gap
footer_y = y + 40
H = footer_y + 390

img = Image.new("RGBA", (W, H), (8, 13, 22, 255))
# Dark navy radial-like glow at the top, approximated with a smooth vertical gradient.
pix = img.load()
for yy in range(min(H, 1100)):
    t = yy / 1100
    glow = max(0.0, 1.0 - t)
    r = int(8 + 13 * glow)
    g = int(13 + 40 * glow)
    b = int(22 + 59 * glow)
    for xx in range(W):
        # Slightly stronger glow near the horizontal center.
        dx = abs(xx - W / 2) / (W / 2)
        factor = glow * max(0.0, 1.0 - dx * 0.72)
        pix[xx, yy] = (int(8 + 13 * factor), int(13 + 40 * factor), int(22 + 59 * factor), 255)

watermark(img, (0, 0, W, 650))
d = ImageDraw.Draw(img)
logo = Image.open("assets/logo.png").convert("RGBA")
# The emblem occupies the full header height: top edge to the divider above the schedule cards.
logo_h = 700
logo_w = round(logo.width * logo_h / logo.height)
logo = logo.resize((logo_w, logo_h), Image.Resampling.LANCZOS)
img.alpha_composite(logo, (W - pad - logo.width, 0))
header_x = pad
d.text((header_x, 132), ("ТЕСТОВИЙ ГРАФІК · НЕ ДЛЯ ПУБЛІКАЦІЇ" if TEST_MODE else "Графік відключень від @krrig_alerts"), font=font(88, True), fill="#7ccfec", anchor="ls")
date_text = next((schedule.get(k, {}).get(DAY_KEY, {}).get("date") for k in keys if schedule.get(k, {}).get(DAY_KEY, {}).get("date")), None)
report_date = datetime.fromisoformat(date_text).astimezone(TZ) if date_text else now
d.text((header_x, 258), ("Тестовий час · " if TEST_MODE else "Усі групи на ") + ukrainian_date(report_date), font=font(108, True), fill="#edf5ff", anchor="ls")
d.text((header_x, 378), ("Тестування автоматичного оновлення та Telegram" if TEST_MODE else "Дніпропетровська обл., Кривий Ріг"), font=font(74), fill="#b7c8d9", anchor="ls")
d.text((header_x, 490), "™ Кривий Ріг АЛЕРТС", font=font(68, True), fill="#91a4ba", anchor="ls")
d.line((pad, 700, W-pad, 700), fill="#26384d", width=2)

for item in prepared:
    x, cy = item["x"], item["y"]
    d.rounded_rectangle((x, cy, x + card_w, cy + card_h), radius=18, fill="#142337", outline="#46617e", width=2)
    watermark(img, (x, cy, card_w, card_h))
    d = ImageDraw.Draw(img)
    inner_x = x + 34
    col_w = card_w - 100
    center_text(d, (x + card_w / 2, cy + 82), item["key"], font(80, True), "#55dcff")
    center_text(d, (x + card_w / 2, cy + 190), "БЕЗ СВІТЛА", font(58, True), "#ff8585")
    if item["diff"]:
        mid_x = x + card_w / 2
        for i, change in enumerate(item["diff"]):
            line_y = cy + 250 + i * 112
            change_font = font(62, True)
            center_text(d, (mid_x, line_y), change["text"], change_font, change["color"])
            if change["strike"]:
                text_box = d.textbbox((0, 0), change["text"], font=change_font)
                text_width = text_box[2] - text_box[0]
                d.line((mid_x - text_width / 2 - 5, line_y, mid_x + text_width / 2 + 5, line_y), fill="#ff6b6b", width=5)
    else:
        for i, line in enumerate(item["off"]):
            center_text(d, (x + card_w / 2, cy + 300 + i * 112), line, font(82, True), "#fff0f0")

watermark(img, (0, footer_y, W, H - footer_y))
d = ImageDraw.Draw(img)
legend_title_y = footer_y + 48
center_text(d, (W / 2, legend_title_y), "ЯК ЧИТАТИ ЗМІНИ", font(58, True), "#91a4ba")
legend_y = footer_y + 175
legend_items = [
    ("#ffffff", "БЕЗ ЗМІН", False),
    ("#ff6b6b", "СТАРИЙ ЧАС", True),
    ("#55dcff", "НОВИЙ ЧАС", False),
]
for i, (color, label, strike) in enumerate(legend_items):
    center_x = pad + i * (card_w + gap) + card_w / 2
    label_font = font(88, True)
    label_width = d.textlength(label, font=label_font)
    start_x = center_x - label_width / 2
    d.text((center_x, legend_y), label, font=label_font, fill=color, anchor="mm")
    if strike:
        d.line((start_x - 8, legend_y, start_x + label_width + 8, legend_y), fill="#ff6b6b", width=6)

disclaimer = ("ТЕСТ · НЕ Є РЕАЛЬНИМ ГРАФІКОМ" if TEST_MODE else "Дані за графіком ДТЕК · Графік може змінюватися")
disclaimer_font = font(56, True)
d.text((W / 2, H - 55), disclaimer, font=disclaimer_font, fill="#c4d4e5", anchor="ms")
# Telegram sendPhoto rejects photos when width + height exceeds 10,000.
# Keep the approved 3:~3.69 proportions while leaving a safe margin.
out = img.convert("RGB")
max_sum = 9900
scale = min(1.0, max_sum / (out.width + out.height))
if scale < 1.0:
    out = out.resize((round(out.width * scale), round(out.height * scale)), Image.Resampling.LANCZOS)
out.save("schedule-update.png", "PNG", optimize=True)
print(f"Created schedule-update.png ({out.width}x{out.height})")
