#!/usr/bin/env python3
"""Send grouped Telegram reminders before scheduled power transitions."""
from __future__ import annotations
import json, os, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
TZ=ZoneInfo("Europe/Kyiv")
GROUPS=[f"{n}.1" for n in range(1,19)]
def read_json(path, default):
    try: return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError): return default
def main():
    now=datetime.now(TZ).replace(second=0,microsecond=0)
    schedule=read_json("schedule.json",{})
    state=read_json(".runtime-state/power-reminder-state.json",{"sent":[]})
    sent=set(state.get("sent",[]))
    # GitHub scheduled workflows run no more often than every five minutes.
    start,end=now+timedelta(minutes=15),now+timedelta(minutes=19)
    events=defaultdict(lambda:{"off":[],"on":[]})
    for group in GROUPS:
        for day_key in ("today","tomorrow"):
            entry=schedule.get(group,{}).get(day_key,{})
            if entry.get("status") not in {"ScheduleApplies","NoOutages","EmergencyShutdowns"}: continue
            try: day=datetime.fromisoformat(str(entry.get("date",""))[:10]).date()
            except ValueError: continue
            slots=entry.get("slots")
            if not isinstance(slots,list) or not slots: continue
            previous=None
            for slot in slots:
                if not isinstance(slot,dict): continue
                kind,minute=slot.get("type"),slot.get("start")
                if not isinstance(minute,int) or kind not in {"Definite","NotPlanned"}: continue
                if previous is not None and kind!=previous:
                    at=datetime.combine(day,datetime.min.time(),TZ)+timedelta(minutes=minute)
                    if start<=at<=end: events[at]["off" if kind=="Definite" else "on"].append(group)
                previous=kind
    pending=[]
    for at,sets in sorted(events.items()):
        off=sorted(set(sets["off"]),key=lambda x:int(x.split(".")[0]))
        on=sorted(set(sets["on"]),key=lambda x:int(x.split(".")[0]))
        identity=at.strftime("%Y-%m-%dT%H:%M")+"|"+",".join(off)+"|"+",".join(on)
        if identity in sent: continue
        sections=[]
        if off: sections.append("🔴 <b>ВІДКЛЮЧЕННЯ ЕЛЕКТРОЕНЕРГІЇ</b>\n<b>Групи:</b>\n"+"\n".join("• "+g for g in off))
        if on: sections.append("🟢 <b>ВІДНОВЛЕННЯ ЕЛЕКТРОПОСТАЧАННЯ</b>\n<b>Групи:</b>\n"+"\n".join("• "+g for g in on))
        heading="⚡ <b>ЗМІНИ В ЕЛЕКТРОПОСТАЧАННІ</b>\n\n" if off and on else ""
        pending.append((identity,heading+"\n\n".join(sections)+f"\n\n🕒 <b>Час:</b> {at:%H:%M}\n⏳ <b>До зміни:</b> близько 15 хвилин"))
    if not pending:
        print("No upcoming transitions in the reminder window.")
        return 0
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    if not token or not chat: raise RuntimeError("Telegram token or chat ID is missing.")
    for identity,message in pending:
        body=urllib.parse.urlencode({"chat_id":chat,"text":message,"parse_mode":"HTML","disable_web_page_preview":"true"}).encode()
        req=urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",data=body)
        with urllib.request.urlopen(req,timeout=25) as response: result=json.loads(response.read().decode())
        if not result.get("ok"): raise RuntimeError("Telegram API error: "+str(result.get("description")))
        sent.add(identity)
        print(f"Sent {identity}; message_id={result['result']['message_id']}")
    Path(".runtime-state").mkdir(parents=True,exist_ok=True)
    Path(".runtime-state/power-reminder-state.json").write_text(json.dumps({"sent":sorted(sent)[-1000:]},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return 0
if __name__=="__main__": raise SystemExit(main())
