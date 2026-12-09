"""
services.diaglog -- Simple diagnostic text log of what Aura hears and says.

Appends timestamped entries to /tmp/aura_diag_<date>.log, one file per day.
/tmp is cleared at reboot; nothing else removes old files.
"""

from __future__ import annotations

import os
from datetime import datetime

_LOG_DIR = "/tmp"


def _log_path() -> str:
    return os.path.join(_LOG_DIR, f"aura_diag_{datetime.now():%Y-%m-%d}.log")


def heard(text: str) -> None:
    """Log what Whisper transcribed (accepted transcript)."""
    _write(f"HEARD: {text}")


def rejected(text: str, reason: str) -> None:
    """Log a rejected transcript or audio segment."""
    _write(f"REJECTED ({reason}): {text}")


def said(text: str, latency_ms: float = 0) -> None:
    """Log what Aura said back."""
    lat = f" [{latency_ms:.0f}ms]" if latency_ms else ""
    _write(f"SAID{lat}: {text}")


def _write(entry: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    try:
        with open(_log_path(), "a") as f:
            f.write(f"[{ts}] {entry}\n")
    except OSError:
        pass
