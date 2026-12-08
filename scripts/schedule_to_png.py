#!/usr/bin/env python3
"""Render the 18-group outage schedule over the fixed Telegram template.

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

from PIL import Image, ImageDraw, ImageFont

from schedule_diff import build_diff_items

TZ = ZoneInfo("Europe/Kyiv")
ICE = "#9cecff"
WHITE = "#f1f8ff"
OLD = "#ff6b6b"
GREEN = "#72e6bd"
FONT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "schedule-template.png"


def font(size: int, bold: bool = False):
    path = FONT_BOLD if bold else FONT_REGULAR
    return ImageFont.truetype(path, max(12, int(size)))



def draw_cell_watermark(img: Image.Image, x: int, y: int, width: int, height: int) -> None:
    """Draw the channel's subtle repeating watermark over one template cell."""
    scale = width / 700
    tile = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    mark_font = font(max(18, round(46 * scale)), True)
    color = (183, 208, 229, 255)
    step_x = max(260, round(width * 0.80))
    step_y = max(110, round(height * 0.48))
    for yy in range(0, height * 2, step_y):
        for xx in range(0, width * 2, step_x):
            td.text((xx, yy), "™ Кривий Ріг АЛЕРТС", font=mark_font, fill=color)
    tile = tile.rotate(15, resample=Image.Resampling.BICUBIC, expand=False)
    crop = tile.crop((width // 2, height // 2, width + width // 2, height + height // 2))
    alpha = crop.getchannel("A").point(lambda value: round(value * 0.075))
    crop.putalpha(alpha)
    img.alpha_composite(crop, (x, y))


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
    return f"{weekdays[dt.weekday()].capitalize()} · {dt.day} {months[dt.month - 1]} {dt.year}"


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
    """Uniform portrait cards sized for the busiest group; no interval is clipped."""
    max_lines = max((len(item["diff"]) if item["diff"] else len(item["off"]) for item in prepared), default=1)
    max_lines = max(1, max_lines)
    card_h = max(330, 185 + max_lines * 64)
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


def render_schedule(schedule: dict, previous_schedule: dict, day_key: str = "today",
                    logo_path: str | Path = "assets/logo.png",
                    output_path: str | Path = "schedule-update.png") -> tuple[int, int]:
    """Overlay only the date and outage times on the immutable template.

    The artwork already contains group labels, badges, cards, icons and decoration.
    This renderer must not redraw any of those elements.
    """
    if day_key not in ("today", "tomorrow"):
        raise ValueError("SCHEDULE_DAY must be today or tomorrow")

    prepared = prepare_groups(schedule, previous_schedule, day_key)
    expected_groups = {f"{number}.1" for number in range(1, 19)}
    actual_groups = {key for key in schedule if re.fullmatch(r"\\d+\\.\\d+", key)}
    missing = sorted(expected_groups - actual_groups)
    extra = sorted(actual_groups - expected_groups)
    if missing or extra or len(prepared) != 18:
        raise ValueError(
            f"Refusing to publish an incomplete 18-group image; missing={missing}, unexpected={extra}"
        )

    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError(f"Required schedule template is missing: {TEMPLATE_PATH}")
    with Image.open(TEMPLATE_PATH) as template:
        template.load()
        img = template.convert("RGBA")

    width, height = img.size
    # Geometry measured from the actual 3x6 template artwork. Keep all
    # coordinates proportional so the overlay remains aligned if the image
    # is exported at a different resolution.
    cols, rows = 3, 6
    pad_x = round(width * 0.030)
    gap_x = round(width * 0.0175)
    grid_top = round(height * 0.185)
    grid_bottom = round(height * 0.9375)
    gap_y = round(height * 0.010)
    cell_w = (width - pad_x * 2 - gap_x * (cols - 1)) // cols
    cell_h = (grid_bottom - grid_top - gap_y * (rows - 1)) // rows
    if cell_w <= 190 or cell_h <= 120:
        raise ValueError(f"Schedule template has unexpected dimensions: {width}x{height}")

    # Use the date from the same schedule day that is being published.
    date_value = next(
        (schedule.get(item["key"], {}).get(day_key, {}).get("date")
         for item in prepared
         if schedule.get(item["key"], {}).get(day_key, {}).get("date")),
        None,
    )
    date_label = ukrainian_date(str(date_value)) if date_value else ukrainian_date(None)

    draw = ImageDraw.Draw(img)
    # The template's calendar/date pill is in the upper header. Add only the
    # dynamic date text; do not draw a replacement calendar, pill or heading.
    date_x = int(width * 0.152)
    date_y = int(height * 0.15)
    date_font = _fit_font(draw, date_label, int(width * 0.34), 32, 22, True)
    draw.text((date_x, date_y), date_label, font=date_font, fill="#f2f8ff",
              anchor="lm", stroke_width=1, stroke_fill=(0, 12, 28, 170))

    for index, item in enumerate(prepared):
        row, col = divmod(index, cols)
        x = pad_x + col * (cell_w + gap_x)
        y = grid_top + row * (cell_h + gap_y)

        # Restore the subtle repeating channel watermark as a separate overlay.
        draw_cell_watermark(img, x, y, cell_w, cell_h)

        # The template already contains every group square and its red
        # "БЕЗ СВІТЛА" badge. Put only the outage times directly underneath
        # that badge, centered and stacked vertically inside the same cell.
        lines = item["diff"] if item["diff"] else item["off"]
        lines = lines or ["Дані тимчасово недоступні"]
        # Keep each group's times compact, slightly higher, and individually aligned.
        # Group numbers below refer to the visual order of the 18 cells (left-to-right,
        # top-to-bottom), not to the DTEK subgroup suffix.
        group_number = index + 1
        # Keep every time block on the same horizontal axis, directly under
        # the red "БЕЗ СВІТЛА" label. The three vertical tiers follow the
        # user's visual group numbering (left-to-right, top-to-bottom).
        # Keep the text safely inside its own cell. The rightward visual
        # offset is retained, but the available width is clamped to the cell.
        max_text_width = int(cell_w * 0.76)
        text_center_x = min(
            x + cell_w - max_text_width / 2 - cell_w * 0.02,
            max(x + max_text_width / 2 + cell_w * 0.02,
                x + cell_w / 2 + cell_w * 0.117),
        )

        # Anchor the stack below the red badge instead of centering it around
        # the middle of the card. All rows share the same safe vertical zone.
        # Four rows fill the zone; five or more rows compress evenly.
        # Groups 10–18 sit higher; retain the small per-group corrections.
        vertical_offset = (-0.045 if group_number >= 10 else 0.0)
        if group_number in {5, 8, 9, 11}:
            vertical_offset += 0.010
        elif group_number in {15, 18}:
            vertical_offset -= 0.010
        # Keep the complete stack in the upper-middle of the cell, well clear
        # of the lower border. Two rows get generous spacing and a larger font;
        # dense groups compress into the same bounded vertical zone.
        zone_top = 0.375 + vertical_offset
        zone_bottom = 0.705 + vertical_offset
        count = max(1, len(lines))
        preferred_step = cell_h * 0.16
        stack_height = min((count - 1) * preferred_step, cell_h * (zone_bottom - zone_top))
        line_step = stack_height / (count - 1) if count > 1 else 0
        first_center_y = y + cell_h * zone_top + (cell_h * (zone_bottom - zone_top) - stack_height) / 2
        nominal_step = line_step if count > 1 else cell_h * 0.12
        font_size = max(16, min(40, int(nominal_step * 0.95)))

        for line_index, line in enumerate(lines):
            if item["diff"]:
                label = str(line["text"])
                color = line["color"]
                strike = bool(line["strike"])
            else:
                label = str(line)
                color = GREEN if item["status"] == "NoOutages" else (
                    ICE if item["status"] == "WaitingForSchedule" else WHITE
                )
                strike = False

            line_font = _fit_font(draw, label, max_text_width, font_size, 14, True)
            cy = int(first_center_y + line_index * line_step)
            draw.text((text_center_x, cy), label, font=line_font, fill=color,
                      anchor="mm", stroke_width=1, stroke_fill=(0, 10, 24, 210))
            if strike:
                text_width = draw.textlength(label, font=line_font)
                strike_left = text_center_x - text_width / 2
                draw.line((strike_left - 3, cy + 2, strike_left + text_width + 3, cy + 2),
                          fill=OLD, width=4)

    out = img.convert("RGB")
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
    
