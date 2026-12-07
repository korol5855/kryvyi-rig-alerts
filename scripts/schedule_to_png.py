#!/usr/bin/env python3
"""Render the existing outage schedule as a winter-glass Telegram infographic.

Presentation only: the schedule JSON contract and schedule_diff logic remain unchanged.
"""
from __future__ import annotations

import json
import math
import os
import re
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
FOOTER_H = 760
BG_TOP = (5, 15, 32)
BG_BOTTOM = (8, 29, 52)
ICE = "#a9edff"
CYAN = "#55dcff"
WHITE = "#f3f9ff"
MUTED = "#a9bfd1"
OLD = "#ff858b"
CORAL = "#ff6877"
GREEN = "#75e5bd"
AMBER = "#ffc17d"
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


def fmt(minutes: int) -> str:
    minutes = int(minutes)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def prepare_groups(schedule: dict, previous_schedule: dict, day_key: str) -> list[dict]:
    """Keep the original schedule-to-display mapping and diff semantics intact."""
    keys = sorted((k for k in schedule if re.fullmatch(r"\d+\.\d+", k)), key=group_sort_key)
    prepared = []
    for key in keys:
        entry = schedule.get(key, {}).get(day_key, {})
        slots = entry.get("slots") if isinstance(entry.get("slots"), list) else []
        outages = [v for v in slots if isinstance(v, dict) and v.get("type") == "Definite"]
        powered = [v for v in slots if isinstance(v, dict) and v.get("type") == "NotPlanned"]

        # These are the same interval values taken directly from parser slots.
        off_lines = [f"{fmt(v['start'])}–{fmt(v['end'])}" for v in outages] or [
            "Немає відключень" if entry.get("status") == "NoOutages" else
            "Екстрені відключення" if entry.get("status") == "EmergencyShutdowns" else
            "Графік не опубліковано" if entry.get("status") == "WaitingForSchedule" else
            "Дані тимчасово недоступні"
        ]
        on_lines = [f"{fmt(v['start'])}–{fmt(v['end'])}" for v in powered] or [
            "Увесь день" if entry.get("status") == "NoOutages" else "Очікуємо дані"
        ]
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
    """Uniform cards grow for the busiest group; every interval gets a row."""
    max_lines = max((len(item["diff"]) if item["diff"] else len(item["off"]) for item in prepared), default=1)
    max_lines = max(1, max_lines)
    card_h = max(420, 300 + max_lines * 104)
    rows = math.ceil(len(prepared) / COLS) if prepared else 0
    grid_bottom = HEADER_H + rows * card_h + max(0, rows - 1) * GAP
    return {
        "card_w": (W - PAD * 2 - GAP * (COLS - 1)) // COLS,
        "card_h": card_h,
        "rows": rows,
        "height": grid_bottom + FOOTER_H,
        "max_lines": max_lines,
    }


def _fit_font(draw, text: str, max_width: int, start_size: int, min_size: int = 34, bold: bool = True):
    size = start_size
    while size > min_size and draw.textbbox((0, 0), text, font=font(size, bold))[2] > max_width:
        size -= 2
    return font(size, bold)


def _rounded_gradient(size, top, bottom, radius, outline=None):
    w, h = size
    strip = Image.new("RGBA", (1, h))
    pixels = []
    for y in range(h):
        t = y / max(1, h - 1)
        eased = t * t * (3 - 2 * t)
        pixels.append(tuple(round(top[i] * (1 - eased) + bottom[i] * eased) for i in range(3)) + (242,))
    strip.putdata(pixels)
    layer = strip.resize((w, h), Image.Resampling.BILINEAR)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    layer.putalpha(mask.point(lambda a: int(a * 0.92)))
    if outline:
        ImageDraw.Draw(layer).rounded_rectangle((1, 1, w - 2, h - 2), radius=radius, outline=outline, width=4)
    return layer


