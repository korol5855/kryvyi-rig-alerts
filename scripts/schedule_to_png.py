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

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

from schedule_diff import build_diff_items

TZ = ZoneInfo("Europe/Kyiv")
W = 4500
PAD = 105
GAP = 72
COLS = 3
HEADER_H = 820
FOOTER_H = 900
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


def draw_clock(draw, cx: int, cy: int, radius: int, color):
    """Small clock mark, drawn with vector strokes to avoid emoji-font differences."""
    width = max(4, radius // 6)
    draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), outline=color, width=width)
    draw.ellipse((cx-3, cy-3, cx+3, cy+3), fill=color)
    draw.line((cx, cy, cx, cy-radius*0.58), fill=color, width=width)
    draw.line((cx, cy, cx+radius*0.48, cy+radius*0.25), fill=color, width=width)


def draw_plug(draw, cx: int, cy: int, size: int, color):
    """Small plug mark for each group badge."""
    width = max(5, size // 7)
    draw.line((cx-size*0.27, cy-size*0.40, cx-size*0.27, cy-size*0.02), fill=color, width=width)
    draw.line((cx+size*0.27, cy-size*0.40, cx+size*0.27, cy-size*0.02), fill=color, width=width)
    draw.arc((cx-size*0.40, cy-size*0.23, cx+size*0.40, cy+size*0.50), 0, 180, fill=color, width=width)
    draw.line((cx, cy+size*0.42, cx, cy+size*0.78), fill=color, width=width)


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

    # Translucent ice glass: deeper blue gradient, double rim and soft upper sheen.
    panel = _rounded_gradient((card_w, card_h), (32, 70, 99), (10, 25, 45), 42, (151, 224, 246, 190))
    img.alpha_composite(panel, (x, y))
    sheen = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheen)
    sd.rounded_rectangle((8, 8, card_w-9, int(card_h*0.28)), radius=36, fill=(170, 230, 250, 18))
    img.alpha_composite(sheen.filter(ImageFilter.GaussianBlur(20)), (x, y))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((x+3, y+3, x+card_w-4, y+card_h-4), radius=40,
                        outline=(210, 244, 255, 155), width=4)
    d.rounded_rectangle((x+13, y+13, x+card_w-14, y+card_h-14), radius=32,
                        outline=(91, 166, 201, 55), width=3)
    d.line((x+62,y+11,x+card_w-82,y+11),fill=(239,251,255,155),width=5)
    d.line((x+11,y+68,x+11,y+card_h-92),fill=(204,239,252,105),width=4)
    d.line((x+card_w-12,y+100,x+card_w-12,y+card_h-72),fill=(15,36,58,170),width=5)
    d.line((x+90,y+card_h-12,x+card_w-80,y+card_h-12),fill=(9,26,45,165),width=5)
    for ox, oy, r in ((28,28,13),(card_w-30,28,11),(30,card_h-30,9),(card_w-31,card_h-31,12)):
        d.line((x+ox-r,y+oy,x+ox+r,y+oy),fill=(226,248,255,90),width=3)
        d.line((x+ox,y+oy-r,x+ox,y+oy+r),fill=(226,248,255,90),width=3)
    d.line((x + 42, y + 7, x + card_w - 42, y + 7), fill=(218, 247, 255, 125), width=4)
    for n in range(20):
        sx = x + 24 + ((n * 173 + 47) % (card_w - 48))
        sy = y + 14 + ((n * 97 + 19) % 38)
        d.ellipse((sx, sy, sx + 4, sy + 4), fill=(224, 247, 255, 78))

    badge_w, badge_h = 245, 100
    bx, by = x + 34, y + 30
    d.rounded_rectangle((bx, by, bx + badge_w, by + badge_h), radius=30,
                        fill=(63, 174, 216, 58), outline=(137, 232, 255, 175), width=3)
    draw_plug(d, bx + 42, by + badge_h//2, 42, (210, 248, 255, 255))
    d.text((bx + 166, by + badge_h / 2), item["key"], font=font(70, True), fill=ICE, anchor="mm")

    title = "БЕЗ СВІТЛА"
    title_font = _fit_font(d, title, card_w - badge_w - 110, 54, 38)
    title_w = min(card_w - badge_w - 76, int(d.textlength(title, font=title_font) + 54))
    title_x = x + card_w - 42 - title_w
    d.rounded_rectangle((title_x, by+7, title_x+title_w, by+badge_h-7), radius=27,
                        fill=(174, 39, 57, 92), outline=(255, 137, 147, 185), width=3)
    d.text((title_x + title_w/2, by + badge_h / 2), title, font=title_font,
           fill=(255, 190, 197, 255), anchor="mm")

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
            text_width = d.textlength(text, font=line_font)
            draw_clock(d, int(center_x - text_width/2 - 54), cy, max(18, text_size // 4), color)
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
            text_width = d.textlength(text, font=line_font)
            draw_clock(d, int(center_x - text_width/2 - 38), cy, max(18, line_font.size // 4), color)
            d.text((center_x, cy), text, font=line_font, fill=color, anchor="mm")




def draw_fir_sprig(draw, x0, y0, length):
    """A small, detailed snow-dusted fir branch cropped into the footer."""
    x1, y1 = x0 + length, y0 - int(length * 0.38)
    draw.line((x0, y0, x1, y1), fill=(91, 111, 101, 255), width=15)
    for i in range(48):
        t = i / 47
        bx, by = x0 + (x1-x0)*t, y0 + (y1-y0)*t
        spread = (0.22 + 0.78 * math.sin(math.pi*t)) * 105
        for side in (-1, 1):
            ex, ey = bx + side*spread*.78, by - spread*(.72 if side < 0 else .38)
            draw.line((bx, by, ex, ey), fill=(18+i%10, 62+i%18, 58+i%14, 255), width=8)
            draw.line((bx+(ex-bx)*.45, by+(ey-by)*.45,
                       bx+(ex-bx)*.45+side*24, by+(ey-by)*.45-22),
                      fill=(53, 111, 96, 255), width=4)


def draw_lantern(img, cx, base_y):
    """Small metal lantern with warm glass, placed at the bottom-right edge."""
    layer = Image.new("RGBA", (260, 370), (0, 0, 0, 0))
    glow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((42, 85, 220, 340), fill=(255, 176, 91, 78))
    layer.alpha_composite(glow.filter(ImageFilter.GaussianBlur(38)))
    d = ImageDraw.Draw(layer, "RGBA")
    metal, edge = (28, 43, 55, 255), (157, 188, 202, 255)
    d.arc((88, 10, 172, 104), 180, 360, fill=edge, width=9)
    d.line((130, 56, 130, 92), fill=edge, width=8)
    d.polygon([(76, 94), (184, 94), (205, 130), (55, 130)], fill=(42, 61, 72, 255), outline=edge)
    d.rounded_rectangle((66, 124, 194, 294), radius=18, fill=metal, outline=edge, width=7)
    d.polygon([(85, 145), (175, 145), (164, 275), (96, 275)], fill=(255, 183, 101, 100))
    d.ellipse((100, 166, 160, 254), fill=(255, 202, 129, 100))
    d.line((130, 154, 130, 278), fill=(255, 230, 182, 190), width=7)
    d.rounded_rectangle((54, 285, 206, 320), radius=10, fill=metal, outline=edge, width=6)
    img.alpha_composite(layer, (cx-130, base_y-350))


def draw_winter_footer(img, footer_y):
    """Photo-based winter edge accents; the information area stays clear."""
    w, h = img.size
    horizon = footer_y + 545

    # A distant, low-contrast reservoir / dam silhouette behind the snow.
    back = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(back, "RGBA")
    d.polygon([(0,horizon+25),(w*.13,horizon-24),(w*.29,horizon-8),
               (w*.43,horizon-48),(w*.59,horizon-13),(w*.78,horizon-38),
               (w,horizon+18),(w,h),(0,h)], fill=(14,35,54,105))
    d.line((w*.08,horizon-13,w*.92,horizon-13), fill=(145,201,222,65), width=6)
    for i in range(18):
        x=int(w*.13+i*w*.043); yy=horizon+34+(i%4)*15
        d.line((x,yy,x+75+(i%3)*28,yy+2),fill=(137,198,220,35),width=4)
    img.alpha_composite(back.filter(ImageFilter.GaussianBlur(8)))

    # Soft snow banks provide a continuous base for the two photographic accents.
    snow = Image.new("RGBA",(w,h),(0,0,0,0))
    sd = ImageDraw.Draw(snow,"RGBA")
    ridge=footer_y+700
    sd.ellipse((-w*.16,ridge-50,w*.48,h+260),fill=(190,221,240,115))
    sd.ellipse((w*.20,ridge-8,w*.84,h+250),fill=(225,240,249,125))
    sd.ellipse((w*.64,ridge-68,w*1.17,h+245),fill=(181,215,236,110))
    sd.arc((-w*.10,ridge-100,w*.48,h+180),195,345,fill=(246,251,255,170),width=9)
    sd.arc((w*.55,ridge-115,w*1.12,h+180),195,345,fill=(241,249,255,150),width=8)
    img.alpha_composite(snow.filter(ImageFilter.GaussianBlur(22)))

    def composite_faded_photo(path, box, centering=(0.5,0.5)):
        photo_path = Path(path)
        if not photo_path.is_file():
            return False
        with Image.open(photo_path) as opened:
            opened.load()
            photo = ImageOps.fit(opened.convert("RGB"), (box[2],box[3]),
                                 method=Image.Resampling.LANCZOS, centering=centering).convert("RGBA")
        # Fade the upper edge into the dark graphic rather than showing a hard rectangle.
        mask = Image.new("L", photo.size, 255)
        md = ImageDraw.Draw(mask)
        top_fade, side_fade = 125, 190
        for yy in range(top_fade):
            alpha = int(255 * (yy / max(1, top_fade-1)) ** 1.8)
            md.line((0,yy,photo.width,yy), fill=alpha)
        for xx in range(side_fade):
            alpha = int(255 * (xx / max(1, side_fade-1)) ** 1.45)
            md.line((xx,0,xx,photo.height), fill=alpha)
            md.line((photo.width-1-xx,0,photo.width-1-xx,photo.height), fill=alpha)
        photo.putalpha(mask)
        img.alpha_composite(photo, (box[0],box[1]))
        return True

    # Unsplash-license photos are downloaded by the workflow before rendering.
    composite_faded_photo("assets/winter-fir.jpg", (-80,h-410,1260,410), (0.34,0.72))
    composite_faded_photo("assets/winter-lantern.jpg", (w-1240,h-420,1240,420), (0.52,0.70))


def draw_winter_atmosphere(img: Image.Image, footer_y: int):
    """Add restrained winter atmosphere without obscuring schedule content."""
    w, h = img.size

    # Cold ambient glow, blurred to avoid flat decorative shapes.
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-w*0.12, h-540, w*0.50, h+230), fill=(172, 220, 246, 28))
    gd.ellipse((w*0.62, h-500, w*1.10, h+180), fill=(112, 190, 229, 24))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(150)))

    # Fine layered snowfall; low opacity keeps text and logo clear.
    snow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(snow)
    for i in range(280):
        x = (i * 197 + 71) % w
        y = (i * 131 + 29) % h
        r = 1 + (i % 3)
        sd.ellipse((x-r, y-r, x+r, y+r), fill=(229, 245, 255, 32 + (i % 4) * 12))
    for i in range(14):
        x = (i * 421 + 83) % w
        y = (i * 283 + 97) % h
        r = 6 + i % 4
        sd.ellipse((x-r, y-r, x+r, y+r), fill=(238, 248, 255, 34))
    img.alpha_composite(snow.filter(ImageFilter.GaussianBlur(1.1)))

    # Soft snow shelf at the very bottom edge, beneath the legend copy.
    base = min(h-12, footer_y + 535)
    bank = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bank)
    bd.ellipse((-w*0.18, base-18, w*0.44, h+240), fill=(190, 220, 239, 35))
    bd.ellipse((w*0.27, base+12, w*0.82, h+250), fill=(222, 239, 248, 30))
    bd.ellipse((w*0.65, base-16, w*1.18, h+220), fill=(178, 213, 235, 32))
    img.alpha_composite(bank.filter(ImageFilter.GaussianBlur(40)))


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
        fnt = font(62, True)
        tw = d.textlength(label, font=fnt)
        pill_w, pill_h = int(tw + 110), 112
        px, py = int(cx-pill_w/2), int(legend_y-pill_h/2)
        d.rounded_rectangle((px,py,px+pill_w,py+pill_h),radius=36,
                            fill=(36,75,100,112),outline=(165,222,244,145),width=4)
        d.line((px+34,py+5,px+pill_w-34,py+5),fill=(230,248,255,125),width=4)
        d.text((cx, legend_y), label, font=fnt, fill=color, anchor="mm")
        if strike:
            d.line((cx-tw/2-9,legend_y,cx+tw/2+9,legend_y),fill=CORAL,width=7)

    d.text((W // 2, footer_y + 245), "Дані за графіком ДТЕК / YASNO", font=font(42, True), fill=(181, 208, 226, 255), anchor="mm")
    d.text((W // 2, footer_y + 310), "Графік може змінюватися протягом дня", font=font(38), fill=(151, 180, 203, 255), anchor="mm")

    draw_winter_atmosphere(img, footer_y)
    draw_winter_footer(img, footer_y)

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
