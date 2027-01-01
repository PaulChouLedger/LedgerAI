"""A report of something wrong, spoken on the device and sent to Telegram.

The settings open a page. The user types their Telegram handle, says what
happened, and sees the words. Send delivers the handle, the words and a
short log to one chat, with the bot token already on the device (the line
TELEGRAM_BOT_TOKEN in .env). The puck only sends. It does not listen, so
the bot on the RTX keeps that token.

**Everything is sent twice, by two bots to two chats** (the user, 24
December: "if one bot is lost or down another is there for back up"). The
second bot's token is TELEGRAM_BACKUP_BOT_TOKEN in .env, and it posts to
BACKUP_CHAT_ID. A message kept on disk says which bots still owe it, so a
bot that is down does not hold the other back, and each sends what it owes
oldest first. A bot whose token Telegram refuses (401: revoked; 403: put out
of its chat) owes nothing: what it would have sent is not kept for it.
A report counts as sent ("report.sent") when either bot sent it.

    listens: "report.send"   text, handle, own   the words, who to find in Telegram, and
                                            whether his own goes with it (true only)
             "update.installed"             a pack is proven and stays: the chat is told
    emits:   "report.sent"                   the chat has them
             "report.saved"                  it could not be sent; it is on disk,
                                             and the next one that can be sent takes it

Besides reports the chat gets two other things, both of the pucks' update
(device/update.py): a line when a new pack is proven and stays
("update.installed"), and one when a pack was put back, with why and with
the log of the start that failed. A start is not said, and neither is a
deploy from a developer's machine.

Every message begins with which device it is from, by the name the device
has on the network ("Report from aura-k7m2"): the boards' hostnames are all
"ubuntu". The name the user gave the puck, when there is one, follows in
parentheses ("Report from aura-k7m2 (kitchen)"), as the settings have it when
the message is sent.

A report that cannot be sent is kept in data/reports/ until one can, and
so is that line.

**What was said in the house, what she answered and the names of the
user's documents are not in the log that is sent** (`without_what_was_said`).
The lines that are nothing but what was said are left out; in every other
line of the parts that hear, answer and speak, what the line quotes is
struck out and its length left ("Saying (what was said, 41 signs), begun
0.52 s after it was asked for"); and a document is "a document" where it
was uploaded or removed, and "document 1", "document 2" in the line that
says which passages a question was given. Until 14 December only the first
was done: every sentence she spoke ("[speaker] Saying ..."), every
transcript ("[whisper_engine] '...'") and every file name went to the chat
with a report. The log on the device is as it was.

**Nor is the name of a Wi-Fi network** (the user, 14 December, 23:13:
"network names should be ommited as well"). The Wi-Fi's lines say "network
1", "network 2" where they named one, numbered as they come, so that a
network that was refused and then joined is seen to be the one. What nmcli
wrote of a network that was not joined is kept, without what it quotes,
which is where it names the network ("No network with SSID (a name) found").

**Nor the time zone the board is in**, which says where its user is: the
lines of device/zone.py say "(a zone)" for the zone's name, and keep how
far it is from UTC, which is what a wrong time is found by ("The board's
time zone is (a zone) now, UTC+1; it was (a zone)").

**Every report carries the voice's numbers, in a file of their own, voice.txt**
(the user, 27 December, 03:26: "Things like speech thresholds detected should
be default to further tune voice recognition, mic settings"): the settings in
force (read off the modules the app has loaded), the microphone's tuning at
this start, and the lines of the parts that hear from the last 10,000 lines of
the log, the listener's heartbeat left out: wake word scores and near misses,
the speech detector and the level of each recording, the lock's score and what
it needs, Whisper's confidence and no-speech (its line with what it heard
struck out), the gain beyond full scale, the volume. Nothing of what was said,
and no sound. The 200 lines of the log are those that are not the heartbeat,
which had filled them after a quiet stretch.

**Only when the user turns it on for that report** ("own" true on report.send),
yours.zip goes with it: the log as the board has it, what was said and what she
answered with it, the last 3,000 lines but for the heartbeat and the names of
networks and the zone; his summary reports; the maps of his documents, the
newest first, as far as 20 MB in all. A report kept for later keeps his choice
and the log of that moment; the update's own lines never carry it. What he told
her (data/told/) and the documents themselves are never sent.

**An error's own text is struck out as a quotation is**: a line with no part's
name (but a traceback's line of the app's own code), and the lines of the parts
whose errors may quote what they were given ([ingest], [bus], ...). A path into
data/input/, told/, parsed/, digests/ or reports/ is "(a name)" after the folder.
The token is never printed.
"""

from __future__ import annotations

import json
import re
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

PUCK_NAME_CHARS = 63         # the most a name on the network has
from device.update import PUT_BACK, PutBack, put_back_in

