"""A report of something wrong, spoken on the device and sent to Telegram.

The settings open a page. The user types their Telegram handle, says what
happened, and sees the words. Send delivers the handle, the words and a
short log to one chat, with the bot token already on the device (the line
TELEGRAM_BOT_TOKEN in .env). The puck only sends. It does not listen, so
the bot on the RTX keeps that token.

    listens: "report.send"   text, handle   the words, and who to find in Telegram
    emits:   "report.sent"                   the chat has them
             "report.saved"                  it could not be sent; it is on disk,
                                             and the next one that can be sent takes it

Besides reports the chat gets one other thing: a line when the device
has put a new pack in place and started from it (device/update.py). A
start is not said, and neither is a deploy from a developer's machine.

Every message begins with which device it is from, by the name the device
has on the network ("Report from aura-k7m2"): the boards' hostnames are all
"ubuntu".

A report that cannot be sent is kept in data/reports/ until one can, and
so is that line. What was said in the house (the lines the diagnostic log
marks HEARD and SAID, and the transcripts the listener prints) is not in
the log that is sent.
The token is never printed.
"""

from __future__ import annotations

import json
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from core.bus import bus
from core.config import DATA_DIR, WORKSPACE_ROOT
from device.local_name import own_name

# The feedback group. The number in the Telegram Web address is this without
# the -100 prefix a supergroup has.
CHAT_ID = "-1005858985522"
ENV_FILE = WORKSPACE_ROOT / ".env"
QUEUE = DATA_DIR / "reports"
TOKEN_NAME = "TELEGRAM_BOT_TOKEN"
PLACEHOLDER = "your_telegram_bot_token"
LOG_LINES = 200
# Lines that are what someone said, or what Aura said back.
_NOT_IN_THE_LOG = ("HEARD:", "SAID", "[mic]", "Ignoring transcript", "Woken by:")


def token_in(path: Path) -> str:
    """The bot token written in `path`, or "" when the line is missing or
    still the placeholder. The value is never printed."""
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip()
        if line.startswith(TOKEN_NAME + "="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value and value != PLACEHOLDER:
                return value
    return ""


def without_what_was_said(log: str) -> str:
    """`log` with the lines that quote anyone, and only the last stretch of what remains."""
    kept = [line for line in log.splitlines() if not any(mark in line for mark in _NOT_IN_THE_LOG)]
    return "\n".join(kept[-LOG_LINES:])


def recent_log() -> str:
    """The app's recent log from the board's journal, or "" when there is none."""
    try:
        out = subprocess.run(
            ["journalctl", "-u", "aura4.service", "-n", str(LOG_LINES), "--no-pager", "-o", "cat"],
            capture_output=True, text=True, timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if out.returncode != 0:
        return ""
    return without_what_was_said(out.stdout)


INSTALLED = "A new pack was installed, and the device has started from it."


def _message(hostname: str, text: str, stamp: str, attached: bool, handle: str = "", report: bool = True) -> str:
    """What the chat is sent. A report says whether its log came with it; a
    line of the device's own (`report` False) has no log to speak of."""
    lines = [f"Report from {hostname}" if report else f"From {hostname}"]
    if stamp:
        lines.append(stamp.splitlines()[0][:200])
    if handle:
        lines.append(handle if handle.startswith("@") else f"@{handle}")
    lines += ["", text.strip()[:3500]]
    if report:
        lines += ["", "The recent log is attached." if attached else "The recent log could not be read."]
    return "\n".join(lines)[:4096]


def signs_as() -> str:
    """Which device a message is from: its name on the network, without the
    ".local" ("aura-k7m2"; device/local_name.py), which no other device has.
    The hostname is "ubuntu" on every board; it is said only on a machine
    that has no id to make a name from."""
    return own_name().removesuffix(".local") or socket.gethostname()


def _post(url: str, fields: dict, filename: str = "", file_bytes: bytes = b"") -> dict:
    """POST `fields` to the Bot API. With `filename`, the body is a file upload."""
    if filename:
        boundary = uuid.uuid4().hex
        body = b""
        for name, value in fields.items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        body += (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{filename}\"\r\n"
            f"Content-Type: text/plain\r\n\r\n"
        ).encode() + file_bytes + f"\r\n--{boundary}--\r\n".encode()
        request = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        request = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode())
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode())


