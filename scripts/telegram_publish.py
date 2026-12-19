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


def telegram(method: str, fields: dict, document: Path | None = None) -> dict:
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
    if document is not None:
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="document"; filename="{document.name}"\r\n'.encode())
        body.extend(b"Content-Type: image/png\r\n\r\n")
        body.extend(document.read_bytes())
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
    # Every confirmed schedule update is a new Telegram post.
    # Do not edit the previous post: subscribers must see a fresh notification.
    # sendDocument preserves the original PNG; sendPhoto recompresses and resizes it.
    published = telegram("sendDocument", {"chat_id": chat_id, "caption": caption}, image)
    print(f"Created new Telegram post for {date}: message_id={published['message_id']}")



if __name__ == "__main__":
    main()