def draw_snowflake(draw, x: int, y: int, radius: int, fill):
    for angle in (0, 60, 120):
        rad = math.radians(angle)
        dx, dy = math.cos(rad) * radius, math.sin(rad) * radius
        draw.line((x - dx, y - dy, x + dx, y + dy), fill=fill, width=max(2, radius // 12))
    draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=fill)


def draw_plug(draw, cx, cy, color, scale=1.0):
    """Small vector plug icon, tinted to match the group number."""
    sw = max(3, int(7 * scale))
    draw.line((cx - 12 * scale, cy - 29 * scale, cx - 12 * scale, cy - 9 * scale), fill=color, width=sw)
    draw.line((cx + 12 * scale, cy - 29 * scale, cx + 12 * scale, cy - 9 * scale), fill=color, width=sw)
    draw.rounded_rectangle((cx - 25 * scale, cy - 13 * scale, cx + 25 * scale, cy + 20 * scale),
                           radius=int(8 * scale), outline=color, width=sw)
    draw.line((cx, cy + 20 * scale, cx, cy + 38 * scale), fill=color, width=sw)
    draw.arc((cx - 1 * scale, cy + 24 * scale, cx + 34 * scale, cy + 57 * scale),
             start=0, end=180, fill=color, width=sw)


def draw_bolt(draw, cx, cy, color, scale=1.0):
    points = [(cx + 7*scale, cy - 29*scale), (cx - 13*scale, cy + 1*scale),
              (cx - 1*scale, cy + 1*scale), (cx - 8*scale, cy + 29*scale),
              (cx + 17*scale, cy - 7*scale), (cx + 4*scale, cy - 7*scale)]
    draw.polygon(points, fill=color)


def draw_clock(draw, cx, cy, color, radius=27):
    width = max(3, radius // 8)
    draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), outline=color, width=width)
    draw.line((cx, cy, cx, cy-radius+7), fill=color, width=width)
    draw.line((cx, cy, cx+radius-8, cy+8), fill=color, width=width)
    draw.ellipse((cx-3, cy-3, cx+3, cy+3), fill=color)


def make_background(height: int) -> Image.Image:
    strip = Image.new("RGB", (1, height))
    pixels = []
    for y in range(height):
        t = y / max(1, height - 1)
        t = t * t * (3 - 2 * t)
        pixels.append(tuple(round(BG_TOP[i] * (1 - t) + BG_BOTTOM[i] * t) for i in range(3)))
    strip.putdata(pixels)
    img = strip.resize((W, height), Image.Resampling.BILINEAR).convert("RGBA")

    glow = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W * 0.14, -420, W * 0.9, 1250), fill=(38, 133, 172, 44))
    gd.ellipse((W * 0.30, HEADER_H + 700, W * 0.76, HEADER_H + 3400), fill=(20, 105, 147, 22))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    return Image.alpha_composite(img, glow)


def _glass_chip(draw, box, fill, outline, radius=26):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=3)