# The feedback group. The number in the Telegram Web address is this without
# the -100 prefix a supergroup has.
CHAT_ID = "-1005858985522"
ENV_FILE = WORKSPACE_ROOT / ".env"
QUEUE = DATA_DIR / "reports"
TOKEN_NAME = "TELEGRAM_BOT_TOKEN"
# The second bot, and the chat it posts to: the same messages, so that one bot lost or down loses nothing.
BACKUP_TOKEN_NAME = "TELEGRAM_BACKUP_BOT_TOKEN"
# The backup chat, Puck_feedback_backup: a basic group, so its id has no -100 (as the Bot API gave it, 24 December).
BACKUP_CHAT_ID = "-5454025458"
BOTS = ("main", "backup")
# What Telegram answers a token that will never send again: revoked (401), or put out of its chat (403).
REFUSED_FOR_GOOD = (401, 403)
PLACEHOLDER = "your_telegram_bot_token"
LOG_LINES = 200
LOG_FROM_LINES = 3000       # how far back the journal is read for the 200 lines that are not the listener's heartbeat
# Lines that are what someone said, or what Aura said back.
_NOT_IN_THE_LOG = ("HEARD:", "SAID", "[mic]", "Ignoring transcript", "Woken by:")
_HEARTBEAT = "[listener] heartbeat"
# Whisper's line of each recording: what it heard, and how sure it was. The numbers go; the words do not.
_MIC_LINE = re.compile(r"^(?P<before>.*?\[mic\] )\"(?P<said>.*)\" (?P<numbers>\(conf=-?[\d.]+, nsp=[\d.]+\))\s*$")
# The same line once it was struck: deliver() strikes again what was struck before, and it must stay.
_MIC_STRUCK = re.compile(r"^.*?\[mic\] \(what was said, \d+ signs\) \(conf=-?[\d.]+, nsp=[\d.]+\)\s*$")

# What a report carries by default for tuning the voice and the microphone (the user, 27 December, 03:26:
# "Things like speech thresholds detected should be default to further tune voice recognition, mic settings").
VOICE_FROM_LINES = 10000    # how far back the journal is read for them: past the heartbeats of a quiet day or two
VOICE_LINES = 400
NEAR_MISS = "[wake_word] Close to the wake phrase"
NEAR_MISSES_MOST = 80       # of the VOICE_LINES: 184 of 400 on the test puck, which kept the recordings out
VOICE_PARTS = ("[wake_word]", "[listener]", "[mic]", "[whisper_engine]", "[lock]", "[volume]", "[alsa_mic]",
               "[boot_mic]", "[enrollment]", "[loudspeaker]", "[chime]")
# The settings in force, read off the modules the app has loaded: nothing is imported for them.
IN_FORCE = {
    "core.config": ("MIC_GAIN", "TTS_VOLUME", "TTS_GAIN", "EMBEDDING_MATCH_THRESHOLD"),
    "speech.wake_word": ("THRESHOLD", "LOG_FROM"),
    "speech.listener": ("MIC_CHANNEL", "VAD_START_THRESH", "VAD_CONFIRM_FRAMES", "VAD_SILENCE_THRESH", "SILENCE_TIMEOUT",
                        "MIN_SPEECH_S", "MIN_RMS_TO_RECORD", "WHISPER_LEVEL", "WHISPER_MAX_NO_SPEECH", "FOLLOW_UP_S",
                        "BARGEIN_VAD_THRESH", "BARGEIN_RMS_MIN", "BARGEIN_RATIO_MIN", "ECHO_HOLDOFF_S"),
    "boot.lock": ("NO_TRY_UNDER_S", "NO_TRY_FAINTER_THAN"),
}
TUNING_UNIT = "xvf3800-tuning.service"

# What the user's own may add, only when he turns it on for that report (the same words: "It should not by
# default, but option to add it should be made available on the form of a toggle for debugging purposes").
OWN_FIELD = "own"
OWN_LOG_LINES = 3000        # the log as it is on the board, but for the listener's heartbeat
OWN_MOST_BYTES = 20_000_000     # of the summaries and the maps, before they are packed: Telegram takes 50 MB a file
OWN_FILE = "yours.zip"
READING_NOTE = "reading_through.json"   # llm/maps.py's note of how far the reading is: no map, and the dashboard has it


