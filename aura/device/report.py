"""A report of something wrong, spoken on the device and sent to Telegram.

The household first adds a reports bot to a group of their own. The
settings show a QR code; the phone scans it and Telegram asks which group
the bot should join. Telegram then tells the bot that group's id. The puck
is the program listening for that, for as long as the QR is on the screen,
and it writes the id down. The user says what happened, sees the words, and
sends them with a short log into that group.

The bot is not the one the RTX already listens with. Its token is one line
in data/report_bot.token. A second listen on the RTX's bot gets nothing
back, so this one is a bot nothing else polls. The id is one line in
data/report_chat. The token is never printed.

    listens: "report.link"             the page is open: show the QR, or the
                                       group is already known
             "report.cancel"           the page was closed before it was sent
             "report.send"   text      the words to send, with the recent log
    emits:   "report.qr"     path      the QR code to show
             "report.linked"           the group is known; the page can listen
             "report.unset"            there is no reports bot on this device
             "report.failed"           Telegram did not answer, or the bot is
                                       already being listened to
             "report.sent"             the group has the report
             "report.saved"            it could not be sent; it is on disk,
                                       and the next one that can be sent takes it

A report that cannot be sent is kept in data/reports/ until one can. What
was said in the house (the lines the diagnostic log marks HEARD and SAID,
and the transcripts the listener prints) is not in the log that is sent.
"""

from __future__ import annotations

import json
import secrets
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
from device.qr import write_qr

# The chat the boot diagnostic on puck-native sent to. A note that the device
# is up still goes there, on the bot token in .env. A report does not.
CHAT_ID = "5460850697"
ENV_FILE = WORKSPACE_ROOT / ".env"
TOKEN_FILE = DATA_DIR / "report_bot.token"
CHAT_FILE = DATA_DIR / "report_chat"
QUEUE = DATA_DIR / "reports"
TOKEN_NAME = "TELEGRAM_BOT_TOKEN"
PLACEHOLDER = "your_telegram_bot_token"
LOG_LINES = 200
# How long one look at Telegram waits. An add is seen at once; leaving the
# page is noticed when the look ends.
POLL_S = 3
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


def report_token(path: Path) -> str:
    """The reports bot's token, one line in `path`, or "" when it is missing
    or still the placeholder. The value is never printed."""
    try:
        value = path.read_text().strip().splitlines()[0].strip().strip('"').strip("'")
    except (OSError, IndexError):
        return ""
    if value and value != PLACEHOLDER and ":" in value:
        return value
    return ""


def chat_in(path: Path) -> str:
    """The group id written in `path`, or "" when the line is missing or not one."""
    try:
        value = path.read_text().strip()
    except OSError:
        return ""
    number = value[1:] if value.startswith("-") else value
    if number.isdigit() and number:
        return value
    return ""


def startgroup(username: str, code: str) -> str:
    """The link a phone opens to add the bot to a group, carrying `code`."""
    return f"https://t.me/{username}?startgroup={code}"


def group_id(updates: list, code: str) -> str:
    """The id of the group in `updates` that was just given `code`, or ""
    when none of them is that. A private chat is not a group."""
    for update in updates:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") not in ("group", "supergroup"):
            continue
        head, _, tail = (message.get("text") or "").strip().partition(" ")
        if tail == code and (head == "/start" or head.startswith("/start@")):
            chat_id = chat.get("id")
            if isinstance(chat_id, int):
                return str(chat_id)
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


def _message(hostname: str, text: str, stamp: str, attached: bool) -> str:
    lines = [f"Report from {hostname}"]
    if stamp:
        lines.append(stamp.splitlines()[0][:200])
    lines += ["", text.strip()[:3500], "", "The recent log is attached." if attached else "The recent log could not be read."]
    return "\n".join(lines)[:4096]


def ask(token: str, method: str, fields: dict = None, timeout: int = 30) -> dict:
    """One call to the Bot API. The token is in the address and is never printed."""
    query = urllib.parse.urlencode(fields or {})
    url = f"https://api.telegram.org/bot{token}/{method}"
    if query:
        url += "?" + query
    with urllib.request.urlopen(url, timeout=timeout) as response:
        body = json.loads(response.read().decode())
    if not body.get("ok"):
        raise ValueError(method)
    return body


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
            hostname: str = "", stamp: str = "") -> bool:
    """Send `text` to `chat_id`, and `log` after it as a file. False when
    either send fails: the caller keeps the report and tries again."""
    host = hostname or socket.gethostname()
    note = _message(host, text, stamp, bool(log.strip()))
    api = f"https://api.telegram.org/bot{token}"
    try:
        sent = post(f"{api}/sendMessage", {"chat_id": chat_id, "text": note})
        if not sent.get("ok", True):
            return False
    except (OSError, urllib.error.URLError, ValueError, KeyError):
        return False
    # The words are the report. The log is sent with them when it can be;
    # a log that does not go still leaves the words delivered.
    if log.strip():
        try:
            post(f"{api}/sendDocument", {"chat_id": chat_id, "caption": host}, "log.txt", log.encode())
        except (OSError, urllib.error.URLError, ValueError, KeyError):
            pass
    return True


