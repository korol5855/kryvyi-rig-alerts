#!/usr/bin/env python3
"""Syntax-check every inline JavaScript block in index.html with Node.js."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

html = Path("index.html").read_text(encoding="utf-8")
blocks = re.findall(r"<script\\b([^>]*)>(.*?)</script\\s*>", html, flags=re.IGNORECASE | re.DOTALL)
checked = 0
for index, (attributes, source) in enumerate(blocks, start=1):
    if re.search(r"\\bsrc\\s*=", attributes, flags=re.IGNORECASE):
        continue
    script_type = re.search(r"""\\btype\\s*=\\s*["']([^"']+)["']""", attributes, flags=re.IGNORECASE)
    if script_type and script_type.group(1).lower() not in {"text/javascript", "application/javascript", "module"}:
        continue
    result = subprocess.run(
        ["node", "--check", "-"],
        input=source,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise SystemExit(
            f"Inline script #{index} failed syntax check:\\n{result.stderr or result.stdout}"
        )
    checked += 1

if not checked:
    raise SystemExit("No inline JavaScript blocks were checked.")
print(f"JavaScript syntax OK: {checked} inline script blocks.")
