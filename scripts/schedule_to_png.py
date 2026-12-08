#!/usr/bin/env python3
"""Render the outage schedule as a winter-themed Telegram infographic.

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
W = 2400
PAD = 36
GAP = 24
COLS = 3
HEADER_H = 430
FOOTER_H = 260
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
TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "schedule-template.png"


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


def _draw_snowflake(draw, cx: int, cy: int, radius: int, fill=(150, 225, 255, 150), width=3):
    for angle in range(0, 360, 60):
        rad = math.radians(angle)
        ex, ey = cx + math.cos(rad) * radius, cy + math.sin(rad) * radius
        draw.line((cx, cy, ex, ey), fill=fill, width=width)
        for side in (-1, 1):
            bx, by = cx + math.cos(rad) * radius * .62, cy + math.sin(rad) * radius * .62
            a = rad + side * math.radians(38)
            draw.line((bx, by, bx - math.cos(a) * radius * .22, by - math.sin(a) * radius * .22),
                      fill=fill, width=max(2, width - 1))


def make_background(height: int) -> Image.Image:
    """Deep winter-night backdrop with snowy city silhouettes and falling snow."""
    img = Image.new("RGBA", (W, height), (4, 17, 39, 255))
    px = img.load()
    for y in range(height):
        t = y / max(1, height - 1)
        col = (int(5 + 4*t), int(22 + 13*t), int(48 + 24*t), 255)
        for x in range(W):
            px[x, y] = col
    glow = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W*.08, -500, W*.95, 1100), fill=(26, 94, 150, 105))
    glow = glow.filter(ImageFilter.GaussianBlur(180))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img, "RGBA")
    # Distant winter skyline
    skyline_y = 250
    for i, (x, w, h) in enumerate([(40,90,150),(150,110,210),(290,75,130),(1880,90,170),(1990,130,250),(2150,100,190),(2270,80,140)]):
        d.rectangle((x, skyline_y-h, x+w, skyline_y), fill=(8, 27, 53, 220))
        for wy in range(skyline_y-h+25, skyline_y-10, 35):
            for wx in range(x+16, x+w-8, 27):
                if (wx+wy+i*13) % 4:
                    d.rectangle((wx, wy, wx+7, wy+12), fill=(76, 153, 190, 95))
    # Mine tower silhouette on upper-right
    tx, ty = 2160, 230
    steel = (9, 19, 35, 245)
    d.line((tx-100,ty,tx-55,ty-170,tx+55,ty-170,tx+100,ty), fill=steel, width=15)
    d.line((tx-85,ty-55,tx+85,ty-55), fill=steel, width=12)
    d.line((tx-70,ty-110,tx+70,ty-110), fill=steel, width=10)
    d.line((tx-55,ty-170,tx-55,ty), fill=steel, width=12)
    d.line((tx+55,ty-170,tx+55,ty), fill=steel, width=12)
    d.line((tx-55,ty-170,tx+55,ty), fill=steel, width=12)
    d.line((tx-80,ty-55,tx+55,ty-170), fill=steel, width=8)
    d.line((tx+80,ty-55,tx-55,ty-170), fill=steel, width=8)
    d.rectangle((tx-18,ty-145,tx+18,ty-112), fill=(245,195,58,230))
    # Snow-covered firs framing the header
    for base_x, base_y, scale in [(15,210,1.0),(115,165,.72),(2310,270,.9),(2240,175,.65)]:
        for k in range(4):
            yy=base_y-k*42*scale
            half=(75-k*12)*scale
            d.polygon([(base_x,yy-75*scale),(base_x-half,yy+18*scale),(base_x+half,yy+18*scale)],
                      fill=(5,31,57,245))
            d.line((base_x-half*.72,yy+5*scale,base_x,yy-75*scale,base_x+half*.72,yy+5*scale),
                   fill=(190,235,250,180),width=max(2,int(7*scale)))
    # Snow bank at the foot of the image
    d.ellipse((-250,height-145,W+250,height+120), fill=(177,220,241,230))
    d.ellipse((-150,height-120,W+180,height+160), fill=(226,243,250,245))
    # Subtle snowflakes and snow
    import random
    rng = random.Random(20261208)
    for _ in range(max(500, height//3)):
        x, y = rng.randrange(W), rng.randrange(height)
        r = rng.choice([1,2,3,4])
        d.ellipse((x-r,y-r,x+r,y+r), fill=(207,239,255,rng.randrange(70,190)))
    for x,y,r in [(90,300,38),(2290,380,32),(95,height-220,30),(2260,height-180,34)]:
        _draw_snowflake(d,x,y,r,(151,222,255,125),3)
    return img


def draw_card(img: Image.Image, item: dict, x: int, y: int, card_w: int, card_h: int, max_lines: int):
    """Draw an icy blue winter card while preserving the schedule's diff semantics."""
    d = ImageDraw.Draw(img, "RGBA")
    # Soft outer glow
    glow = Image.new("RGBA", (card_w+36, card_h+36), (0,0,0,0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle((14,14,card_w+20,card_h+20), radius=42,
                         outline=(58,190,255,130), width=18)
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    img.alpha_composite(glow, (x-18,y-18))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle((x,y,x+card_w,y+card_h), radius=38,
                        fill=(4,32,69,235), outline=(126,218,255,245), width=6)
    d.rounded_rectangle((x+9,y+9,x+card_w-9,y+card_h-9), radius=31,
                        outline=(48,135,190,190), width=3)
    # Frosted top edges and icicles
    d.arc((x+4,y-8,x+150,y+105), 185, 350, fill=(235,250,255,235), width=17)
    for ix in range(5):
        xx=x+28+ix*24
        length=18+(ix%3)*13
        d.polygon([(xx,y+4),(xx+11,y+4),(xx+5,y+length)], fill=(220,245,255,220))
    # Group number badge
    badge=(x+28,y+28,x+205,y+140)
    d.rounded_rectangle(badge, radius=30, fill=(2,20,45,245), outline=(82,199,246,240), width=5)
    d.text(((badge[0]+badge[2])//2,(badge[1]+badge[3])//2),item["key"],
           font=font(68,True),fill=WHITE,anchor="mm")
    # Red outage badge with a simple plug glyph
    bx,by,bw,bh=x+230,y+30,card_w-260,92
    d.rounded_rectangle((bx,by,bx+bw,by+bh),radius=40,fill=(165,17,37,245),
                        outline=(255,111,128,255),width=4)
    pcx,pcy=bx+44,by+46
    d.line((pcx-12,pcy-19,pcx-12,pcy-5),fill=(255,255,255,255),width=7)
    d.line((pcx+12,pcy-19,pcx+12,pcy-5),fill=(255,255,255,255),width=7)
    d.arc((pcx-19,pcy-10,pcx+19,pcy+25),0,180,fill="white",width=7)
    d.line((pcx,pcy+24,pcx,pcy+36),fill="white",width=7)
    d.text((bx+bw//2+22,by+bh//2),"БЕЗ СВІТЛА",font=_fit_font(d,"БЕЗ СВІТЛА",bw-100,43,30),
           fill="white",anchor="mm")
    lines = item["diff"] if item["diff"] else item["off"]
    count=max(1,len(lines))
    line_step=min(66,max(48,(card_h-155)/count))
    start_y=y+155
    for index,line in enumerate(lines):
        cy=int(start_y+index*line_step)
        if item["diff"]:
            text=line["text"]
            color=line["color"]
            strike=line["strike"]
        else:
            text=line
            strike=False
            color=GREEN if item["status"]=="NoOutages" else (ICE if item["status"]=="WaitingForSchedule" else WHITE)
        # Clock icon
        icon_color=color if item["diff"] else (210,239,255,255)
        icx,icy=x+235,cy
        d.ellipse((icx-18,icy-18,icx+18,icy+18),outline=icon_color,width=5)
        d.line((icx,icy-10,icx,icy+1,icx+9,icy+7),fill=icon_color,width=4)
        line_font=_fit_font(d,text,card_w-305,45,27)
        tx=x+275
        d.text((tx,cy),text,font=line_font,fill=color,anchor="lm")
        if strike:
            tw=d.textlength(text,font=line_font)
            d.line((tx-4,cy+2,tx+tw+4,cy+2),fill=OLD,width=5)
    # Snowflake watermark at lower-left, away from interval text
    _draw_snowflake(d,x+105,y+card_h-78,38,(127,218,255,130),4)


def render_schedule(schedule: dict, previous_schedule: dict, day_key: str = "today",
                    logo_path: str | Path = "assets/logo.png",
                    output_path: str | Path = "schedule-update.png") -> tuple[int, int]:
    global W
    if day_key not in ("today", "tomorrow"):
        raise ValueError("SCHEDULE_DAY must be today or tomorrow")
    logo_file=Path(logo_path)
    if not logo_file.is_file():
        raise FileNotFoundError(f"Required original logo is missing: {logo_file}")
    with Image.open(logo_file) as opened:
        opened.load()
        logo=opened.convert("RGBA")
    if logo.width<2 or logo.height<2:
        raise ValueError(f"Required original logo is invalid: {logo_file}")
    prepared=prepare_groups(schedule,previous_schedule,day_key)
    if not prepared:
        raise ValueError("No schedule groups were found; refusing to publish an empty infographic")
    # The template defines the real canvas width. Load it before calculating
    # card geometry; the old order calculated cards for the stale 2400px width.
    # Keep the approved template dimensions, but render the actual winter
    # background instead of reusing the old template artwork as the canvas.
    with Image.open(TEMPLATE_PATH) as template:
        W, template_height = template.size
    img = make_background(template_height)
    layout=calculate_layout(prepared)
    card_w,card_h=layout["card_w"],layout["card_h"]
    height=layout["height"]
    if height > template_height:
        # Keep the approved template intact and extend only its bottom edge so
        # all 18 groups and the legend remain inside the exported PNG.
        edge=img.crop((0,template_height-1,W,template_height))
        extension=edge.resize((W,height-template_height),Image.Resampling.NEAREST)
        extended=Image.new("RGBA",(W,height))
        extended.paste(img,(0,0))
        extended.paste(extension,(0,template_height))
        img=extended
    d=ImageDraw.Draw(img,"RGBA")
    # Brand capsule
    cap=(PAD+210,18,W-PAD-210,142)
    d.rounded_rectangle(cap,radius=62,fill=(2,20,48,225),outline=(94,198,245,235),width=5)
    logo_h=150
    logo_w=round(logo.width*logo_h/logo.height)
    logo=logo.resize((logo_w,logo_h),Image.Resampling.LANCZOS)
    img.alpha_composite(logo,(W//2-430,8))
    d=ImageDraw.Draw(img,"RGBA")
    d.text((W//2-230,57),"⚡ КРИВИЙ РІГ ALERTS",font=font(58,True),fill=WHITE,anchor="lm")
    d.text((W//2-220,111),"✈ @krrig_alerts",font=font(38),fill="#bfeaff",anchor="lm")
    d.text((W//2,205),"Графік відключень ⚡",font=font(104,True),fill="#f0f8ff",anchor="mm",
           stroke_width=2,stroke_fill=(38,105,155,220))
    date_value=next((schedule.get(k,{}).get(day_key,{}).get("date")
                     for k in sorted(schedule,key=group_sort_key)
                     if isinstance(schedule.get(k),dict) and schedule.get(k,{}).get(day_key,{}).get("date")),None)
    date_text=ukrainian_date(date_value)
    d.rounded_rectangle((PAD+120,278,W-PAD-120,365),radius=42,
                        fill=(2,27,59,215),outline=(79,174,221,210),width=4)
    d.text((W//2,321),f"▦  {date_text}     |     Дніпропетровська область · Кривий Ріг",
           font=_fit_font(d,f"▦  {date_text}     |     Дніпропетровська область · Кривий Ріг",W-400,43,28,False),
           fill="#e4f5ff",anchor="mm")
    for index,item in enumerate(prepared):
        row,col=divmod(index,COLS)
        x=PAD+col*(card_w+GAP)
        y=HEADER_H+row*(card_h+GAP)
        draw_card(img,item,x,y,card_w,card_h,layout["max_lines"])
    footer_y=HEADER_H+layout["rows"]*card_h+max(0,layout["rows"]-1)*GAP+20
    d=ImageDraw.Draw(img,"RGBA")
    # Frosted legend panel
    panel=(PAD,footer_y,W-PAD,footer_y+FOOTER_H-22)
    d.rounded_rectangle(panel,radius=42,fill=(3,28,62,235),outline=(111,207,247,245),width=5)
    d.text((PAD+35,footer_y+48),"Умовні позначення:",font=font(42,True),fill=WHITE,anchor="lm")
    legend_y=footer_y+142
    legend=[
        (WHITE,"Без змін",False),
        (OLD,"Старий час",True),
        (CYAN,"Новий / змінений",False),
        ("#ff5265","Період без світла",False),
    ]
    cell_w=(W-2*PAD-50)//4
    for i,(color,label,strike) in enumerate(legend):
        lx=PAD+25+i*cell_w
        # clock / plug marker
        if i<3:
            d.ellipse((lx+4,legend_y-22,lx+48,legend_y+22),outline=color,width=5)
            d.line((lx+26,legend_y-12,lx+26,legend_y+2,lx+37,legend_y+10),fill=color,width=4)
        else:
            d.rounded_rectangle((lx+1,legend_y-26,lx+53,legend_y+26),radius=15,fill=(175,20,43,255))
            d.text((lx+27,legend_y),"✚",font=font(35,True),fill="white",anchor="mm")
        tx=lx+64
        fnt=_fit_font(d,label,cell_w-78,31,22,True)
        d.text((tx,legend_y),label,font=fnt,fill=color,anchor="lm")
        if strike:
            tw=d.textlength(label,font=fnt)
            d.line((tx-2,legend_y+2,tx+tw+2,legend_y+2),fill=OLD,width=4)
    # Bottom snowline and lantern-like warm accent
    d.ellipse((PAD+12,footer_y+FOOTER_H-68,PAD+80,footer_y+FOOTER_H-1),
              fill=(255,181,66,210),outline=(255,229,157,230),width=4)
    d.text((W//2,footer_y+FOOTER_H-48),"КРИВИЙ РІГ ALERTS  ·  @krrig_alerts",
           font=font(27,True),fill="#c7e8fa",anchor="mm")
    out=img.convert("RGB")
    scale=min(1.0,9900/(out.width+out.height))
    if scale<1.0:
        out=out.resize((round(out.width*scale),round(out.height*scale)),Image.Resampling.LANCZOS)
    out.save(output_path,"PNG",optimize=True)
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
    
