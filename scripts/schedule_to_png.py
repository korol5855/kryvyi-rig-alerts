#!/usr/bin/env python3
"""Render the existing outage schedule as a winter glass Telegram infographic.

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
FOOTER_H = 650
BG_TOP = (7, 18, 37)
BG_BOTTOM = (10, 31, 54)
ICE = "#9cecff"
CYAN = "#5ce4ff"
WHITE = "#f1f8ff"
MUTED = "#a9bdcf"
OLD = "#aebdca"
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
        powered = [v for v in slots if isinstance(v, dict) and v.get("type") != "Definite"]
        off_lines = [f"{int(v['start']) // 60:02d}:{int(v['start']) % 60:02d}–{int(v['end']) // 60:02d}:{int(v['end']) % 60:02d}" for v in outages]
        on_lines = [f"{int(v['start']) // 60:02d}:{int(v['start']) % 60:02d}–{int(v['end']) // 60:02d}:{int(v['end']) % 60:02d}" for v in powered]
        if not off_lines:
            status = entry.get("status")
            if status == "NoOutages":
                off_lines = ["Немає відключень"]
            elif status == "EmergencyShutdowns":
                off_lines = ["Екстрені відключення"]
            elif status == "WaitingForSchedule":
                off_lines = ["Графік не опубліковано"]
            else:
                off_lines = ["Дані тимчасово недоступні"]
        old_entry = previous_schedule.get(key, {}).get(day_key, {})
        diff = build_diff_items(old_entry, entry)
        prepared.append({
            "key": key,
            "off": off_lines,
            "on": on_lines,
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


def draw_snowflake(draw, x: int, y: int, radius: int, fill):
    for angle in (0, 60, 120):
        rad = math.radians(angle)
        dx, dy = math.cos(rad) * radius, math.sin(rad) * radius
        draw.line((x - dx, y - dy, x + dx, y + dy), fill=fill, width=max(2, radius // 12))
    draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=fill)


def make_background(height: int) -> Image.Image:
    img = Image.new("RGB", (W, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        t = t * t * (3 - 2 * t)
        color = tuple(round(BG_TOP[i] * (1 - t) + BG_BOTTOM[i] * t) for i in range(3))
        draw.line((0, y, W, y), fill=color)
    # A blurred, translucent cyan glow gives depth without a costly per-pixel loop.
    glow = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W * 0.18, -420, W * 0.88, 1250), fill=(34, 115, 151, 36))
    gd.ellipse((W * 0.34, HEADER_H + 400, W * 0.72, HEADER_H + 2600), fill=(17, 86, 124, 18))
    glow = glow.filter(ImageFilter.GaussianBlur(180))
    img = Image.alpha_composite(img.convert("RGBA"), glow)
    return img


def draw_card(img: Image.Image, item: dict, x: int, y: int, card_w: int, card_h: int, max_lines: int):
    # Soft shadow, then a translucent navy/ice glass panel.
    shadow = Image.new("RGBA", (card_w + 42, card_h + 42), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((18, 18, card_w + 18, card_h + 18), radius=42, fill=(0, 0, 0, 110))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img.alpha_composite(shadow, (x - 18, y - 12))

    panel = _rounded_gradient((card_w, card_h), (26, 55, 79), (13, 31, 53), 38, (115, 204, 232, 150))
    img.alpha_composite(panel, (x, y))
    d = ImageDraw.Draw(img, "RGBA")
    # Inner frost highlight and subtle frozen edge specks.
    d.line((x + 34, y + 4, x + card_w - 34, y + 4), fill=(185, 239, 255, 95), width=3)
    for n in range(18):
        sx = x + 24 + ((n * 173 + 47) % (card_w - 48))
        sy = y + 14 + ((n * 97 + 19) % 32)
        d.ellipse((sx, sy, sx + 4, sy + 4), fill=(202, 243, 255, 90))

    # Group number in a compact icy capsule.
    badge_w, badge_h = 220, 100
    bx, by = x + 34, y + 30
    d.rounded_rectangle((bx, by, bx + badge_w, by + badge_h), radius=28, fill=(74, 183, 220, 45), outline=(113, 224, 255, 125), width=2)
    d.text((bx + badge_w / 2, by + badge_h / 2), item["key"], font=font(76, True), fill=ICE, anchor="mm")

    title = "БЕЗ СВІТЛА"
    title_font = _fit_font(d, title, card_w - badge_w - 110, 54, 38)
    d.text((x + card_w - 42, by + badge_h / 2), title, font=title_font, fill=(255, 143, 153, 255), anchor="rm")

    lines = item["diff"] if item["diff"] else item["off"]
    count = max(1, len(lines))
    content_top = y + 170
    content_bottom = y + card_h - 35
    available_h = max(90, content_bottom - content_top)
    line_step = min(108, available_h / count)
    text_size = max(38, min(72, int(line_step * 0.66)))
    fnt = font(text_size, True)
    center_x = x + card_w // 2

    for index, line in enumerate(lines):
        cy = int(content_top + line_step * (index + 0.5))
        if item["diff"]:
            text = line["text"]
            color = OLD if line["strike"] else (WHITE if line["color"] == "#fff0f0" else CYAN)
            line_font = _fit_font(d, text, card_w - 100, text_size, 34)
            d.text((center_x, cy), text, font=line_font, fill=color, anchor="mm")
            if line["strike"]:
                width = d.textlength(text, font=line_font)
                d.line((center_x - width / 2 - 7, cy, center_x + width / 2 + 7, cy), fill=CORAL, width=max(4, text_size // 13))
        else:
            text = line
            if item["status"] == "NoOutages":
                color = GREEN
            elif item["status"] == "EmergencyShutdowns":
                color = "#ffbd79"
            elif item["status"] == "WaitingForSchedule":
                color = ICE
            else:
                color = "#ff9da5"
            line_font = _fit_font(d, text, card_w - 90, min(68, text_size + 8), 32)
            d.text((center_x, cy), text, font=line_font, fill=color, anchor="mm")



def draw_winter_atmosphere(img: Image.Image, footer_y: int):
    """Subtle winter accents only; keep the original schedule layout untouched."""
    d = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    for i in range(180):
        x = (i * 197 + 71) % w
        y = (i * 131 + 29) % h
        r = 2 + (i % 3)
        d.ellipse((x, y, x + r, y + r), fill=(225, 244, 255, 38 + (i % 4) * 13))

    base = footer_y + 405
    d.ellipse((-260, base - 18, 1650, h + 170), fill=(187, 218, 234, 95))
    d.ellipse((900, base + 8, 3050, h + 190), fill=(220, 237, 246, 115))
    d.ellipse((2600, base - 22, w + 350, h + 180), fill=(180, 214, 232, 100))
    d.arc((-200, base - 30, 1650, h + 140), 190, 330, fill=(245, 251, 255, 180), width=9)
    d.arc((2300, base - 28, w + 300, h + 150), 195, 335, fill=(245, 251, 255, 165), width=8)

    # Small natural spruce tip at lower-left; no lights or ornaments.
    bx, by = -45, h - 42
    d.line((bx, by, 570, h - 155), fill=(75, 86, 72, 255), width=19)
    rng = __import__("random").Random(12)
    for i in range(27):
        t = i / 26
        x = int(bx + (570 - bx) * t)
        y = int(by + (h - 155 - by) * t)
        for side in (-1, 1):
            ex = x + int(rng.uniform(25, 75))
            ey = y + side * int(rng.uniform(18, 66))
            d.line((x, y, ex, ey), fill=(18, 78 + rng.randrange(25), 61, 255), width=6)
            for n in range(5):
                px = int(x + (ex - x) * n / 5)
                py = int(y + (ey - y) * n / 5)
                d.line((px, py, px + rng.randint(-15, 12), py + side * rng.randint(8, 22)),
                       fill=(25, 101, 78, 245), width=3)
        if i % 4 == 0:
            d.line((x - 4, y - 7, x + 35, y - 16), fill=(235, 246, 251, 210), width=7)

    # Small lantern low on the right with a warm, subtle glow.
    lx, ly = w - 175, h - 85
    light = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(light).ellipse((lx - 190, ly - 155, lx + 120, ly + 80),
                                  fill=(255, 184, 111, 48))
    img.alpha_composite(light.filter(ImageFilter.GaussianBlur(55)))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((lx - 31, ly - 103, lx + 31, ly - 25), radius=9,
                        fill=(24, 42, 54, 255), outline=(160, 192, 205, 255), width=5)
    d.polygon([(lx - 40, ly - 103), (lx, ly - 128), (lx + 40, ly - 103)],
              fill=(34, 52, 64, 255), outline=(183, 211, 222, 255))
    d.rounded_rectangle((lx - 18, ly - 91, lx + 18, ly - 37), radius=5,
                        fill=(255, 203, 137, 240))
    d.line((lx, ly - 25, lx, ly + 22), fill=(30, 47, 58, 255), width=10)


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

    # Sparse snow, kept away from the information area as much as possible.
    for i in range(68):
        sx = (i * 641 + 113) % W
        sy = (i * 197 + 41) % min(height, 1500)
        radius = 5 + (i % 4) * 2
        draw_snowflake(d, sx, sy, radius, (177, 230, 250, 42 + (i % 3) * 10))

    date_value = next((schedule.get(k, {}).get(day_key, {}).get("date")
                       for k in sorted(schedule, key=group_sort_key)
                       if isinstance(schedule.get(k), dict) and schedule.get(k, {}).get(day_key, {}).get("date")), None)
    date_text = "Графік на " + ukrainian_date(date_value)
    header_max_w = W - PAD * 2 - 690
    title = "ГРАФІК ВІДКЛЮЧЕНЬ"
    title_font = _fit_font(d, title, header_max_w, 92, 64)
    d.text((PAD, 120), title, font=title_font, fill=ICE, anchor="ls")
    date_font = _fit_font(d, date_text, header_max_w, 100, 54)
    d.text((PAD, 275), date_text, font=date_font, fill=WHITE, anchor="ls")
    subtitle = "Дніпропетровська область  ·  Кривий Ріг"
    subtitle_font = _fit_font(d, subtitle, header_max_w, 58, 42, False)
    d.text((PAD, 410), subtitle, font=subtitle_font, fill=MUTED, anchor="ls")
    channel_font = font(48, True)
    d.text((PAD, 535), "КРИВИЙ РІГ ALERTS", font=channel_font, fill=(119, 190, 220, 255), anchor="ls")

    # Original logo, aspect ratio and artwork preserved.
    logo.thumbnail((570, 570), Image.Resampling.LANCZOS)
    logo_x = W - PAD - logo.width
    logo_y = 55 + (570 - logo.height) // 2
    img.alpha_composite(logo, (logo_x, logo_y))
    d = ImageDraw.Draw(img, "RGBA")
    d.line((PAD, HEADER_H - 24, W - PAD, HEADER_H - 24), fill=(120, 197, 224, 105), width=3)
    draw_snowflake(d, W - PAD - 660, HEADER_H - 100, 25, (170, 228, 248, 90))

    for index, item in enumerate(prepared):
        row, col = divmod(index, COLS)
        x = PAD + col * (card_w + GAP)
        y = HEADER_H + row * (card_h + GAP)
        draw_card(img, item, x, y, card_w, card_h, layout["max_lines"])

    footer_y = HEADER_H + layout["rows"] * card_h + max(0, layout["rows"] - 1) * GAP + 36
    d = ImageDraw.Draw(img, "RGBA")
    d.text((W // 2, footer_y + 32), "ЯК ЧИТАТИ ЗМІНИ", font=font(58, True), fill=MUTED, anchor="mm")
    legend = [
        (WHITE, "БЕЗ ЗМІН", False),
        (OLD, "СТАРИЙ ЧАС", True),
        (CYAN, "НОВИЙ ЧАС", False),
    ]
    legend_y = footer_y + 145
    for col, (color, label, strike) in enumerate(legend):
        cx = PAD + col * (card_w + GAP) + card_w // 2
        fnt = font(68, True)
        d.text((cx, legend_y), label, font=fnt, fill=color, anchor="mm")
        if strike:
            tw = d.textlength(label, font=fnt)
            d.line((cx - tw / 2 - 9, legend_y, cx + tw / 2 + 9, legend_y), fill=CORAL, width=6)

    d.text((W // 2, footer_y + 245), "Дані за графіком ДТЕК / YASNO", font=font(42, True), fill=(181, 208, 226, 255), anchor="mm")
    d.text((W // 2, footer_y + 310), "Графік може змінюватися протягом дня", font=font(38), fill=(151, 180, 203, 255), anchor="mm")

    draw_winter_atmosphere(img, footer_y)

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
