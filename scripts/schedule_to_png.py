#!/usr/bin/env python3
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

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

with open("schedule.json", "r", encoding="utf-8") as f:
    schedule = json.load(f)
try:
    with open("previous-schedule.json", "r", encoding="utf-8") as f:
        previous_schedule = json.load(f)
except (OSError, json.JSONDecodeError):
    previous_schedule = {}

keys = sorted((k for k in schedule if __import__("re").fullmatch(r"\d+\.\d+", k)), key=lambda k: int(k.split(".")[0]))
if len(keys) != 18:
    raise SystemExit(f"Expected 18 groups, found {len(keys)}")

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
    old_times = [f"{fmt(v['start'])}–{fmt(v['end'])}" for v in old_slots if v.get("type") == "Definite"]
    new_times = [f"{fmt(v['start'])}–{fmt(v['end'])}" for v in outages]
    valid_statuses = {"ScheduleApplies", "WaitingForSchedule", "NoOutages"}
    diff = None
    if (old_entry.get("date") and entry.get("date")
        and str(old_entry.get("date"))[:10] == str(entry.get("date"))[:10]
        and old_entry.get("status") in valid_statuses and entry.get("status") in valid_statuses
        and old_times != new_times):
        diff = {"old": ", ".join(old_times) if old_times else "Немає відключень",
                "new": ", ".join(new_times) if new_times else "Немає відключень"}
    prepared.append({"key": key, "off": off_lines, "on": on_lines, "diff": diff})

card_h = max(280 + max(len(v["off"]) + (2 if v["diff"] else 0), len(v["on"])) * 92 for v in prepared)
rows = [prepared[i:i+cols] for i in range(0, len(prepared), cols)]
y = start_y
for row in rows:
    for i, item in enumerate(row):
        item["x"], item["y"] = pad + i * (card_w + gap), y
    y += card_h + gap
footer_y = y + 40
H = footer_y + 220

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
logo.thumbnail((360, 360), Image.Resampling.LANCZOS)
img.alpha_composite(logo, (pad, 28))
header_x = pad + 410
d.text((header_x, 132), "Графік відключень від @krrig_alerts", font=font(88, True), fill="#7ccfec", anchor="ls")
date_text = next((schedule.get(k, {}).get(DAY_KEY, {}).get("date") for k in keys if schedule.get(k, {}).get(DAY_KEY, {}).get("date")), None)
report_date = datetime.fromisoformat(date_text).astimezone(TZ) if date_text else now
d.text((header_x, 258), "Усі групи на " + ukrainian_date(report_date), font=font(108, True), fill="#edf5ff", anchor="ls")
d.text((header_x, 378), "Дніпропетровська обл., Кривий Ріг", font=font(74), fill="#b7c8d9", anchor="ls")
d.text((header_x, 490), "™ Кривий Ріг АЛЕРТС", font=font(68, True), fill="#91a4ba", anchor="ls")
d.line((pad, 700, W-pad, 700), fill="#26384d", width=2)

for item in prepared:
    x, cy = item["x"], item["y"]
    d.rounded_rectangle((x, cy, x + card_w, cy + card_h), radius=18, fill="#142337", outline="#46617e", width=2)
    watermark(img, (x, cy, card_w, card_h))
    d = ImageDraw.Draw(img)
    inner_x = x + 34
    col_gap = 28
    col_w = (card_w - 68 - col_gap) / 2
    right_x = inner_x + col_w + col_gap
    center_text(d, (x + card_w / 2, cy + 82), item["key"], font(80, True), "#55dcff")
    d.line((x + card_w / 2, cy + 150, x + card_w / 2, cy + card_h - 22), fill="#344b63", width=2)
    center_text(d, (inner_x + col_w / 2, cy + 190), "БЕЗ СВІТЛА", font(58, True), "#ff8585")
    center_text(d, (right_x + col_w / 2, cy + 190), "ЗІ СВІТЛОМ", font(58, True), "#42e6a0")
    if item["diff"]:
        old_y, new_y = cy + 250, cy + 334
        center_text(d, (inner_x + col_w / 2, old_y), item["diff"]["old"], font(62, True), "#d99a9a")
        old_box = d.textbbox((0, 0), item["diff"]["old"], font=font(62, True))
        old_width = old_box[2] - old_box[0]
        mid_x = inner_x + col_w / 2
        d.line((mid_x - old_width / 2, old_y, mid_x + old_width / 2, old_y), fill="#d99a9a", width=3)
        center_text(d, (mid_x, new_y), item["diff"]["new"], font(72, True), "#ffffff")
    else:
        for i, line in enumerate(item["off"]):
            center_text(d, (inner_x + col_w / 2, cy + 280 + i * 92), line, font(72, True), "#fff0f0")
    for i, line in enumerate(item["on"]):
        center_text(d, (right_x + col_w / 2, cy + 315 + i * 92), line, font(72, True), "#eafff4")

watermark(img, (0, footer_y, W, H - footer_y))
d = ImageDraw.Draw(img)
legend_y = footer_y + 60
legend_items = [("#ffffff", "Білий — час без змін"), ("#d99a9a", "Червоний — старий час"), ("#55dcff", "Голубий — новий час")]
for i, (color, label) in enumerate(legend_items):
    center_x = pad + i * (card_w + gap) + card_w / 2
    label_font = font(76, True)
    label_width = d.textlength(label, font=label_font)
    start_x = center_x - (label_width + 78) / 2
    d.ellipse((start_x, legend_y - 22, start_x + 44, legend_y + 22), fill=color)
    d.text((start_x + 66, legend_y), label, font=label_font, fill="#e1edf8", anchor="lm")

disclaimer = "Дані за графіком ДТЕК · Графік може змінюватися"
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