def draw_card(img: Image.Image, item: dict, x: int, y: int, card_w: int, card_h: int, max_lines: int):
    shadow = Image.new("RGBA", (card_w + 48, card_h + 48), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((20, 20, card_w + 20, card_h + 20),
        radius=48, fill=(0, 0, 0, 125))
    shadow = shadow.filter(ImageFilter.GaussianBlur(22))
    img.alpha_composite(shadow, (x - 22, y - 14))

    panel = _rounded_gradient((card_w, card_h), (34, 76, 105), (12, 31, 54), 46,
                              (145, 224, 246, 175))
    img.alpha_composite(panel, (x, y))
    d = ImageDraw.Draw(img, "RGBA")

    # Icy bevels and small frost crystals around the rim.
    d.line((x + 46, y + 5, x + card_w - 46, y + 5), fill=(218, 247, 255, 125), width=4)
    d.line((x + 8, y + 45, x + 8, y + card_h - 45), fill=(164, 226, 247, 75), width=3)
    d.line((x + card_w - 8, y + 45, x + card_w - 8, y + card_h - 45), fill=(164, 226, 247, 65), width=3)
    for n in range(24):
        sx = x + 30 + ((n * 173 + 47) % (card_w - 60))
        sy = y + 12 + ((n * 97 + 19) % 40)
        d.ellipse((sx, sy, sx + 5, sy + 5), fill=(222, 248, 255, 125))

    # Group label and plug icon share the same ice-blue accent.
    group_color = (128, 225, 250, 255)
    badge = (x + 34, y + 30, x + 365, y + 140)
    _glass_chip(d, badge, (68, 174, 211, 60), (124, 226, 255, 155), 30)
    draw_plug(d, x + 82, y + 85, group_color, 0.72)
    d.text((x + 132, y + 86), item["key"], font=font(75, True), fill=group_color, anchor="lm")

    # Frosted coral status badge with a lightning bolt.
    label = "БЕЗ СВІТЛА"
    label_font = _fit_font(d, label, card_w - 520, 55, 40)
    label_width = d.textlength(label, font=label_font)
    chip_w = int(label_width + 112)
    chip_x = x + card_w - chip_w - 34
    chip_y = y + 42
    _glass_chip(d, (chip_x, chip_y, chip_x + chip_w, chip_y + 88),
                (153, 45, 62, 105), (255, 128, 139, 185), 28)
    draw_bolt(d, chip_x + 38, chip_y + 44, (255, 151, 158, 255), 0.72)
    d.text((chip_x + 72, chip_y + 44), label, font=label_font, fill=(255, 165, 171, 255), anchor="lm")

    lines = item["diff"] if item["diff"] else item["off"]
    count = max(1, len(lines))
    content_top = y + 190
    content_bottom = y + card_h - 36
    available_h = max(90, content_bottom - content_top)
    line_step = available_h / count
    text_size = max(38, min(72, int(line_step * 0.66)))
    center_x = x + card_w // 2

    for index, line in enumerate(lines):
        cy = int(content_top + line_step * (index + 0.5))
        if item["diff"]:
            text = line["text"]
            color = OLD if line["strike"] else (WHITE if line["color"] == "#fff0f0" else CYAN)
            line_font = _fit_font(d, text, card_w - 170, text_size, 34)
            width = d.textlength(text, font=line_font)
            draw_clock(d, int(center_x - width / 2 - 52), cy, color, radius=25)
            d.text((center_x, cy), text, font=line_font, fill=color, anchor="mm")
            if line["strike"]:
                d.line((center_x - width / 2 - 7, cy, center_x + width / 2 + 7, cy),
                       fill=CORAL, width=max(5, text_size // 12))
        else:
            text = line
            if item["status"] == "NoOutages":
                color = GREEN
            elif item["status"] == "EmergencyShutdowns":
                color = AMBER
            elif item["status"] == "WaitingForSchedule":
                color = ICE
            else:
                color = CORAL
            line_font = _fit_font(d, text, card_w - 170, min(68, text_size + 8), 32)
            width = d.textlength(text, font=line_font)
            draw_clock(d, int(center_x - width / 2 - 52), cy, color, radius=25)
            d.text((center_x, cy), text, font=line_font, fill=color, anchor="mm")


def draw_winter_footer(img: Image.Image, footer_y: int, width: int):
    """Decorative snowy dam, reflected lights and a small fir branch at the foot."""
    d = ImageDraw.Draw(img, "RGBA")
    base = footer_y + 505

    # Distant snow-covered ridge.
    d.polygon([(0, base + 70), (0, base + 8), (320, base - 26), (620, base + 20),
               (940, base - 8), (1280, base + 34), (1650, base - 12),
               (2050, base + 24), (2480, base - 18), (2860, base + 28),
               (3300, base - 10), (3700, base + 26), (4100, base - 22),
               (4500, base + 20), (4500, base + 150)], fill=(191, 224, 239, 28))

    # Dam wall with a cold luminous crest.
    d.polygon([(1250, base + 28), (4250, base + 28), (4500, base + 105),
               (4500, base + 185), (1250, base + 118)], fill=(17, 43, 64, 230),
              outline=(116, 195, 221, 130))
    d.line((1280, base + 25, 4240, base + 25), fill=(177, 237, 255, 210), width=8)
    for i in range(9):
        lx = 1450 + i * 330
        d.ellipse((lx - 12, base + 4, lx + 12, base + 28), fill=(189, 239, 255, 235))
        d.ellipse((lx - 55, base - 38, lx + 55, base + 72), fill=(79, 180, 224, 34))
    # Icy water and long reflected light streaks.
    d.polygon([(1250, base + 125), (4500, base + 190), (4500, base + 255),
               (1250, base + 190)], fill=(24, 93, 128, 75))
    for i in range(13):
        x = 1450 + i * 235
        y = base + 145 + (i % 3) * 19
        d.line((x, y, x + 90 + (i % 4) * 25, y + 4), fill=(113, 210, 242, 65), width=5)

    # A snow-covered fir tree entering from the lower-left edge.
    tx, ty = 300, base + 155
    d.rectangle((tx - 18, ty - 5, tx + 18, ty + 190), fill=(66, 78, 75, 230))
    for level in range(5):
        top = ty - 245 + level * 78
        half = 150 - level * 18
        d.polygon([(tx, top), (tx - half, top + 130), (tx + half, top + 130)],
                  fill=(13, 67 + level * 5, 68, 245))
        d.line((tx, top + 4, tx - half + 12, top + 130), fill=(211, 239, 246, 210), width=12)
        d.line((tx, top + 4, tx + half - 12, top + 130), fill=(211, 239, 246, 185), width=12)
        d.polygon([(tx - half - 8, top + 126), (tx, top + 146), (tx + half + 8, top + 126)],
                  fill=(229, 244, 250, 225))
    # Snow drifts soften the bottom edge.
    d.ellipse((-260, base + 170, 1700, base + 390), fill=(206, 231, 242, 48))
    d.ellipse((2750, base + 185, 4900, base + 390), fill=(201, 229, 241, 42))


def render_schedule(schedule: dict, previous_schedule: dict, day_key: str = "today",
                    logo_path: str | Path = "assets/logo.png",
                    output_path: str | Path = "schedule-update.png") -> tuple[int, int]:
    if day_key not in ("today", "tomorrow"):
        raise ValueError("SCHEDULE_DAY must be today or tomorrow")

    # The original project logo is mandatory; load it fully before drawing anything.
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

    # Restrained snow and crystalline glints.
    for i in range(92):
        sx = (i * 641 + 113) % W
        sy = (i * 197 + 41) % min(height, HEADER_H + 500)
        radius = 5 + (i % 4) * 2
        draw_snowflake(d, sx, sy, radius, (190, 235, 250, 38 + (i % 3) * 12))

    # Dynamic date text stays in a reserved left column; the logo never moves.
    date_value = next((schedule.get(k, {}).get(day_key, {}).get("date")
                       for k in sorted(schedule, key=group_sort_key)
                       if isinstance(schedule.get(k), dict) and schedule.get(k, {}).get(day_key, {}).get("date")), None)
    title = "ГРАФІК ВІДКЛЮЧЕНЬ"
    date_text = ukrainian_date(date_value)
    subtitle = "Дніпропетровська область  ·  Кривий Ріг"
    channel = "КРИВИЙ РІГ ALERTS"

    logo_box_w, logo_box_h = 650, 650
    logo.thumbnail((logo_box_w, logo_box_h), Image.Resampling.LANCZOS)
    logo_x = W - PAD - logo.width
    logo_y = 36 + (logo_box_h - logo.height) // 2

    header_text_w = W - PAD * 2 - logo_box_w - 95
    title_font = _fit_font(d, title, header_text_w, 96, 64)
    date_font = _fit_font(d, date_text, header_text_w, 100, 52)
    subtitle_font = _fit_font(d, subtitle, header_text_w, 58, 40, False)
    d.text((PAD, 145), title, font=title_font, fill=ICE, anchor="ls")
    d.text((PAD, 300), date_text, font=date_font, fill=WHITE, anchor="ls")
    d.text((PAD, 435), subtitle, font=subtitle_font, fill=MUTED, anchor="ls")
    d.text((PAD, 565), channel, font=font(48, True), fill=(119, 190, 220, 255), anchor="ls")

    # A subtle icy frame behind the unmodified original logo.
    d.rounded_rectangle((logo_x - 24, logo_y - 24, logo_x + logo.width + 24, logo_y + logo.height + 24),
                        radius=48, fill=(40, 99, 130, 55), outline=(150, 224, 246, 115), width=4)
    img.alpha_composite(logo, (logo_x, logo_y))
    d = ImageDraw.Draw(img, "RGBA")
    d.line((PAD, HEADER_H - 24, W - PAD, HEADER_H - 24), fill=(130, 204, 230, 105), width=4)
    draw_snowflake(d, W - PAD - 720, HEADER_H - 100, 27, (184, 235, 251, 105))

    # Grid count and group order are derived entirely from parser keys.
    for index, item in enumerate(prepared):
        row, col = divmod(index, COLS)
        x = PAD + col * (card_w + GAP)
        y = HEADER_H + row * (card_h + GAP)
        draw_card(img, item, x, y, card_w, card_h, layout["max_lines"])

    footer_y = HEADER_H + layout["rows"] * card_h + max(0, layout["rows"] - 1) * GAP + 28
    d = ImageDraw.Draw(img, "RGBA")
    d.text((W // 2, footer_y + 58), "ЯК ЧИТАТИ ГРАФІК", font=font(62, True),
           fill=(195, 226, 240, 255), anchor="mm")

    legend = [
        (WHITE, "БЕЗ ЗМІН", False),
        (CYAN, "НОВИЙ ЧАС", False),
        (OLD, "СТАРИЙ ЧАС", True),
    ]
    legend_y = footer_y + 175
    for col, (color, label, strike) in enumerate(legend):
        cx = PAD + col * (card_w + GAP) + card_w // 2
        tw = d.textlength(label, font=font(62, True))
        chip_w = int(tw + 105)
        chip_x = cx - chip_w // 2
        _glass_chip(d, (chip_x, legend_y - 47, chip_x + chip_w, legend_y + 47),
                    (42, 91, 120, 85), (155, 218, 239, 130), 28)
        d.ellipse((chip_x + 22, legend_y - 10, chip_x + 42, legend_y + 10), fill=color)
        d.text((chip_x + 58, legend_y), label, font=font(62, True), fill=color, anchor="lm")
        if strike:
            d.line((chip_x + 58, legend_y, chip_x + 58 + tw, legend_y), fill=CORAL, width=6)

    d.text((W // 2, footer_y + 300), "Джерело: графік ДТЕК / YASNO", font=font(42, True),
           fill=(181, 208, 226, 255), anchor="mm")
    d.text((W // 2, footer_y + 365), "Графік може змінюватися протягом дня", font=font(38),
           fill=(151, 180, 203, 255), anchor="mm")

    draw_winter_footer(img, footer_y, W)

    # Bring footer copy back above the illustration.
    d = ImageDraw.Draw(img, "RGBA")
    d.text((W // 2, footer_y + 300), "Джерело: графік ДТЕК / YASNO", font=font(42, True),
           fill=(181, 208, 226, 255), anchor="mm")
    d.text((W // 2, footer_y + 365), "Графік може змінюватися протягом дня", font=font(38),
           fill=(151, 180, 203, 255), anchor="mm")

    out = img.convert("RGB")
    # Telegram sendPhoto limit: width + height must remain below 10,000.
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