def token_in(path: Path, name: str = TOKEN_NAME) -> str:
    """The bot token written in `path` on the line `name`, or "" when the line
    is missing or still the placeholder. The value is never printed."""
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip()
        if line.startswith(name + "="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value and value != PLACEHOLDER:
                return value
    return ""


# The parts that hear, answer and speak. Whatever one of their lines quotes
# is what somebody said, or what she said, which is often what a document says.
QUOTES_WHAT_WAS_SAID = ("[listener]", "[mic]", "[whisper_engine]", "[conversation]", "[llm_client]", "[llm_engine]",
                        "[speaker]", "[boot]", "[lock]", "[household]", "[enrollment]",
                        # Parts whose lines end in an error's own text, which may quote what it was given: a
                        # sentence of a document, or of what was said (27 December).
                        "[bus]", "[ingest]", "[keeps]", "[told]", "[filler]", "[reads]", "[digest]", "[maps]")
_QUOTE_MARKS = "\"'"
# A line of a traceback that names the app's own code, which is sent as it is; any other line with no part's
# name is an error's own text, or something a library wrote, and what it quotes is struck out.
_CODES_LINE = re.compile(r'^\s*File "[^"]+\.py", line \d+')
# A path into what is the user's own on the board, wherever a line has one: what follows it is a name of his.
_HIS_PATH = re.compile(r"(data/(?:input|told|parsed|digests|reports)/)[^'\"\n]*")

# The lines of the upload page that name a document (device/upload.py), and what is left of each.
_UPLOAD_LINES = (
    (re.compile(r"^(.*?\[upload\] ).+ \((\d+) bytes\) → .*$"), r"\1a document (\2 bytes)"),
    (re.compile(r"^(.*?\[upload\] ).+ (was removed, from \S+)$"), r"\1a document \2"),
    (re.compile(r"^(.*?\[upload\] ).+ (was removed at the screen)$"), r"\1a document \2"),
    (re.compile(r"^(.*?\[upload\] ).+ (was not removed at the screen: "
                r"(?:there is no such document|it could not be deleted \([^()]*\)))$"), r"\1a document \2"),
)
# The engine's line that says which passages a question was given (llm/engine.py):
# "[llm_engine] Passages: policy.pdf (page 3, paragraphs 2 to 4) 0.86, notes.txt 0.61 by its words"
# "[llm_engine] Passages: spent.xlsx (paragraphs 1 to 7) 0.62 as the whole of it"
_PASSAGES = "[llm_engine] Passages: "
_PLACE = r"pages? \d+(?: to \d+)?(?:, paragraphs? \d+(?: to \d+)?)?|paragraphs? \d+(?: to \d+)?"
# How a passage came to be given, as the engine says it after the score. The words are the engine's own and
# are sent as they are. A line with a mark that is not among these is not written out at all, so
# tests/aura/test_report.py fails when the engine has one this does not know.
_MARKS = (" by its words", " as its other paragraphs begin", " as the whole of it", " as the rest of it")
_PASSAGE = re.compile(rf"(?P<name>.+?) (?:\((?P<place>{_PLACE})\) )?(?P<score>-?\d\.\d\d)"
                      rf"(?P<mark>{'|'.join(map(re.escape, _MARKS))})?(?:, |$)")
# ... and when it was given none: "none", or "none (the nearest, at 0.52, has none of its words)". Why the
# nearest was not given is in the engine's own words, whichever they are: they are written in the engine and
# have nothing of the user's in them (tests/aura/test_report.py holds it to that), so the engine may say a new
# reason without this file knowing it. A line that names a document cannot be taken for this one: it ends in a
# score or in how the passage was found, and this ends in the bracket.
_NO_PASSAGES = re.compile(r"none(?: \(the nearest, at -?\d\.\d\d, [^()]+\))?")
_AS_THE_CONVERSATION = "; searched for as the conversation, which it says little without"


def _without_the_documents_names(line: str) -> str:
    """`line` with "a document" where it names one of the user's documents."""
    if "[upload] " in line:
        for shape, left in _UPLOAD_LINES:
            if shape.match(line):
                return shape.sub(left, line)
        return line
    before, mark, found = line.partition(_PASSAGES)
    if not mark:
        return line
    after = ""
    if found.endswith(_AS_THE_CONVERSATION):
        found, after = found[:-len(_AS_THE_CONVERSATION)], _AS_THE_CONVERSATION
    if _NO_PASSAGES.fullmatch(found):
        return line
    # Each document is numbered as it first comes, so that two passages of one are still seen to be of one.
    numbers: dict[str, int] = {}
    said, at = [], 0
    while at < len(found):
        passage = _PASSAGE.match(found, at)
        if passage is None:
            return f"{before}{mark}(not written out: its documents' names could not be told from the rest)"
        number = numbers.setdefault(passage["name"], len(numbers) + 1)
        place = f"({passage['place']}) " if passage["place"] else ""
        said.append(f"document {number} {place}{passage['score']}{passage['mark'] or ''}")
        at = passage.end()
    return before + mark + ", ".join(said) + after


def _without_what_it_quotes(line: str) -> str:
    """`line` with what it quotes struck out, when it is a line of a part
    that hears, answers or speaks. From the first quotation mark of the
    line to its last, of either kind: what was said may have marks of its
    own in it, and a line that loses more than it had to has lost nothing
    that was anybody's."""
    if not any(part in line for part in QUOTES_WHAT_WAS_SAID):
        return line
    return _struck(line)


def _struck(line: str) -> str:
    """`line` from its first quotation mark to its last struck out, and their length left."""
    marks = [at for at, sign in enumerate(line) if sign in _QUOTE_MARKS]
    if len(marks) < 2:
        return line
    first, last = marks[0], marks[-1]
    return f"{line[:first]}(what was said, {last - first - 1} signs){line[last + 1:]}"


# The Wi-Fi's lines that name a network (device/wifi.py): "[wifi] Joined NAME", "[wifi] Forgot NAME", and
# "[wifi] Could not join NAME: WHY", "[wifi] Could not forget NAME: WHY", where WHY is what nmcli wrote or
# what wifi.py says in its place. A name can have anything in it, a colon and a quotation mark too.
_WIFI = "[wifi] "
_NAMED_ALONE = ("Joined ", "Forgot ")
_NAMED_WITH_WHY = ("Could not join ", "Could not forget ")
# How a WHY begins: nmcli's own words, and wifi.py's.
_WHY_BEGINS = ("Error", "Warning", "the Wi-Fi is not on it, and nmcli wrote: ", "the Wi-Fi is on no network",
               "there is no nmcli here", "nmcli had not finished after ", "[Errno ")
_A_NETWORK = "a network"
_STRUCK_NETWORK = re.compile(r"network \d+")
_WHY_NOT_WRITTEN = "(why is not written out: the name could not be told from it)"
_A_NAME = "(a name)"


def _without_quotes(text: str) -> str:
    """`text` with "(a name)" from its first quotation mark to its last: nmcli quotes the network it speaks of."""
    marks = [at for at, sign in enumerate(text) if sign in _QUOTE_MARKS]
    return text if len(marks) < 2 else text[:marks[0]] + _A_NAME + text[marks[-1] + 1:]


def _network(name: str, numbers: dict) -> str:
    """What stands for the network `name`: "network 1" for the first of a log, "network 2" for the next.
    One that is struck out already stays as it is: a log is sent through here twice (a report that was kept)."""
    if name == _A_NETWORK or _STRUCK_NETWORK.fullmatch(name):
        return name
    return f"network {numbers.setdefault(name, len(numbers) + 1)}"


def _without_the_networks_name(line: str, numbers: dict) -> str:
    """`line` without the name of a Wi-Fi network, when it is one of the Wi-Fi's lines that have one."""
    before, mark, said = line.partition(_WIFI)
    if not mark:
        return line
    for begins in _NAMED_ALONE:
        if said.startswith(begins):
            return before + mark + begins + _network(said[len(begins):], numbers)
    for begins in _NAMED_WITH_WHY:
        if not said.startswith(begins):
            continue
        rest = said[len(begins):]
        # The name ends where the why begins: at the last place that reads so. What is between the first
        # quotation mark and the last is nmcli quoting the name, or the name itself: the why does not begin there.
        marks = [at for at, sign in enumerate(rest) if sign in _QUOTE_MARKS]
        quoted = range(marks[0], marks[-1] + 1) if len(marks) > 1 else range(0)
        ends = [at for at in range(len(rest)) if at not in quoted
                and any(rest.startswith(": " + why, at) for why in _WHY_BEGINS)]
        if not ends:
            return f"{before}{mark}{begins}{_A_NETWORK} {_WHY_NOT_WRITTEN}"
        return f"{before}{mark}{begins}{_network(rest[:ends[-1]], numbers)}: {_without_quotes(rest[ends[-1] + 2:])}"
    return line


# The lines of the time zone (device/zone.py) name the zone the board is in or was asked to be in, as tzdata
# names it: "Europe/Berlin", "America/Argentina/Buenos_Aires". What timedatectl wrote of one that was not
# set may name it too, in quotation marks or not. "UTC", and how far a zone is from it, name no place.
_ZONE = "[zone] "
_ZONES_NAME = re.compile(r"[\w+\-]+(?:/[\w+\-]+)+")
_A_ZONE = "(a zone)"


def _without_the_zones_name(line: str) -> str:
    """`line` with "(a zone)" for each time zone it names, when it is one of the time zone's lines."""
    before, mark, said = line.partition(_ZONE)
    return before + mark + _ZONES_NAME.sub(_A_ZONE, said) if mark else line


def _whispers_numbers(line: str) -> str:
    """Whisper's line of a recording with what it heard struck out and how sure it was kept: what a voice
    is tuned by (27 December). "" for any other line of [mic], which goes as it did: not at all."""
    if _MIC_STRUCK.match(line):
        return line
    said = _MIC_LINE.match(line)
    return f"{said['before']}(what was said, {len(said['said'])} signs) {said['numbers']}" if said else ""


def without_what_was_said(log: str, last: int = LOG_LINES) -> str:
    """`log` as it may leave the device: without the lines that are what
    anyone said, without what the other lines quote, without the names of
    the user's documents, of the Wi-Fi's networks and of the time zone
    the board is in, and only the last `last` lines of what remains."""
    kept, networks, nmcli_goes_on = [], {}, False
    for line in log.splitlines():
        if "[mic]" in line:
            line = _whispers_numbers(line)
            if line:
                kept.append(line)
            continue
        if any(mark in line for mark in _NOT_IN_THE_LOG):
            continue
        if _WIFI in line:
            nmcli_goes_on = True
            line = _without_the_networks_name(line, networks)
        elif _ZONE in line:
            nmcli_goes_on = False
            line = _without_the_zones_name(line)
        elif nmcli_goes_on and not line.lstrip().startswith("["):
            line = _without_quotes(line)        # what nmcli wrote had more than one line: the others are its too
        else:
            nmcli_goes_on = False
            if not line.lstrip().startswith("[") and not _CODES_LINE.match(line):
                line = _struck(line)            # an error's own text, or a library's
        line = _HIS_PATH.sub(r"\1(a name)", _without_what_it_quotes(_without_the_documents_names(line)))
        kept.append(line)
    return "\n".join(kept[-last:])


def _without_the_places(log: str) -> str:
    """`log` with nothing struck out but the names of the Wi-Fi's networks and of the time zone: the log of a
    report that carries the user's own, at his word."""
    kept, networks, nmcli_goes_on = [], {}, False
    for line in log.splitlines():
        if _WIFI in line:
            nmcli_goes_on = True
            line = _without_the_networks_name(line, networks)
        elif _ZONE in line:
            nmcli_goes_on = False
            line = _without_the_zones_name(line)
        elif nmcli_goes_on and not line.lstrip().startswith("["):
            line = _without_quotes(line)
        else:
            nmcli_goes_on = False
        kept.append(line)
    return "\n".join(kept)


def _without_heartbeats(log: str) -> str:
    """`log` with the listener's heartbeat once, its last: every 30 s, it filled the 200 lines of a
    report sent after a quiet stretch, back an hour and a half (the lead, 27 December, 03:27)."""
    lines = log.splitlines()
    last = max((n for n, line in enumerate(lines) if _HEARTBEAT in line), default=-1)
    return "\n".join(line for n, line in enumerate(lines) if _HEARTBEAT not in line or n == last)


def _journal(unit: str, lines: int, this_start: bool = False) -> str:
    """The last `lines` of `unit`'s journal as they were written, or "" when there is none."""
    try:
        out = subprocess.run(["journalctl", "-u", unit, "-n", str(lines), "--no-pager", "-o", "cat"]
                             + (["-b"] if this_start else []), capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout if out.returncode == 0 else ""


def in_force(modules: dict | None = None) -> str:
    """The settings the voice and the microphone are held to now, one a line, read off the modules the app
    has loaded (none is imported here), and the user's volume."""
    import sys
    modules = sys.modules if modules is None else modules
    lines = []
    for name, settings in IN_FORCE.items():
        module = modules.get(name)
        for setting in settings:
            value = getattr(module, setting, None) if module is not None else None
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                lines.append(f"{name}.{setting} = {value}")
    state = modules.get("core.state")
    volume = getattr(getattr(state, "state", None), "volume", None)
    if isinstance(volume, int):
        lines.append(f"volume = {volume}")
    return "\n".join(lines)


def _near_misses_held(lines: str) -> str:
    """The last VOICE_LINES of `lines` as they may leave, of which no more than NEAR_MISSES_MOST are the wake
    word's near misses (its latest), so that the recordings reach further back."""
    kept, misses = [], 0
    for line in reversed(without_what_was_said(lines, last=10 ** 6).splitlines()):
        if NEAR_MISS in line:
            misses += 1
            if misses > NEAR_MISSES_MOST:
                continue
        kept.append(line)
        if len(kept) == VOICE_LINES:
            break
    return "\n".join(reversed(kept))


def voice_numbers(log: str, settings: str = "", tuning: str = "") -> str:
    """What a report carries by default to tune the voice and the microphone by: the settings in force, the
    microphone's tuning at this start, and the lines of the parts that hear, with nothing of what was said."""
    lines = [line for line in _without_heartbeats(log).splitlines()
             if any(part in line for part in VOICE_PARTS) and _HEARTBEAT not in line]
    heard = _near_misses_held("\n".join(lines))
    parts = [("The settings in force", settings),
             (f"The microphone's tuning at this start ({TUNING_UNIT})", without_what_was_said(tuning, last=80)),
             (f"What the parts that hear wrote, the last {VOICE_LINES} lines at most", heard)]
    return "\n\n".join(f"== {title}\n{said.strip() or '(nothing)'}" for title, said in parts)


def recent_voice() -> str:
    return voice_numbers(_journal("aura4.service", VOICE_FROM_LINES), in_force(), _journal(TUNING_UNIT, 80, this_start=True))


def own_log() -> str:
    """The app's log as the board has it, what was said and what she answered with it, but for the
    listener's heartbeat and the names of networks and the zone: only at the user's word."""
    lines = _without_heartbeats(_journal("aura4.service", OWN_LOG_LINES * 2)).splitlines()
    return "\n".join(lines[-OWN_LOG_LINES:])


def own_archive(log: str, data_dir: Path | None = None) -> bytes:
    """The user's own, packed: the log of `log`, his summary reports, and the maps of his documents, the
    newest first as far as OWN_MOST_BYTES. Read when it is sent, so a report kept for later has them as
    they are then; its log is the one of when he sent it."""
    import io
    import zipfile
    data_dir = Path(DATA_DIR if data_dir is None else data_dir)
    newest_first = lambda paths: sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True)
    files = newest_first((data_dir / "digests").glob("*/digest.json"))      # llm/digest.py: digests/<id>/digest.json
    files += newest_first(path for path in (data_dir / "embeddings" / "maps").glob("*.json")
                          if path.name != READING_NOTE)
    packed, used = io.BytesIO(), len(log.encode())
    # A zip holds no time before 1980, and a board whose clock the network has not set yet may be in 1970.
    now = zipfile.ZipInfo("conversation.log", max(time.localtime()[:6], (1980, 1, 1, 0, 0, 0)))
    now.compress_type = zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
        archive.writestr(now, _without_the_places(log))
        for path in files:
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if used + size > OWN_MOST_BYTES:
                continue
            archive.write(path, path.relative_to(data_dir).as_posix())
            used += size
    return packed.getvalue()


def recent_log() -> str:
    """The app's recent log from the board's journal, the heartbeat once, or "" when there is none."""
    return without_what_was_said(_without_heartbeats(_journal("aura4.service", LOG_FROM_LINES)))


INSTALLED = "A new pack was installed, and the device has started from it."
# The guard's line in the unit's log when it puts a pack back (setup/update_guard.sh).
PUT_BACK_LINE = "[update] The pack "
PUT_BACK_LINE_HAS = " is put back: "
LOG_BEFORE_LINES = 1500     # how far back the unit's log is read for that line


def put_back_says(back: PutBack) -> str:
    """What the chat is told of a pack that was put back."""
    return (f"The pack {back.commit[:8] or '(no commit)'} was put back: {back.why}. "
            f"{back.runs[:8] or 'The tree before'} runs again. ({back.when})")


def log_of_the_start_that_failed(log: str) -> str:
    """The stretch of the unit's log before the guard's last line that a
    pack is put back, without what was said. "" when the line is not there."""
    lines = log.splitlines()
    at = max((number for number, line in enumerate(lines)
              if PUT_BACK_LINE in line and PUT_BACK_LINE_HAS in line), default=-1)
    return without_what_was_said("\n".join(lines[:at + 1])) if at >= 0 else ""


def log_before_the_pack_was_put_back() -> str:
    try:
        out = subprocess.run(
            ["journalctl", "-u", "aura4.service", "-n", str(LOG_BEFORE_LINES), "--no-pager", "-o", "cat"],
            capture_output=True, text=True, timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return log_of_the_start_that_failed(out.stdout) if out.returncode == 0 else ""


def _message(hostname: str, text: str, stamp: str, attached: bool, handle: str = "", report: bool = True,
             own: bool = False) -> str:
    """What the chat is sent. A report says whether its log came with it, and whether the user's own did;
    a line of the device's own (`report` False) has no log to speak of."""
    lines = [f"Report from {hostname}" if report else f"From {hostname}"]
    if stamp:
        lines.append(stamp.splitlines()[0][:200])
    if handle:
        lines.append(handle if handle.startswith("@") else f"@{handle}")
    lines += ["", text.strip()[:3500]]
    if report:
        lines += ["", "The recent log is attached." if attached else "The recent log could not be read."]
        if own:
            lines.append(f"At the user's word, his conversations, summary reports and maps are attached ({OWN_FILE}).")
    return "\n".join(lines)[:4096]


def puck_name() -> str:
    """The name the user gave the puck (puck_name in the app's settings), or "" when none is set."""
    try:
        from core.state import state
        name = state.puck_name
    except Exception:           # settings that cannot be read leave the board's name alone
        return ""
    return " ".join(name.split())[:PUCK_NAME_CHARS] if isinstance(name, str) else ""


def signs_as() -> str:
    """Which device a message is from: its name on the network, without the
    ".local" ("aura-k7m2"; device/local_name.py), which no other device has,
    and the name the user gave it after, in parentheses ("aura-k7m2 (kitchen)";
    the user, 1 January, 16:02: "Append puck name to board name"). The
    hostname is "ubuntu" on every board; it is said only on a machine that has
    no id to make a name from."""
    board = own_name().removesuffix(".local") or socket.gethostname()
    given = puck_name()
    return f"{board} ({given})" if given else board


def _post(url: str, fields: dict, filename: str = "", file_bytes: bytes = b"") -> dict:
    """POST `fields` to the Bot API. With `filename`, the body is a file upload."""
    if filename:
        boundary = uuid.uuid4().hex
        body = b""
        for name, value in fields.items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        body += (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {'application/zip' if filename.endswith('.zip') else 'text/plain'}\r\n\r\n"
        ).encode() + file_bytes + f"\r\n--{boundary}--\r\n".encode()
        request = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        request = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode())
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode())


