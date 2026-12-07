#!/usr/bin/env python3
"""Render the existing outage schedule in the standard dark Telegram infographic style.

This module is presentation-only: it reads the existing schedule JSON contract and
never fetches, transforms, or writes schedule data.
"""
from __future__ import annotations

import json
import os
import re
import math
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont, ImageFilter

from schedule_diff import build_diff_items

TZ = ZoneInfo("Europe/Kyiv")
W = 4500
PAD = 105
GAP = 72
COLS = 3
HEADER_H = 820
FOOTER_H = 410
BG_TOP = (7, 18, 37)
BG_BOTTOM = (10, 31, 54)
ICE = "#9cecff"
CYAN = "#5ce4ff"
WHITE = "#f1f8ff"
MUTED = "#a9bdcf"
OLD = "#ff6b6b"
CORAL = "#ff7884"
GREEN = "#72e6bd"
FONT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(size: int, bold: bool = False):
    path = FONT_BOLD if bold else FONT_REGULAR
    return ImageFont.truetype(path, max(12, int(size)))


def ukrainian_date(value: str | None) -> str:
    weekdays = ["понеділок", "вівторок", "середа", "четвер", "п’ятниця", "субота", "неділя"]
    months = ["січня", "лютого", "березня", "квітня", "травня", "червня",
              "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
    if value:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TZ)
        dt = parsed.astimezone(TZ)
    else:
        dt = datetime.now(TZ)
    return f"{weekdays[dt.weekday()].capitalize()}, {dt.day} {months[dt.month - 1]} {dt.year}"


def group_sort_key(value: str):
    match = re.fullmatch(r"(\d+)\.(\d+)", value)
    return (int(match.group(1)), int(match.group(2))) if match else (10**9, 10**9)


def prepare_groups(schedule: dict, previous_schedule: dict, day_key: str) -> list[dict]:
    """Prepare display-only rows without changing the source schedule."""
    keys = sorted((k for k in schedule if re.fullmatch(r"\d+\.\d+", k)), key=group_sort_key)
    prepared = []
    for key in keys:
        entry = schedule.get(key, {}).get(day_key, {})
        slots = entry.get("slots") if isinstance(entry.get("slots"), list) else []
        outages = [v for v in slots if isinstance(v, dict) and v.get("type") == "Definite"]
        off_lines = [f"{int(v['start']) // 60:02d}:{int(v['start']) % 60:02d}–{int(v['end']) // 60:02d}:{int(v['end']) % 60:02d}" for v in outages]
        if not off_lines:
            status = entry.get("status")
            if status == "NoOutages":
                off_lines = ["Немає відключень"]
            elif status == "EmergencyShutdowns":
                off_lines = ["Екстрені відключення"]
            elif status == "WaitingForSchedule":
                off_lines = ["Графік ще не опубліковано"]
            else:
                off_lines = ["Дані тимчасово недоступні"]
        old_entry = previous_schedule.get(key, {}).get(day_key, {})
        diff = build_diff_items(old_entry, entry)
        prepared.append({
            "key": key,
            "off": off_lines,
            "diff": diff or [],
            "status": entry.get("status"),
            "source": entry.get("source"),
        })
    return prepared


def calculate_layout(prepared: list[dict]) -> dict:
    """Uniform cards sized for the busiest group; no interval is clipped."""
    max_lines = max((len(item["diff"]) if item["diff"] else len(item["off"]) for item in prepared), default=1)
    max_lines = max(1, max_lines)
    card_h = max(390, 300 + max_lines * 104)
    rows = math.ceil(len(prepared) / COLS) if prepared else 0
    grid_bottom = HEADER_H + rows * card_h + max(0, rows - 1) * GAP
    return {
        "card_w": (W - PAD * 2 - GAP * (COLS - 1)) // COLS,
        "card_h": card_h,
        "rows": rows,
        "height": grid_bottom + FOOTER_H,
        "max_lines": max_lines,
    }


def _fit_font(draw, text: str, max_width: int, start_size: int, min_size: int = 38, bold: bool = True):
    size = start_size
    while size > min_size and draw.textbbox((0, 0), text, font=font(size, bold))[2] > max_width:
        size -= 2
    return font(size, bold)