class Reporter:
    """Sends reports to the household's group, and learns that group from the QR."""

    def __init__(self, token: str = "", chat_id: str = "", queue: Path = QUEUE, post=_post,
                 token_file: Path = TOKEN_FILE, chat_file: Path = CHAT_FILE, ask=ask) -> None:
        self._token = token
        self._chat_id = chat_id
        self._queue = queue
        self._post = post
        self._token_file = token_file
        self._chat_file = chat_file
        self._ask = ask
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()
        self._listen = 0            # the QR that is being waited on; a newer one retires it
        bus.on("report.send", self._on_send)
        bus.on("report.link", self._on_link)
        bus.on("report.cancel", self._on_cancel)

    def close(self) -> None:
        bus.off("report.send", self._on_send)
        bus.off("report.link", self._on_link)
        bus.off("report.cancel", self._on_cancel)

    def token(self) -> str:
        return self._token or report_token(self._token_file)

    def chat(self) -> str:
        return self._chat_id or chat_in(self._chat_file)

    def start(self) -> None:
        """Send what was kept, and say the device is up when the old token is there."""
        threading.Thread(target=self._start, daemon=True, name="report").start()

    def _start(self) -> None:
        if self.token() and self.chat():
            self._flush()
        env = token_in(ENV_FILE)
        if env:
            self._announce(env)
        elif not self.token():
            print("[report] No report bot token in data/report_bot.token — reports will be kept until there is one")

    def _announce(self, token: str) -> None:
        if not deliver("Aura is up.", "", token, post=self._post, stamp=_stamp()):
            print("[report] Could not send the startup note")

    def _on_link(self, **_kw) -> None:
        """The report page opened. The group is already known, or the QR goes up."""
        if self.chat():
            bus.emit("report.linked")
            return
        if not self.token():
            print("[report] No report bot token in data/report_bot.token")
            bus.emit("report.unset")
            return
        self._listen += 1
        threading.Thread(target=self._wait_for_the_group, args=(self._listen,),
                         daemon=True, name="report-link").start()

    def _on_cancel(self, **_kw) -> None:
        """The page was closed. A listen that is in progress stops."""
        self._listen += 1

    def _code(self) -> str:
        return "puck-" + secrets.token_hex(4)

    def _wait_for_the_group(self, generation: int) -> None:
        code = self._code()
        with self._poll_lock:
            if generation != self._listen:
                return
            try:
                me = self._ask(self.token(), "getMe", timeout=20)
                username = me["result"]["username"]
            except (OSError, urllib.error.URLError, ValueError, KeyError):
                self._failed(generation, "The report bot could not be reached")
                return
            url = startgroup(username, code)
            picture = self._queue / f"{code}.png"
            try:
                write_qr(picture, url)
            except OSError:
                self._failed(generation, "The code could not be drawn")
                return
            if generation != self._listen:
                return
            for old in self._queue.glob("puck-*.png"):
                if old != picture:
                    old.unlink(missing_ok=True)
            bus.emit("report.qr", path=str(picture))
            print("[report] Waiting for the group")
            offset = 0
            while generation == self._listen:
                fields = {"timeout": POLL_S, "allowed_updates": '["message"]'}
                if offset:
                    fields["offset"] = offset
                try:
                    body = self._ask(self.token(), "getUpdates", fields, timeout=POLL_S + 10)
                    if generation != self._listen:
                        return
                    updates = body.get("result") or []
                    if updates:
                        offset = max(int(item["update_id"]) for item in updates) + 1
                    found = group_id(updates, code)
                except urllib.error.HTTPError as error:
                    if error.code == 409:
                        self._failed(generation, "The report bot is already being listened to")
                    else:
                        self._failed(generation, "Telegram did not answer")
                    return
                except (OSError, urllib.error.URLError, ValueError, KeyError):
                    self._failed(generation, "Telegram did not answer")
                    return
                if found:
                    self._keep_the_chat(found)
                    print("[report] The group is saved")
                    bus.emit("report.linked")
                    return

    def _failed(self, generation: int, why: str) -> None:
        if generation == self._listen:
            print(f"[report] {why}")
            bus.emit("report.failed", why=why)

    def _keep_the_chat(self, chat_id: str) -> None:
        self._chat_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._chat_file.with_suffix(".tmp")
        temporary.write_text(chat_id + "\n")
        temporary.replace(self._chat_file)
        self._chat_id = chat_id

    def _on_send(self, text: str = "", **_kw) -> None:
        words = (text or "").strip()
        if not words:
            return
        threading.Thread(target=self._send, args=(words,), daemon=True, name="report-send").start()

    def _send(self, words: str) -> None:
        log = recent_log()
        stamp = _stamp()
        if self.token() and self.chat() and deliver(
                words, log, self.token(), chat_id=self.chat(), post=self._post, stamp=stamp):
            print(f"[report] Sent ({len(words)} characters)")
            bus.emit("report.sent")
            self._flush()
            return
        self._keep(words, log, stamp)
        print("[report] Kept — it will be sent when it can be")
        bus.emit("report.saved")

    def _keep(self, words: str, log: str, stamp: str) -> None:
        self._queue.mkdir(parents=True, exist_ok=True)
        path = self._queue / f"{time.time():.0f}-{uuid.uuid4().hex[:8]}.json"
        path.write_text(json.dumps({"text": words, "log": log, "stamp": stamp}))

    def _flush(self) -> None:
        """Send what was kept, oldest first. One that fails stays, and so does everything after it."""
        with self._lock:
            if not self._queue.is_dir() or not self.token() or not self.chat():
                return
            for path in sorted(self._queue.glob("*.json")):
                try:
                    kept = json.loads(path.read_text())
                except (OSError, ValueError):
                    continue
                if not deliver(kept.get("text", ""), kept.get("log", ""), self.token(),
                               chat_id=self.chat(), post=self._post, stamp=kept.get("stamp", "")):
                    return
                path.unlink(missing_ok=True)
                print("[report] Sent one that had been kept")


def _stamp() -> str:
    try:
        return (WORKSPACE_ROOT / ".deploy_stamp").read_text()
    except OSError:
        return ""