def deliver(text: str, log: str, token: str, chat_id: str = CHAT_ID, post=_post,
            hostname: str = "", stamp: str = "", handle: str = "", report: bool = True,
            refused: list | None = None, voice: str = "", own_log: str | None = None,
            data_dir: Path | None = None) -> bool:
    """Send `text` to `chat_id`, and `log` after it as a file, with the voice's numbers as another, and
    the user's own as a third when `own_log` is given (he turned it on). False when the message does not
    go: the caller keeps the report and tries again, unless Telegram refused the token for good, whose
    code is then put in `refused`."""
    host = hostname or signs_as()
    # Whatever the caller made of the log: a report kept by code of before this was written has its log as it came.
    log = without_what_was_said(log)
    voice = without_what_was_said(voice, last=10 ** 6) if voice.strip() else ""
    own = report and own_log is not None
    note = _message(host, text, stamp, bool(log.strip()), handle, report, own)
    api = f"https://api.telegram.org/bot{token}"
    try:
        sent = post(f"{api}/sendMessage", {"chat_id": chat_id, "text": note})
        if not sent.get("ok", True):
            if refused is not None and sent.get("error_code") in REFUSED_FOR_GOOD:
                refused.append(sent["error_code"])
            return False
    except urllib.error.HTTPError as error:         # the Bot API answers a refusal with its status too
        if refused is not None and error.code in REFUSED_FOR_GOOD:
            refused.append(error.code)
        return False
    except (OSError, urllib.error.URLError, ValueError, KeyError):
        return False
    files = [("log.txt", lambda: log.encode() if log.strip() else b""),
             ("voice.txt", lambda: voice.encode()),
             (OWN_FILE, lambda: own_archive(own_log, data_dir) if own else b"")]
    for filename, made in files:
        try:
            body = made()
            if body:
                post(f"{api}/sendDocument", {"chat_id": chat_id, "caption": host}, filename, body)
        except (OSError, urllib.error.URLError, ValueError, KeyError):
            pass
    return True