def _rounded_gradient(size, top, bottom, radius, outline=None):
    w, h = size
    strip = Image.new("RGBA", (1, h))
    strip.putdata([
        (*tuple(round(top[i] * (1 - (y / max(1, h - 1)) ** 2 * (3 - 2 * (y / max(1, h - 1)))) +
                    bottom[i] * ((y / max(1, h - 1)) ** 2 * (3 - 2 * (y / max(1, h - 1))))) for i in range(3)), 238)
        for y in range(h)
    ])
    layer = strip.resize((w, h), Image.Resampling.BILINEAR)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    layer.putalpha(mask.point(lambda a: int(a * 0.93)))
    if outline:
        ImageDraw.Draw(layer).rounded_rectangle((1, 1, w - 2, h - 2), radius=radius, outline=outline, width=3)
    return layer


def make_background(height: int) -> Image.Image:
    """Restore the familiar dark navy background used by the website PNG export."""
    img = Image.new("RGBA", (W, height), (8, 13, 22, 255))
    glow = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W * 0.12, -520, W * 0.9, 1050), fill=(24, 66, 104, 105))
    glow = glow.filter(ImageFilter.GaussianBlur(210))
    return Image.alpha_composite(img, glow)


def draw_card(img: Image.Image, item: dict, x: int, y: int, card_w: int, card_h: int, max_lines: int):
    """Draw the original simple dark-blue schedule card, without winter/glass decoration."""
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((x, y, x + card_w, y + card_h), radius=18,
                        fill=(20, 35, 55, 255), outline=(70, 97, 126, 255), width=3)
    watermark = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    wd = ImageDraw.Draw(watermark)
    wf = font(30, True)
    for yy in range(-card_h, card_h * 2, 150):
        for xx in range(-card_h, card_w + card_h, 430):
            wd.text((xx, yy), "™ Кривий Ріг АЛЕРТС", font=wf, fill=(183, 208, 229, 14))
    watermark = watermark.rotate(15, resample=Image.Resampling.BICUBIC, expand=False)
    img.alpha_composite(watermark, (x, y))
    d = ImageDraw.Draw(img, "RGBA")
    d.text((x + card_w / 2, y + 82), item["key"], font=font(80, True), fill="#55dcff", anchor="mm")
    d.text((x + card_w / 2, y + 190), "БЕЗ СВІТЛА", font=font(58, True), fill="#ff8585", anchor="mm")
    lines = item["diff"] if item["diff"] else item["off"]
    count = max(1, len(lines))
    line_step = min(112, max(70, (card_h - 250) / count))
    for index, line in enumerate(lines):
        cy = int(y + 250 + index * line_step)
        if item["diff"]:
            text = line["text"]
            color = line["color"]
            line_font = _fit_font(d, text, card_w - 100, 62, 34)
            d.text((x + card_w / 2, cy), text, font=line_font, fill=color, anchor="mm")
            if line["strike"]:
                width = d.textlength(text, font=line_font)
                d.line((x + card_w / 2 - width / 2 - 7, cy, x + card_w / 2 + width / 2 + 7, cy),
                       fill=CORAL, width=5)
        else:
            text = line
            if item["status"] == "NoOutages":
                color = GREEN
            elif item["status"] == "EmergencyShutdowns":
                color = "#ffbd79"
            elif item["status"] == "WaitingForSchedule":
                color = ICE
            else:
                color = "#fff0f0"
            line_font = _fit_font(d, text, card_w - 90, 82, 32)
            d.text((x + card_w / 2, cy), text, font=line_font, fill=color, anchor="mm")


