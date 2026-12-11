#!/usr/bin/env python3
"""Publish a daily schedule image, editing the existing date post when possible."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.telegram.org/bot"
STATE_PATH = Path(".runtime-state/telegram-posts.json")


def telegram(method: str, fields: dict, photo: Path | None = None) -> dict:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    boundary = "----KRRIGAlertsTelegramBoundary"
    body = bytearray()

    def add_field(name: str, value: str) -> None:
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(value.encode())
        body.extend(b"\r\n")

    for key, value in fields.items():
        add_field(key, str(value))
    if photo is not None:
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="photo"; filename="{photo.name}"\r\n'.encode())
        body.extend(b"Content-Type: image/png\r\n\r\n")
        body.extend(photo.read_bytes())
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    request = urllib.request.Request(
        f"{API}{token}/{method}", data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        payload = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram HTTP {error.code}: {payload}") from error
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result["result"]


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit("Usage: telegram_publish.py <today|tomorrow> <YYYY-MM-DD> <png> <caption>")
    day_key, date, image_name, caption = sys.argv[1:]
    if day_key not in {"today", "tomorrow"}:
        raise SystemExit("Invalid schedule day")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not chat_id:
        raise SystemExit("TELEGRAM_CHAT_ID is empty")
    image = Path(image_name)
    if not image.is_file() or image.stat().st_size == 0:
        raise SystemExit(f"PNG not found or empty: {image}")
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            state = {}
    except (OSError, json.JSONDecodeError):
        state = {}
    key = f"{chat_id}:{date}"
    previous = state.get(key, {})
    message_id = previous.get("message_id") if isinstance(previous, dict) else None
    published = None

    if message_id:
        media = json.dumps({"type": "photo", "media": "attach://photo", "caption": caption}, ensure_ascii=False)
        try:
            published = telegram("editMessageMedia", {
                "chat_id": chat_id, "message_id": message_id, "media": media,
            }, image)
            print(f"Updated existing Telegram post for {date}: message_id={message_id}")
        except Exception as error:
            print(f"Could not edit previous post ({error}); sending a new post.")
    if published is None:
        published = telegram("sendPhoto", {"chat_id": chat_id, "caption": caption}, image)
        message_id = published["message_id"]
        print(f"Created Telegram post for {date}: message_id={message_id}")

    state[key] = {
        "chat_id": chat_id,
        "date": date,
        "day": day_key,
        "message_id": int(message_id),
        "updated_at": published.get("date"),
    }
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
