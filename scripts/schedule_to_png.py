#!/usr/bin/env python3
"""Render the 18-group outage schedule over the fixed Telegram template.

This module is presentation-only: it reads the existing schedule JSON contract and
never fetches, transforms, or writes schedule data.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

from schedule_diff import build_diff_items


_SUPERSCRIPT_DIGITS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_INTERVAL_LABEL_RE = re.compile(r"(?<!\\d)(\\d{1,2}):(\\d{2})\\s*[–-]\\s*(\\d{1,2}):(\\d{2})(?!\\d)")


def compact_interval_label(value: str) -> str:
    """Format outage ranges for the Telegram image without changing schedule data."""
    def replace(match):
        start_hour, start_minute, end_hour, end_minute = match.groups()
        return (
            f"{int(start_hour)}{start_minute.translate(_SUPERSCRIPT_DIGITS)}"
            f"–{int(end_hour)}{end_minute.translate(_SUPERSCRIPT_DIGITS)}"
        )

    return _INTERVAL_LABEL_RE.sub(replace, str(value))


TZ = ZoneInfo("Europe/Kyiv")
ICE = "#9cecff"
WHITE = "#f1f8ff"
OLD = "#55dcff"
NEW = "#ff6b6b"
GREEN = "#72e6bd"
FONT_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
FONT_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "schedule-template.png"


def font(size: int, bold: bool = False, family: str = "Aptos Display"):
    """Use the installed metrically compatible sans-serif font on GitHub runners."""
    candidates = FONT_BOLD_CANDIDATES if bold else FONT_REGULAR_CANDIDATES
    path = next((candidate for candidate in candidates if Path(candidate).is_file()), None)
    if path is None:
        raise FileNotFoundError(
            "Required renderer font is missing. Checked: " + ", ".join(candidates)
        )
    return ImageFont.truetype(path, max(10, int(size)))


def draw_schedule_watermark(img: Image.Image, x: int, y: int, width: int, height: int, settings: dict | None = None) -> None:
    """Draw one continuous, subtly repeated watermark layer across the full group grid."""
    tile = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    settings = settings or {}
    mark_size = max(8, min(120, int(settings.get("watermarkSize", max(18, round(width * 0.022))))))
    mark_font = font(mark_size, True, "Aptos Display")
    raw_color = str(settings.get("watermarkColor", "#b7d0e5")).lstrip("#")
    try:
        rgb = tuple(int(raw_color[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        rgb = (183, 208, 229)
    color = (*rgb, 255)
    step_x = max(120, round(width * 0.27))
    step_y = max(60, round(height * 0.08))
    watermark_text = str(settings.get("watermarkText", "™ Кривий Ріг АЛЕРТС"))
    for yy in range(0, height * 2, step_y):
        for xx in range(0, width * 2, step_x):
            td.text((xx, yy), watermark_text, font=mark_font, fill=color)
    angle = max(-90, min(90, float(settings.get("watermarkAngle", 15))))
    tile = tile.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False)
    crop = tile.crop((width // 2, height // 2, width + width // 2, height + height // 2))
    opacity = max(0, min(100, float(settings.get("watermarkOpacity", 7.5)))) / 100
    alpha = crop.getchannel("A").point(lambda value: round(value * opacity))
    crop.putalpha(alpha)
    if bool(settings.get("watermarkEnabled", True)) and str(settings.get("watermarkText", "™ Кривий Ріг АЛЕРТС")).strip():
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
            elif status == "ScheduleApplies" and slots and all(
                isinstance(slot, dict) and slot.get("type") == "NotPlanned"
                for slot in slots
            ):
                # A complete published schedule with no outage intervals means
                # power is planned to remain on all day, not that data is missing.
                off_lines = ["Немає запланованих відключень"]
            else:
                off_lines = ["Дані тимчасово недоступні"]
        old_entry = previous_schedule.get(key, {}).get(day_key, {})
        diff = build_diff_items(old_entry, entry)
        full_day_power = (
            entry.get("status") == "ScheduleApplies"
            and bool(slots)
            and all(
                isinstance(slot, dict) and slot.get("type") == "NotPlanned"
                for slot in slots
            )
        )
        # Keep the cancelled old interval visible, but also state the new
        # confirmed condition so the group does not look as if its data vanished.
        if diff and full_day_power:
            diff.append({
                "text": "Немає запланованих відключень",
                "color": GREEN,
                "strike": False,
                "sort_start": 1440,
                "sort_order": 3,
            })
        prepared.append({
            "key": key,
            "off": off_lines,
            "diff": diff or [],
            "status": entry.get("status"),
        })
    return prepared


def _fit_font(draw, text: str, max_width: int, start_size: int, min_size: int = 38, bold: bool = True, family: str = "Arial"):
    size = start_size
    while size > min_size and draw.textbbox((0, 0), text, font=font(size, bold, family))[2] > max_width:
        size -= 2
    return font(size, bold, family)


def render_schedule(schedule: dict, previous_schedule: dict, day_key: str = "today",
                    output_path: str | Path = "schedule-update.png",
                    design_settings: dict | None = None) -> tuple[int, int]:
    """Overlay only the date and outage times on the immutable template.

    The artwork already contains group labels, badges, cards, icons and decoration.
    This renderer must not redraw any of those elements.
    """
    if day_key not in ("today", "tomorrow"):
        raise ValueError("SCHEDULE_DAY must be today or tomorrow")

    prepared = prepare_groups(schedule, previous_schedule, day_key)
    expected_groups = {f"{number}.1" for number in range(1, 19)}
    actual_groups = {key for key in schedule if re.fullmatch(r"\d+\.\d+", key)}
    missing = sorted(expected_groups - actual_groups)
    extra = sorted(actual_groups - expected_groups)
    if missing or extra or len(prepared) != 18:
        raise ValueError(
            f"Refusing to publish an incomplete 18-group image; missing={missing}, unexpected={extra}"
        )

    # All editor settings are initialized before resolving the selected background.
    settings = design_settings if isinstance(design_settings, dict) else {}
    # A custom background selected in Export Studio is persisted as a data URL
    # in export-settings.json and takes precedence over the repository default.
    background_data = settings.get("templateDataUrl")
    if isinstance(background_data, str) and background_data.startswith("data:image/") and "," in background_data:
        try:
            encoded_background = background_data.split(",", 1)[1]
            with Image.open(io.BytesIO(base64.b64decode(encoded_background, validate=True))) as template:
                template.load()
                img = template.convert("RGBA")
        except (ValueError, OSError) as exc:
            raise ValueError(f"Invalid templateDataUrl in export-settings.json: {exc}") from exc
    else:
        if not TEMPLATE_PATH.is_file():
            raise FileNotFoundError(f"Required schedule template is missing: {TEMPLATE_PATH}")
        with Image.open(TEMPLATE_PATH) as template:
            template.load()
            img = template.convert("RGBA")

    width, height = img.size
    # All editor geometry is stored as percentages, independent of PNG resolution.
    cols = max(1, min(18, int(settings.get("columns", 3))))
    rows = (18 + cols - 1) // cols
    pad_x = round(width * float(settings.get("gridX", 3)) / 100)
    grid_top = round(height * float(settings.get("gridY", 18.5)) / 100)
    grid_width = round(width * float(settings.get("gridW", 94)) / 100)
    grid_height = round(height * float(settings.get("gridH", 75.25)) / 100)
    gap_x = round(width * float(settings.get("gap", 1.75)) / 100)
    gap_y = round(height * float(settings.get("gap", 1.75)) / 100)
    grid_bottom = grid_top + grid_height
    cell_w = (grid_width - gap_x * (cols - 1)) // cols
    cell_h = (grid_height - gap_y * (rows - 1)) // rows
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
    date_x = int(width * float(settings.get("dateX", 15.2)) / 100)
    date_y = int(height * float(settings.get("dateY", 14.3)) / 100)
    date_size = max(10, min(180, int(settings.get("dateSize", 32))))
    date_font = _fit_font(draw, date_label, int(width * 0.65), date_size, 10, True, "Aptos Display")
    date_color = str(settings.get("dateColor", "#f2f8ff"))
    draw.text((date_x, date_y), date_label, font=date_font, fill=date_color,
              anchor="lm", stroke_width=1, stroke_fill=(0, 12, 28, 170))

    # One uninterrupted watermark layer spans all 18 group cards and gutters.
    draw_schedule_watermark(img, pad_x, grid_top,
                            max(1, grid_width), max(1, grid_height), settings)

    for index, item in enumerate(prepared):
        row, col = divmod(index, cols)
        card_w, card_h = cell_w, cell_h
        x = pad_x + col * (cell_w + gap_x)
        y = grid_top + row * (cell_h + gap_y)
        transforms = settings.get("transforms")
        if isinstance(transforms, list) and index < len(transforms) and isinstance(transforms[index], dict):
            transform = transforms[index]
            x = round(width * float(transform.get("x", x / width * 100)) / 100)
            y = round(height * float(transform.get("y", y / height * 100)) / 100)
            card_w = max(1, round(width * float(transform.get("w", card_w / width * 100)) / 100))
            card_h = max(1, round(height * float(transform.get("h", card_h / height * 100)) / 100))

        # The template already contains every group square and its red
        # "БЕЗ СВІТЛА" badge. Put only the outage times directly underneath
        # that badge, centered and stacked vertically inside the same cell.
        lines = item["diff"] if item["diff"] else item["off"]
        lines = lines or ["Дані тимчасово недоступні"]
        # Anchor the first time row to the bottom edge of the fixed red
        # "БЕЗ СВІТЛА" badge in the template, then fit the stack below it.
        max_text_width = int(card_w * 0.72)
        text_center_x = x + card_w * 0.61
        count = max(1, len(lines))
        badge_bottom_y = y + card_h * 0.26
        badge_gap = card_h * 0.04
        first_center_y = badge_bottom_y + badge_gap
        safe_bottom_y = y + card_h * 0.88
        available_step = (safe_bottom_y - first_center_y) / (count - 1) if count > 1 else card_h * 0.14
        line_step = min(card_h * 0.14, available_step) if count > 1 else 0
        font_size = max(10, min(100, int((line_step * 0.78 if count > 1 else card_h * 0.105) * max(0.4, min(1.8, float(settings.get("timeScale", 100)) / 100)))))

        for line_index, line in enumerate(lines):
            if item["diff"]:
                label = compact_interval_label(str(line["text"]))
                color = str(line["color"])  # Semantic diff colors must not be overridden by stale editor settings.
                strike = bool(line["strike"])
            else:
                label = compact_interval_label(str(line))
                color = str(settings.get("timeColor", WHITE))
                strike = False

            line_font = _fit_font(draw, label, max_text_width, font_size, 10, True, "Aptos Display")
            cy = int(first_center_y + line_index * line_step)
            draw.text((text_center_x, cy), label, font=line_font, fill=color,
                      anchor="mm", stroke_width=1, stroke_fill=(0, 10, 24, 210))
            if strike:
                text_width = draw.textlength(label, font=line_font)
                strike_left = text_center_x - text_width / 2
                draw.line((strike_left - 3, cy + 2, strike_left + text_width + 3, cy + 2),
                          fill=OLD, width=4)

    # The editor logo is stored as a data URL in export-settings.json.
    logo_data = settings.get("logoDataUrl")
    if isinstance(logo_data, str) and logo_data.startswith("data:image/") and "," in logo_data:
        try:
            encoded = logo_data.split(",", 1)[1]
            logo_image = Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))).convert("RGBA")
            logo_width = max(1, round(width * max(1, min(60, float(settings.get("logoWidth", 12)))) / 100))
            logo_height = max(1, round(logo_width * logo_image.height / logo_image.width))
            logo_image.thumbnail((logo_width, logo_height), Image.Resampling.LANCZOS)
            alpha = logo_image.getchannel("A").point(lambda value: round(value * max(0, min(100, float(settings.get("logoOpacity", 100)))) / 100))
            logo_image.putalpha(alpha)
            logo_x = round(width * max(0, min(100, float(settings.get("logoX", 5)))) / 100)
            logo_y = round(height * max(0, min(100, float(settings.get("logoY", 4)))) / 100)
            img.alpha_composite(logo_image, (logo_x, logo_y))
        except (ValueError, OSError, TypeError) as exc:
            raise ValueError(f"Invalid logoDataUrl in export-settings.json: {exc}") from exc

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
    design_settings = {}
    settings_path = Path("export-settings.json")
    if settings_path.is_file():
        try:
            stored = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(stored, dict) and isinstance(stored.get("settings"), dict):
                design_settings = {**stored["settings"], "transforms": stored.get("transforms", []),
                                   "logoDataUrl": stored.get("logoDataUrl"),
                                   "templateDataUrl": stored.get("templateDataUrl")}
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Warning: could not load export-settings.json ({exc}); using built-in design.")
    width, height = render_schedule(schedule, previous_schedule, day_key,
                                    design_settings=design_settings)
    print(f"Created schedule-update.png ({width}x{height})")


if __name__ == "__main__":
    main()
    