def render_schedule(schedule: dict, previous_schedule: dict, day_key: str = "today",
                    logo_path: str | Path = "assets/logo.png",
                    output_path: str | Path = "schedule-update.png") -> tuple[int, int]:
    if day_key not in ("today", "tomorrow"):
        raise ValueError("SCHEDULE_DAY must be today or tomorrow")

    # Fail loudly if the original logo is missing, unreadable, or empty.
    logo_file = Path(logo_path)
    if not logo_file.is_file():
        raise FileNotFoundError(f"Required original logo is missing: {logo_file}")
    with Image.open(logo_file) as opened:
        opened.load()
        logo = opened.convert("RGBA")
    if logo.width < 2 or logo.height < 2:
        raise ValueError(f"Required original logo is invalid: {logo_file}")

    prepared = prepare_groups(schedule, previous_schedule, day_key)
    if not prepared:
        raise ValueError("No schedule groups were found; refusing to publish an empty infographic")
    layout = calculate_layout(prepared)
    card_w, card_h, height = layout["card_w"], layout["card_h"], layout["height"]
    img = make_background(height)
    d = ImageDraw.Draw(img, "RGBA")

    date_value = next((schedule.get(k, {}).get(day_key, {}).get("date")
                       for k in sorted(schedule, key=group_sort_key)
                       if isinstance(schedule.get(k), dict) and schedule.get(k, {}).get(day_key, {}).get("date")), None)
    date_text = "Усі групи на " + ukrainian_date(date_value)
    header_max_w = W - PAD * 2 - 760
    title = "Графік відключень від @krrig_alerts"
    title_font = _fit_font(d, title, header_max_w, 88, 56)
    d.text((PAD, 132), title, font=title_font, fill="#7ccfec", anchor="ls")
    date_font = _fit_font(d, date_text, header_max_w, 108, 58)
    d.text((PAD, 258), date_text, font=date_font, fill="#edf5ff", anchor="ls")
    subtitle = "Дніпропетровська обл., Кривий Ріг"
    subtitle_font = _fit_font(d, subtitle, header_max_w, 74, 42, False)
    d.text((PAD, 378), subtitle, font=subtitle_font, fill="#b7c8d9", anchor="ls")
    d.text((PAD, 490), "™ Кривий Ріг АЛЕРТС", font=font(68, True), fill="#91a4ba", anchor="ls")
    logo_h = 700
    logo_w = round(logo.width * logo_h / logo.height)
    logo = logo.resize((logo_w, logo_h), Image.Resampling.LANCZOS)
    img.alpha_composite(logo, (W - PAD - logo.width, 0))
    d = ImageDraw.Draw(img, "RGBA")
    d.line((PAD, 700, W - PAD, 700), fill=(38, 56, 77, 255), width=3)

    for index, item in enumerate(prepared):
    for index, item in enumerate(prepared):
        row, col = divmod(index, COLS)
        x = PAD + col * (card_w + GAP)
        y = HEADER_H + row * (card_h + GAP)
        draw_card(img, item, x, y, card_w, card_h, layout["max_lines"])

    footer_y = HEADER_H + layout["rows"] * card_h + max(0, layout["rows"] - 1) * GAP + 36
    d = ImageDraw.Draw(img, "RGBA")
    d.text((W // 2, footer_y + 48), "ЯК ЧИТАТИ ЗМІНИ", font=font(58, True), fill="#91a4ba", anchor="mm")
    legend = [(WHITE, "БЕЗ ЗМІН", False), (CORAL, "СТАРИЙ ЧАС", True), (CYAN, "НОВИЙ ЧАС", False)]
    legend_y = footer_y + 175
    for col, (color, label, strike) in enumerate(legend):
        cx = PAD + col * (card_w + GAP) + card_w // 2
        fnt = font(88, True)
        d.text((cx, legend_y), label, font=fnt, fill=color, anchor="mm")
        if strike:
            tw = d.textlength(label, font=fnt)
            d.line((cx - tw / 2 - 8, legend_y, cx + tw / 2 + 8, legend_y), fill=CORAL, width=6)
    d.text((W // 2, footer_y + 300), "Дані за графіком ДТЕК · Графік може змінюватися",
           font=font(56, True), fill="#c4d4e5", anchor="mm")

    # Telegram sendPhoto limit: width + height must remain below 10,000.
    out = img.convert("RGB")
    scale = min(1.0, 9900 / (out.width + out.height))
    if scale < 1.0:
        out = out.resize((round(out.width * scale), round(out.height * scale)), Image.Resampling.LANCZOS)
    out.save(output_path, "PNG", optimize=True)
    return out.size


def main():
    day_key = os.environ.get("SCHEDULE_DAY", "today")
    with open("schedule.json", "r", encoding="utf-8") as f:
        schedule = json.load(f)
    try:
        with open("previous-schedule.json", "r", encoding="utf-8") as f:
            previous_schedule = json.load(f)
    except (OSError, json.JSONDecodeError):
        previous_schedule = {}
    width, height = render_schedule(schedule, previous_schedule, day_key)
    print(f"Created schedule-update.png ({width}x{height})")


if __name__ == "__main__":
    main()