class Reporter:
    """Sends reports through both bots, and anything kept from a time the network or a bot was down."""

    def __init__(self, token: str = "", chat_id: str = "", queue: Path = QUEUE, post=_post,
                 put_back: Path = PUT_BACK, failed_log=log_before_the_pack_was_put_back,
                 backup_token: str = "", backup_chat_id: str = "", data_dir: Path | None = None) -> None:
        self._data_dir = data_dir
        self._token = token
        self._chat_id = chat_id
        self._backup_token = backup_token
        self._backup_chat_id = backup_chat_id
        # Tokens given are the only ones: .env is read only when none is.
        self._given = bool(token or backup_token)
        self._queue = queue
        self._post = post
        self._put_back = put_back
        self._failed_log = failed_log
        self._lock = threading.Lock()
        bus.on("report.send", self._on_send)
        bus.on("update.installed", self._on_installed)

    def close(self) -> None:
        bus.off("report.send", self._on_send)
        bus.off("update.installed", self._on_installed)

    def token(self) -> str:
        return self._token or ("" if self._given else token_in(ENV_FILE))

    def chat(self) -> str:
        return self._chat_id or CHAT_ID

    def bots(self) -> dict:
        """Each bot that can send, by name: (token, chat)."""
        backup = self._backup_token or ("" if self._given else token_in(ENV_FILE, BACKUP_TOKEN_NAME))
        able = {"main": (self.token(), self.chat()), "backup": (backup, self._backup_chat_id or BACKUP_CHAT_ID)}
        return {name: bot for name, bot in able.items() if all(bot)}

    def _deliver(self, bots: dict, owed: list, kept: dict) -> tuple[list, list]:
        """Send `kept` by each bot of `owed`: which sent it, and which still owe it."""
        sent, still = [], []
        for name in owed:
            refused: list = []
            token, chat = bots[name]
            if deliver(kept.get("text", ""), kept.get("log", ""), token, chat_id=chat, post=self._post,
                       stamp=kept.get("stamp", ""), handle=kept.get("handle", ""), report=kept.get("report", True),
                       refused=refused, voice=kept.get("voice", ""),
                       own_log=kept.get("own_log") if kept.get(OWN_FIELD) else None, data_dir=self._data_dir):
                sent.append(name)
            elif refused:
                print(f"[report] Telegram refuses the {name} bot ({refused[0]}): it is not kept for that bot")
            else:
                still.append(name)
        return sent, still

    def start(self) -> None:
        """Send what was kept, and say of each pack that was put back since
        the chat was last told. No start is said."""
        threading.Thread(target=self._start, daemon=True, name="report").start()

    def _on_installed(self, **_kw) -> None:
        """A new pack is proven and stays (device/update.py)."""
        self._keep(INSTALLED, "", _stamp(), "", report=False)      # sent now, or with what was kept at a later start
        threading.Thread(target=self._flush, daemon=True, name="report-installed").start()

    def _packs_put_back(self) -> None:
        """Keep a line for each pack the guard put back that the chat has
        not been told of. How many were told is kept beside the guard's file."""
        lines = put_back_in(self._put_back)
        told_file = self._put_back.with_name(self._put_back.name + ".told")
        try:
            told = int(told_file.read_text().strip())
        except (OSError, ValueError):
            told = 0
        if len(lines) <= told:
            return
        untold = lines[told:]
        for back in untold:
            # The log in reach is that of the last start that failed.
            self._keep(put_back_says(back), self._failed_log() if back is untold[-1] else "", _stamp(), "", report=False)
        try:
            told_file.write_text(f"{len(lines)}\n")
        except OSError:
            pass

    def _start(self) -> None:
        self._packs_put_back()
        bots = self.bots()
        if not bots:
            print("[report] No telegram token in .env — reports will be kept until there is one")
            return
        if len(bots) < len(BOTS):
            print(f"[report] Only the {next(iter(bots))} bot can send: there is no second one to fall back on")
        self._flush()

    def _on_send(self, text: str = "", handle: str = "", **kw) -> None:
        words = (text or "").strip()
        if not words:
            return
        own = kw.get(OWN_FIELD) is True             # off when it is missing, or anything but true
        threading.Thread(target=self._send, args=(words, handle.strip(), own), daemon=True, name="report-send").start()

    def _send(self, words: str, handle: str, own: bool = False) -> None:
        log = recent_log()
        more = {"voice": recent_voice()}
        if own:
            more.update({OWN_FIELD: True, "own_log": own_log()})
        stamp = _stamp()
        bots = self.bots()
        # Anything kept before goes first, so that each bot sends in order.
        self._flush()
        sent, still = self._deliver(bots, list(bots), {"text": words, "log": log, "stamp": stamp, "handle": handle, **more})
        if sent:
            print(f"[report] Sent ({len(words)} characters) by the {' and the '.join(sent)} bot"
                  + (", with the user's own at his word" if own else ""))
            if still:
                self._keep(words, log, stamp, handle, owed=still, **more)
            bus.emit("report.sent")
            return
        self._keep(words, log, stamp, handle, owed=still or None, **more)
        print("[report] Kept — it will be sent when it can be")
        bus.emit("report.saved")

    def _keep(self, words: str, log: str, stamp: str, handle: str, report: bool = True,
              owed: list | None = None, **more) -> None:
        """Keep a message for the bots of `owed`; None is every bot that can send when it is sent. `more` is
        the voice's numbers, and the user's choice to send his own with the log of that moment: a report
        kept for later keeps them. The device's own lines have neither."""
        self._queue.mkdir(parents=True, exist_ok=True)
        # Oldest first by name, also for two that are kept in the same second.
        path = self._queue / f"{time.time():.6f}-{uuid.uuid4().hex[:8]}.json"
        path.write_text(json.dumps({"text": words, "log": log, "stamp": stamp, "handle": handle, "report": report,
                                    "owed": owed, **(more if report else {})}))

    def _flush(self) -> None:
        """Send what was kept, oldest first, by each bot that owes it. A bot that fails sends nothing more
        this time, so it keeps its order; the other goes on."""
        with self._lock:
            bots = self.bots()
            if not self._queue.is_dir() or not bots:
                return
            stalled: set = set()
            for path in sorted(self._queue.glob("*.json")):
                try:
                    kept = json.loads(path.read_text())
                except (OSError, ValueError):
                    continue
                # Kept before there were two bots, or before any could send: every bot that can send now.
                owed = [name for name in (kept.get("owed") or list(bots)) if name in bots]
                trying = [name for name in owed if name not in stalled]
                if not trying:
                    continue
                sent, still = self._deliver(bots, trying, kept)
                stalled.update(still)
                left = still + [name for name in owed if name not in trying]
                if left:
                    if left != owed:
                        path.write_text(json.dumps({**kept, "owed": left}))
                else:
                    path.unlink(missing_ok=True)
                if sent:
                    print("[report] Sent one that had been kept")


def _stamp() -> str:
    try:
        return (WORKSPACE_ROOT / ".deploy_stamp").read_text()
    except OSError:
        return ""