def deliver(text: str, log: str, token: str, chat_id: str = CHAT_ID, post=_post,
            hostname: str = "", stamp: str = "", handle: str = "", report: bool = True) -> bool:
    """Send `text` to `chat_id`, and `log` after it as a file. False when
    the message does not go: the caller keeps the report and tries again."""
    host = hostname or signs_as()
    note = _message(host, text, stamp, bool(log.strip()), handle, report)
    api = f"https://api.telegram.org/bot{token}"
    try:
        sent = post(f"{api}/sendMessage", {"chat_id": chat_id, "text": note})
        if not sent.get("ok", True):
            return False
    except (OSError, urllib.error.URLError, ValueError, KeyError):
        return False
    if log.strip():
        try:
            post(f"{api}/sendDocument", {"chat_id": chat_id, "caption": host}, "log.txt", log.encode())
        except (OSError, urllib.error.URLError, ValueError, KeyError):
            pass
    return True


class Reporter:
    """Sends reports to the one chat, and anything kept from a time the network was down."""

    def __init__(self, token: str = "", chat_id: str = "", queue: Path = QUEUE, post=_post) -> None:
        self._token = token
        self._chat_id = chat_id
        self._queue = queue
        self._post = post
        self._lock = threading.Lock()
        bus.on("report.send", self._on_send)

    def close(self) -> None:
        bus.off("report.send", self._on_send)

    def token(self) -> str:
        return self._token or token_in(ENV_FILE)

    def chat(self) -> str:
        return self._chat_id or CHAT_ID

    def start(self, installed: bool = False) -> None:
        """Send what was kept. With `installed`, this start is the first
        from a new pack, and the chat is told so; no other start is said."""
        threading.Thread(target=self._start, args=(installed,), daemon=True, name="report").start()

    def _start(self, installed: bool = False) -> None:
        if installed:
            self._keep(INSTALLED, "", _stamp(), "", report=False)      # sent with what was kept, or at a later start
        if not self.token():
            print("[report] No telegram token in .env — reports will be kept until there is one")
            return
        self._flush()

    def _on_send(self, text: str = "", handle: str = "", **_kw) -> None:
        words = (text or "").strip()
        if not words:
            return
        threading.Thread(target=self._send, args=(words, handle.strip()), daemon=True, name="report-send").start()

    def _send(self, words: str, handle: str) -> None:
        log = recent_log()
        stamp = _stamp()
        if self.token() and deliver(words, log, self.token(), chat_id=self.chat(), post=self._post,
                                    stamp=stamp, handle=handle):
            print(f"[report] Sent ({len(words)} characters)")
            bus.emit("report.sent")
            self._flush()
            return
        self._keep(words, log, stamp, handle)
        print("[report] Kept — it will be sent when it can be")
        bus.emit("report.saved")

    def _keep(self, words: str, log: str, stamp: str, handle: str, report: bool = True) -> None:
        self._queue.mkdir(parents=True, exist_ok=True)
        path = self._queue / f"{time.time():.0f}-{uuid.uuid4().hex[:8]}.json"
        path.write_text(json.dumps({"text": words, "log": log, "stamp": stamp, "handle": handle, "report": report}))

    def _flush(self) -> None:
        """Send what was kept, oldest first. One that fails stays, and so does everything after it."""
        with self._lock:
            if not self._queue.is_dir() or not self.token():
                return
            for path in sorted(self._queue.glob("*.json")):
                try:
                    kept = json.loads(path.read_text())
                except (OSError, ValueError):
                    continue
                if not deliver(kept.get("text", ""), kept.get("log", ""), self.token(),
                               chat_id=self.chat(), post=self._post, stamp=kept.get("stamp", ""),
                               handle=kept.get("handle", ""), report=kept.get("report", True)):
                    return
                path.unlink(missing_ok=True)
                print("[report] Sent one that had been kept")


def _stamp() -> str:
    try:
        return (WORKSPACE_ROOT / ".deploy_stamp").read_text()
    except OSError:
        return ""
