"""
device.upload -- the page for sending documents to the puck.

A browser on the same network opens https://<puck>:8080 and drops files. It
has to be let in first, by somebody at the device: the screen's files page
shows a QR code from the start and the six digits once the room has been confirmed there, and a
browser that was let in stays so for a quarter of an hour after the last
thing done on the page, and for two hours at the most
(device/pairing.py says how). Each file is saved to data/input/, where the ingest
service (aura-ingest) picks it up. Under the drop area the page lists every
document on the device and what became of it: being read, ready to be asked
about, or that it cannot be used and why (it needs a password, say). What
became of them is the ingest's to know; the page is given a function that
tells it (llm.library.listing, by aura.py). Each has a control that removes
it, which asks "Remove?" first: the file is deleted from data/input/, and
the ingest forgets what it said within two seconds. "Select" beside the
list's name has several chosen, or all, and removed after one question that
says how many; they are asked of the device one after another, as one is.

Files that are sent are a lot, shown under the drop area until the next is
chosen: one bar for all of it and one for each file. A file's bar is as
long as what has been sent of it, which the browser tells (the request is
made with XMLHttpRequest for that). The lot is over when the device has
read every file, not when it has them, and the page then says so ("All 12
documents are ready"), or which were not taken and why. When the device is
not reached the files that have not gone stay in the lot, to be sent again
at a tap. The names of what a lot has not sent yet are kept in the browser
(localStorage) while it is going, so a page that was closed in the middle
says once, when it is opened again, which were not sent.

**The page asks for her passcode before it shows anything, and opens on the
chat** (the user, 1 January). Until the puck has taken the passcode (POST
/chat/pair) the page is that one field. Then it is three views, Chat, Files
and Reports, and the address says which (nothing after the `#`, or `#chat`,
is the chat). Files and Reports are her documents, which the code on her
screen opens and not her passcode: in a browser that is not let in to them
the two show the room's switch and a field for the six digits in the
documents' place (POST /documents/pair), and nothing is asked of the
documents until then. A puck that has no passcode asks for none: its chat
says where one is set, and the page opens on the files.

"Sign out", at the top, ends both stays: it asks first, says POST /leave
and then POST /chat/leave, and loads the page anew, which asks for her
passcode.

That page asks the device once, as it opens, whether this browser is let in
already (GET /, which sends one that is not back to it), and is the upload
page at once if it is: reached from a link on another site's page it comes
without its cookie, and the device then shows the six boxes to a browser
that has no need of them.

The page and the one that asks for the six digits look as AuraVision's
website does (auravision.co), and as the device's screen does (aura/screen/):
a near-black ground, warm off-white ink, AuraVision's mark and name at the
top, the ember as the one light (the thing to do next, with dark ink), and
the screen's own words for what became of a document. Each is laid out
twice: for a phone, one column; for a computer's window, side by side. The
typefaces and the mark are the screen's own files, which a browser fetches
from the device (/kit/...), and the icons are the screen's, written into
the page.

The device's screen has a files page, which is told the address to open, the
QR code and the digits, and lists the same documents (tell_the_screen). The
address a computer is given has the device's name in it where that is
announced on the network ("aura-k7m2.local:8080"; device/local_name.py), and
the numbers otherwise. The QR code always has the numbers: a phone then
depends on nothing but being on the network.

At the bottom of the page the user can give their name. The documents name
people, so Aura has to know whose "my passport" is; typed here, the name is
spelled the way the documents spell it. It is kept in the app's settings
(core.state, which aura.py gives the page) and the model is told it with
every question (llm.engine). One name, for whoever speaks.

The device also has a password, for a script: a request that carries it
(HTTP Basic, any user name) is let in without the screen. It is made the
first time the app starts and kept in data/upload_password.txt, readable by
the app's account only. It is never in git and never printed in the log.
To read it from the Mac:

    ops/run_remote.sh 'cat data/upload_password.txt'

To choose your own, write it to that file and restart the app. A browser
asks for it at /login.

**While she is locked (boot/lock.py, "lock.state") no phone or computer is
let in**: there is no QR code and no digits though the files page be opened,
the code and the QR code's address are refused with a sentence that says
why, and the screen is told there is nothing to be let in with and no
documents. Somebody who cannot open her can so not have a phone of theirs
let in. A browser that was let in before goes on working: it was let in by
somebody at the open device, and she is locked every time she has slept.
What the screen's pages ask for is not done either while she is locked (a
document removed, every phone forgotten, another name): her own page is
over them then, and this is for a page that is reached all the same.

**A reset forgets every phone and computer, locked or not** ("reset.done",
boot/reset.py): it is asked for by somebody who cannot open her, it says
"files.forget" before it erases, which is not done while she is locked, and
a browser that was still let in would go on listing and sending documents
on a device that has just been erased.

**One browser is let out at its own word** (POST /leave): the device forgets
its token and takes its cookie away, locked or open, and it is let in again
only at the screen. The others stay. The log says that one was let out and
from which address.

**A browser counts once among what is let in.** One that shows a good cookie
is not asked for the code: /pair sends it to the page. One that is let in
again while it has the cookie of a stay before (the QR code scanned a second
time, the code typed on a page that was still open) has that stay ended.
**And an address on the network counts once**: a browser that shows no
cookie (another browser on the same computer, a private window, or the
device asked for by its other name, since a cookie is kept for the name it
came from) is the same computer to whoever counts them, so every earlier
stay of the address it is let in from ends too. A second phone has an
address of its own and is counted beside the first.

**A stay ends by itself** (device/pairing.py: a quarter of an hour after the
last thing done, two hours after it began). What is done is the page being
loaded and everything that changes something (a document sent or removed,
the name). What the page asks by itself is not: how far the documents are
(/documents), the name (/user), and whether it is still let in (/stay),
which it asks every half minute and whenever it is looked at again. When it
is not, the page loads itself anew, so that nothing of the documents is
left in it, and Files and Reports ask for the room and the code. A browser whose
stay is over still shows its cookie, which is worth nothing: it is answered
401 "not let in any more", without the line that would have the browser put
up its own password box, and "/" sends it to /pair.

    /           the page; a browser that has not been let in is sent to /pair
    /pair       asks for the six digits; needs nothing. A browser that is let in is sent to the page
    /p/KEY      what the QR code says: lets the first browser in, once
    /login      the browser's own box for the password
    /upload, /remove, /documents, /user     what the page uses
    /check      which of the files a browser is about to send are here with the same
                content, and whether the rest fit (_Handler._check)
    /upload/kept  how much Aura has of a file whose upload did not end (?sha256=);
                /upload with sha256= and from= sends the rest (_Handler._upload_part)
    /reading/go_on  the reading through that was left until she is asleep begins now
    /chat       the conversation, spoken and typed: GET ?after=AT what changed, POST a typed line (Chat);
                let in by her passcode (POST /chat/pair), not by the code, and locked too
    /chat/pair  her passcode lets this browser in to the chat; /chat/leave ends that
    /leave      ends this browser's stay ("Sign out" on the page)
    /stay       whether the browser that asks is let in, and for how many
                seconds more if nothing is done; needs nothing, and is not
                something done
    /kit/inter.ttf, /kit/michroma.ttf, /kit/orbitron.ttf, /kit/mark.png
                                    the screen's typefaces and AuraVision's mark; need nothing

A request that changes something (a document sent or removed, the user's
name) must come from the page itself: a browser says where each such request comes
from (Origin), and one from another site's page is refused, since that
browser would send this device's cookie with it.

The page is HTTPS only, so the files and whatever lets a browser in are
encrypted on the network. A request without TLS, as a browser sends when the
address is typed without "https://", is answered with the same address with
https and nothing else. The certificate also belongs to
the device: it is made the first time the app starts (data/upload_cert.pem,
with its key in data/upload_key.pem, readable by the app's account only).
One that is there is used as it is, whatever names it has. No authority
signed it, so a browser warns on the first visit. To be sure the browser
reached this device and not another one, compare the SHA-256 fingerprint
the browser shows for the certificate with the one in the log:

    ops/logs.sh unit aura4.service 200 | grep fingerprint

Who is let in is the code shown on the device (the QR code, or the six
digits), or the password for a script. Standard library, and the openssl
program to make the certificate. Runs in a daemon thread.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import shutil
import socket
import socketserver
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, quote, urlsplit

from core.bus import bus
from core.config import DATA_DIR
from device import qr
from device.local_name import LocalName, own_name
from device.pairing import Pairing
from llm import digest

PORT = 8080
INPUT_DIR = DATA_DIR / "input"
PASSWORD_FILE = DATA_DIR / "upload_password.txt"
CERT_FILE = DATA_DIR / "upload_cert.pem"
KEY_FILE = DATA_DIR / "upload_key.pem"
# Where the app of before kept who was let in. Nothing is kept there now, and the file is removed (device/pairing.py).
SESSIONS_FILE = DATA_DIR / "upload_sessions.json"
CERT_DAYS = 3650                # how long a new certificate is valid

# The file types the ingest reads: FILE_TYPES, and the image kinds IMAGE_TYPES, in
# ingest/parse/__init__.py. A test keeps the page, this list and the ingest in step.
# FILE_TYPES stays the kinds that are not pictures. The page shows this list and the size limit below.
ALLOWED_SUFFIXES = {".pdf", ".txt", ".md", ".docx", ".xlsx", ".html", ".htm",
                    ".jpg", ".jpeg", ".png", ".webp"}
# A web page's other ending is taken as .html is, and the page's line of types says "html" for the two.
SAID_AS_ANOTHER = {".htm"}
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_NAME_BYTES = 255            # the file system's limit
MAX_USER_NAME_CHARS = 60
MAX_USER_NAME_BYTES = 1024      # the most that is read of a request that gives the name
MAX_DIGEST_SETTINGS_BYTES = 256     # the most that is read of a request that sets the summary report's hours
# What she wrote of his documents is given only with these: no browser or proxy keeps a copy, and
# none takes it for anything but JSON.
NOT_KEPT = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
MIN_PASSWORD_LENGTH = 8
FAILED_LOGIN_DELAY_S = 1.0      # slows down guessing
REQUEST_TIMEOUT_S = 60          # a stalled connection is dropped after this
COOKIE = "aura"                 # what a browser that was let in keeps its token in
# How long the browser keeps it. Far longer than a stay lasts (device/pairing.py), and on purpose: a cookie
# whose stay is over lets nothing in, and tells the device that this is a browser that was let in once,
# which is told "not let in any more" and never asked for the password.
COOKIE_KEPT_S = 30 * 24 * 3600
KEY_PATH = "/p/"                # the address in the QR code is this and the key
MAX_CODE_BYTES = 256            # the most that is read of a request that gives the code
PLAIN_HEAD_BYTES = 8192         # the most that is read of a request that came without TLS
# What may stand in a request's Host line and in the address it asks for,
# for either to be said back in a "Location".
HOST_GIVEN = re.compile(r"[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?")
PATH_GIVEN = re.compile(r"/[!-~]{0,1024}")
COPY_CHUNK_BYTES = 1024 * 1024
# The room an upload must leave on the disk: an update makes a new environment beside the old one (3.8 GB on
# the Orin NX, 27 December) and may bring models (7 GB there), and the ingest writes what it makes of each
# document. A document that would leave less is refused before its bytes are kept, and so is a drop, asked.
KEEP_FREE_BYTES = 16 * 1024 ** 3
# What a browser may ask at once of which of its files are on Aura already (POST /check).
MAX_CHECK_BYTES = 4 * 1024 * 1024
MAX_CHECK_FILES = 20000
# Uploads from one phone or computer with less than this between them are one drop, and the log has one line
# for it when it is over: a line a file pushed everything else out of what a report sends (27 December).
DROP_ENDS_S = 60.0

# A generated password: four groups of four, without the look-alikes l/1, o/0, i.
PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
PASSWORD_GROUPS = 4
PASSWORD_GROUP_LENGTH = 4

TEMP_PREFIX = ".upload-"        # unfinished uploads, in data/ next to input/
# An upload sent with its SHA-256 is written to a part of this name, which a cut connection leaves, so that it
# goes on from where it stopped. A part is kept a day after it was last written to, and a reset takes it.
PART_PREFIX = TEMP_PREFIX + "part-"
PART_KEPT_S = 24 * 3600
# The conversation as the dashboard's Chat tab is given it (Chat): the turns of this run of the app, in memory
# only, the last CHAT_TURNS_KEPT of them. A typed line is CHAT_LINE_CHARS at the most, and one that nothing
# has been said of for CHAT_WAITS_S is over, as not answered.
CHAT_TURNS_KEPT = 200
CHAT_LINE_CHARS = 2000
CHAT_WAITS_S = 120
CHAT_NOT_ANSWERED = "Aura did not answer."
CHAT_ANSWERING = "She is answering. Send it when she is done."
# The chat is let in by her passcode (boot/passcode.py, set at the puck in the first setup), not by the code on
# the screen: the user, 31 December, 21:59, "Chat will require passcode generated at puck during set up to be
# able to chat". A browser let in so keeps CHAT_COOKIE; its stay lasts CHAT_STAY_IDLE_S after it was last
# used and CHAT_STAY_MOST_S at the most, over the app's restarts (CHAT_STAYS_FILE keeps the tokens' hashes),
# and ends when the passcode is set anew or forgotten.
CHAT_COOKIE = "aura_chat"
# What a browser says of a request its page's script makes (Sec-Fetch-Mode); a page it opens says "navigate".
FETCHED = ("cors", "same-origin", "no-cors")
CHAT_STAY_IDLE_S = 7 * 24 * 3600
CHAT_STAY_MOST_S = 30 * 24 * 3600
CHAT_STAYS_FILE = DATA_DIR / "chat_stays.json"
CHAT_PASSCODE_BYTES = 256
CHAT_NO_PASSCODE = "Aura has no passcode yet. Set one at the puck, on the Security page."
CHAT_WRONG_PASSCODE = "That is not her passcode."
SHA256_GIVEN = re.compile(r"[0-9a-f]{64}")

# How often the page asks what became of the documents while one of them is
# still being read, in milliseconds. The ingest looks every two seconds.
LISTING_EVERY_MS = 2000
# ... and goes on asking this long after what it lists last changed, though nothing is on its way: Aura
# begins to read a long document through some seconds after the ingest has read it (QUIET_BEFORE_S in
# llm/reads.py, and longer while somebody speaks to her), and until then it is listed as ready.
ASKS_ON_MS = 30000
# How often the page asks what has become of the summary reports while they are shown, in milliseconds:
# one is being written, or she is locked or opened meanwhile. A summary takes her a good part of an hour.
DIGESTS_EVERY_MS = 5000
# The Chat tab asks what changed this often while an answer is still to come, and this often while none is
# (a turn spoken at the puck comes in meanwhile).
CHAT_WAITING_EVERY_MS = 500
CHAT_EVERY_MS = 2000
# How often the page asks whether it is still let in, in milliseconds.
STAY_ASKED_EVERY_MS = 30000

# --- How the pages look ------------------------------------------------------
#
# As AuraVision's website does (auravision.co), and so as the device's screen
# (aura/screen/, and AuraKit's Look.qml there): the room at night. A
# near-black ground, warm off-white ink with one tone under it for what is
# said about a thing, dark panels with a fine line round them, and one warm
# light, the ember: the thing to do next is of it, with dark ink. What went
# wrong is in the screen's warm red. AuraVision's mark and name are at the
# top. The name and what a page is are in Michroma, what is tapped and a
# small label in Orbitron, capitals with room between them, and everything
# that is read in Inter. The typefaces, the mark and the icons are the
# screen's own files, so the two cannot drift apart; the colours are written
# here, and tests/aura/test_upload_page.py holds them to the screen's.
#
# Each page is laid out twice. For a phone, which is what the rules say
# first: one column as wide as the screen. For a window 900 px wide and
# more, a computer's: two columns side by side, as wide as the website's.
#
# Nothing is behind a page, nothing on it blurs what is under it and nothing
# moves by itself, so a phone draws it once.

KIT = Path(__file__).resolve().parents[1] / "screen" / "AuraKit"

# The screen's files a page asks the device for. Anybody on the network may
# have them, let in or not: the page that asks for the six digits is drawn
# with them, and they say nothing of this device.
KIT_FILES = {
    "/kit/inter.ttf": (KIT / "fonts" / "InterVariable.ttf", "font/ttf"),
    "/kit/michroma.ttf": (KIT / "fonts" / "Michroma-Regular.ttf", "font/ttf"),
    "/kit/orbitron.ttf": (KIT / "fonts" / "Orbitron.ttf", "font/ttf"),
    "/kit/mark.png": (KIT / "AuraVisionMark.png", "image/png"),
}
KIT_KEPT_S = 7 * 24 * 3600      # how long a browser may keep one without asking again


def _icon(name: str) -> str:
    """One of the screen's icons, as CSS takes a picture that is written out
    in the style sheet. Without its file there is no icon, and the page works."""
    try:
        drawn = " ".join((KIT / "icons" / f"{name}.svg").read_text().split())
    except OSError:
        return 'url("data:image/svg+xml,")'
    return f'url("data:image/svg+xml,{quote(drawn, safe="")}")'


_LOOK_CSS = """\
@font-face {
    font-family: "Inter"; font-weight: 100 900; font-display: swap;
    src: url("/kit/inter.ttf") format("truetype");
  }
  @font-face {
    font-family: "Michroma"; font-weight: 400; font-display: swap;
    src: url("/kit/michroma.ttf") format("truetype");
  }
  @font-face {
    font-family: "Orbitron"; font-weight: 400 900; font-display: swap;
    src: url("/kit/orbitron.ttf") format("truetype");
  }
  :root {
    color-scheme: dark;
    --ground: #08070a;                      /* the room at night */
    --panel: #111017;                       /* a surface on it, */
    --rule: #26232b;                        /* and the line round it and between two rows of it */
    --ink: #ece6de;                         /* what is written */
    --muted: #a79f93;                       /* what is said beside the main thing */
    --ember: #f2a25c;                       /* the one light: the thing to do next, */
    --ember-deep: #c97e3d;                  /* the line round what matters most, */
    --ember-glow: rgba(242,162,92,0.14);    /* and what is held over */
    --on-ember: #171007;                    /* what is written on the ember */
    --warm: #ff8a70;                        /* what went wrong */
    --round: 16px;                          /* how round: a surface that holds things, */
    --control: 12px;                        /* and a thing that is typed in */
    --settles: cubic-bezier(0.22, 1, 0.36, 1);          /* how a thing moves: quickly, and slowly to rest */
    --upload: __ICON_UPLOAD__;
    --file: __ICON_FILE__;
    --file-refused: __ICON_FILE_REFUSED__;
    --trash: __ICON_TRASH__;
    --check: __ICON_CHECK__;
    --back: __ICON_BACK__;
    --lock: __ICON_LOCK__;
    --folder: __ICON_FOLDER__;
    --pencil: __ICON_PENCIL__;
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  html { background: #08070a; }
  body {
    font-family: "Inter", system-ui, sans-serif; font-size: 16px; line-height: 1.5; color: var(--ink);
    min-height: 100vh;
    -webkit-font-smoothing: antialiased; -webkit-tap-highlight-color: transparent;
  }
  /* Type: 12 for a small label, 14 for what is said about a thing and on what is tapped, 16 to read,
     18 and 24 for what a part and the page are (36 in a computer's window), 32 for the digits. */
  .brand {
    display: flex; align-items: center; gap: 12px;
    font-family: "Michroma", "Inter", sans-serif; font-size: 14px; letter-spacing: 0.14em;
  }
  .brand img { display: block; width: 2em; height: 2em; }
  h1, h2 { font-family: "Michroma", "Inter", sans-serif; font-weight: 400; }
  h1 { font-size: 24px; line-height: 1.3; }
  .label, button {
    font-family: "Orbitron", "Inter", sans-serif; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase;
  }
  .label { display: block; font-size: 12px; color: var(--ember); }
  input { font: inherit; color: var(--ink); -webkit-appearance: none; appearance: none; }
  input { background: var(--panel); border: 1px solid var(--rule); border-radius: var(--control); caret-color: var(--ember); outline: none; }
  input:focus { border-color: var(--ember); }
  /* What is tapped is a pill, as the website's: a line round it, or the ember when it is the thing to do next. */
  button {
    font-size: 14px; color: var(--ink); background: none; border: 1px solid var(--rule); border-radius: 999px;
    cursor: pointer; -webkit-appearance: none; appearance: none;
  }
  button:active { opacity: 0.5; }           /* what is held dims, as on the screen */
  button:focus-visible { outline: 2px solid var(--ember); outline-offset: 3px; }
  .lit { color: var(--on-ember); background: var(--ember); border-color: var(--ember); }
  .err { color: var(--warm); }"""

_BRAND_HTML = '<div class="brand"><img src="/kit/mark.png" alt=""><span>AURAVISION</span></div>'
_HEAD_HTML = """\
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#08070a">
<link rel="icon" href="/kit/mark.png">
<title>AuraVision</title>"""


def _drawn(page: str) -> str:
    """A page with the look put in."""
    return (page.replace("__HEAD__", _HEAD_HTML).replace("__LOOK__", _LOOK_CSS).replace("__BRAND__", _BRAND_HTML)
            .replace("__ICON_UPLOAD__", _icon("upload")).replace("__ICON_FILE__", _icon("file-text"))
            .replace("__ICON_FILE_REFUSED__", _icon("file-x")).replace("__ICON_TRASH__", _icon("trash"))
            .replace("__ICON_CHECK__", _icon("check")).replace("__ICON_BACK__", _icon("chevron-left"))
            .replace("__ICON_LOCK__", _icon("lock")).replace("__ICON_FOLDER__", _icon("folder"))
            .replace("__ICON_PENCIL__", _icon("pencil")))


_UPLOAD_HTML = _drawn("""\
<!DOCTYPE html>
<html>
<head>
__HEAD__
<style>
  __LOOK__
  /* Made for a phone first: one column as wide as the screen, controls a
     finger finds, type that is read at arm's length, and nothing that
     shows only under a pointer. (Under 16 px a phone enlarges the page
     when a field is typed in.) Sending comes first, then the documents
     the device has, then the name. */
  [hidden] { display: none !important; }
  .top { padding: 12px 20px; border-bottom: 1px solid var(--rule); }
  .top .line, .top .leaving { max-width: 520px; margin: 0 auto; }  /* in line with what is under it */
  .top .line { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 48px; }
  /* The way out: at the end of the name's line. It asks first, under that line. */
  .top button { padding: 13px 18px; }
  .top .leaving { padding: 12px 0 6px; font-size: 14px; color: var(--muted); }
  .top .leaving footer { display: flex; gap: 8px; margin-top: 10px; }
  .top .leaving span { display: block; margin-top: 8px; }
  .top .leaving span:empty { display: none; }
  .sheet {
    display: grid; grid-template-columns: minmax(0, 1fr); grid-template-areas: "send" "have" "who"; gap: 36px;
    width: 100%; max-width: 560px; margin: 0 auto; padding: 32px 20px 48px;
  }
  .send { grid-area: send; }
  .have { grid-area: have; }
  .who { grid-area: who; }
  .send > p { margin-top: 8px; color: var(--muted); }
  .drop, .documents { background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round); }
  .drop {
    margin-top: 24px; padding: 20px 20px 18px;
    text-align: center; transition: background-color 0.2s var(--settles), border-color 0.2s var(--settles);
    cursor: pointer;
  }
  .drop.over { background: var(--ember-glow); border-color: var(--ember); }
  .drop p { margin-top: 12px; font-size: 14px; color: var(--muted); }
  .choose { display: block; width: 100%; padding: 17px 28px; }
  .choose::before {
    content: ""; display: inline-block; width: 1.3em; height: 1.3em; margin-right: 0.7em;
    vertical-align: -0.28em; background: currentColor;
    -webkit-mask: var(--upload) center / contain no-repeat; mask: var(--upload) center / contain no-repeat;
  }
  /* Dropping is for a computer: said only where there is a pointer to drop with. So is choosing a folder,
     which a phone mostly cannot. */
  .drop .drops { display: none; font-size: 16px; color: var(--ink); }
  .drop .folders { display: none; }
  .choose.folders::before { -webkit-mask-image: var(--folder); mask-image: var(--folder); }
  @media (hover: hover) and (pointer: fine) { .drop .drops { display: block; } .drop .folders { display: inline-block; } .drop .choose { margin: 5px; } }
  .ok { color: var(--ink); }
  /* What was chosen to be sent, under the place it was chosen at: one bar for the lot, which says when
     all of it is done, and one for each file. A bar is as long as the file is on its way to being asked
     about: sent is the first part of that way and read the rest, so a bar is full only when Aura has read
     it (the script's `far`). The lot's is as long as its files are, taken together. Nothing moves but as
     far as that has come. */
  .batch {
    margin-top: 16px; padding: 18px 20px 6px; overflow-wrap: anywhere;
    background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round);
  }
  .batch b { display: block; font-size: 16px; font-weight: 500; line-height: 1.4; white-space: pre-wrap; }
  .bar { position: relative; height: 6px; margin-top: 10px; overflow: hidden; background: var(--rule); border-radius: 3px; }
  .bar i { position: absolute; left: 0; top: 0; bottom: 0; width: 0; background: var(--ember); }
  .batch .notes { margin-top: 12px; font-size: 14px; line-height: 1.4; color: var(--warm); }
  .batch .notes:empty { display: none; }
  .batch .notes p { color: var(--muted); }
  .batch .again { margin-top: 12px; padding: 13px 22px; }
  /* A dropped folder, before it is sent: what will go, and what will not, and which. */
  .batch.plan { padding-bottom: 18px; }
  .batch.plan .notes { color: var(--muted); }
  .batch details { margin-top: 8px; }
  .batch summary { cursor: pointer; color: var(--warm); }
  .batch details ul { margin: 8px 0 0; padding-left: 18px; max-height: 240px; overflow-y: auto; color: var(--muted); }
  .documents .more { display: block; margin: 12px auto; padding: 13px 22px; }
  .each { margin-top: 16px; max-height: 312px; overflow-y: auto; border-top: 1px solid var(--rule); }
  .each:empty { display: none; }
  .each > div { padding: 12px 0; }
  .each > div + div { border-top: 1px solid var(--rule); }
  .each b { font-size: 14px; }
  .each span { display: block; margin-top: 2px; font-size: 14px; line-height: 1.4; color: var(--muted); }
  .each .bar { height: 4px; margin-top: 8px; }
  .each .ready span { color: var(--ink); }
  .each .unusable span, .each .refused span, .each .lost span { color: var(--warm); }
  .each .unusable .bar, .each .refused .bar, .each .lost .bar, .each .waiting .bar { visibility: hidden; }
  /* The documents, as the screen's files page lists them: each its name, and under it what became of it. */
  h2 { font-size: 18px; line-height: 1.3; }
  .head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px; margin-bottom: 14px; }
  .head:has(+ .documents:empty) { display: none; }
  /* Over them, while Aura reads long ones through: that she answers nothing meanwhile, and about when she does. */
  .reads {
    margin-bottom: 14px; padding: 14px 20px; font-size: 14px; line-height: 1.4;
    color: var(--ink); background: var(--ember-glow); border: 1px solid var(--ember); border-radius: var(--round);
  }
  /* Documents she was told to read through later, while she is asleep: how many, and a control that has
     her begin now. And how long what the puck is doing with all of them will still take (`estimate`). */
  .later, .estimate {
    margin-bottom: 14px; padding: 14px 20px; font-size: 14px; line-height: 1.4;
    color: var(--ink); background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round);
  }
  .later p, .estimate p { margin: 0; }
  .estimate p + p { margin-top: 6px; }
  .later button { margin-top: 12px; padding: 13px 22px; }
  .batch .left { margin: 8px 0 0; font-size: 14px; color: var(--muted); }
  .batch.plan .notes .err { color: var(--warm); }
  /* Beside "Files": what chooses several of them, and removes those. It asks first, here. */
  .tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-height: 48px; font-size: 14px; color: var(--muted); }
  /* On a phone what it says has a line to itself, over what is tapped. */
  .tools:has(span) { flex: 1 0 100%; }
  .tools span { flex: 1 0 100%; }
  .tools button { padding: 13px 18px; }
  .tools button:disabled { color: var(--muted); cursor: default; }
  .tools button:disabled:active { opacity: 1; }
  .documents { padding: 4px 0; overflow-wrap: anywhere; }
  .documents:empty { display: none; }
  .documents div { position: relative; padding: 14px 64px; }               /* a long name goes over two lines */
  .documents div::before {
    content: ""; position: absolute; left: 20px; top: 16px; width: 1.75em; height: 1.75em; background: var(--ember);
    -webkit-mask: var(--file) center / contain no-repeat; mask: var(--file) center / contain no-repeat;
  }
  .documents div + div::after {
    content: ""; position: absolute; left: 64px; right: 20px; top: 0; border-top: 1px solid var(--rule);
  }
  .documents b { display: block; font-size: 16px; font-weight: 500; line-height: 1.4; white-space: pre-wrap; }
  .documents span { display: block; margin-top: 2px; font-size: 14px; line-height: 1.4; color: var(--muted); }
  .documents .reading::before { opacity: 0.5; }
  .documents .through span { color: var(--ink); }
  .documents .refused::before {
    background: var(--warm);
    -webkit-mask-image: var(--file-refused); mask-image: var(--file-refused);
  }
  .documents .refused span { color: var(--warm); }
  /* What removes a document: at the end of its row, as large as a finger. It asks first, in the row. */
  .documents .remove { position: absolute; right: 8px; top: 8px; width: 48px; height: 48px; border: 0; }
  .documents .remove::before {
    content: ""; display: block; width: 20px; height: 20px; margin: auto; background: var(--muted);
    -webkit-mask: var(--trash) center / contain no-repeat; mask: var(--trash) center / contain no-repeat;
  }
  .documents .asking span { color: var(--ink); }
  /* While several are chosen a row is tapped anywhere, and has a box in the bin's place: ticked when it is one of them. */
  .documents .pick { cursor: pointer; }
  .documents .box { position: absolute; right: 20px; top: 20px; width: 24px; height: 24px; border: 2px solid var(--muted); border-radius: 6px; }
  .documents .picked .box { background: var(--ember); border-color: var(--ember); }
  .documents .picked .box::before {
    content: ""; display: block; width: 100%; height: 100%; background: var(--on-ember);
    -webkit-mask: var(--check) center / 16px no-repeat; mask: var(--check) center / 16px no-repeat;
  }
  .documents .pick:focus-visible { outline: 2px solid var(--ember); outline-offset: -2px; }
  .documents .err { color: var(--warm); }
  .documents footer { display: flex; gap: 8px; margin-top: 10px; }
  /* As tall as a finger, and both on one line of a phone's row: words on what is tapped are not broken. */
  .documents footer button { padding: 13px 18px; white-space: nowrap; }
  .documents p { padding: 40px 20px; text-align: center; color: var(--muted); }
  .documents footer { flex-wrap: wrap; }
  /* A folder, over the documents: a tap anywhere on its row opens it, and at its end what renames it and
     what removes it. A row that asks something has the whole of its width for the answers. */
  .documents .folder { padding-right: 112px; }
  .documents .folder::before { -webkit-mask-image: var(--folder); mask-image: var(--folder); }
  .documents .folder.asking, .documents .naming { padding-right: 20px; }
  .documents .folder:not(.naming) { cursor: pointer; }
  .documents .folder b:focus-visible { outline: 2px solid var(--ember); outline-offset: 3px; border-radius: 4px; }
  .documents .rename { position: absolute; right: 56px; top: 8px; width: 48px; height: 48px; border: 0; }
  .documents .rename::before {
    content: ""; display: block; width: 20px; height: 20px; margin: auto; background: var(--muted);
    -webkit-mask: var(--pencil) center / contain no-repeat; mask: var(--pencil) center / contain no-repeat;
  }
  .documents .name { display: block; width: 100%; padding: 11px 14px; font-size: 16px; }
  .documents .naming span { margin-top: 8px; }
  /* Where: the folders over the one that is open, each a way back up to it. */
  .path { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; margin-bottom: 10px; font-size: 14px; color: var(--muted); }
  .path button { padding: 13px 18px; }
  .path button:first-child { padding-left: 12px; }
  .path button:first-child::before {
    content: ""; display: inline-block; width: 1.2em; height: 1.2em; margin: 0 0.2em 0 -0.2em; vertical-align: -0.25em; background: currentColor;
    -webkit-mask: var(--back) center / contain no-repeat; mask: var(--back) center / contain no-repeat;
  }
  .who { font-size: 16px; color: var(--muted); }
  .who .label { margin-bottom: 12px; }
  .who p { margin-top: 12px; font-size: 14px; }
  .who .row { display: flex; gap: 8px; }
  .who input { flex: 1; min-width: 0; padding: 14px 18px; font-size: 16px; }
  .who button { padding: 14px 24px; }
  .who span { display: block; margin-top: 8px; min-height: 24px; }
  input[type=file] { display: none; }
  /* Two views of the one page, chosen at the top: the files, and the summary reports Aura writes of them
     (the user, 19 December: "Report would be visible in file upload dashboard so separate view or tab is
     needed"). The one that is shown has the ember under its name. */
  .tabs { display: flex; gap: 28px; max-width: 520px; margin: 6px auto -13px; }
  .tabs button { padding: 14px 2px 12px; color: var(--muted); border: 0; border-bottom: 2px solid transparent; border-radius: 0; }
  .tabs button[aria-selected=true] { color: var(--ink); border-bottom-color: var(--ember); }
  /* Beside "Reports": something there waits for him (she asks whether to write a new one). */
  .tabs i, .digests .new { display: inline-block; width: 8px; height: 8px; margin-left: 8px; vertical-align: 1px; border-radius: 50%; background: var(--ember); }
  .reports { width: 100%; max-width: 560px; margin: 0 auto; padding: 32px 20px 48px; overflow-wrap: anywhere; }
  .reports .about { margin-top: 8px; color: var(--muted); }
  /* She is locked: that, and nothing else. */
  .reports .locked { margin-top: 24px; padding: 40px 20px; text-align: center; color: var(--muted);
    background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round); }
  .reports .locked::before {
    content: ""; display: block; width: 28px; height: 28px; margin: 0 auto 12px; background: var(--muted);
    -webkit-mask: var(--lock) center / contain no-repeat; mask: var(--lock) center / contain no-repeat;
  }
  /* Whether she writes one by herself, and in which hours. */
  .schedule { margin-top: 24px; padding: 0 20px; background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round); }
  .schedule .row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; min-height: 64px; padding: 8px 0; }
  .schedule .row + .row { border-top: 1px solid var(--rule); }
  .schedule .row > span:first-child { flex: 1; }
  .schedule .hours.off { color: var(--muted); }
  .schedule p { padding: 0 0 16px; font-size: 14px; line-height: 1.4; color: var(--muted); }
  .schedule p.err { color: var(--warm); }
  .schedule p:empty { display: none; }
  select {
    font: inherit; color: var(--ink); background: #08070a; border: 1px solid var(--rule); border-radius: var(--control);
    padding: 11px 14px; -webkit-appearance: none; appearance: none; cursor: pointer;
  }
  select:focus-visible { border-color: var(--ember); outline: none; }
  .switch { position: relative; flex: none; width: 58px; height: 34px; background: var(--rule); transition: background-color 0.2s var(--settles), border-color 0.2s var(--settles); }
  .switch::after { content: ""; position: absolute; inset: -8px; }          /* as large as a finger */
  .switch i { position: absolute; left: 3px; top: 3px; width: 26px; height: 26px; border-radius: 50%; background: var(--ink); transition: transform 0.2s var(--settles), background-color 0.2s var(--settles); }
  .switch[aria-checked=true] { background: var(--ember); border-color: var(--ember); }
  .switch[aria-checked=true] i { transform: translateX(24px); background: var(--on-ember); }
  @media (prefers-reduced-motion: reduce) { .switch, .switch i { transition: none; } }
  /* She asks whether a new one is wanted: the documents have changed since the last. */
  .asks { margin-top: 16px; padding: 16px; background: var(--ember-glow); border: 1px solid var(--ember); border-radius: var(--round); }
  .asks footer, .does { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
  /* On a phone her two answers do not fit on one line: each has a line, as wide as the thumb's reach. */
  .asks button { flex: 1 0 auto; padding: 13px 22px; white-space: nowrap; }
  .does button, .reports .tools button { padding: 13px 22px; }
  .reports .head { margin: 36px 0 14px; min-height: 48px; }
  .reports .tools { min-height: 0; }
  .reports .tools span:empty { display: none; }
  /* A row a summary, as a document's: what it is, what is becoming of it, and when. One that is ready is
     opened by a tap anywhere on its row. */
  .digests .bar { height: 4px; margin-top: 8px; padding: 0; }             /* a div of the list, but no row of it */
  .digests .bar::before, .digests .bar::after { content: none; }
  .digests a { color: inherit; text-decoration: none; }
  .digests .new { margin: 0 8px 0 0; }                                  /* before the words, not after */
  .digests a::after { content: ""; position: absolute; inset: 0; }
  .digests a:focus-visible { outline: 2px solid var(--ember); outline-offset: 3px; border-radius: 4px; }
  .digests .ready { cursor: pointer; }
  .digests .ready span:first-of-type { color: var(--ink); }
  .digests .failed::before { background: var(--warm); -webkit-mask-image: var(--file-refused); mask-image: var(--file-refused); }
  .digests .failed span:first-of-type { color: var(--warm); }
  .digests .writing::before, .digests .stopped::before { opacity: 0.5; }
  /* Being written: a circle turns before the words, so that a bar that has not moved for minutes is not
     taken for one that is stuck. Slower, not still, where less movement is asked for. */
  .digests .turns { display: inline-block; width: 14px; height: 14px; margin: 0 8px -2px 0; box-sizing: border-box;
                    border: 2px solid var(--rule); border-top-color: var(--ember); border-radius: 50%; animation: turns 0.9s linear infinite; }
  @keyframes turns { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .digests .turns { animation-duration: 3s; } }
  .digests footer { position: relative; }                                 /* over the link, as the bin is: its answers are tapped */
  /* One of them, to be read: her words, as a page. */
  .back { padding: 13px 20px 13px 14px; }
  .back::before {
    content: ""; display: inline-block; width: 1.2em; height: 1.2em; margin-right: 0.3em; vertical-align: -0.25em; background: currentColor;
    -webkit-mask: var(--back) center / contain no-repeat; mask: var(--back) center / contain no-repeat;
  }
  .summary h1 { margin-top: 24px; }
  .summary h2 { margin-top: 36px; }
  .summary .text p { margin-top: 12px; white-space: pre-wrap; }
  .summary .note { margin-top: 28px; font-size: 14px; line-height: 1.4; color: var(--muted); }
  .summary .note:empty { display: none; }
  .summary .reads { margin: 20px 0 0; }
  .summary details { margin-top: 28px; font-size: 14px; color: var(--muted); }
  .summary summary { padding: 12px 0; cursor: pointer; }
  .summary ul { list-style: none; }
  .summary li { padding: 3px 0; white-space: pre-wrap; }
  .does { margin-top: 32px; align-items: center; }
  .does span { flex: 1 0 100%; font-size: 14px; }
  .does span:empty { display: none; }
  /* The conversation, spoken and typed: his on the right in pale ink, hers on the left on a surface, as the
     puck's face has them. It scrolls in its own box, the newest at the foot, over the line he writes. */
  .chat .turns { display: flex; flex-direction: column; gap: 12px; margin-top: 24px; padding: 16px;
    height: max(260px, calc(100vh - 360px)); height: max(260px, calc(100dvh - 360px)); overflow-y: auto; overscroll-behavior: contain;
    background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round); }
  .chat .turns:empty { display: none; }
  .chat .none { margin-top: 24px; padding: 40px 20px; text-align: center; color: var(--muted);
    background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round); }
  .chat .asked, .chat .answer { max-width: 85%; padding: 10px 16px; border-radius: 20px; white-space: pre-wrap; }
  .chat .asked { align-self: flex-end; color: var(--ground); background: var(--ink); border-bottom-right-radius: 6px; }
  .chat .answer { align-self: flex-start; background: var(--ground); border: 1px solid var(--rule); border-bottom-left-radius: 6px; }
  .chat .answer.refused { color: var(--muted); font-style: italic; }
  .chat .by { align-self: flex-end; margin: -8px 4px 0 0; font-size: 14px; color: var(--muted); }
  /* Her answer is still to come: three dots that rise in turn, slower where less movement is asked for (still,
     they would look like an answer that is stuck), as the circle of a report being written. */
  .chat .dots { display: inline-flex; gap: 5px; padding: 6px 0; }
  .chat .dots i { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); animation: dot 1.2s ease-in-out infinite; }
  .chat .dots i:nth-child(2) { animation-delay: 0.15s; }
  .chat .dots i:nth-child(3) { animation-delay: 0.3s; }
  @keyframes dot { 0%, 60%, 100% { opacity: 0.35; transform: none; } 30% { opacity: 1; transform: translateY(-3px); } }
  @media (prefers-reduced-motion: reduce) { .chat .dots i { animation-duration: 3.6s; } }
  /* Her passcode, which the page asks for before anything else, and the code on her screen, which it asks for when
     her documents are opened: as the panel of the locked summaries, with a field for six digits. */
  .gate .passcode { margin-top: 24px; padding: 40px 20px 32px; text-align: center; color: var(--muted);
    background: var(--panel); border: 1px solid var(--rule); border-radius: var(--round); }
  .gate .passcode::before {
    content: ""; display: block; width: 28px; height: 28px; margin: 0 auto 12px; background: var(--muted);
    -webkit-mask: var(--lock) center / contain no-repeat; mask: var(--lock) center / contain no-repeat;
  }
  .gate .passcode p { max-width: 400px; margin: 0 auto; }
  .gate .passcode .row { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 24px; }
  .gate .passcode input { width: 7.5em; padding: 8px 14px; font-size: 32px; letter-spacing: 0.14em; text-align: center; background: var(--ground); }
  .gate .passcode button { padding: 13px 22px; }
  .gate .passcode button:disabled { opacity: 0.4; cursor: default; }
  .gate .passcode .err { margin-top: 16px; font-size: 14px; color: var(--warm); }
  .gate .passcode .err:empty { display: none; }
  /* The room's word and its switch, over the digits: in one line, the switch as large as the one of the reports. */
  .gate .passcode .room { align-items: center; gap: 14px; color: var(--ink); }
  .gate .passcode .switch { padding: 0; }
  /* Until her passcode is given the page is that and nothing else. */
  body.gated .tabs, body.gated #out, body.gated .leaving { display: none; }
  .chat .say { display: flex; align-items: flex-end; gap: 8px; margin-top: 12px; }
  .chat textarea {
    flex: 1; min-width: 0; max-height: 160px; padding: 13px 18px; resize: none; overflow-y: auto;
    font: inherit; font-size: 16px; color: var(--ink); background: var(--panel); border: 1px solid var(--rule);
    border-radius: var(--control); caret-color: var(--ember); outline: none; -webkit-appearance: none; appearance: none;
  }
  .chat textarea:focus { border-color: var(--ember); }
  .chat .say button { flex: none; padding: 13px 24px; }
  .chat .say button:disabled { opacity: 0.4; cursor: default; }
  .chat > div > .err { margin-top: 8px; font-size: 14px; }
  .chat > div > .err:empty { display: none; }
  /* On paper, or saved as a PDF by the browser: her words in black on white, and nothing that is tapped.
     Paper is not the room at night, so the page's colours are given others here, by their names. */
  @media print {
    :root { color-scheme: light; --ink: black; --muted: dimgray; --panel: white; --rule: silver; --ember: black; --ember-glow: white; }
    html, body { background: white; }
    .top, .does, .back, #files, #summaries, #chat { display: none !important; }
    .reports { max-width: none; padding: 0; }
    .summary summary { list-style: none; }
    .summary summary::-webkit-details-marker { display: none; }
  }
  /* In a computer's window: AuraVision's name across the top, sending on the left with a wide place to
     drop on, and the documents the device has beside it, as wide as the website. */
  @media (min-width: 900px) {
    .top { padding: 16px 40px; }
    .top .line, .top .leaving { max-width: 1120px; }
    .sheet {
      grid-template-columns: minmax(0, 5fr) minmax(0, 6fr); grid-template-rows: auto 1fr;
      grid-template-areas: "send have" "who have"; gap: 48px 64px; align-items: start;
      max-width: 1200px; padding: 64px 40px 80px;
    }
    h1 { font-size: 36px; }
    .send > p { font-size: 18px; }
    .drop { margin-top: 36px; padding: 56px 32px 48px; }
    .choose { display: inline-block; width: auto; }
    .head { margin: 6px 0 16px; }
    .tools:has(span), .tools span { flex: none; }
    .tools span { margin-right: 4px; }
    .documents p { padding: 96px 20px; }
    .tabs { max-width: 1120px; margin-bottom: -17px; }
    .reports { max-width: 800px; padding: 64px 40px 80px; }
    .reports .about, .summary .text p { font-size: 18px; }
    .asks button { flex: none; }
    .chat { padding-bottom: 32px; }
    .chat .turns { height: max(320px, calc(100vh - 410px)); height: max(320px, calc(100dvh - 410px)); }
  }
</style>
</head>
<body>
<header class="top">
<div class="line">__BRAND__<button type="button" id="out">Sign out</button></div>
<div class="leaving" id="leaving" hidden>
  <p>Sign out? This browser then needs Aura's passcode again, and the code on her screen for her documents.</p>
  <footer><button type="button" class="err" id="leave">Sign out</button><button type="button" id="stay">Stay</button></footer>
  <span class="err" id="left"></span>
</div>
<nav class="tabs" role="tablist" aria-label="What is shown">
  <button type="button" role="tab" id="tab-chat" aria-selected="false" aria-controls="chat">Chat</button>
  <button type="button" role="tab" id="tab-files" aria-selected="false" aria-controls="files">Files</button>
  <button type="button" role="tab" id="tab-reports" aria-selected="false" aria-controls="reports">Reports<i id="tab-mark" hidden></i></button>
</nav>
</header>
<main class="reports gate" id="gate" hidden>
<h1>Aura</h1>
<form class="passcode" id="chat-asks">
  <p>Aura's dashboard is opened by her passcode, the one set at her screen.</p>
  <div class="row"><input type="password" id="chat-passcode" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="off" aria-label="Aura's passcode" aria-describedby="chat-asks-said"><button class="lit" id="chat-by">Open</button></div>
  <p class="err" id="chat-asks-said" role="alert"></p>
</form>
</main>
<main class="reports gate" id="code" hidden>
<h1 id="code-of">Files</h1>
<form class="passcode code" id="code-asks">
  <p>Aura's documents are opened at her screen. Open Files there, and type the six digits it shows.</p>
  <div class="row room"><span id="code-room-says">Room is secure</span><button type="button" class="switch" role="switch" id="code-room" aria-checked="false" aria-labelledby="code-room-says"><i></i></button></div>
  <div class="row"><input type="text" id="code-digits" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="one-time-code" aria-label="The six digits on Aura's screen" aria-describedby="code-said"><button class="lit" id="code-by">Connect</button></div>
  <p class="err" id="code-said" role="alert"></p>
</form>
</main>
<main class="sheet" id="files" hidden>
<section class="send">
<h1>Send documents</h1>
<p>Aura reads each one, and can then be asked about it.</p>
<div class="drop" id="drop">
  <button type="button" class="choose lit">Choose files</button>
  <button type="button" class="choose folders" id="choose-folder">Choose a folder</button>
  <p class="drops">or drop files and folders here</p>
  <p>__TYPES_SHOWN__</p>
</div>
<div class="batch plan" id="plan" hidden>
  <b id="plan-says"></b>
  <div class="notes" id="plan-notes"></div>
  <footer class="does"><button type="button" class="lit" id="plan-go">Send</button><button type="button" id="plan-not">Cancel</button></footer>
</div>
<div class="batch" id="batch" hidden>
  <b id="all"></b>
  <div class="bar"><i id="all-far"></i></div>
  <p class="left" id="left" hidden></p>
  <div class="notes" id="notes"></div>
  <button type="button" class="again" id="again" hidden></button>
  <div class="each" id="each"></div>
</div>
</section>
<section class="have">
<p class="reads" id="reads" hidden></p>
<div class="later" id="later" hidden><p id="later-says"></p><button type="button" id="later-go">Read them now</button></div>
<div class="estimate" id="estimate" hidden></div>
<nav class="path" id="path" aria-label="The folders over this one" hidden></nav>
<div class="head"><h2 id="here">Files</h2><div class="tools" id="tools"></div></div>
<div class="documents" id="documents"></div>
</section>
<form class="who" id="who">
  <label class="label" for="name">Your name</label>
  <div class="row"><input type="text" id="name" maxlength="__MAX_USER_NAME_CHARS__" autocomplete="off"><button>Save</button></div>
  <span id="saved"></span>
  <p>As your documents have it. Aura takes "I" and "my" in a question to mean this person.</p>
</form>
</main>
<main class="reports" id="reports" hidden>
<section id="summaries">
<h1>Summary reports</h1>
<p class="about" id="summaries-about">Aura reads all your documents and writes what they show as a whole: what stands out, what is missing, what she suggests and what she would ask you.</p>
<p class="locked" id="summaries-locked" hidden>Aura is locked. Open her at her screen to see the summary reports.</p>
<div id="summaries-open" hidden>
<div class="schedule">
  <div class="row"><span id="summary-on-says">Write a summary overnight</span><button type="button" class="switch" role="switch" id="summary-on" aria-checked="false" aria-labelledby="summary-on-says"><i></i></button></div>
  <div class="row hours" id="summary-hours"><label for="summary-from">From</label><select id="summary-from"></select><label for="summary-to">to</label><select id="summary-to"></select></div>
  <p id="summary-when"></p>
  <p class="err" id="summary-set"></p>
</div>
<div class="asks" id="summary-asks" hidden>
  <p>Your documents have changed since the last summary report. Write a new one?</p>
  <footer><button type="button" class="lit" id="summary-yes">Write a new one</button><button type="button" id="summary-no">Not now</button></footer>
</div>
<div class="head"><h2>Reports</h2><div class="tools"><span id="summary-said"></span><select id="summary-of-which" aria-label="Of which documents" hidden></select><button type="button" id="summary-now">Write one now</button></div></div>
<div class="documents digests" id="digests"></div>
</div>
</section>
<article class="summary" id="summary" hidden>
  <button type="button" class="back" id="summary-back">Reports</button>
  <h1 id="summary-title"></h1>
  <p class="about" id="summary-about"></p>
  <p class="reads" id="summary-changed" hidden>Documents were added, removed or changed after this was written.</p>
  <div class="text" id="summary-text"></div>
  <p class="note" id="summary-left-out"></p>
  <details id="summary-of"><summary id="summary-of-says"></summary><ul id="summary-documents"></ul></details>
  <footer class="does" id="summary-does"></footer>
</article>
</main>
<main class="reports chat" id="chat" hidden>
<h1>Chat</h1>
<p class="about" id="chat-about">The same conversation as speaking to Aura. What you write here she answers here, in writing, and says nothing aloud.</p>
<p class="locked" id="chat-unset" hidden>Aura has no passcode yet. Set one at her screen, on the Security page, to write to her here.</p>
<div id="chat-open" hidden>
<div class="turns" id="turns" role="log" aria-live="polite" aria-label="The conversation"></div>
<p class="none" id="chat-none" hidden>Nothing said yet. Ask her about your documents, or anything else.</p>
<form class="say" id="chat-form">
  <textarea id="chat-line" rows="1" maxlength="__CHAT_LINE_CHARS__" placeholder="Write to Aura" aria-label="Write to Aura"></textarea>
  <button class="lit" id="chat-send">Send</button>
</form>
<p class="err" id="chat-said"></p>
</div>
</main>
<input type="file" id="file" multiple
       accept="__TYPES_ACCEPTED__">
<input type="file" id="folder-file" webkitdirectory multiple>
<script>
const drop = document.getElementById('drop');
const file = document.getElementById('file');
const list = document.getElementById('documents');
const TYPES = '__TYPES_ACCEPTED__'.split(',');
const MAX_BYTES = __MAX_BYTES__;
const UNSENT = 'aura.unsent';       // where this browser keeps the names of what a lot has not sent yet
// A path's folder, '' at the top, and its last part.
const parentOf = path => path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '';
const lastOf = path => path.slice(path.lastIndexOf('/') + 1);

// This browser's stay with her documents (Files and Reports), which the code on her screen lets it in to,
// ends by itself: a quarter of an hour after the last thing done here, and two hours after it was let in at
// the latest. The puck is asked whether it holds when Files or Reports is first opened, every half minute
// after, and whenever the page is looked at again; while it does not, those two ask for the room and the
// code in the documents' place, and the chat is as it was. Asking is not doing something: a page left open
// keeps no stay alive.
//
// When a stay that held is over, the page is loaded anew: nothing of the documents is then left in it (their
// names, the summaries, the user's name), shown or not. A line he was writing to her is carried over that
// one load, in this tab's own store, and taken out of it as the page begins.
const WRITTEN = 'aura.chat.written';
let filesIn = null;        // let in to her documents: null until the puck has said, then true or false
async function stillLetIn() {
  if (!entered) return;
  if (filesIn === null && shown().chat) return;      // not asked before Files or Reports is opened
  let stay;
  try {
    stay = await (await fetch(location.origin + '/stay', { cache: 'no-store' })).json();
  } catch(e) {
    return;                         // the puck is not reached: that ends nothing
  }
  const holds = stay.let_in !== false;
  if (holds === filesIn || !entered) return;
  if (filesIn === true) {
    try { if (chatLine.value) sessionStorage.setItem(WRITTEN, chatLine.value); } catch(e) {}
    location.reload();
    return;
  }
  filesIn = holds;
  if (holds) docsBegin();
  showView();
}
// What is asked of the puck once this browser is let in to her documents: which there are, and the user's name.
function docsBegin() {
  showDocuments();
  fetch(location.origin + '/user').then(r => r.json()).then(j => { if (typeof j.name === 'string') who.value = j.name; }).catch(() => {});
}
setInterval(stillLetIn, __STAY_ASKED_EVERY_MS__);
document.addEventListener('visibilitychange', () => { if (!document.hidden) stillLetIn(); });
window.addEventListener('pageshow', stillLetIn);

drop.addEventListener('click', () => file.click());      // the control in it, and all of it
drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', e => {
  e.preventDefault(); drop.classList.remove('over');
  // What was dropped is only there while the drop is: its entries are taken now, and walked after.
  const files = [...e.dataTransfer.files], items = [...(e.dataTransfer.items || [])].filter(i => i.kind === 'file');
  const entries = items.map(i => typeof i.webkitGetAsEntry === 'function' ? i.webkitGetAsEntry() : null);
  if (!entries.some(entry => entry && entry.isDirectory)) { choose(files); return; }
  const loose = [];
  items.forEach((i, at) => { if (!entries[at]) { const f = i.getAsFile(); if (f) loose.push({ rel: f.name, file: f }); } });
  plan.hidden = false;
  document.getElementById('plan-says').textContent = 'Looking through what was dropped';
  document.getElementById('plan-notes').replaceChildren();
  document.getElementById('plan-go').hidden = true;
  gather(entries.filter(Boolean)).then(found => offer(loose.concat(found.files), found.dirs, found.unread));
});
file.addEventListener('change', () => {
  choose([...file.files]);
  file.value = '';                  // so that the same file chosen again is a choice again
});
const folderFile = document.getElementById('folder-file');
document.getElementById('choose-folder').addEventListener('click', e => { e.stopPropagation(); folderFile.click(); });
folderFile.addEventListener('change', () => {
  const files = [...folderFile.files];
  folderFile.value = '';
  offer(files.map(f => ({ rel: f.webkitRelativePath || f.name, file: f })), [], 0);
});

// What dropped folders hold, all the way down: each file with its path in them, and every folder, empty or
// not. Hidden ones (a name that begins with a dot) are left out quietly, with what is in them. A folder
// gives at most 100 of its entries at a time (Chrome): it is asked until it gives none. The files are not
// read here: each is read from the computer when its turn to be sent comes.
async function gather(entries) {
  const files = [], dirs = [];
  let unread = 0;
  const all = reader => new Promise((done, failed) => {
    const got = [];
    const more = () => reader.readEntries(some => { if (!some.length) done(got); else { got.push(...some); more(); } }, failed);
    more();
  });
  const walk = async (entry, at) => {
    if (entry.name.startsWith('.')) return;
    const rel = at ? at + '/' + entry.name : entry.name;
    if (entry.isFile) { files.push({ rel: rel, entry: entry }); return; }
    if (!entry.isDirectory) return;
    dirs.push(rel);
    let inside;
    try { inside = await all(entry.createReader()); } catch(e) { unread += 1; return; }
    for (const one of inside) await walk(one, rel);
  };
  for (const entry of entries) await walk(entry, '');
  return { files: files, dirs: dirs, unread: unread };
}

// Folders and files that were dropped or chosen, put to the user before anything is sent: how many
// documents in how many folders, and where they go; how many take the place of a document of the same
// name, as any file sent does; how many are on Aura already with the same content, and are not sent again;
// whether the rest fit on the puck; and which are left out, and why. `found` is [{ rel, file | entry }],
// each path from the top of what was dropped.
//
// What is the same is told by content and not by size (the same size is not the same document): the page
// hashes the files whose path and size are a document's, and only those, and asks the puck (`POST /check`),
// which compares them with its own and says whether everything else fits. Hashing is the browser's own
// (`crypto.subtle`), off the page's thread, one file at a time, so thousands do not hold the page up.
const plan = document.getElementById('plan');
let planned = null;
let offering = 0;               // which offer is the newest: one that was cancelled or followed stops
const AT_ONCE = 500;            // files of a dropped folder asked of the computer together, for their size
async function offer(found, dirs, unread) {
  const mine = ++offering;
  const hidden = path => path.split('/').some(part => part.startsWith('.'));
  const into = rel => (here ? here + '/' : '') + rel;
  const wanted = new Set(dirs.filter(d => !hidden(d)).map(into));
  const has = new Map(listed.map(d => [pathOf(d), d]));
  const lot = { files: [], out: [], replaces: 0, had: 0, folders: [], into: here, room: null };
  let candidates = [];
  for (const f of found) {
    if (hidden(f.rel)) continue;
    for (let up = parentOf(f.rel); up; up = parentOf(up)) wanted.add(into(up));
    const path = into(f.rel);
    if (!TYPES.some(t => path.toLowerCase().endsWith(t))) lot.out.push({ path: path, why: 'file type not accepted' });
    else candidates.push({ path: path, file: f.file || null, entry: f.entry || null, there: has.get(path) || null });
  }
  for (let n = 0; n < unread; n++) lot.out.push({ path: '', why: 'a folder could not be read from the computer' });
  // Each folder after the one it is in, so that it has somewhere to be made.
  lot.folders = [...wanted].filter(f => !folders.includes(f)).sort((a, b) => a.split('/').length - b.split('/').length || byName(a, b));
  lot.many = wanted.size;
  planned = lot;
  showPlan(lot, candidates.length ? 'Looking at what Aura has already' : '');
  // How large each is: what a dropped folder holds is asked of the computer, many at a time.
  for (let at = 0; at < candidates.length; at += AT_ONCE) {
    await Promise.all(candidates.slice(at, at + AT_ONCE).map(async f => {
      if (!f.file && f.entry) { try { f.file = await fileOf(f.entry); } catch(e) { f.unread = true; } }
    }));
    if (mine !== offering) return;
  }
  for (const f of candidates) {
    if (f.unread || !f.file) lot.out.push({ path: f.path, why: 'it could not be read from the computer' });
    else if (f.file.size > MAX_BYTES) lot.out.push({ path: f.path, why: 'larger than ' + (MAX_BYTES / 1048576) + ' MB' });
    else lot.files.push(f);
  }
  const alike = lot.files.filter(f => alikeOnAura(f.there, f.file.size));
  for (let n = 0; n < alike.length; n++) {
    showPlan(lot, 'Comparing ' + (n + 1) + ' of ' + alike.length + ' with what Aura has');
    alike[n].sha256 = await hashOf(alike[n].file);
    alike[n].checked = true;
    if (mine !== offering) return;
  }
  const checked = await checkWith(alike.filter(f => f.sha256), lot.files.reduce((sum, f) => sum + f.file.size, 0));
  if (mine !== offering) return;
  const same = new Set(checked.same);
  lot.had = lot.files.filter(f => same.has(f.path)).length;
  lot.files = lot.files.filter(f => !same.has(f.path));
  lot.replaces = lot.files.filter(f => f.there).length;
  lot.room = checked.room;
  showPlan(lot, '');
}
// The plan as it stands. `busy`: what the page is doing before it can say; nothing can be sent meanwhile.
function showPlan(lot, busy) {
  const docs = lot.files.length;
  const full = lot.room && lot.room.fits === false && docs > 0;
  document.getElementById('plan-says').textContent = busy ? busy
    : docs ? 'Send ' + many(docs, 'document') + (lot.many ? ' in ' + many(lot.many, 'folder') : '') + ' to ' + folderSays(lot.into) + '?'
    : lot.folders.length ? 'Make ' + many(lot.folders.length, 'folder') + ' in ' + folderSays(lot.into) + '?'
    : 'Nothing here is to be sent';
  const notes = [];
  const note = (words, warm) => { const line = document.createElement('p'); line.textContent = words; if (warm) line.className = 'err'; notes.push(line); };
  if (!busy) {
    if (full) note(lot.room.error || 'There is not room for them on Aura.', true);
    if (lot.replaces) note(lot.replaces === 1 ? '1 takes the place of a document of the same name.' : lot.replaces + ' take the place of documents of the same name.');
    if (lot.had) note(lot.had === 1 ? '1 is on Aura already, and is not sent again.' : lot.had + ' are on Aura already, and are not sent again.');
  }
  if (lot.out.length) notes.push(leftOut(lot.out.length === 1 ? '1 is left out' : lot.out.length + ' are left out', lot.out));
  document.getElementById('plan-notes').replaceChildren(...notes);
  const go = document.getElementById('plan-go');
  go.hidden = !!busy || full || !(docs || lot.folders.length);
  go.textContent = docs ? 'Send' : 'Make them';
  document.getElementById('plan-not').textContent = go.hidden && !busy ? 'Close' : 'Cancel';
  plan.hidden = false;
}
// Whether a file of this size might be the document at its path: the same size, or a puck that does not say.
const alikeOnAura = (there, size) => !!there && (typeof there.size !== 'number' || there.size === size);
// A file's SHA-256, in hex; '' where the browser cannot work it out (it is then sent as before, whole).
async function hashOf(file) {
  try {
    const made = new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()));
    return Array.from(made, b => b.toString(16).padStart(2, '0')).join('');
  } catch(e) {
    return '';
  }
}
// Which of these files the puck has with the same content, and whether `bytes`, less those, fit: asked in
// pieces the puck takes (at most 20,000 files and 4 MB a request), the room with the last. A puck that does
// not answer says nothing is the same and nothing of the room.
const CHECK_FILES_AT_MOST = 5000;
async function checkWith(files, bytes) {
  const same = [];
  for (let at = 0; at < files.length; at += CHECK_FILES_AT_MOST) {
    const answer = await tell('/check', { files: files.slice(at, at + CHECK_FILES_AT_MOST).map(f => ({ path: f.path, size: f.file.size, sha256: f.sha256 })), bytes: 0 });
    if (!answer.ok || !Array.isArray(answer.said.same)) return { same: [], room: null };
    same.push(...answer.said.same.map(String));
  }
  const saved = files.filter(f => same.includes(f.path)).reduce((sum, f) => sum + f.file.size, 0);
  const room = await tell('/check', { files: [], bytes: Math.max(0, bytes - saved) });
  return { same: same, room: room.ok && room.said.room && typeof room.said.room === 'object' ? room.said.room : null };
}
// Which were left out and why, folded: there may be hundreds. Up to 200 are listed, and how many more.
const LISTED_AT_MOST = 200;
function leftOut(says, out) {
  const fold = document.createElement('details'), summary = document.createElement('summary'), list = document.createElement('ul');
  summary.textContent = says;
  list.append(...out.slice(0, LISTED_AT_MOST).map(o => {
    const line = document.createElement('li');
    line.textContent = o.path ? o.path + ': ' + o.why : o.why;
    return line;
  }));
  if (out.length > LISTED_AT_MOST) {
    const rest = document.createElement('li');
    rest.textContent = 'and ' + (out.length - LISTED_AT_MOST) + ' more';
    list.append(rest);
  }
  fold.append(summary, list);
  return fold;
}
document.getElementById('plan-not').addEventListener('click', () => { planned = null; offering += 1; plan.hidden = true; });
document.getElementById('plan-go').addEventListener('click', () => {
  const lot = planned;
  planned = null; plan.hidden = true;
  if (!lot) return;
  if (!batch.some(d => GOING.includes(d.state))) { batch = []; each.replaceChildren(); }
  toMake.push(...lot.folders.filter(f => !toMake.includes(f)));
  for (const f of lot.files) {
    batch.push({ name: lastOf(f.path), path: f.path, folder: parentOf(f.path), file: f.file, entry: f.entry,
                 sha256: f.sha256 || '', checked: !!f.checked, state: 'waiting', part: 0, read: 0, told: false, why: '' });
  }
  for (const o of lot.out) batch.push({ name: lastOf(o.path), path: o.path, folder: parentOf(o.path), file: null, state: 'refused', part: 0, read: 0, told: false, why: o.why });
  showBatch();
  pump();
});

// The lot that was chosen to be sent, each file with how far it is:
//   waiting     its turn has not come
//   sending     `part` of it (0 to 1) has gone to the puck
//   reading     the puck has all of it and is reading it: received is not the end. `read` (0 to 1) is how
//               far the puck says it has read, when it says (`told`); it says nothing yet, and then 0
//   ready       the puck can be asked about it
//   unusable    the puck could make nothing of it, and `why`
//   refused     it was not taken, here or by the puck, and `why`
//   lost        it was not sent, because the puck could not be reached or the page was closed
// One file is sent at a time. Files chosen while a lot is going join it; chosen after, they are a new lot.
let batch = [];
let pumping = false;
let toMake = [];                // the folders of a dropped folder still to be made, each after the one it is in
let made = 0;                   // how many of them have been made in this lot
// Files whose sending was cut short, by their SHA-256: the puck keeps what came of each for a day, and the
// file sent again, from this page or after it was closed and the file chosen again, goes on from there
// (`GET /upload/kept`). Until 29 December the browser kept the paths it had sent of a lot instead
// ('aura.sent'), and a folder dropped again skipped those by path and size.
const CUT = 'aura.cut', CUT_KEPT_AT_MOST = 500;
let cut = [];
try { cut = JSON.parse(localStorage.getItem(CUT) || '[]').filter(one => typeof one === 'string'); localStorage.removeItem('aura.sent'); } catch(e) {}
function noteCut(sha256, isCut) {
  if (!sha256) return;
  cut = cut.filter(one => one !== sha256);
  if (isCut) cut = [...cut, sha256].slice(-CUT_KEPT_AT_MOST);
  try { if (cut.length) localStorage.setItem(CUT, JSON.stringify(cut)); else localStorage.removeItem(CUT); } catch(e) {}
}
// How much of that file the puck has from an upload that did not end: 0 when nothing, or it cannot say.
async function keptOf(sha256) {
  try {
    const answer = await (await fetch(location.origin + '/upload/kept?sha256=' + sha256)).json();
    return typeof answer.bytes === 'number' && answer.bytes > 0 ? answer.bytes : 0;
  } catch(e) {
    return 0;
  }
}
// How long sending the lot will still take, from how fast it has gone since it began going (`sendingSince`).
let sendingSince = 0, sentSince = 0;
const box = document.getElementById('batch');
const each = document.getElementById('each');
const sendAgain = document.getElementById('again');
const GOING = ['waiting', 'sending', 'reading'];

// How far a file is on its way to being asked about, 0 to 1, which is how long its bar is. Having sent it
// is the first three tenths of the way and no more (the user at a puck, 15 December: "progress bars get
// fully filled before fully read"; a bar was full when the file had arrived, and Aura was still reading
// it). The rest is the reading: as far as the puck says it has read, when it says, and until then the bar
// stands where the sending left it. It is full when the puck can be asked about the file, or when nothing
// more will come of it, and at no other time: one the puck says it has read to its end, and does not yet
// list as ready, stops just short. Nothing is made up between what the puck says.
// A long document that the puck has read, Aura then reads through, and answers nothing until she has
// ('through', below): its bar stops just short too, and its words have no figure beside "ready in about
// 4 minutes", so that no figure stands over a bar that says another.
const SENT_IS = 0.3, READ_IS_SHORT_OF_READY = 0.97;
function far(d) {
  return d.state === 'waiting' || d.state === 'lost' ? 0
       : d.state === 'sending' ? SENT_IS * d.part
       : d.state === 'reading' ? Math.min(READ_IS_SHORT_OF_READY, SENT_IS + (1 - SENT_IS) * d.read)
       : d.state === 'through' ? READ_IS_SHORT_OF_READY
       : 1;
}

// A document the puck has read that Aura is now reading through, or that waits for that (the puck says
// how far it is, 0 to 1, and in how many seconds she will have read it): she answers nothing until she
// has. One she reads while she is asleep, after she was told to stop, has no seconds: she answers, nobody
// waits for it, and it is ready to be asked about.
const through = d => 'passages' in d && typeof d.read_through === 'number' && typeof d.ready_in_s === 'number';
// How long that will still take, as she says it aloud and as the puck's face has it.
function inAbout(seconds) {
  if (seconds < 50) return 'in under a minute';
  const minutes = Math.max(1, Math.floor(seconds / 60 + 0.5));
  return minutes === 1 ? 'in about a minute' : 'in about ' + minutes + ' minutes';
}
// She reads one after another: the one that is done soonest is the one she is at, and the others wait.
const firstThrough = documents => documents.filter(through).reduce((first, d) => first && first.ready_in_s <= d.ready_in_s ? first : d, null);
// What the row of such a document says under "Files": "Being read" is the puck's reading, so this is "read through".
function throughSays(d, first) {
  return (d === first ? 'Being read through, ' + Math.floor(100 * Math.min(1, Math.max(0, d.read_through))) + '%' : 'Waiting to be read through')
       + ', ready ' + inAbout(d.ready_in_s);
}

function choose(files) {
  if (!files.length) return;
  if (!batch.some(d => GOING.includes(d.state))) { batch = []; each.replaceChildren(); }
  for (const f of files) {
    const d = { name: f.name, path: (here ? here + '/' : '') + f.name, folder: here, file: f, state: 'waiting', part: 0, read: 0, told: false, why: '' };
    // The puck checks type and size again; checking here gives the reason at once.
    if (!TYPES.some(t => f.name.toLowerCase().endsWith(t))) { d.state = 'refused'; d.why = 'file type not accepted'; }
    else if (f.size > MAX_BYTES) { d.state = 'refused'; d.why = 'larger than ' + (MAX_BYTES / 1048576) + ' MB'; }
    batch.push(d);
  }
  showBatch();
  pump();
}

// One file to the puck. `sent` is told how much of it has gone, which fetch cannot tell. With its SHA-256
// the puck keeps what arrives even when the connection is cut, and `from` sends the rest of it.
// Gives { why }: null when the puck has it, else why not; `lost` when the puck was not reached; `room` when
// the puck has no room for it; `again`, where to send it from, when the puck cannot go on from `from`.
function send(f, folder, sent, sha256, from) {
  from = sha256 && from > 0 ? from : 0;
  return new Promise(done => {
    const x = new XMLHttpRequest();
    x.open('POST', location.origin + '/upload?name=' + encodeURIComponent(f.name) + (folder ? '&folder=' + encodeURIComponent(folder) : '')
                   + (sha256 ? '&sha256=' + sha256 : '') + (from ? '&from=' + from : ''));
    x.upload.addEventListener('progress', e => { if (e.lengthComputable && e.total) sent((from + e.loaded) / f.size); });
    x.addEventListener('load', () => {
      let why = null, said = {};
      if (x.status !== 200) {
        try { said = JSON.parse(x.responseText) || {}; why = said.error; } catch(e) {}
        why = why || 'refused';
      }
      done({ why: why, lost: false, room: x.status === 507,
             again: x.status === 409 && typeof said.bytes === 'number' ? (said.bytes < f.size ? said.bytes : 0)
                  : x.status === 422 && sha256 ? 0 : undefined });
    });
    for (const ended of ['error', 'abort', 'timeout']) {
      x.addEventListener(ended, () => done({ why: 'the connection to Aura was lost', lost: true }));
    }
    x.send(from ? f.slice(from) : f);
  });
}

// The puck is not reached: each of the rest would wait for that as well. They stay, to be sent again.
function lose(why) {
  for (const w of batch) if (w.state === 'waiting') { w.state = 'lost'; w.why = why; }
}
const fileOf = entry => new Promise((done, failed) => entry.file(done, failed));
async function pump() {
  if (pumping) return;
  pumping = true;
  // The folders first, each after the one it is in. One that is there already is gone on with.
  while (toMake.length && batch.some(w => w.state === 'waiting')) {
    showBatch();
    const answer = await tell('/folders/make', { path: toMake[0] });
    if (!answer.ok && answer.said === 'connection error') { lose('the connection to Aura was lost'); break; }
    if (!answer.ok && !answer.said.startsWith('there is already')) {
      for (const w of batch) if (w.state === 'waiting' && under(w.path, toMake[0])) { w.state = 'refused'; w.why = 'its folder could not be made: ' + answer.said; }
    }
    toMake.shift(); made += 1;
  }
  if (!toMake.length) soonDocuments();
  for (let d; !toMake.length && (d = batch.find(w => w.state === 'waiting')); ) {
    d.state = 'sending'; d.part = 0;
    showBatch();
    if (!d.file && d.entry) {
      try { d.file = await fileOf(d.entry); } catch(e) { d.state = 'refused'; d.why = 'it could not be read from the computer'; continue; }
    }
    if (d.file.size > MAX_BYTES) { d.state = 'refused'; d.why = 'larger than ' + (MAX_BYTES / 1048576) + ' MB'; d.file = null; continue; }
    d.size = d.file.size;
    if (!d.sha256) d.sha256 = await hashOf(d.file);
    // One whose path and size are a document's, and that no plan has compared: the puck is asked first.
    if (d.sha256 && !d.checked && alikeOnAura(onAura(d.path || d.name), d.size)) {
      d.checked = true;
      const asks = await tell('/check', { files: [{ path: d.path || d.name, size: d.size, sha256: d.sha256 }], bytes: 0 });
      if (asks.ok && Array.isArray(asks.said.same) && asks.said.same.length) {
        d.state = 'reading'; d.read = 0; d.told = false; d.since = asked; d.had = true; d.file = null; d.entry = null;
        showBatch();
        continue;
      }
    }
    let from = cut.includes(d.sha256) ? await keptOf(d.sha256) : 0;
    if (from >= d.size) from = 0;
    if (!sendingSince) { sendingSince = Date.now(); sentSince = sentOf(); }
    const sent = part => { d.part = part; showBatch(); };
    let answer = await send(d.file, d.folder || '', sent, d.sha256, from);
    if (answer.again !== undefined) answer = await send(d.file, d.folder || '', sent, d.sha256, answer.again);    // once
    if (answer.lost) {
      d.state = 'lost'; d.why = answer.why;
      if (d.part > 0) noteCut(d.sha256, true);
      lose('the connection to Aura was lost');
    } else if (answer.room) {
      // Nothing more fits: the rest are not sent, and say why in the puck's words.
      d.state = 'refused'; d.why = answer.why;
      for (const w of batch) if (w.state === 'waiting') { w.state = 'refused'; w.why = answer.why; w.file = null; w.entry = null; }
    } else if (answer.why !== null) {
      d.state = 'refused'; d.why = answer.why;
    } else {
      d.state = 'reading'; d.read = 0; d.told = false;
      d.since = asked;                          // what the puck says of it is taken from an answer asked for after this
      d.file = null; d.entry = null;            // it is on the puck: nothing of it is held here any more
      noteCut(d.sha256, false);
    }
    showBatch();
    soonDocuments();
  }
  pumping = false;
  sendingSince = 0;
  showBatch();
}
// The document the puck last listed at that path, or none.
let onAuraOf = null, onAuraBy = new Map();
function onAura(path) {
  if (onAuraOf !== listed) { onAuraOf = listed; onAuraBy = new Map(listed.map(d => [pathOf(d), d])); }
  return onAuraBy.get(path) || null;
}
// How much of the lot has gone to the puck, in bytes: what was sent of each, and of the one going.
function sentOf() {
  return batch.reduce((sum, d) => sum + (d.had || !d.size ? 0
    : d.state === 'sending' ? d.part * d.size
    : ['reading', 'through', 'ready', 'unusable'].includes(d.state) ? d.size : 0), 0);
}
// How long a thing will still take, rounded as it is said: "under a minute", "about 4 minutes", "about 1 hour
// 20 minutes", "about 5 hours", "about 2 days".
function leftSays(seconds) {
  if (seconds < 50) return 'under a minute';
  const minutes = Math.max(1, Math.round(seconds / 60));
  if (minutes < 60) return minutes === 1 ? 'about a minute' : 'about ' + minutes + ' minutes';
  const hours = seconds / 3600;
  if (hours < 3) {
    const whole = Math.floor(hours), tens = Math.round((minutes - whole * 60) / 10) * 10;
    return tens === 60 ? 'about ' + (whole + 1) + ' hours'
         : 'about ' + (whole === 1 ? '1 hour' : whole + ' hours') + (tens ? ' ' + tens + ' minutes' : '');
  }
  if (hours < 36) return 'about ' + Math.round(hours) + ' hours';
  const days = Math.round(hours / 24);
  return days === 1 ? 'about a day' : 'about ' + days + ' days';
}

sendAgain.addEventListener('click', () => {
  for (const d of batch) if (d.state === 'lost' && (d.file || d.entry)) { d.state = 'waiting'; d.why = ''; d.part = 0; }
  showBatch();
  pump();
});

// What a file's row says. The figure is the bar's own, how far the file is on its whole way, so that the
// words and the bar say one thing: "Sending, 12%", then "Being read, 65%" (until 16 December the words
// counted the sending and the reading each from nought, and a row said "Being read, 50%" over a bar at 65;
// the user, asked, had it be the bar's). A file the puck has, and has not begun to read, is waiting for
// its turn and says so: the puck reads one at a time, and until then every file of a lot that had been
// sent said "Being read".
function wordsOf(d) {
  const figure = ', ' + Math.round(100 * far(d)) + '%';
  return d.state === 'waiting' ? 'Waiting'
       : d.state === 'sending' ? 'Sending' + figure
       : d.state === 'reading' ? (d.told ? 'Being read' + figure : 'Waiting to be read')
       : d.state === 'through' ? (d.first ? 'Being read through' : 'Waiting to be read through') + ', ready ' + inAbout(d.readyIn)
       : d.state === 'ready' ? 'Ready to be asked about'
       : d.state === 'unusable' ? 'Cannot be used: ' + d.why
       : 'Not sent: ' + d.why;
}

// The lot's bar and words, and each file's while it has few: up to ROWS_UP_TO files have a row each, made
// once and written on after; a lot of more (a dropped folder may have thousands) has the one bar and its
// words, and which were not taken, folded, and is drawn at most ten times a second however often it is asked.
const ROWS_UP_TO = 30;
let batchSoon = null;
function showBatch() {
  if (batch.length <= ROWS_UP_TO) { clearTimeout(batchSoon); batchSoon = null; showBatchNow(); return; }
  if (!batchSoon) batchSoon = setTimeout(() => { batchSoon = null; showBatchNow(); }, 100);
}
function showBatchNow() {
  const n = batch.length;
  box.hidden = !n;
  if (!n) return;
  const tally = {};
  for (const d of batch) tally[d.state] = (tally[d.state] || 0) + 1;
  const count = state => tally[state] || 0;
  const ready = count('ready'), lost = count('lost'), waiting = count('waiting'), sending = count('sending');
  const done = ready + count('unusable') + count('refused');
  const read = count('through');
  const over = !waiting && !sending && !count('reading') && !read;
  const rows = n <= ROWS_UP_TO;
  const left = waiting + sending;
  // A lot with a row for each has a bar as long as its files are on their way; a large one, the bar its
  // words count: so many sent of so many, and then so many read (until 29 December the large one's bar was
  // the rows' too, and stood at 12 % over "Sending 241 of 600": sent is three tenths of a file's way).
  const going = batch.find(d => d.state === 'sending');
  const allFar = rows ? batch.reduce((sum, d) => sum + far(d), 0) / n
    : waiting || sending ? (n - left - count('refused') + (going ? going.part : 0)) / Math.max(1, n - count('refused'))
    : count('reading') ? done / n
    : batch.reduce((sum, d) => sum + far(d), 0) / n;
  document.getElementById('all-far').style.width = (100 * Math.min(1, allFar)) + '%';
  // How long the sending will still take, from how fast it has gone: said once it has gone for a while.
  const toSend = batch.reduce((sum, d) => sum + (d.state === 'waiting' || d.state === 'sending' ? (d.size || (d.file ? d.file.size : 0)) * (1 - (d.state === 'sending' ? d.part : 0)) : 0), 0);
  const gone = sentOf() - sentSince, took = (Date.now() - sendingSince) / 1000;
  const leftLine = document.getElementById('left');
  leftLine.hidden = !(sendingSince && (waiting || sending) && took >= 3 && gone > 0 && toSend > 0);
  leftLine.textContent = leftLine.hidden ? '' : leftSays(toSend / (gone / took)) + ' left to send';
  document.getElementById('all').textContent =
      toMake.length && waiting ? 'Making folders: ' + made + ' of ' + (made + toMake.length)
    : (waiting || sending) && !rows ? 'Sending ' + (n - left - count('refused') + 1) + ' of ' + (n - count('refused')) + ', ' + left + ' left. Keep this page open until they are sent.'
    : waiting || sending ? 'Sending ' + (1 + batch.findIndex(d => d.state === (sending ? 'sending' : 'waiting'))) + ' of ' + n
    : count('reading') ? (n === 1 ? 'Aura is reading it' : 'Aura is reading them: ' + done + ' of ' + n + ' done')
    : read ? 'Aura is reading ' + (read === 1 ? 'it' : 'them') + ' through: ready '
             + inAbout(Math.max(...batch.filter(d => d.state === 'through').map(d => d.readyIn)))
    : ready === n ? (n === 1 ? 'The document is ready' : 'All ' + n + ' documents are ready')
    : lost === n ? (n === 1 ? 'The document was not sent' : 'None of the ' + n + ' documents was sent')
    : ready ? ready + ' of ' + n + ' documents ' + (ready === 1 ? 'is' : 'are') + ' ready'
    : n === 1 ? 'The document was not taken' : 'None of the ' + n + ' documents was taken';
  // When it is over: which were not taken, and why, where it is seen without looking through the rows.
  // Many are folded: there may be hundreds.
  const notes = document.getElementById('notes');
  const unsaid = over ? batch.filter(d => d.state !== 'ready') : [];
  const said = d => (d.path || d.name) + ': ' + (d.state === 'unusable' ? 'cannot be used, ' : 'not sent, ') + d.why;
  if (unsaid.length > 8) {
    notes.replaceChildren(leftOut(unsaid.length + ' were not taken', unsaid.map(d => ({ path: '', why: said(d) }))));
  } else {
    notes.replaceChildren(...unsaid.map(d => {
      const line = document.createElement('div');
      line.textContent = said(d);
      return line;
    }));
  }
  const anew = batch.filter(d => d.state === 'lost' && (d.file || d.entry)).length;
  sendAgain.hidden = !(over && anew);
  sendAgain.textContent = anew === 1 ? 'Continue sending' : 'Continue sending the ' + anew + ' left';
  if (over && lost > anew) {
    const how = document.createElement('p');
    how.textContent = 'Choose ' + (lost - anew === 1 ? 'it' : 'them') + ' again to send ' + (lost - anew === 1 ? 'it' : 'them') + '.'
                    + ' What Aura has already is not sent again, and a file that was cut short goes on where it stopped.';
    notes.append(how);
  }
  if (!rows && each.firstChild) { each.replaceChildren(); for (const d of batch) d.row = null; }
  for (const d of rows ? batch : []) {
    if (!d.row) {
      d.row = document.createElement('div');
      const bar = document.createElement('div');
      bar.className = 'bar';
      bar.append(document.createElement('i'));
      d.row.append(document.createElement('b'), document.createElement('span'), bar);
      d.row.firstChild.textContent = d.path || d.name;
      each.append(d.row);
    }
    d.row.className = d.state;
    d.row.children[1].textContent = wordsOf(d);
    d.row.children[2].firstChild.style.width = (100 * far(d)) + '%';
  }
  // The names of what has not gone yet are kept in this browser while the lot is going, and no longer:
  // a page that is closed in the middle says, when it is opened again, which were not sent.
  const unsent = batch.filter(d => (d.file || d.entry) && (d.state === 'waiting' || d.state === 'sending' || d.state === 'lost')).map(d => d.path || d.name);
  try {
    if (unsent.length) localStorage.setItem(UNSENT, JSON.stringify(unsent));
    else localStorage.removeItem(UNSENT);
  } catch(e) {}
}

// A page closed in the middle of sending is asked about first, by the browser, in its own words.
window.addEventListener('beforeunload', e => {
  if (batch.some(d => d.state === 'waiting' || d.state === 'sending')) { e.preventDefault(); e.returnValue = ''; }
});

// What a lot had not sent when the page was last closed. Said once: the files themselves are gone with the page.
try {
  const unsent = JSON.parse(localStorage.getItem(UNSENT) || '[]');
  localStorage.removeItem(UNSENT);
  if (Array.isArray(unsent) && unsent.length) {
    batch = unsent.map(path => ({ name: lastOf(String(path)), path: String(path), folder: parentOf(String(path)), file: null,
                                  state: 'lost', part: 0, read: 0, told: false, why: 'the page was closed' }));
    showBatch();
  }
} catch(e) {}

// Every document on the puck and what became of it, in the words of the
// screen's files page. Receiving a file is not the end of it: the puck reads
// it afterwards, and a file it can make nothing of is said here. While one is
// still being read, ask again.
let asked = 0, again = null;
let listed = [];        // the documents as the puck last gave them,
let drawn = null;       // and as the rows were last made from them
// What the rows are made from: how far one has been read is not in a row, only that the puck has begun
// it, so that the rows are not made anew under a finger each time the puck has read a little more.
// Of one that Aura reads through, what its row says: it is made anew when its words change, a figure or a minute.
const rowsOf = documents => {
  const first = firstThrough(documents);
  return JSON.stringify(documents.map(d => {
    const { progress, read_through, ready_in_s, ...rest } = d;
    return 'progress' in d ? { ...rest, begun: true } : through(d) ? { ...rest, through: throughSays(d, first) } : rest;
  }));
};
let asksOnUntil = 0;    // until when the puck is asked on though nothing is on its way: a reading through begins some seconds after
let asking = null;      // the name of the one whose row asks "Remove?",
let going = null;       // and of the one the puck is being asked to remove
let failed = {};        // name -> why it could not be removed, until the puck is asked again
let picking = false;    // several are being chosen: a tap on a row chooses it
let picked = new Set(); // the names of those chosen
let sure = false;       // "Remove 3 documents?" is asked
let removing = null;    // { names, at }: those chosen are being removed, one after another
let removed = '';       // what came of that, said beside "Files" until something else is done there
// Folders, as the puck keeps them under its documents: each by its path ("Business/Tax"), and a document's
// name is its path too. One is open at a time, '' being the top: its folders are listed over its
// documents, a file chosen goes into it, and only its documents are chosen, removed and moved.
let folders = [];       // every folder, as the puck last gave them
let here = '';          // the folder that is open
let making = false;     // "New folder" asks for a name, in a row over the others
let renaming = null;    // the path of the folder whose row asks for its new name
let typed = '';         // what is typed in that name, kept though the rows are made anew under it
let toName = false;     // the name is to be typed in at once
let named = '';         // why the name was not taken, under it
let folderAsking = null;// the path of the folder whose row asks whether to remove it,
let folderGoing = null; // and of the one the puck is being asked to remove
let folderFailed = {};  // path -> why it was not removed
let moving = false;     // those chosen are given the folder they go to
let shifting = 0;       // how many the puck is moving now
const pathOf = d => String(d.path || d.name);
const under = (path, folder) => path.startsWith(folder + '/');
const folderSays = path => path === '' ? 'Files' : path.split('/').join(' / ');
const byName = (a, b) => a.localeCompare(b);
const shownDocuments = () => listed.filter(d => parentOf(pathOf(d)) === here);
const goesTo = () => ['', ...folders.slice().sort(byName)].filter(f => f !== here);
const drawnOf = () => rowsOf(listed) + JSON.stringify(folders);
const many = (n, one) => n + ' ' + one + (n === 1 ? '' : 's');
// What a folder's row says it has: the folders in it, and the documents in it and in those.
// Counted once for the list as the puck last gave it, not for each row: there may be thousands.
let tallied = null, talliedFolders = null, docsIn = new Map(), subsIn = new Map();
function hasSays(path) {
  if (tallied !== listed || talliedFolders !== folders) {
    tallied = listed; talliedFolders = folders; docsIn = new Map(); subsIn = new Map();
    for (const d of listed) for (let up = parentOf(pathOf(d)); up; up = parentOf(up)) docsIn.set(up, (docsIn.get(up) || 0) + 1);
    for (const f of folders) subsIn.set(parentOf(f), (subsIn.get(parentOf(f)) || 0) + 1);
  }
  const docs = docsIn.get(path) || 0, subs = subsIn.get(path) || 0;
  return [subs ? many(subs, 'folder') : '', docs ? many(docs, 'document') : ''].filter(Boolean).join(' and ') || 'Empty';
}
// Why a folder's name is not taken here, before the puck is asked: '' when it may be.
function nameRefused(name) {
  return !name ? 'Give it a name.'
       : name.includes('/') || name.includes(String.fromCharCode(92)) ? 'A name has no slash in it.'
       : name.startsWith('.') ? 'A name does not begin with a dot.' : '';
}
// A folder's documents are drawn SHOWN_AT_ONCE at a time, with a control under them for as many more.
const SHOWN_AT_ONCE = 200;
let shownUpTo = SHOWN_AT_ONCE;
function openFolder(path) {
  shownUpTo = SHOWN_AT_ONCE;
  here = path; making = false; renaming = null; named = ''; folderAsking = null; folderFailed = {};
  asking = null; moving = false; sure = false; removed = '';
  draw();
}
// While the files of a large lot go, the list is asked for once in a while, not after each: with thousands of
// documents it is long. A small lot asks after each, as the list is short.
let lastAsked = 0, askSoon = null;
const listingEvery = () => __LISTING_EVERY_MS__ * Math.max(1, Math.ceil(listed.length / 1000));
function soonDocuments() {
  if (batch.length <= ROWS_UP_TO) { showDocuments(); return; }
  if (askSoon) return;
  askSoon = setTimeout(() => { askSoon = null; showDocuments(); }, Math.max(0, lastAsked + listingEvery() - Date.now()));
}
async function showDocuments() {
  const mine = ++asked;
  lastAsked = Date.now();
  clearTimeout(again);
  let found, answer;
  try {
    answer = await (await fetch(location.origin + '/documents')).json();
    found = answer.documents;
  } catch(e) {
    found = null;
  }
  if (mine !== asked) return;         // asked again meanwhile: that answer is the newer one
  if (found === null) {
    again = setTimeout(showDocuments, listingEvery());
    return;
  }
  // An answer that is no list (this browser's stay is over, and the puck says so in its place): nothing
  // is shown of it and it is not asked for again. The page's own look at its stay takes it to the code.
  if (!Array.isArray(found)) return;
  folders = Array.isArray(answer.folders) ? answer.folders.filter(f => typeof f === 'string' && f !== '') : [];
  while (here && !folders.includes(here)) here = parentOf(here);    // it is gone: the nearest one over it that is there
  // Drawn anew only when something changed: a row that is drawn again under a finger loses the tap.
  const said = Object.keys(failed).length > 0;
  listed = found;
  failed = {};
  // What became of the files of the lot that the puck has: from an answer asked for after it had them.
  const first = firstThrough(found);
  const byPath = new Map(found.map(l => [pathOf(l), l]));
  for (const d of batch) {
    if (!['reading', 'through', 'ready'].includes(d.state) || mine <= d.since) continue;
    const has = byPath.get(d.path || d.name);
    if (d.state !== 'reading') {
      // One the puck has read: Aura reads it through, which begins some seconds after, or she has.
      if (has && through(has)) { d.state = 'through'; d.first = has === first; d.readyIn = has.ready_in_s; }
      else if (has && 'passages' in has) d.state = 'ready';
      continue;
    }
    if (!has) { d.state = 'refused'; d.why = 'it was removed'; }
    else if ('error' in has) { d.state = 'unusable'; d.why = has.error; }
    else if (through(has)) { d.state = 'through'; d.first = has === first; d.readyIn = has.ready_in_s; }
    else if ('passages' in has) d.state = 'ready';
    else if (typeof has.progress === 'number' && has.progress >= 0) {
      // How far the puck has read it. Never back: an answer that says less than the one before is not shown.
      d.read = Math.max(d.read, Math.min(1, has.progress)); d.told = true;
    }
  }
  showBatch();
  // Over the list, while she reads any through: that she answers nothing meanwhile, and about when she does.
  const reads = found.filter(through), says = document.getElementById('reads');
  says.hidden = !reads.length;
  says.textContent = !reads.length ? '' : 'Aura is reading ' + (reads.length === 1 ? 'a document' : reads.length + ' documents')
      + ' through and answers nothing meanwhile. She is ready ' + inAbout(Math.max(...reads.map(d => d.ready_in_s))) + '.';
  showLater(found);
  const works = showEstimate(answer.estimate);
  const anew = drawnOf() !== drawn;
  if (anew) asksOnUntil = Date.now() + __ASKS_ON_MS__;
  if (said || anew) draw();
  if (anew) showSummaries();        // she may now ask whether a new summary report is wanted: the mark beside "Reports"
  // Asked again while a file is still to be read, or is read through; and for a while after anything
  // changed: Aura begins to read a long document through some seconds after the puck has read it (when
  // nobody has spoken to her for eight), and until then the puck lists it as ready.
  if (found.some(d => (!('error' in d) && !('passages' in d)) || through(d)) || works || Date.now() < asksOnUntil)
    again = setTimeout(showDocuments, listingEvery());
}

// Documents she was told to read through later (on the puck, "Read them later"): she reads them while she is
// asleep, and they say nothing of it, as she answers meanwhile (`ready_in_s` is none). The control has her
// begin now (`POST /reading/go_on`); she then answers nothing until she has read them, which is said.
const putOff = d => 'passages' in d && typeof d.read_through === 'number' && d.read_through < 1 && d.ready_in_s === null;
let laterSaid = '';             // what the puck answered the control, until the documents are no longer put off
function showLater(documents) {
  const waiting = documents.filter(putOff).length;
  if (!waiting) laterSaid = '';
  document.getElementById('later').hidden = !waiting;
  document.getElementById('later-says').textContent = laterSaid || (waiting === 1 ? '1 document is' : waiting + ' documents are')
      + ' left to be read through while Aura is asleep. Read now, she answers nothing until she has read '
      + (waiting === 1 ? 'it' : 'them') + '.';
  document.getElementById('later-go').hidden = !!laterSaid;
}
document.getElementById('later-go').addEventListener('click', async () => {
  document.getElementById('later-go').disabled = true;
  const answer = await tell('/reading/go_on');
  document.getElementById('later-go').disabled = false;
  laterSaid = answer.ok ? 'Aura begins reading them through now.'
            : answer.said === 'Aura is locked' ? 'Aura is locked. Open her on the puck, then try again.'
            : answer.said === 'connection error' ? '' : 'Aura did not begin: ' + answer.said + '.';
  if (!answer.ok && !laterSaid) laterSaid = 'Aura could not be reached. Try again.';
  if (!answer.ok) setTimeout(() => { laterSaid = ''; showLater(listed); }, 6000);
  showLater(listed);
  setTimeout(showDocuments, 0);
});

// How long what the puck does with all the documents will still take, as it says (`estimate`): until all
// can be asked about, and until all are summarised. Each with how many are done of how many, how long is
// left, that it is still being worked out, or that it is paused and why. Gives whether anything waits.
function showEstimate(estimate) {
  const lines = [];
  const line = (what, one) => {
    if (!one || typeof one !== 'object') return;
    const done = Math.max(0, Number(one.done) || 0), waiting = Math.max(0, Number(one.waiting) || 0);
    if (!waiting) return;
    const left = typeof one.left_s === 'number' && one.left_s >= 0 ? leftSays(one.left_s) : '';
    const why = one.paused === 'conversation' ? 'while Aura is spoken to' : one.paused === 'summary_report' ? 'while Aura writes a summary report' : '';
    lines.push(what + ': ' + done.toLocaleString('en-US') + ' of ' + (done + waiting).toLocaleString('en-US') + ', '
             + (one.paused ? 'paused ' + (why || 'for now') + (left ? ', then ' + left + ' left' : '')
                : left ? left + ' left' : 'working out how long'));
  };
  if (estimate && typeof estimate === 'object') {
    line('Ready to be asked about', estimate.askable);
    line('Summaries written', estimate.summaries);
  }
  document.getElementById('estimate').hidden = !lines.length;
  document.getElementById('estimate').replaceChildren(...lines.map(words => { const p = document.createElement('p'); p.textContent = words; return p; }));
  return lines.length > 0;
}

// The rows, from what the puck last gave. Each has a control that removes
// its document; tapped, the row asks first, and only "Remove" removes.
// While the puck is asked, the row has nothing to tap.
function draw() {
  if (!listed.some(d => d.name === asking)) asking = null;       // it is gone: there is nothing to ask about
  if (!folders.includes(renaming)) renaming = null;
  if (!folders.includes(folderAsking)) folderAsking = null;
  const shown = shownDocuments(), names = shown.map(d => d.name);
  picked = new Set(names.filter(name => picked.has(name)));
  sure = sure && picked.size > 0;
  moving = moving && picked.size > 0;
  drawn = drawnOf();
  whichFolders();
  const button = (words, kind, tapped) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = kind; b.textContent = words;
    b.addEventListener('click', tapped);
    return b;
  };
  // Over the rows, in a folder: the folders over it, each a way back up, and its own name in the place of "Files".
  const over = [];
  for (let f = here; f !== ''; ) { f = parentOf(f); over.unshift(f); }
  const path = document.getElementById('path');
  path.hidden = here === '';
  path.replaceChildren(...over.flatMap((f, i) => {
    const up = button(f === '' ? 'Files' : lastOf(f), '', () => openFolder(f));
    if (i) { const slash = document.createElement('span'); slash.textContent = '/'; return [slash, up]; }
    return [up];
  }));
  document.getElementById('here').textContent = here === '' ? 'Files' : lastOf(here);
  // Beside "Files": "New folder"; "Select", when there is more than one to choose from or a folder to move
  // one to; while they are chosen, how many are, all or none of them, "Move to" and "Remove", which asks how
  // many first; while "Move to" is asked, the folders they may go to; and what came of it.
  const word = words => { const s = document.createElement('span'); s.textContent = words; return s; };
  const tools = [];
  if (removing) {
    tools.push(word('Removing ' + Math.min(removing.at + 1, removing.names.length) + ' of ' + removing.names.length));
  } else if (shifting) {
    tools.push(word('Moving ' + many(shifting, 'document')));
  } else if (moving) {
    tools.push(word('Move ' + many(picked.size, 'document') + ' to'),
               ...goesTo().map(f => button(folderSays(f), 'to', () => moveThem(f))),
               button('Cancel', '', () => { moving = false; draw(); }));
  } else if (!picking) {
    if (removed) tools.push(word(removed));
    if (shown.length > 1 || (shown.length && goesTo().length))
      tools.push(button('Select', '', () => { picking = true; removed = ''; asking = null; making = false; renaming = null; folderAsking = null; draw(); }));
    tools.push(button('New folder', '', () => {
      making = true; typed = ''; toName = true; named = ''; renaming = null; folderAsking = null; folderFailed = {}; removed = ''; draw();
    }));
  } else if (sure) {
    tools.push(word('Remove ' + picked.size + (picked.size === 1 ? ' document?' : ' documents?')),
               button('Remove', 'err', removeThem), button('Keep', '', () => { sure = false; draw(); }));
  } else {
    const all = picked.size === shown.length;
    const remove = button('Remove', picked.size ? 'err' : '', () => { sure = true; draw(); });
    remove.disabled = !picked.size;
    tools.push(word(picked.size + ' selected'),
               button(all ? 'Select none' : 'Select all', '', () => { picked = new Set(all ? [] : names); draw(); }));
    if (goesTo().length) {
      const move = button('Move to', '', () => { moving = true; draw(); });
      move.disabled = !picked.size;
      tools.push(move);
    }
    tools.push(remove, button('Done', '', () => { picking = false; picked.clear(); draw(); }));
  }
  document.getElementById('tools').replaceChildren(...tools);
  // A row that asks for a folder's name: a new one's, or a new name for one. What is typed outlives the rows.
  let field = null;
  const naming = (what, done, cancel) => {
    const line = document.createElement('div'), says = document.createElement('span'), answers = document.createElement('footer');
    field = document.createElement('input');
    line.className = 'folder naming';
    field.type = 'text'; field.className = 'name'; field.value = typed; field.maxLength = 120; field.autocomplete = 'off';
    field.setAttribute('aria-label', what);
    field.addEventListener('input', () => { typed = field.value; });
    const go = () => {
      const name = field.value.trim(), why = nameRefused(name);
      if (why) { named = why; draw(); return; }
      done(name);
    };
    field.addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); go(); } else if (e.key === 'Escape') { e.preventDefault(); cancel(); }
    });
    says.textContent = named || what; says.className = named ? 'err' : '';
    answers.append(button(what === 'New folder' ? 'Make' : 'Save', 'lit', go), button('Cancel', '', cancel));
    line.append(field, says, answers);
    return line;
  };
  const folderRow = f => {
    if (f === renaming) return naming('Rename the folder', name => renameFolder(f, name), () => { renaming = null; named = ''; draw(); });
    // A tap anywhere on its row opens it, but on what is tapped in the row; and its name is reached by the keyboard.
    const line = document.createElement('div'), name = document.createElement('b'), says = document.createElement('span');
    line.className = 'folder';
    name.textContent = lastOf(f);
    name.tabIndex = 0;
    name.setAttribute('role', 'link');
    line.addEventListener('click', e => { if (!e.target.closest('button')) openFolder(f); });
    name.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); openFolder(f); } });
    says.textContent = hasSays(f);
    line.append(name, says);
    if (picking || removing || shifting) return line;
    if (f === folderAsking) {
      // Empty, it goes after one question. With anything in it, he says what becomes of that: it goes too,
      // or it is kept, and then it is in the folder over this one.
      const answers = document.createElement('footer'), not = () => { folderAsking = null; draw(); };
      line.className += ' asking';
      if (hasSays(f) === 'Empty') {
        says.textContent = 'Remove this folder?';
        answers.append(button('Remove', 'err', () => removeFolder(f, 'delete')), button('Keep', '', not));
      } else {
        says.textContent = 'Remove this folder? It has ' + hasSays(f) + '. Kept, what is in it goes to ' + folderSays(parentOf(f)) + '.';
        answers.append(button('Remove them too', 'err', () => removeFolder(f, 'delete')),
                       button('Keep them', '', () => removeFolder(f, 'keep')), button('Cancel', '', not));
      }
      line.append(answers);
    } else if (f === folderGoing) {
      says.textContent = 'Being removed';
    } else {
      if (f in folderFailed) { says.textContent = 'Not removed: ' + folderFailed[f]; says.className = 'err'; }
      const pen = button('', 'rename', () => {
        renaming = f; typed = lastOf(f); toName = true; named = ''; making = false; folderAsking = null; folderFailed = {}; removed = ''; draw();
      });
      const bin = button('', 'remove', () => { folderAsking = f; renaming = null; making = false; folderFailed = {}; removed = ''; draw(); });
      pen.setAttribute('aria-label', 'Rename ' + lastOf(f));
      bin.setAttribute('aria-label', 'Remove ' + lastOf(f));
      line.append(pen, bin);
    }
    return line;
  };
  const typing = document.activeElement && document.activeElement.classList.contains('name');
  const reading = firstThrough(listed);     // the one Aura is reading through now, if she reads any
  const rows = [];
  if (making && !picking) rows.push(naming('New folder', makeFolder, () => { making = false; named = ''; draw(); }));
  rows.push(...folders.filter(f => parentOf(f) === here).sort(byName).map(folderRow));
  rows.push(...shown.slice(0, shownUpTo).map(d => {
    const line = document.createElement('div'), name = document.createElement('b'), says = document.createElement('span');
    name.textContent = lastOf(d.name);
    if ('error' in d) { says.textContent = 'Cannot be used: ' + d.error; line.className = 'refused'; }
    else if (through(d)) { says.textContent = throughSays(d, reading); line.className = 'through'; }
    else if ('passages' in d) { says.textContent = 'Ready to be asked about'; line.className = 'ready'; }
    else { says.textContent = 'progress' in d ? 'Being read' : 'Waiting to be read'; line.className = 'reading'; }
    line.append(name, says);
    if (picking) {
      const on = picked.has(d.name), tick = document.createElement('i');
      const tapped = () => {
        if (removing || shifting) return;
        if (on) picked.delete(d.name); else picked.add(d.name);
        draw();
      };
      tick.className = 'box';
      line.className += on ? ' pick picked' : ' pick';
      line.tabIndex = 0;
      line.setAttribute('role', 'checkbox');
      line.setAttribute('aria-checked', on ? 'true' : 'false');
      line.addEventListener('click', tapped);
      line.addEventListener('keydown', e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); tapped(); } });
      if (removing && removing.names[removing.at] === d.name) says.textContent = 'Being removed';
      line.append(tick);
    } else if (d.name === asking) {
      const answers = document.createElement('footer');
      says.textContent = 'Remove?';
      line.className += ' asking';
      answers.append(button('Remove', 'err', () => removeIt(d.name)),
                     button('Keep', '', () => { asking = null; draw(); }));
      line.append(answers);
    } else if (d.name === going) {
      says.textContent = 'Being removed';
    } else {
      if (d.name in failed) { says.textContent = 'Not removed: ' + failed[d.name]; says.className = 'err'; }
      const bin = button('', 'remove', () => { asking = d.name; removed = ''; draw(); });
      bin.setAttribute('aria-label', 'Remove ' + lastOf(d.name));
      line.append(bin);
    }
    return line;
  }));
  if (shown.length > shownUpTo) {
    const rest = shown.length - shownUpTo;
    rows.push(button('Show ' + Math.min(rest, SHOWN_AT_ONCE) + ' more of ' + rest, 'more', () => { shownUpTo += SHOWN_AT_ONCE; draw(); }));
  }
  list.replaceChildren(...rows);
  if (field && (toName || typing)) { field.focus(); field.setSelectionRange(field.value.length, field.value.length); toName = false; }
  if (!rows.length) {
    const none = document.createElement('p');
    none.textContent = here === '' ? 'No documents yet' : 'Nothing in this folder yet';
    list.append(none);
  }
}

// What is done to a folder. The page says why it was not done, in the row it was asked in, and is drawn
// from what the puck lists after.
async function makeFolder(name) {
  const answer = await tell('/folders/make', { path: here ? here + '/' + name : name });
  await showDocuments();
  if (answer.ok) { making = false; named = ''; } else named = 'Not made: ' + answer.said;
  draw();
}

async function renameFolder(path, name) {
  const answer = name === lastOf(path) ? { ok: true } : await tell('/folders/rename', { path: path, to: name });
  await showDocuments();
  if (answer.ok) { renaming = null; named = ''; } else named = 'Not renamed: ' + answer.said;
  draw();
}

async function removeFolder(path, documents) {
  folderAsking = null; folderGoing = path;
  draw();
  const answer = await tell('/folders/remove', { path: path, documents: documents });
  await showDocuments();
  folderGoing = null;
  if (!answer.ok && folders.includes(path)) folderFailed[path] = answer.said;
  draw();
}

// Those chosen, into one folder, all of them or none: the puck takes none when one cannot go.
async function moveThem(to) {
  const names = shownDocuments().map(d => d.name).filter(name => picked.has(name));
  moving = false; shifting = names.length;
  draw();
  const answer = await tell('/move', { paths: names, to: to });
  await showDocuments();
  shifting = 0; picking = false; picked.clear();
  removed = answer.ok ? many(names.length, 'document') + ' moved to ' + folderSays(to) : 'Not moved: ' + answer.said;
  draw();
}

// The folders a summary report may be written of, beside "Write one now": those that have a document.
function whichFolders() {
  const which = document.getElementById('summary-of-which');
  const having = folders.filter(f => listed.some(d => under(pathOf(d), f))).sort(byName);
  if (which.dataset.of !== JSON.stringify(having)) {
    const was = which.value;
    which.dataset.of = JSON.stringify(having);
    which.replaceChildren(...['', ...having].map(f => {
      const o = document.createElement('option');
      o.value = f; o.textContent = f === '' ? 'All documents' : folderSays(f);
      return o;
    }));
    which.value = having.includes(was) ? was : '';
  }
  which.hidden = !having.length || document.getElementById('summary-now').hidden;
}

// The puck deletes the file, and forgets what it said within two seconds.
// Gives why it was not removed, or null.
async function removeOne(name) {
  try {
    const r = await fetch(location.origin + '/remove?name=' + encodeURIComponent(name), { method: 'POST' });
    return r.ok ? null : (await r.json()).error;
  } catch(e) {
    return 'connection error';
  }
}

async function removeIt(name) {
  asking = null; going = name;
  draw();
  const why = await removeOne(name);
  await showDocuments();
  going = null;
  if (why !== null && listed.some(d => d.name === name)) failed[name] = why;
  draw();
}

// Those chosen, one after another, as the puck takes them: one that is not removed does not stop the
// rest. At the end it is said how many went, and each that stayed says why in its row.
async function removeThem() {
  const names = shownDocuments().map(d => d.name).filter(name => picked.has(name));
  const not = {};
  sure = false; removing = { names: names, at: 0 };
  for (; removing.at < names.length; removing.at++) {
    draw();
    const why = await removeOne(names[removing.at]);
    if (why !== null) not[names[removing.at]] = why;
  }
  await showDocuments();
  const stayed = names.filter(name => name in not && listed.some(d => d.name === name));
  for (const name of stayed) failed[name] = not[name];
  const gone = names.length - stayed.length;
  removed = gone + (gone === 1 ? ' document removed' : ' documents removed') + (stayed.length ? ', ' + stayed.length + ' not' : '');
  removing = null; picking = false; picked.clear();
  draw();
}

// The way out, of the chat and of her documents both (the user, 1 January). It asks first: after it this
// browser needs her passcode again, and for her documents the code on her screen.
const out = document.getElementById('out');
const leaving = document.getElementById('leaving');
const left = document.getElementById('left');
out.addEventListener('click', () => { left.textContent = ''; leaving.hidden = false; out.hidden = true; });
document.getElementById('stay').addEventListener('click', () => { leaving.hidden = true; out.hidden = false; });
document.getElementById('leave').addEventListener('click', async () => {
  let why = null;
  try {
    // Her documents' stay first, which the puck may refuse to end: the chat's is then left as it is too. It is
    // asked whether or not Files was opened here: a browser that came by the code has a stay all the same.
    // (One that has none, or whose stay is over by now, is answered 401, which is as good as ended.)
    const r = await fetch(location.origin + '/leave', { method: 'POST' });
    if (!r.ok && r.status !== 401) why = String((await r.json()).error);
    if (why === null) {
      const chatLeft = await fetch(location.origin + '/chat/leave', { method: 'POST' });
      if (!chatLeft.ok) why = String((await chatLeft.json()).error);
    }
  } catch(e) {
    why = 'connection error';
  }
  if (why !== null) { left.textContent = 'Not signed out: ' + why; return; }
  try { localStorage.removeItem(UNSENT); } catch(e) {}
  location.replace('/');            // the page anew, which asks for her passcode
});

// The user's name, as the puck has it.
const who = document.getElementById('name');
const saved = document.getElementById('saved');
document.getElementById('who').addEventListener('submit', async e => {
  e.preventDefault();
  const say = (text, kind) => { saved.textContent = text; saved.className = kind; };
  try {
    const r = await fetch(location.origin + '/user', { method: 'POST', body: JSON.stringify({ name: who.value }) });
    const j = await r.json();
    if (r.ok) { who.value = j.name; say('saved', 'ok'); }
    else say(j.error, 'err');
  } catch(e) {
    say('connection error', 'err');
  }
});

// --- The summary reports ---------------------------------------------------------------------------
// Chat, Files and Reports are three views of this one page, and which is shown is in the address, after
// the `#`: nothing, or `#chat`, is the chat, which the page opens on (the user, 1 January); `#files` is the
// documents; `#reports` is the list of summaries and `#reports/ID` is one of them, to be read. So the
// browser's own way back goes from a summary to the list and from the list to where he was. On a puck
// that has no passcode nobody can write to her here, and the page opens on the files.
// What Aura wrote is her words about his documents, and every character of it, and of what the puck
// says about it, is put into the page as text (textContent): nothing of it is ever read as markup.
const el = id => document.getElementById(id);
const tabFiles = el('tab-files'), tabReports = el('tab-reports'), tabChat = el('tab-chat');
let sums = null;          // what the puck last said of the summaries (GET /digests),
let sumsDrawn = null;     // and what the rows were last made from
let sumsAsked = 0, sumsAgain = null;
let sumAsking = null;     // the id of the one whose row asks "Remove?",
let sumGoing = null;      // and of the one the puck is being asked to remove
let sumFailed = {};       // id -> why it could not be removed, until the puck is asked again
let wanted = false;       // he asked for one here, and she has not begun it yet
let sumSaid = '';         // beside "Reports": what came of asking for one, when it did not reach her
let opened = null;        // the id of the summary that is read, or null
let openedSure = false;   // its "Remove?" is asked

const shown = () => {     // { reports, id } from the address
  const at = location.hash.slice(1).split('/');
  let id = null;
  if (at[0] === 'reports' && at.length > 1) { try { id = decodeURIComponent(at.slice(1).join('/')); } catch(e) {} }
  const reports = at[0] === 'reports', files = at[0] === 'files' || (noPasscode && !reports && at[0] !== 'chat');
  return { reports: reports, files: files, chat: !reports && !files, id: id || null };
};
tabFiles.addEventListener('click', () => { location.hash = 'files'; });
tabReports.addEventListener('click', () => { location.hash = 'reports'; });
tabChat.addEventListener('click', () => { location.hash = 'chat'; if (noPasscode) enter(); });    // she may have one by now
el('summary-back').addEventListener('click', () => { location.hash = 'reports'; });

// An hour of the day as the puck's face says the time, with which half of the day: "1:00 AM".
const hourSays = (hour, minute) => (hour % 12 || 12) + ':' + String(minute || 0).padStart(2, '0') + (hour < 12 ? ' AM' : ' PM');
const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
// When a summary was written, as the puck's clock had it: "Sunday 20 December, 1:14 AM". '' for what is no time.
function whenSays(iso) {
  const t = /^([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2})/.exec(String(iso || ''));
  if (!t || +t[2] < 1 || +t[2] > 12 || +t[4] > 23) return '';
  return DAYS[new Date(+t[1], +t[2] - 1, +t[3]).getDay()] + ' ' + (+t[3]) + ' ' + MONTHS[+t[2] - 1] + ', ' + hourSays(+t[4], +t[5]);
}
const ofDocuments = n => n === 1 ? '1 document' : n + ' documents';
const percent = d => Math.floor(Math.min(100, Math.max(0, Number(d.done) || 0)));
// What a summary's row says of what is becoming of it.
function stateSays(d) {
  return d.state === 'ready' ? (d.unread === true ? 'Ready to read, not opened yet' : 'Ready to read')
       : d.state === 'writing' ? 'Being written, ' + percent(d) + '%'
       : d.state === 'stopped' ? 'Stopped at ' + percent(d) + '%. ' + goesOn(d)
       : d.state === 'failed' ? 'Could not be finished' + (d.why ? ': ' + d.why : '')
       : '';
}
// When a stopped one goes on. One asked for here goes on when she is open again, whatever the hours and
// the switch; one of the night goes on the next night. A folder's is only ever asked for here. A row that
// does not say which it is (`asked_now`) is told in words that hold for both.
const goesOn = d => d.asked_now === true || String(d.folder || '') !== '' ? 'She goes on with it when she is open again.'
                  : d.asked_now === false ? 'She goes on with it the next night.'
                  : 'She goes on with it when she can.';
const titleOf = d => String(d.title || '').trim() || 'Summary report';
// Her text in paragraphs: the runs of lines between empty ones, each with its lines as she broke them.
const LINE = String.fromCharCode(10);
function paragraphsOf(text) {
  const runs = [[]];
  for (const line of String(text || '').split(LINE)) {
    if (line.trim()) runs[runs.length - 1].push(line.trimEnd());
    else if (runs[runs.length - 1].length) runs.push([]);
  }
  return runs.filter(run => run.length).map(run => run.join(LINE));
}

for (const which of ['summary-from', 'summary-to']) {
  for (let hour = 0; hour < 24; hour++) {
    const o = document.createElement('option');
    o.value = hour; o.textContent = hourSays(hour);
    el(which).append(o);
  }
  el(which).addEventListener('change', () => setSummaries({ [which === 'summary-from' ? 'from' : 'to']: Number(el(which).value) }));
}
el('summary-on').addEventListener('click', () => { if (sums) setSummaries({ on: !sums.on }); });

// Says to the puck and gives { ok, said }: what it answered, or why it did not take it.
async function tell(path, body) {
  try {
    const r = await fetch(location.origin + path, body === undefined ? { method: 'POST' } : { method: 'POST', body: JSON.stringify(body) });
    const said = await r.json();
    return r.ok ? { ok: true, said: said } : { ok: false, said: r.status === 423 ? 'Aura is locked' : String(said.error || 'refused') };
  } catch(e) {
    return { ok: false, said: 'connection error' };
  }
}

// The switch, or one of the two hours. The puck answers with the whole of what it has, which is shown.
async function setSummaries(what) {
  const mine = ++sumsAsked;
  const answer = await tell('/digests/settings', what);
  if (mine !== sumsAsked) return;
  el('summary-set').textContent = answer.ok ? '' : 'Not changed: ' + answer.said;
  if (answer.ok && Array.isArray(answer.said.digests)) { sums = answer.said; drawSummaries(); }
  else showSummaries();
}

// One is wanted: "Write a new one" to her question, and "Write one now". She begins it when nobody is
// using her, so nothing in the list changes at once, and the page says that she will.
async function writeOne(folder) {
  const answer = await tell('/digests/now', folder ? { folder: folder } : undefined);
  wanted = answer.ok;
  sumSaid = answer.ok ? '' : 'Not asked for: ' + answer.said;
  await showSummaries();
  drawSummaries();
}
el('summary-now').addEventListener('click', () => writeOne(el('summary-of-which').value));
el('summary-yes').addEventListener('click', () => writeOne(''));
el('summary-no').addEventListener('click', async () => {
  const answer = await tell('/digests/not_now');
  sumSaid = answer.ok ? '' : 'Not taken: ' + answer.said;
  await showSummaries();
  drawSummaries();
});

// What the puck has of the summaries. Asked whenever the documents that are listed have changed, the
// first time among them (for the mark beside "Reports": she asks whether a new one is wanted), and again
// and again while the reports are shown: one is written, or stopped, or ready, or she is locked or
// opened, and the page follows. Asking is not doing something: it keeps no stay alive.
async function showSummaries() {
  const mine = ++sumsAsked;
  clearTimeout(sumsAgain);
  let found = null;
  try {
    found = await (await fetch(location.origin + '/digests', { cache: 'no-store' })).json();
  } catch(e) {}
  if (mine !== sumsAsked) return;
  if (shown().reports && !document.hidden) sumsAgain = setTimeout(showSummaries, __DIGESTS_EVERY_MS__);
  // An answer that is no list (the puck is not reached, or this browser's stay is over): what is shown stays.
  if (!found || !Array.isArray(found.digests)) return;
  const said = Object.keys(sumFailed).length > 0;
  sums = found;
  sumFailed = {};
  if (said || JSON.stringify(sums) !== sumsDrawn) drawSummaries();
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && filesIn === true) showSummaries(); });

// The reports' view, from what the puck last said. Drawn anew only when that changed, as the files are.
function drawSummaries() {
  if (!sums) return;
  sumsDrawn = JSON.stringify(sums);
  const rows = sums.digests.filter(d => d && typeof d.id === 'string');
  if (sums.now || rows.some(d => d.state === 'writing')) wanted = false;      // she has begun it
  if (!rows.some(d => d.id === sumAsking)) sumAsking = null;
  const asks = sums.asks === true && !wanted && !sums.locked;
  const unread = rows.some(d => d.state === 'ready' && d.unread === true);
  el('tab-mark').hidden = !(asks || unread) || !!sums.locked;     // she asks, or one has not been opened yet
  el('summaries-locked').hidden = !sums.locked;
  el('summaries-open').hidden = el('summaries-about').hidden = !!sums.locked;
  showPart();
  // She is locked: that, and nothing of what she wrote. One that was being read is put away, and is
  // fetched again when she has been opened.
  if (sums.locked) {
    el('digests').replaceChildren();
    return;
  }
  const on = sums.on === true, toggle = el('summary-on');
  toggle.setAttribute('aria-checked', on ? 'true' : 'false');
  el('summary-hours').classList.toggle('off', !on);
  for (const [which, hour] of [['summary-from', sums.from], ['summary-to', sums.to]]) {
    if (document.activeElement !== el(which)) el(which).value = String(hour);   // not under a finger
  }
  el('summary-when').textContent = on
      ? 'She writes it in these hours, while nobody is using her. When your documents change after that, she asks you before she writes a new one.'
      : 'Off. She writes one only when you ask for it here.';
  el('summary-asks').hidden = !asks;
  el('summary-said').textContent = sumSaid || (wanted ? 'Asked for. She begins when nobody has used her for a while.' : '');
  el('summary-said').className = sumSaid ? 'err' : '';
  el('summary-now').hidden = wanted || asks || !!sums.now;
  whichFolders();
  const button = (words, kind, tapped) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = kind; b.textContent = words;
    b.addEventListener('click', tapped);
    return b;
  };
  el('digests').replaceChildren(...rows.map(d => {
    const line = document.createElement('div'), name = document.createElement('b'), says = document.createElement('span'), when = document.createElement('span');
    const state = ['ready', 'writing', 'stopped', 'failed'].includes(d.state) ? d.state : 'failed';
    line.className = state;
    if (state === 'ready') {
      // All of the row opens it: the link is its name, and lies over the row.
      const link = document.createElement('a');
      link.href = '#reports/' + encodeURIComponent(d.id);
      link.textContent = titleOf(d);
      name.append(link);
    } else {
      name.textContent = titleOf(d);
    }
    says.textContent = stateSays(d);
    if (state === 'ready' && d.unread === true) {
      const light = document.createElement('i');      // not opened yet: the tab's light, before the words
      light.className = 'new';
      says.prepend(light);
    }
    if (state === 'writing') {
      const turns = document.createElement('i');
      turns.className = 'turns';
      turns.setAttribute('aria-hidden', 'true');
      says.prepend(turns);
    }
    when.textContent = whenSays(d.made || d.began);
    line.append(name, says, when);
    if (String(d.folder || '') !== '') {
      const of = document.createElement('span');
      of.className = 'of';
      of.textContent = 'From the folder ' + folderSays(String(d.folder));
      line.append(of);
    }
    if (state === 'writing' || state === 'stopped') {
      const bar = document.createElement('div');
      bar.className = 'bar';
      bar.append(document.createElement('i'));
      bar.firstChild.style.width = percent(d) + '%';
      line.append(bar);
    }
    if (d.changed_since === true && state === 'ready') {
      const since = document.createElement('span');
      since.className = 'since';
      since.textContent = 'Your documents have changed since.';
      line.append(since);
    }
    if (d.id === sumAsking) {
      const answers = document.createElement('footer');
      says.textContent = 'Remove?';
      line.className += ' asking';
      answers.append(button('Remove', 'err', () => removeSummary(d.id)),
                     button('Keep', '', () => { sumAsking = null; drawSummaries(); }));
      line.append(answers);
    } else if (d.id === sumGoing) {
      says.textContent = 'Being removed';
    } else {
      if (d.id in sumFailed) { says.textContent = 'Not removed: ' + sumFailed[d.id]; says.className = 'err'; }
      const bin = button('', 'remove', () => { sumAsking = d.id; drawSummaries(); });
      bin.setAttribute('aria-label', 'Remove ' + titleOf(d));
      line.append(bin);
    }
    return line;
  }));
  if (!rows.length) {
    const none = document.createElement('p');
    none.textContent = 'No summary report yet';
    el('digests').append(none);
  }
}

// The puck forgets the summary. Gives why it was not removed, or null.
async function removeSummary(id) {
  sumAsking = null; sumGoing = id;
  drawSummaries();
  const answer = await tell('/digests/remove?id=' + encodeURIComponent(id));
  await showSummaries();
  sumGoing = null;
  if (!answer.ok && sums && sums.digests.some(d => d.id === id)) sumFailed[id] = answer.said;
  drawSummaries();
  return answer.ok ? null : answer.said;
}

// One summary, to be read: `one` is what the puck gave of it, `null` puts the page away, and a string
// is why it is not shown. Her words are set as text, a paragraph for each run of lines.
function showSummary(one) {
  const text = el('summary-text'), does = el('summary-does');
  const button = (words, kind, tapped) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = kind; b.textContent = words;
    b.addEventListener('click', tapped);
    return b;
  };
  text.replaceChildren(); does.replaceChildren(); el('summary-documents').replaceChildren();
  el('summary-left-out').textContent = ''; el('summary-about').textContent = '';
  el('summary-changed').hidden = true; el('summary-of').hidden = true; el('summary-of').open = false;
  el('summary-title').textContent = one === null ? '' : typeof one === 'string' ? 'Summary report' : titleOf(one);
  if (one === null) return;
  if (typeof one === 'string') { el('summary-about').textContent = one; return; }
  const row = sums && sums.digests.find(d => d.id === one.id);
  const names = Array.isArray(one.documents) ? one.documents.map(String) : [];
  el('summary-about').textContent = [String(one.kind || '').trim(), String(one.folder || '') ? 'From the folder ' + folderSays(String(one.folder)) : '',
                                      whenSays(one.made), ofDocuments(names.length)].filter(Boolean).join(' · ');
  el('summary-changed').hidden = !(row && row.changed_since === true);
  for (const section of Array.isArray(one.sections) ? one.sections : []) {
    if (String(section.title || '').trim()) {
      const h = document.createElement('h2');
      h.textContent = String(section.title).trim();
      text.append(h);
    }
    for (const lines of paragraphsOf(section.text)) {
      const p = document.createElement('p');
      p.textContent = lines;
      text.append(p);
    }
  }
  const out = Number(one.left_out) || 0;
  el('summary-left-out').textContent = !out ? ''
      : (out === 1 ? 'One sentence was left out: it had a figure' : out + ' sentences were left out: they had figures') + ' that Aura did not find in your documents.';
  el('summary-of').hidden = !names.length;
  el('summary-of-says').textContent = 'Written from ' + ofDocuments(names.length);
  el('summary-documents').replaceChildren(...names.map(name => { const li = document.createElement('li'); li.textContent = name; return li; }));
  // Kept as a file by the browser's own printing, which saves a PDF.
  if (openedSure) {
    const ask = document.createElement('span');
    ask.textContent = 'Remove this summary report?';
    does.append(ask, button('Remove', 'err', async () => {
      const why = await removeSummary(one.id);
      openedSure = false;
      if (why === null) { location.hash = 'reports'; return; }
      showSummary(one);
      const not = document.createElement('span');
      not.className = 'err'; not.textContent = 'Not removed: ' + why;
      does.prepend(not);
    }), button('Keep', '', () => { openedSure = false; showSummary(one); }));
  } else {
    does.append(button('Print or save', 'lit', () => window.print()),
                button('Remove', '', () => { openedSure = true; showSummary(one); }));
  }
}

async function openSummary(id) {
  opened = id; openedSure = false;
  showSummary('');
  let r = null, one = null;
  try {
    r = await fetch(location.origin + '/digests/one?id=' + encodeURIComponent(id), { cache: 'no-store' });
    one = await r.json();
  } catch(e) {}
  if (opened !== id) return;                // another was opened, or the list, meanwhile
  if (r && r.status === 423) { showSummary('Aura is locked.'); showSummaries(); return; }     // locked meanwhile: the list's part says so
  if (!r || !one) showSummary('It could not be fetched: connection error.');
  else if (!r.ok) showSummary(r.status === 404 ? 'This summary report is no longer kept.' : 'It could not be fetched: ' + String(one.error || 'refused') + '.');
  else showSummary(one);
}

// Which part of the reports is shown, from the address: the list, or one summary. While she is locked
// it is the list's part, which says that she is, whatever the address: nothing of what she wrote is shown.
function showPart() {
  const at = shown(), one = at.reports && at.id !== null && filesIn === true && !(sums && sums.locked);
  el('summaries').hidden = one;
  el('summary').hidden = !one;
  if (!one) { opened = null; showSummary(null); }
  else if (at.id !== opened) openSummary(at.id);
}

// --- The chat ----------------------------------------------------------------------------------------
// The same conversation as the one spoken at the puck: what he writes here is answered here, in writing,
// and a turn spoken at the puck comes here too, with her answer as she says it. The puck is asked what
// changed since it was last asked (GET /chat?after=AT), every half second while an answer is still to
// come and every two while none is, and only while the chat is shown. Every character said, his and
// hers, is put into the page as text (textContent), as her summaries are.
const turns = el('turns'), chatLine = el('chat-line'), chatSend = el('chat-send');
let chat = new Map();     // n -> the turn, as the puck last said it
let chatAt = 0;           // the number of the last change the puck said
let chatIn = null;        // let in by her passcode: null until the puck has said, then true, or false while it wants it
let noPasscode = false;   // the puck has none: nobody is let in to the chat, and the page is her documents', by the code
let entered = false;      // past the page that asks for her passcode (or there is none to ask for)
let chatWait = null;      // the countdown after too many wrong passcodes
let chatAsked = 0, chatAgain = null;
let chatDrawn = null;     // what the turns were last drawn from
let chatSending = false;

async function showChat() {
  const mine = ++chatAsked;
  clearTimeout(chatAgain);
  let r = null, found = null;
  try {
    r = await fetch(location.origin + '/chat?after=' + chatAt, { cache: 'no-store' });
    found = await r.json();
  } catch(e) {}
  if (mine !== chatAsked) return;
  if (shown().chat && !document.hidden) {
    chatAgain = setTimeout(showChat, [...chat.values()].some(t => !t.done) ? __CHAT_WAITING_EVERY_MS__ : __CHAT_EVERY_MS__);
  }
  if (r && r.status === 401) { chatIn = false; if (entered && !noPasscode) enter(); else drawChat(); return; }
  // An answer that is no list (the puck is not reached): what is shown stays.
  if (!found || !Array.isArray(found.turns)) return;
  chatIn = true;
  for (const t of found.turns) if (t && Number.isInteger(t.n)) chat.set(t.n, t);
  if (Number.isInteger(found.at)) chatAt = found.at;
  drawChat();
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden || !entered || !shown().chat) return;
  if (noPasscode) enter(); else showChat();         // a puck that had no passcode may have one by now
});

// The turns, from what the puck last said. Drawn anew only when that changed; the newest is kept in sight
// when it was in sight, and not when he has scrolled back to read.
function drawChat() {
  el('chat-unset').hidden = !noPasscode;
  const shut = el('chat-open').hidden;
  el('chat-open').hidden = chatIn !== true;
  if (shut && chatIn === true && chatLine.value && !el('chat').hidden) fitLine();     // a line carried over a load
  const list = [...chat.values()].sort((a, b) => a.n - b.n);
  el('chat-none').hidden = chatIn !== true || list.length > 0;
  const answering = list.some(t => !t.done);
  chatSend.disabled = chatSending || answering;
  const now = JSON.stringify([chatIn, list]);
  if (now === chatDrawn) return;
  chatDrawn = now;
  const atEnd = turns.scrollHeight - turns.scrollTop - turns.clientHeight < 40;
  const made = [];
  const add = (cls, text) => { const e = document.createElement('div'); e.className = cls; e.textContent = text; made.push(e); return e; };
  for (const t of list) {
    add('asked', String(t.asked || ''));
    if (t.by === 'spoken') add('by', 'Said at Aura');
    const answer = (Array.isArray(t.answer) ? t.answer : []).map(String).join(' ');
    if (t.refused) add('answer refused', String(t.refused));
    else if (answer) add('answer', answer);
    else if (!t.done) {
      const dots = add('answer', '');
      dots.setAttribute('aria-label', 'Aura is answering');
      const d = document.createElement('span'); d.className = 'dots';
      for (let i = 0; i < 3; i++) d.appendChild(document.createElement('i'));
      dots.appendChild(d);
    }
  }
  turns.replaceChildren(...made);
  if (atEnd) turns.scrollTop = turns.scrollHeight;
}

// The line he wrote, sent. It shows at once, with the dots under it, and the puck's answers follow.
async function sendLine() {
  const text = chatLine.value.trim();
  const said = el('chat-said');
  if (!text || chatSending || chatSend.disabled) return;
  chatSending = true;
  drawChat();
  let r = null, j = {};
  try {
    r = await fetch(location.origin + '/chat', { method: 'POST', body: JSON.stringify({ text: text }) });
    j = await r.json();
  } catch(e) {}
  chatSending = false;
  if (r && r.ok && Number.isInteger(j.n)) {
    said.textContent = '';
    chatLine.value = '';
    fitLine();
    if (!chat.has(j.n)) chat.set(j.n, { n: j.n, by: 'typed', asked: text, answer: [], done: false, refused: '' });
    turns.scrollTop = turns.scrollHeight;
    drawChat();
    turns.scrollTop = turns.scrollHeight;
    showChat();
    return;
  }
  if (r && r.status === 401) { chatIn = false; enter(); return; }
  said.textContent = !r ? 'Not sent: the puck is not reached.' : 'Not sent: ' + String(j.error || 'refused');
  drawChat();
  showChat();
}
el('chat-form').addEventListener('submit', e => { e.preventDefault(); sendLine(); });
// Enter sends, as in any chat; Shift and Enter begin a new line. Not while a phone's keyboard composes a word.
chatLine.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendLine(); }
});
// The field grows with what is written, up to a few lines, and then scrolls.
function fitLine() { chatLine.style.height = 'auto'; chatLine.style.height = chatLine.scrollHeight + 2 + 'px'; }
chatLine.addEventListener('input', () => { fitLine(); if (el('chat-said').textContent) el('chat-said').textContent = ''; });
// A line that was being written when the page was loaded anew (her documents' stay was over): here again, and kept nowhere.
try {
  const written = sessionStorage.getItem(WRITTEN);
  sessionStorage.removeItem(WRITTEN);
  if (written) chatLine.value = written.slice(0, __CHAT_LINE_CHARS__);
} catch(e) {}

// Her passcode, which the page asks for before it shows anything else, sent once it is six digits. What the puck says of a wrong one is said under it; after too many
// it says how long to wait, and that is counted down here, with the button held until it is over.
const passcode = el('chat-passcode'), chatBy = el('chat-by'), asksSaid = el('chat-asks-said');
function passcodeReady() { chatBy.disabled = chatWait !== null || !/^[0-9]{6}$/.test(passcode.value); }
passcode.addEventListener('input', () => {
  passcode.value = passcode.value.replace(/[^0-9]/g, '').slice(0, 6);
  if (chatWait === null) asksSaid.textContent = '';
  passcodeReady();
  if (!chatBy.disabled) sendPasscode();
});
el('chat-asks').addEventListener('submit', e => { e.preventDefault(); sendPasscode(); });
passcodeReady();
async function sendPasscode() {
  if (chatBy.disabled) return;
  chatBy.disabled = true;
  let r = null, j = {};
  try {
    r = await fetch(location.origin + '/chat/pair', { method: 'POST', body: JSON.stringify({ passcode: passcode.value }) });
    j = await r.json();
  } catch(e) {}
  passcode.value = '';
  if (r && r.ok) { asksSaid.textContent = ''; chatIn = null; passcodeReady(); await enter(); return; }
  if (r && r.status === 429) {
    let left = Math.max(1, Math.round(Number(j.wait_s) || 1));
    clearInterval(chatWait);
    const tell = () => { asksSaid.textContent = 'Try again in ' + left + (left === 1 ? ' second.' : ' seconds.'); };
    tell();
    chatWait = setInterval(() => {
      left -= 1;
      if (left > 0) { tell(); return; }
      clearInterval(chatWait); chatWait = null; asksSaid.textContent = ''; passcodeReady(); passcode.focus();
    }, 1000);
  } else {
    asksSaid.textContent = !r ? 'Not sent: the puck is not reached.' : String(j.error || 'Not taken.');
    passcode.focus();
  }
  passcodeReady();
}

// The room and the code on her screen, which her documents are opened by: asked for in the place of Files and
// of Reports, when one of them is opened in a browser that is not let in to them (the user, 1 January: "clking
// document tab then shows the room secure/code generated by puck ... rather than being shown at initial log
// in"). What the puck says of a code it does not take is said under it, in the puck's words.
const codeRoom = el('code-room'), codeDigits = el('code-digits'), codeBy = el('code-by'), codeSaid = el('code-said');
let codeSending = false;
function codeReady() {
  codeBy.disabled = codeSending || codeRoom.getAttribute('aria-checked') !== 'true' || !/^[0-9]{6}$/.test(codeDigits.value);
}
codeRoom.addEventListener('click', () => {
  const on = codeRoom.getAttribute('aria-checked') !== 'true';
  codeRoom.setAttribute('aria-checked', on ? 'true' : 'false');
  codeSaid.textContent = '';
  codeReady();
  if (on) codeDigits.focus();
});
codeDigits.addEventListener('input', () => {
  codeDigits.value = codeDigits.value.replace(/[^0-9]/g, '').slice(0, 6);
  codeSaid.textContent = '';
  codeReady();
});
el('code-asks').addEventListener('submit', e => { e.preventDefault(); sendCode(); });
codeReady();
async function sendCode() {
  if (codeBy.disabled) return;
  codeSending = true;
  codeReady();
  let r = null, j = {};
  try {
    r = await fetch(location.origin + '/documents/pair', { method: 'POST', body: JSON.stringify({ room: true, code: codeDigits.value }) });
    j = await r.json();
  } catch(e) {}
  codeSending = false;
  codeDigits.value = '';
  if (r && r.ok) {
    codeSaid.textContent = '';
    codeRoom.setAttribute('aria-checked', 'false');
    codeReady();
    filesIn = true;
    docsBegin();
    showView();
    return;
  }
  codeSaid.textContent = !r ? 'Not sent: the puck is not reached.' : String(j.error || 'Not taken.');
  codeReady();
  codeDigits.focus();
}

// The way in: her passcode, before anything else (the user, 1 January: "trying to access dashboard should ask
// for puck passcode and defeualt to starting in chat interface"). The puck says whether this browser has given
// it (GET /chat answers 401 until it has). A puck that has none says so to a passcode that is no passcode
// (409, and nothing is counted as a wrong one): there is nothing to ask for then, the chat says that she
// has none, and her documents are opened by the code on her screen, as they always were.
let enterAgain = null;
async function enter() {
  clearTimeout(enterAgain);
  if (chatIn !== true) {
    let r = null;
    try { r = await fetch(location.origin + '/chat?after=' + chatAt, { cache: 'no-store' }); } catch(e) {}
    if (r && r.ok) chatIn = true;
    else if (r && r.status === 401) {
      chatIn = false;
      let asked = null;
      try { asked = await fetch(location.origin + '/chat/pair', { method: 'POST', body: '{}' }); } catch(e) {}
      noPasscode = !!asked && asked.status === 409;
    } else {
      // The puck is not reached: asked again in a moment, and the page asks for her passcode meanwhile.
      chatIn = false;
      enterAgain = setTimeout(() => { if (!entered) enter(); }, 2000);
    }
  }
  entered = chatIn === true || noPasscode;
  showView();
}

// Which of the views is shown, from the address; or, before her passcode is given, the page that asks for it.
function showView() {
  const at = shown();
  const docs = at.files || at.reports;          // what the code on her screen opens
  const asksCode = entered && docs && filesIn === false;
  document.body.classList.toggle('gated', !entered);
  const gateWas = el('gate').hidden;
  el('gate').hidden = entered;
  el('code').hidden = !asksCode;
  el('files').hidden = !(entered && at.files && filesIn === true);
  el('reports').hidden = !(entered && at.reports && filesIn === true);
  el('chat').hidden = !(entered && at.chat);
  tabFiles.setAttribute('aria-selected', at.files ? 'true' : 'false');
  tabReports.setAttribute('aria-selected', at.reports ? 'true' : 'false');
  tabChat.setAttribute('aria-selected', at.chat ? 'true' : 'false');
  if (!entered) {
    clearTimeout(sumsAgain);
    clearTimeout(chatAgain);
    if (gateWas) { passcode.value = ''; passcodeReady(); passcode.focus(); }
    return;
  }
  if (docs && filesIn === null) stillLetIn();
  if (asksCode) el('code-of').textContent = at.reports ? 'Reports' : 'Files';
  showPart();
  if (at.reports && filesIn === true) showSummaries(); else clearTimeout(sumsAgain);
  // (A puck without a passcode is not asked for the turns: it lets nobody in to them.)
  if (at.chat) {
    if (noPasscode) clearTimeout(chatAgain); else showChat();
    drawChat();
    if (chatIn === true && chatLine.value) fitLine();
  } else clearTimeout(chatAgain);
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', showView);
window.addEventListener('beforeprint', () => { el('summary-of').open = true; });     // on paper with what it was written from
enter();
</script>
</body>
</html>
""")

# What a browser that has not been let in is shown. The script only arranges
# the form: the six boxes stay hidden until the slide or the switch sets
# `room` to 1, and are then written into the one field the server already
# reads. Connect stays quiet until all six are typed.
_PAIR_HTML = _drawn("""\
<!DOCTYPE html>
<html>
<head>
__HEAD__
<style>
  __LOOK__
  /* For a phone first: AuraVision's mark and name as the website's first page has them, what to do,
     and under it the slide, the digits and Connect, in one column. */
  body { display: flex; justify-content: center; align-items: center; }
  form {
    display: grid; grid-template-columns: minmax(0, 1fr); gap: 32px;
    width: 100%; max-width: 420px; padding: 40px 24px 48px; text-align: center;
  }
  .brand { flex-direction: column; gap: 20px; font-size: 12px; letter-spacing: 0.52em; }
  .brand img { width: 96px; height: 96px; }
  .brand span { margin-right: -0.52em; }                /* the room after the last letter is not part of the name */
  h1 { margin-top: 28px; }
  p { margin-top: 12px; font-size: 16px; color: var(--muted); }
  .panel { display: flex; flex-direction: column; }
  /* Six boxes, as the screen shows the digits. Hidden until the room is confirmed, then a wider gap after the third. */
  .digits { display: none; justify-content: center; gap: 8px; margin-top: 24px; order: 2; }
  .digits.on { display: flex; }
  .digits input {
    width: 48px; height: 64px; padding: 0; text-align: center;
    font-size: 32px; font-weight: 500; font-variant-numeric: tabular-nums;
  }
  .digits input:nth-child(4) { margin-left: 8px; }
  /* The slide. The words sit in the track and the knob starts at the left, as a phone is turned off.
     A computer (a fine pointer) gets the switch below instead: there it is a click. */
  label.track {
    position: relative; display: block; order: 1; height: 60px; touch-action: none;
    background: var(--panel); border: 2px solid var(--rule); border-radius: 30px;
  }
  label.track span {
    position: absolute; inset: 0; z-index: 1; display: flex; align-items: center; justify-content: center;
    font-size: 16px; color: var(--muted); pointer-events: none;
  }
  label.track b {
    position: absolute; z-index: 2; top: 6px; left: 6px; width: 44px; height: 44px;
    border-radius: 22px; background: var(--ember); pointer-events: none;
  }
  label.track b::after {
    content: ""; position: absolute; top: 16px; left: 15px; width: 10px; height: 10px;
    border-right: 3px solid var(--on-ember); border-bottom: 3px solid var(--on-ember); transform: rotate(-45deg);
  }
  label.track input { position: absolute; width: 1px; height: 1px; margin: 0; padding: 0; border: 0; opacity: 0; }
  label.track:focus-within { border-color: var(--ember); }
  label.track b, label.track span { transition: left 0.25s var(--settles), opacity 0.25s var(--settles); }
  label.track.held b, label.track.held span { transition: none; }
  label.track.done { background: var(--ember); border-color: var(--ember); }
  label.track.done b { background: var(--on-ember); }
  label.track.done b::after { border-color: var(--ember); }
  label.track.done span { color: var(--on-ember); font-weight: 500; opacity: 1; }
  .switch { display: none; order: 1; }
  @media (pointer: fine) {
    label.track { display: none; }
    .switch {
      position: relative; display: flex; align-items: center; justify-content: space-between;
      padding: 0 14px 0 24px; height: 60px; text-align: left; cursor: pointer;
      background: var(--panel); border: 1px solid var(--rule); border-radius: 30px;
      font-size: 16px; color: var(--ink);
    }
  }
  .switch input { position: absolute; width: 1px; height: 1px; opacity: 0; }
  .switch i {
    position: relative; width: 52px; height: 32px; flex: none; border-radius: 16px; background: var(--rule);
  }
  .switch i::after {
    content: ""; position: absolute; top: 3px; left: 3px; width: 26px; height: 26px;
    border-radius: 13px; background: var(--ink);
  }
  .switch input:checked + i { background: var(--ember); }
  .switch input:checked + i::after { left: 23px; background: var(--on-ember); }
  .switch input:focus-visible + i { outline: 2px solid var(--ember); outline-offset: 3px; }
  /* Quiet until all six digits are typed. `.lit` is the one thing to do next. */
  button { order: 3; width: 100%; margin-top: 12px; padding: 18px 28px; color: var(--muted); }
  button.lit { color: var(--on-ember); }
  button:disabled { cursor: default; }
  button:disabled:active { opacity: 1; }
  .err { order: 4; margin-top: 20px; min-height: 24px; color: var(--warm); }
  /* While she is locked there is no code to type: the page says so where it says what to do, in place of
     the slide, the digits and Connect, and has one thing to tap, which asks again. */
  .again { display: none; }
  .say.locked + .panel { display: none; }
  .say.locked p { color: var(--ink); }
  .say.locked .again {
    display: inline-block; margin-top: 32px; padding: 18px 28px; text-decoration: none;
    font-size: 14px; color: var(--ink); border: 1px solid var(--rule); border-radius: 999px;
  }
  .say.locked .again:active { opacity: 0.5; }
  .say.locked .again:focus-visible { outline: 2px solid var(--ember); outline-offset: 3px; }
  /* In a computer's window: the name and what to do on the left, and beside it a panel, with the
     ember's line round it, that holds the switch, the digits and Connect. */
  @media (min-width: 900px) {
    form {
      grid-template-columns: minmax(0, 1fr) minmax(0, 460px); gap: 96px; align-items: center;
      max-width: 1120px; padding: 64px 40px; text-align: left;
    }
    .brand { align-items: flex-start; gap: 28px; }
    .brand img { width: 128px; height: 128px; }
    h1 { margin-top: 44px; font-size: 36px; }
    .say p { margin-top: 18px; max-width: 24em; font-size: 18px; }
    .panel {
      padding: 44px 40px 28px; text-align: center;
      background: var(--panel); border: 1px solid var(--ember-deep); border-radius: var(--round);
    }
    .panel .switch, .panel input { background: var(--ground); }
    .digits input { width: 52px; height: 68px; }
  }
  @media (prefers-reduced-motion: reduce) { label.track b, label.track span { transition: none; } }
</style>
</head>
<body>
<form method="post" action="/pair">
  <div class="say__HOW__">
  __BRAND__
  <h1>Connect to Aura</h1>
  <p>__DO__</p>
  <a class="again label" href="/pair">Try again</a>
  </div>
  <div class="panel">
  <input type="hidden" name="code" value="">
  <div class="digits" role="group" aria-label="The six digits">
    <input class="box" inputmode="numeric" autocomplete="one-time-code" maxlength="6" aria-label="Digit 1">
    <input class="box" inputmode="numeric" maxlength="1" aria-label="Digit 2">
    <input class="box" inputmode="numeric" maxlength="1" aria-label="Digit 3">
    <input class="box" inputmode="numeric" maxlength="1" aria-label="Digit 4">
    <input class="box" inputmode="numeric" maxlength="1" aria-label="Digit 5">
    <input class="box" inputmode="numeric" maxlength="1" aria-label="Digit 6">
  </div>
  <label class="track">
    <span>Room is secure</span>
    <b></b>
    <input type="range" name="room" min="0" max="1" value="0" step="1" aria-valuemin="0" aria-valuemax="1" aria-label="Room is secure">
  </label>
  <label class="switch">Room is secure
    <input type="checkbox" aria-label="Room is secure">
    <i></i>
  </label>
  <button disabled>Connect</button>
  <p class="err">__SAYS__</p>
  </div>
</form>
<script>
(function () {
  var boxes = document.querySelectorAll(".box");
  var code = document.querySelector('input[name="code"]');
  var room = document.querySelector('input[name="room"]');
  var track = document.querySelector("label.track");
  var knob = track.querySelector("b");
  var words = track.querySelector("span");
  var toggle = document.querySelector(".switch input");
  var go = document.querySelector("button");
  var boxesWrap = document.querySelector(".digits");
  var drag = null;
  function digitsOf(text) { return text.replace(/[^0-9]/g, ""); }
  function write() {
    var text = "";
    for (var i = 0; i < boxes.length; i++) text += digitsOf(boxes[i].value).charAt(0);
    code.value = text;
    arm();
  }
  function spread(text) {
    var n = digitsOf(text).slice(0, boxes.length);
    for (var i = 0; i < boxes.length; i++) boxes[i].value = n.charAt(i);
    boxes[Math.min(n.length, boxes.length - 1)].focus();
    write();
  }
  function arm() {
    var on = room.value === "1";
    var was = boxesWrap.classList.contains("on");
    boxesWrap.classList.toggle("on", on);
    if (on && !was) boxes[0].focus();
    var full = code.value.length === boxes.length;
    go.disabled = !(on && full);
    go.classList.toggle("lit", on && full);
  }
  function endX() { return track.clientWidth - knob.offsetWidth - 6; }
  function at(x) {
    var end = endX();
    if (end < 6) return;
    if (x < 6) x = 6;
    if (x > end) x = end;
    knob.style.left = x + "px";
    if (!track.classList.contains("done"))
      words.style.opacity = String(1 - (x - 6) / (end - 6));
  }
  function showDone(on) {
    track.classList.toggle("done", on);
    words.textContent = on ? "Secure" : "Room is secure";
    if (on) words.style.opacity = "1";
  }
  for (var i = 0; i < boxes.length; i++) {
    (function (box, i) {
      box.addEventListener("input", function () {
        var n = digitsOf(box.value);
        if (n.length > 1) {
          var before = "";
          for (var j = 0; j < i; j++) before += boxes[j].value;
          spread(before + n);
          return;
        }
        box.value = n;
        if (n && boxes[i + 1]) boxes[i + 1].focus();
        write();
      });
      box.addEventListener("paste", function (e) {
        var text = e.clipboardData ? e.clipboardData.getData("text") : "";
        if (!text) return;
        e.preventDefault();
        var before = "";
        for (var j = 0; j < i; j++) before += boxes[j].value;
        spread(before + text);
      });
      box.addEventListener("keydown", function (e) {
        if (e.key === "Backspace" && box.value === "" && boxes[i - 1]) {
          boxes[i - 1].value = "";
          boxes[i - 1].focus();
          write();
        }
      });
    })(boxes[i], i);
  }
  track.addEventListener("pointerdown", function (e) {
    if (e.button) return;
    var knobBox = knob.getBoundingClientRect();
    if (e.clientX < knobBox.left - 12 || e.clientX > knobBox.right + 12 || e.clientY < knobBox.top - 12 || e.clientY > knobBox.bottom + 12) return;
    drag = e.clientX - knobBox.left;
    track.classList.add("held");
    track.setPointerCapture(e.pointerId);
    at(e.clientX - track.getBoundingClientRect().left - drag);
  });
  track.addEventListener("pointermove", function (e) {
    if (drag === null) return;
    at(e.clientX - track.getBoundingClientRect().left - drag);
  });
  function release() {
    if (drag === null) return;
    drag = null;
    track.classList.remove("held");
    var end = endX();
    var x = parseFloat(knob.style.left) || 6;
    var on = x >= end - 8;
    room.value = on ? "1" : "0";
    showDone(on);
    at(on ? end : 6);
    arm();
  }
  track.addEventListener("pointerup", release);
  track.addEventListener("pointercancel", release);
  room.addEventListener("input", function () { at(room.value === "1" ? endX() : 6); arm(); });
  toggle.addEventListener("change", function () {
    room.value = toggle.checked ? "1" : "0";
    arm();
  });
  document.querySelector("form").addEventListener("submit", function (e) {
    write();
    if (room.value !== "1" || code.value.length !== 6) e.preventDefault();
  });
  arm();
  // A browser that is let in is not asked for the code. The device sees to that when it is shown the
  // cookie; but a page reached from a link on another site's page comes without it (SameSite=Strict),
  // and a request of this page's own carries it. It asks for "/" and nothing else: one that is not let
  // in is sent back here by "/", which is not followed, where any other address would answer with the
  // browser's own password box.
  if (window.fetch) fetch("/", { redirect: "manual", cache: "no-store" }).then(function (r) {
    if (r.ok) location.replace("/#files");
  }).catch(function () {});
})();
</script>
</body>
</html>
""")

# Why a code or a QR code was not taken, as the page says it.
NOT_LET_IN = {
    "room": "Slide Room is secure to the right.",
    "wrong": "That is not the code on Aura's screen.",
    "wait": "Too many wrong codes. Aura's screen shows a new one; try it in half a minute.",
    "closed": "There is no code just now. Open Files on Aura's screen.",
    "key": "That QR code has been used, or is more than five minutes old. Open Files on Aura's screen again.",
    "locked": "Aura is locked. Unlock her at the device, then open Files on her screen.",
}

# What a browser is given with its cookie. It goes on to the page by itself,
# and from this page, not from the camera or the form that brought it here:
# the cookie is sent only with what one of this device's own pages asks for.
# The address with the key in it is not kept in the browser's history.
# Of the ground's colour, as the page it goes on to: it is seen for a moment.
_LET_IN_HTML = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="1;url=/#files">
<meta name="theme-color" content="#08070a">
<title>AuraVision</title>
<style>html { background: #08070a; } a { color: #ece6de; }</style>
<script>location.replace('/#files');</script>
</head>
<body><a href="/#files">AuraVision</a></body>
</html>
"""


def new_password() -> str:
    groups = ["".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_GROUP_LENGTH))
              for _ in range(PASSWORD_GROUPS)]
    return "-".join(groups)


def load_or_create_password(path: Path) -> str:
    """The device's upload password; made and saved the first time."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            handle.write(new_password() + "\n")
    password = path.read_text().strip()
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"the password in {path} is shorter than {MIN_PASSWORD_LENGTH} characters")
    return password


def _openssl(*arguments: str) -> None:
    done = subprocess.run(["openssl", *arguments], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"openssl {arguments[0]} failed: {done.stderr.strip()}")


def create_certificate(cert_path: Path, key_path: Path, announced: str = "") -> None:
    """Make this device's key and a certificate for its name, with and
    without ".local", and for the name it is `announced` under on the
    network, if it has one (device/local_name.py)."""
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    name = socket.gethostname().removesuffix(".local")
    names = [name, f"{name}.local"] + ([announced] if announced else [])
    key_path.unlink(missing_ok=True)        # a key whose certificate was never finished
    os.close(os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    _openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-out", str(key_path))
    unfinished = cert_path.with_name(cert_path.name + ".new")
    _openssl("req", "-x509", "-new", "-key", str(key_path), "-out", str(unfinished), "-days", str(CERT_DAYS),
             "-subj", f"/CN={name}", "-addext", "subjectAltName=" + ",".join(f"DNS:{each}" for each in names))
    os.replace(unfinished, cert_path)       # the certificate appears last, so it never exists without its key


def tls_settings(cert_path: Path, key_path: Path, announced: str = "") -> ssl.SSLContext:
    """TLS with the device's certificate, which is made the first time. One
    that is there is used as it is, whatever names it has: a browser that was
    told to go on to it would warn anew at another."""
    if not cert_path.exists():
        create_certificate(cert_path, key_path, announced)
    settings = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)      # TLS 1.2 and 1.3
    settings.load_cert_chain(cert_path, key_path)
    return settings


def certificate_fingerprint(cert_path: Path) -> str:
    """SHA-256 of the certificate, written the way browsers show it."""
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert_path.read_text().strip())).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


MAX_FOLDER_JSON_BYTES = 8192     # a path, a few paths, or a folder's name: nothing of a document


def not_a_part(part: object) -> bool:
    """True if `part` cannot be one name in a path under the input folder."""
    return (not isinstance(part, str) or not part or part in (".", "..") or part.startswith(".")
            or "/" in part or "\\" in part or len(part.encode()) > MAX_NAME_BYTES
            or any(ord(character) < 32 for character in part))


def parts_of(path: object, empty_ok: bool = False) -> list[str] | None:
    """The parts of a path under the input folder, or None if it cannot be one.
    "" is the top when `empty_ok`. No leading or trailing slash, no `..`, no
    part that begins with a dot."""
    if not isinstance(path, str):
        return None
    if path == "":
        return [] if empty_ok else None
    if path.startswith("/") or path.endswith("/") or "\\" in path:
        return None
    parts = path.split("/")
    if any(not_a_part(part) for part in parts):
        return None
    return parts


def inside(root: Path, path: object, empty_ok: bool = False) -> Path | None:
    """`path` as a place under `root`, after it is resolved, or None if it is not one."""
    parts = parts_of(path, empty_ok=empty_ok)
    if parts is None:
        return None
    try:
        root_r = Path(root).resolve()
        target = root_r.joinpath(*parts) if parts else root_r
        resolved = target.resolve()
    except OSError:
        return None
    if resolved != root_r and root_r not in resolved.parents:
        return None
    return resolved


def not_a_documents_name(name: object) -> bool:
    """True if `name` cannot be the name of a file in the input folder: it
    is none, or would be a file somewhere else, or one the folder does not
    show (the ingest and the listing pass over a name that begins with a dot).
    A path with a folder in it is a document's name once folders are there."""
    return parts_of(name) is None


def name_problem(name: str) -> str | None:
    """Why a file name is refused, or None if it is acceptable. The name of an
    upload is the file's own, with no folder in it: the folder is given beside it."""
    if not isinstance(name, str) or not_a_part(name):
        return "bad file name"
    if Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
        return "file type not accepted"
    return None


def remove_document(input_dir: Path, name: object) -> str | None:
    """Take the document of that name off the device: its file is deleted
    from the input folder, and the ingest forgets what it said when it next
    looks. Returns why it was not removed, or None when it is gone. Whatever
    the listing shows can be removed, a file of a type that is not read too.
    The name is the document's path in the input folder."""
    target = inside(input_dir, name)
    if target is None:
        return "bad file name"
    try:
        if not target.is_file() or target.is_symlink():
            return "there is no such document"
        target.unlink()
    except FileNotFoundError:           # removed by somebody else in this moment
        return "there is no such document"
    except OSError as error:
        return f"it could not be deleted ({error.strerror or type(error).__name__})"
    return None


def walk_input(input_dir: Path, sizes: dict | None = None) -> tuple[list[str], list[str]]:
    """Every document's path and every folder's path under the input folder.
    Empty folders are included. A name that begins with a dot is skipped, and
    a link to a folder is not walked. `sizes`, when it is given, gets each
    document's size in bytes by its path."""
    files: list[str] = []
    folders: list[str] = []
    root = Path(input_dir)
    waiting = [root]
    while waiting:
        at = waiting.pop()
        try:
            entries = list(os.scandir(at))
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                about = entry.stat(follow_symlinks=False)
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            rel = Path(entry.path).relative_to(root).as_posix()
            if is_dir:
                folders.append(rel)
                waiting.append(Path(entry.path))
            elif stat.S_ISREG(about.st_mode):
                files.append(rel)
                if sizes is not None:
                    sizes[rel] = about.st_size
    return sorted(files), sorted(folders)


def listed_of(listing: list, input_dir: Path) -> tuple[list[dict], list[str]]:
    """The documents as the page is given them: each with its path, and what
    the ingest has said of it when it has. A file the ingest has not seen
    yet (in a folder, until the ingest walks folders) is listed by its path."""
    by_name = {one.get("name"): one for one in listing if isinstance(one, dict)}
    sizes: dict = {}
    files, folders = walk_input(input_dir, sizes)
    documents = []
    for path in files:
        row = dict(by_name.get(path) or {"name": path})
        row["name"] = path
        row["path"] = path
        row["size"] = sizes[path]
        documents.append(row)
    return documents, folders


def spoken_bytes(count: int) -> str:
    """`count` bytes as the page and the log say it: "640 KB", "3.2 GB"."""
    for unit, size in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if count >= size:
            return f"{count / size:.1f} {unit}".replace(".0 ", " ")
    return f"{count} bytes"


def room(folder: Path, adding: int) -> dict:
    """Whether `adding` bytes more leave the disk of `folder` KEEP_FREE_BYTES, as POST /check and a refused
    upload say it: {"fits", "free_bytes", "kept_free_bytes", "error"}, "error" in words the page shows."""
    free = shutil.disk_usage(folder).free
    fits = free - adding >= KEEP_FREE_BYTES
    left = max(0, free - KEEP_FREE_BYTES)
    return {"fits": fits, "free_bytes": free, "kept_free_bytes": KEEP_FREE_BYTES,
            "error": None if fits else (f"There is not room on Aura for {spoken_bytes(adding)}: it has "
                                        f"{spoken_bytes(left)} left for documents. Remove some documents first.")}


class Contents:
    """The SHA-256 of each document by its path, worked out when it was uploaded or first asked of, and
    again when its size or time of writing changed since."""

    def __init__(self, input_dir: Path) -> None:
        self.input_dir = Path(input_dir)
        self._known: dict[str, tuple[int, int, str]] = {}
        self._lock = threading.Lock()

    def note(self, path: str, sha256: str) -> None:
        try:
            about = (self.input_dir / path).stat()
        except OSError:
            return              # removed as soon as it was kept: there is nothing to know it by
        with self._lock:
            self._known[path] = (about.st_size, about.st_mtime_ns, sha256)

    def of(self, path: str) -> str | None:
        """The SHA-256 of the document at `path`, or None when there is none."""
        where = inside(self.input_dir, path)
        try:
            about = where.stat() if where is not None else None
        except OSError:
            return None
        if about is None or not stat.S_ISREG(about.st_mode):
            return None
        with self._lock:
            known = self._known.get(path)
        if known and known[:2] == (about.st_size, about.st_mtime_ns):
            return known[2]
        made = hashlib.sha256()
        try:
            with open(where, "rb") as f:
                while chunk := f.read(COPY_CHUNK_BYTES):
                    made.update(chunk)
        except OSError:
            return None
        with self._lock:
            self._known[path] = (about.st_size, about.st_mtime_ns, made.hexdigest())
        return made.hexdigest()


class Parts:
    """The parts of uploads that did not end (PART_PREFIX), one being written at a time for each file. A part
    not written to for PART_KEPT_S is removed when the next is begun, and when the app starts."""

    def __init__(self, temp_dir: Path) -> None:
        self.temp_dir = Path(temp_dir)
        self._busy: set[str] = set()
        self._lock = threading.Lock()

    def take(self, sha256: str) -> bool:
        """Whether the part of `sha256` may be written now: False while another upload writes it."""
        with self._lock:
            if sha256 in self._busy:
                return False
            self._busy.add(sha256)
            self.sweep(but=self._busy)
        return True

    def give_back(self, sha256: str) -> None:
        with self._lock:
            self._busy.discard(sha256)

    def sweep(self, but: set = frozenset()) -> None:
        old = time.time() - PART_KEPT_S
        for part in self.temp_dir.glob(PART_PREFIX + "*"):
            try:
                if part.name[len(PART_PREFIX):] not in but and part.stat().st_mtime < old:
                    part.unlink()
            except OSError:
                pass


class Chat:
    """The conversation, spoken and typed, as the dashboard's Chat tab is given it (GET /chat), and the typed
    lines it sends (POST /chat). What is said is kept here only, in memory, for this run of the app: it is
    never written to the log or to a file.

    A typed line is said on the bus as "chat.typed" (id, text), for the conversation (dialog/, Aura
    Latency/quality's), which answers it in text only. What is heard of any turn:

        "llm.started"   text [, typed]       a question is given to her: a spoken one, or the typed
        "chat.started"  id, text             line `typed`/`id` when it is one
        "llm.sentence"  text                 a sentence of the answer
        "chat.sentence" text
        "llm.finished"                       the answer is over
        "chat.finished"
        "chat.refused"  id, why              the typed line `id` is not answered, and why (locked,
                                             muted, asleep, reading, ...), in words the page shows

    Each turn: {"n", "by": "spoken"|"typed", "asked", "answer": [sentences], "done", "refused"}. Each
    change has a number (`at`), so a page asks only for what changed since it last asked."""

    def __init__(self, now: Callable[[], float] = time.monotonic, waits_s: float = CHAT_WAITS_S) -> None:
        self._now = now
        self._waits_s = waits_s
        self._lock = threading.Lock()
        self._turns: list[dict] = []
        self._at = 0
        self._current: dict | None = None
        self._heard: dict[str, Callable] = {}

    def listen(self) -> None:
        self._heard = {
            "llm.started": lambda text="", typed=None, **_said: self._started(text, typed),
            "chat.started": lambda text="", id=None, **_said: self._started(text, id),
            "llm.sentence": lambda text="", **_said: self._sentence(text),
            "chat.sentence": lambda text="", **_said: self._sentence(text),
            "llm.finished": lambda **_said: self._finished(),
            "chat.finished": lambda **_said: self._finished(),
            "chat.refused": lambda id=None, why="", **_said: self._refused(id, why),
        }
        for event, heard in self._heard.items():
            bus.on(event, heard)

    def close(self) -> None:
        for event, heard in self._heard.items():
            bus.off(event, heard)
        self._heard = {}

    def _changed(self, turn: dict) -> None:
        self._at += 1
        turn["at"] = self._at
        turn["since"] = self._now()

    def _turn(self, by: str, asked: str) -> dict:
        turn = {"n": (self._turns[-1]["n"] + 1) if self._turns else 1, "by": by, "asked": asked,
                "answer": [], "done": False, "refused": ""}
        self._turns.append(turn)
        del self._turns[:-CHAT_TURNS_KEPT]
        self._changed(turn)
        return turn

    def _typed(self, n) -> dict | None:
        return next((turn for turn in self._turns if turn["n"] == n and turn["by"] == "typed"), None)

    def _started(self, text: str, typed) -> None:
        with self._lock:
            turn = self._typed(typed) if typed is not None else None
            if turn is None and typed is None:
                # The typed line given to her without its number: the one that waits, when it is its words.
                last = self._turns[-1] if self._turns else None
                if last and last["by"] == "typed" and not last["done"] and last["asked"] == str(text or ""):
                    turn = last
            if turn is None:
                turn = self._turn("spoken", str(text or ""))
            self._current = turn
            self._changed(turn)

    def _sentence(self, text: str) -> None:
        with self._lock:
            turn = self._current
            if turn is None or turn["done"] or not text:
                return
            turn["answer"].append(str(text))
            self._changed(turn)

    def _finished(self) -> None:
        with self._lock:
            turn, self._current = self._current, None
            if turn is not None and not turn["done"]:
                turn["done"] = True
                self._changed(turn)

    def _refused(self, n, why: str) -> None:
        with self._lock:
            turn = self._typed(n)
            if turn is None or turn["done"]:
                return
            turn["done"], turn["refused"] = True, str(why or CHAT_NOT_ANSWERED)
            if self._current is turn:
                self._current = None
            self._changed(turn)

    def _over_by_now(self) -> None:
        """A turn nothing has been said of for CHAT_WAITS_S is over: the page is not left waiting for ever."""
        for turn in self._turns:
            if not turn["done"] and self._now() - turn["since"] >= self._waits_s:
                turn["done"] = True
                if not turn["answer"]:
                    turn["refused"] = CHAT_NOT_ANSWERED
                if self._current is turn:
                    self._current = None
                self._changed(turn)

    def typed(self, text: str) -> tuple[int, dict]:
        """A line typed on the dashboard: passed on to her, one at a time."""
        with self._lock:
            self._over_by_now()
            if any(not turn["done"] for turn in self._turns):
                return 409, {"error": CHAT_ANSWERING}
            turn = self._turn("typed", text)
        bus.emit("chat.typed", id=turn["n"], text=text)
        return 200, {"n": turn["n"], "at": turn["at"]}

    def since(self, at: int) -> dict:
        """The turns that changed after `at`, and the number to ask with next."""
        with self._lock:
            self._over_by_now()
            changed = [{key: turn[key] for key in ("n", "by", "asked", "answer", "done", "refused")}
                       for turn in self._turns if turn["at"] > at]
            return {"turns": changed, "at": self._at}


class NoPasscode:
    """A device without the lock: no passcode, so nobody is let in to the chat by one."""

    wrong = 0

    def is_set(self) -> bool:
        return False


class ChatStays:
    """The browsers let in to the chat by her passcode: each token's hash, when it was let in and last used,
    and the passcode it was let in by (its salt), kept in CHAT_STAYS_FILE for the app's account alone."""

    def __init__(self, path: Path, passcode, now: Callable[[], float] = time.time) -> None:
        self._path = Path(path)
        self._passcode = passcode
        self._now = now
        self._lock = threading.Lock()
        try:
            kept = json.loads(self._path.read_text())
            self._stays = kept if isinstance(kept, dict) else {}
        except (OSError, ValueError):
            self._stays = {}

    def _mark(self) -> str:
        """What the passcode is now, without the passcode: its salt, new each time one is set."""
        return str(getattr(self._passcode, "_kept", {}).get("salt", "")) if self._passcode.is_set() else ""

    def _write(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            being_written = self._path.with_name(self._path.name + ".new")
            with open(os.open(being_written, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
                json.dump(self._stays, file)
            os.replace(being_written, self._path)
        except OSError as error:
            print(f"[upload] The chat's stays could not be kept ({error}): a restart asks for the passcode again")

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def let_in(self) -> str:
        token = secrets.token_urlsafe(32)
        now = self._now()
        with self._lock:
            self._stays = {key: stay for key, stay in self._stays.items() if self._holds(stay, now)}
            self._stays[self._hash(token)] = {"since": now, "used": now, "mark": self._mark()}
            self._write()
        return token

    def _holds(self, stay, now: float) -> bool:
        return (isinstance(stay, dict) and bool(stay.get("mark")) and stay.get("mark") == self._mark()
                and now - float(stay.get("since", 0)) < CHAT_STAY_MOST_S
                and now - float(stay.get("used", 0)) < CHAT_STAY_IDLE_S)

    def knows(self, token: str) -> bool:
        """Whether `token` is a chat stay that holds; it is used now, so it lasts CHAT_STAY_IDLE_S from now."""
        if not token:
            return False
        key, now = self._hash(token), self._now()
        with self._lock:
            stay = self._stays.get(key)
            if stay is None or not self._holds(stay, now):
                return False
            written = now - float(stay.get("used", 0)) > 3600      # written once an hour at the most
            stay["used"] = now
            if written:
                self._write()
            return True

    def end(self, token: str) -> None:
        with self._lock:
            if self._stays.pop(self._hash(token), None) is not None:
                self._write()

    def forget_all(self) -> int:
        with self._lock:
            forgotten, self._stays = len(self._stays), {}
        return forgotten


def chat_token_given(header: str) -> str:
    """The chat's token in a request's Cookie line, or "" if it has none."""
    for part in header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == CHAT_COOKIE:
            return value
    return ""


class Drops:
    """What came from each phone or computer, one line in the log for each drop when it is over: the
    uploads from one address with less than DROP_ENDS_S between them."""

    def __init__(self) -> None:
        self._open: dict[str, dict] = {}
        self._lock = threading.Lock()

    def came(self, peer: str, folder: str, length: int) -> None:
        with self._lock:
            drop = self._going_on(peer)
            drop["documents"] += 1
            drop["bytes"] += length
            drop["folders"].add(folder)

    def refused(self, peer: str, why: str) -> None:
        with self._lock:
            drop = self._going_on(peer)
            drop["refused"][why] = drop["refused"].get(why, 0) + 1

    def _going_on(self, peer: str) -> dict:
        """The drop from `peer`, begun now if there is none, and over DROP_ENDS_S from now. Under the lock."""
        drop = self._open.get(peer)
        if drop is None:
            drop = self._open[peer] = {"began": time.monotonic(), "documents": 0, "bytes": 0,
                                       "folders": set(), "refused": {}, "timer": None}
        if drop["timer"] is not None:
            drop["timer"].cancel()
        drop["timer"] = threading.Timer(DROP_ENDS_S, self.over, (peer,))
        drop["timer"].daemon = True
        drop["timer"].start()
        drop["last"] = time.monotonic()
        return drop

    def over(self, peer: str) -> None:
        with self._lock:
            drop = self._open.pop(peer, None)
        if drop is None:
            return
        drop["timer"].cancel()
        took = drop["last"] - drop["began"]
        line = (f"[upload] {drop['documents']} document(s), {spoken_bytes(drop['bytes'])}, came from {peer} "
                f"in {took:.0f} s, into {len(drop['folders'])} folder(s)")
        if drop["refused"]:
            line += "; refused: " + ", ".join(f"{n} {why}" for why, n in sorted(drop["refused"].items()))
        print(line)

    def all_over(self) -> None:
        for peer in list(self._open):
            self.over(peer)


def free_name(folder: Path, name: str) -> str:
    """`name` in `folder`, or the same with a number added when that name is already there."""
    if not (folder / name).exists():
        return name
    stem, suffix = Path(name).stem, Path(name).suffix
    n = 2
    while True:
        candidate = f"{stem} ({n}){suffix}"
        if not (folder / candidate).exists():
            return candidate
        n += 1


def user_name_problem(name: object) -> str | None:
    """Why a name for the user is refused, or None if it is acceptable."""
    if not isinstance(name, str) or not name.isprintable():
        return "bad name"
    if len(name) > MAX_USER_NAME_CHARS:
        return f"longer than {MAX_USER_NAME_CHARS} characters"
    return None


class UploadServer(socketserver.ThreadingTCPServer):
    """Holds what the handler needs. One thread per connection, so a browser's
    idle connection does not hold up an upload.

    Not http.server.HTTPServer: that looks up the machine's name when it
    starts, which can take half a minute on a device with no name server.
    """

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], password: str, input_dir: Path, temp_dir: Path,
                 tls: ssl.SSLContext, listing: Callable[[], list], settings, pairing: Pairing | None = None,
                 passcode=None):
        # Before the port is bound: one that cannot be has socketserver call server_close, which uses them.
        self.contents = Contents(input_dir)
        self.drops = Drops()
        self.parts = Parts(temp_dir)
        self.chat = Chat()
        super().__init__(address, _Handler)
        self.password = password
        self.input_dir = input_dir
        self.temp_dir = temp_dir
        self.tls = tls
        self.listing = listing      # the documents and what became of each, as llm.library.listing gives them
        self.settings = settings    # the app's settings (core.state); the user's name is one of them
        # The phones and computers that were let in, and the key and the code that let one in.
        self.pairing = pairing or Pairing(temp_dir / SESSIONS_FILE.name)
        # Her passcode, which lets a browser in to the chat: the lock's own (boot/passcode.py), so a wrong one
        # typed here counts with the ones typed at the screen. Without a lock there is none to let in by.
        self.passcode = passcode or NoPasscode()
        self.chat_stays = ChatStays(temp_dir / CHAT_STAYS_FILE.name, self.passcode)
        # The summary reports she writes of the documents (llm/digest.py), in the data folder.
        self.digests = digest.Digests(digest.folder(temp_dir))

    # A connection is looked at, and its TLS handshake made, on the
    # connection's own thread (_Handler.setup), so a client that connects
    # and then says nothing does not hold up the others.

    def server_close(self):
        """A drop that is still open is over: its line is written now, and no timer outlives the server."""
        super().server_close()
        self.drops.all_over()

    def handle_error(self, request, client_address):
        """One line for a connection that failed; the full report for a fault in this code."""
        error = sys.exc_info()[1]
        if isinstance(error, OSError):      # includes TLS errors and timeouts
            print(f"[upload] connection from {client_address[0]} ended: {error}")
        else:
            super().handle_error(request, client_address)


TO_BE_LET_IN = "Open Files on Aura's screen, and type the six digits it shows."


def pair_html(why: str = "") -> str:
    """The page that asks for the six digits, saying why the last were not
    taken. While she is locked it asks for none: it says that she is, where
    it otherwise says what to do, and has "Try again" in place of the boxes
    (they are in the page all the same, not shown)."""
    locked = why == "locked"
    return (_PAIR_HTML.replace("__HOW__", " locked" if locked else "")
            .replace("__DO__", html.escape(NOT_LET_IN["locked"]) if locked else TO_BE_LET_IN)
            .replace("__SAYS__", "" if locked else html.escape(NOT_LET_IN.get(why, ""))))


def cookie_given(header: str) -> str:
    """The token in a request's Cookie line, or "" if it has none."""
    for part in header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE:
            return value
    return ""


def page_html() -> str:
    types = sorted(ALLOWED_SUFFIXES)
    return (_UPLOAD_HTML
            .replace("__TYPES_SHOWN__", ", ".join(suffix[1:] for suffix in types if suffix not in SAID_AS_ANOTHER))
            .replace("__TYPES_ACCEPTED__", ",".join(types))
            .replace("__MAX_BYTES__", str(MAX_UPLOAD_BYTES))
            .replace("__MAX_USER_NAME_CHARS__", str(MAX_USER_NAME_CHARS))
            .replace("__LISTING_EVERY_MS__", str(LISTING_EVERY_MS))
            .replace("__ASKS_ON_MS__", str(ASKS_ON_MS))
            .replace("__DIGESTS_EVERY_MS__", str(DIGESTS_EVERY_MS))
            .replace("__CHAT_LINE_CHARS__", str(CHAT_LINE_CHARS))
            .replace("__CHAT_EVERY_MS__", str(CHAT_EVERY_MS))
            .replace("__CHAT_WAITING_EVERY_MS__", str(CHAT_WAITING_EVERY_MS))
            .replace("__STAY_ASKED_EVERY_MS__", str(STAY_ASKED_EVERY_MS)))


class _Handler(BaseHTTPRequestHandler):
    timeout = REQUEST_TIMEOUT_S

    def setup(self):
        """What a connection begins with says what it is. A TLS handshake
        begins with the byte 22; a request without TLS, as a browser sends
        when the address is typed without "https://", with a letter."""
        self.request.settimeout(self.timeout)
        self.plain = self.request.recv(1, socket.MSG_PEEK).isalpha()
        if not self.plain:
            self.request = self.server.tls.wrap_socket(self.request, server_side=True, do_handshake_on_connect=False)
            try:
                self.request.do_handshake()     # anything that is not TLS ends here
            except BaseException:
                self.request.close()
                raise
        super().setup()

    def handle(self):
        if self.plain:
            self._send_on_to_https()
        else:
            super().handle()

    def finish(self):
        # The server closes the socket it accepted; the encrypted one made of it in setup is this handler's to close.
        try:
            super().finish()
        finally:
            try:
                self.request.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            self.request.close()

    def _send_on_to_https(self) -> None:
        """Answer a request that came without TLS with the same address with
        https. Nothing else is said in the clear, and nothing in the request
        is done. If it asked for the address in the QR code, the key has been
        on the network for anybody to read, and is dead."""
        head = b""
        while b"\r\n\r\n" not in head and len(head) < PLAIN_HEAD_BYTES:
            more = self.request.recv(PLAIN_HEAD_BYTES - len(head))
            if not more:
                break
            head += more
        lines = head.split(b"\r\n\r\n")[0].decode("latin-1").split("\r\n")
        asked = lines[0].split(" ")
        if len(asked) != 3 or not asked[2].startswith("HTTP/"):
            return                              # not a request: no answer
        path = asked[1] if PATH_GIVEN.fullmatch(asked[1]) else "/"
        if path.startswith(KEY_PATH):
            self.server.pairing.spoil(path[len(KEY_PATH):])
        host = next((value.strip() for name, _, value in (line.partition(":") for line in lines[1:])
                     if name.strip().lower() == "host"), "")
        if not HOST_GIVEN.fullmatch(host):
            host = self.request.getsockname()[0]
        if ":" not in host:
            # A name with no port was asked on port 80. Send it to 443 when that
            # port is open, and to 8080 otherwise. On 8080 itself, keep this port.
            port = getattr(self.server, "https_port", None) or self.server.server_address[1]
            if port != 443:
                host += f":{port}"
        self.request.sendall(f"HTTP/1.1 301 Moved Permanently\r\nLocation: https://{host}{path}\r\n"
                             f"Content-Length: 0\r\nConnection: close\r\n\r\n".encode("latin-1"))
        print(f"[upload] {self.client_address[0]} asked without https and was sent on to it")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in KIT_FILES:
            self._kit_file(*KIT_FILES[path])
            return
        if path == "/stay":
            self._stay()
            return
        if path == "/pair":
            if self._let_in_before(used=False):
                self._send_to("/")              # it is let in: it is not asked for a code it has no need of
                return
            self._page(200, pair_html("locked" if self.server.pairing.locked else ""))
            return
        if path.startswith(KEY_PATH):
            token = self.server.pairing.take_key(path[len(KEY_PATH):])
            if token:
                print(f"[upload] {self.client_address[0]} was let in by the QR code on the screen")
                self._let_in(token)
            else:
                self._page(403, pair_html("locked" if self.server.pairing.locked else "key"))
            return
        if path == "/chat":
            if self._chat_authorized():
                self._chat_since(parse_qs(urlsplit(self.path).query).get("after", ["0"])[0])
            return
        if path == "/" and "Authorization" not in self.headers and not self._let_in_before(used=False):
            if self.headers.get("Sec-Fetch-Mode") in FETCHED:
                self._send_to("/pair")          # the page that asks for the code asks so whether it was let in
                return
            # Opened, the page itself, which has nothing of the user's in it and asks for what it needs: her
            # passcode for the chat (POST /chat/pair), the room and the code for the documents (POST
            # /documents/pair). The user, 1 January, 06:51: the passcode first, the code only for Documents.
            self._page(200, page_html(), NOT_KEPT)
            return
        # The page being loaded is something done with a stay. What the page asks by itself is not.
        if not self._authorized(used=path == "/", box=path == "/login"):
            return
        if path == "/login":
            self._send_to("/")
            return
        if path == "/documents":
            documents, folders = listed_of(self.server.listing(), self.server.input_dir)
            self._json(200, {"documents": documents, "folders": folders})
            return
        if path == "/user":
            self._json(200, {"name": self.server.settings.active_user_name or ""})
            return
        if path == "/upload/kept":
            self._part_kept(parse_qs(urlsplit(self.path).query).get("sha256", [""])[0])
            return
        if path == "/digests":
            self._json(200, self._digests(), NOT_KEPT)
            return
        if path == "/digests/one":
            self._digest(parse_qs(urlsplit(self.path).query).get("id", [""])[0])
            return
        if path != "/":
            self._json(404, {"error": "not found"})
            return
        # A browser that was let in is given its cookie anew with the page. That lengthens no stay (COOKIE_KEPT_S).
        self._page(200, page_html(), self._cookie(cookie_given(self.headers.get("Cookie", ""))) if self.by_cookie else None)

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path == "/pair":
            self._take_code()
            return
        if url.path in ("/chat", "/chat/pair", "/chat/leave"):
            self._chat_asked(url.path)
            return
        if url.path == "/documents/pair":
            if self._sent_by_the_page_itself():
                self._take_code_asked()
            return
        if not self._authorized(used=False) or not self._from_this_page():
            return
        # Something is done with the stay, now that it is known to come from the page itself.
        self._let_in_before(used=True)
        if url.path == "/user":
            self._set_user()
            return
        if url.path == "/remove":
            self._remove(parse_qs(url.query).get("name", [""])[0])
            return
        if url.path == "/leave":
            self._leave()
            return
        if url.path in ("/folders/make", "/folders/rename", "/folders/remove", "/move"):
            self._folders_asked(url.path)
            return
        if url.path.startswith("/digests/"):
            self._digest_asked(url.path, parse_qs(url.query).get("id", [""])[0])
            return
        if url.path == "/check":
            self._check()
            return
        if url.path == "/reading/go_on":
            self._go_on_reading()
            return
        if url.path != "/upload":
            self._json(404, {"error": "not found"})
            return
        self._upload(parse_qs(url.query))

    def _upload(self, query: dict) -> None:
        """Keep the request's body as the document `name` in `folder`. What came is counted in the drop it is
        part of, and the log has a line for the drop, with no document's name in it."""
        name = query.get("name", [""])[0]
        problem = name_problem(name)
        if problem:
            self._refuse(400, problem)
            return
        folder = query.get("folder", [""])[0]
        dest_dir = inside(self.server.input_dir, folder, empty_ok=True)
        if dest_dir is None or (folder and not dest_dir.is_dir()):
            self._refuse(400 if dest_dir is None else 404, "bad folder" if dest_dir is None else "there is no such folder")
            return

        sha256 = query.get("sha256", [""])[0].lower()
        from_text = query.get("from", ["0"])[0]
        if (sha256 and not SHA256_GIVEN.fullmatch(sha256)) or not from_text.isdigit() or (int(from_text) and not sha256):
            self._refuse(400, "bad part")
            return
        start = int(from_text)
        length_text = self.headers.get("Content-Length", "")
        if not length_text.isdigit():
            self._refuse(411, "length required")
            return
        length = int(length_text)
        if length == 0 and not start:
            self._refuse(400, "empty file")
            return
        if start + length > MAX_UPLOAD_BYTES:
            self._refuse(413, f"larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
            return
        fits = room(self.server.temp_dir, length)
        if not fits["fits"]:
            # Read and thrown away, so the browser is told why and not that the connection broke as it sent.
            self._skip(length)
            self._refuse(507, fits["error"], room=fits)
            return
        kept = f"{folder}/{name}" if folder else name
        if sha256:
            self._upload_part(dest_dir / name, kept, folder, sha256, start, length)
            return

        # The body is the file. It is written next to the input folder and
        # moved in when complete, so the ingest service never sees part of one.
        descriptor, temp_name = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=self.server.temp_dir)
        made = hashlib.sha256()
        try:
            with os.fdopen(descriptor, "wb") as out:
                self._copy(out, length, made)
            os.replace(temp_name, dest_dir / name)
        except BaseException:
            os.unlink(temp_name)
            raise
        self._kept(kept, folder, length, made.hexdigest())

    def _upload_part(self, dest: Path, kept: str, folder: str, sha256: str, start: int, length: int) -> None:
        """An upload sent with the SHA-256 of the whole file: written to its part, which a cut connection
        leaves, and moved in when the whole file is there and is the file the SHA-256 is of. `start` is where
        this body begins in the file, and must be where what Aura has of it ends (GET /upload/kept)."""
        part = self.server.temp_dir / f"{PART_PREFIX}{sha256}"
        if not self.server.parts.take(sha256):
            self._skip(length)
            self._refuse(409, "it is being sent already")
            return
        try:
            have = part.stat().st_size if part.exists() else 0
            if start and start != have:
                self._skip(length)
                self._refuse(409, "Aura has another part of it", bytes=have)
                return
            made = hashlib.sha256()
            if start:
                with open(part, "rb") as before:
                    while chunk := before.read(COPY_CHUNK_BYTES):
                        made.update(chunk)
            with open(part, "ab" if start else "wb", buffering=0) as out:
                self._copy(out, length, made)
            if made.hexdigest() != sha256:
                part.unlink()
                self._refuse(422, "What arrived is not that file: send it again from the start.")
                return
            os.replace(part, dest)
        finally:
            self.server.parts.give_back(sha256)
        self._kept(kept, folder, start + length, sha256)

    def _copy(self, out, length: int, made) -> None:
        while length:
            chunk = self.rfile.read1(min(COPY_CHUNK_BYTES, length))     # what came, so a cut keeps all of it
            if not chunk:
                raise ConnectionError("the upload stopped before the end of the file")
            out.write(chunk)
            made.update(chunk)
            length -= len(chunk)

    def _kept(self, kept: str, folder: str, length: int, sha256: str) -> None:
        self.server.contents.note(kept, sha256)
        self.server.drops.came(self._peer(), folder, length)
        self._json(200, {"ok": True, "file": kept, "bytes": length, "sha256": sha256})

    def _part_kept(self, sha256: str) -> None:
        """How much of the file of that SHA-256 Aura has from an upload that did not end: {"bytes": N}."""
        sha256 = sha256.lower()
        if not SHA256_GIVEN.fullmatch(sha256):
            self._json(400, {"error": "bad part"})
            return
        part = self.server.temp_dir / f"{PART_PREFIX}{sha256}"
        self._json(200, {"bytes": part.stat().st_size if part.exists() else 0})

    def _in_the_chat(self) -> bool:
        return self.server.chat_stays.knows(chat_token_given(self.headers.get("Cookie", "")))

    def _chat_authorized(self) -> bool:
        """True for a browser let in to the chat by her passcode, or a request with the device's password;
        otherwise 401 "passcode required". Not the code on the screen: that lets in to the documents."""
        self.by_cookie = self._in_the_chat()
        if self.by_cookie or self._by_password():
            return True
        self._json(401, {"error": "passcode required"}, {"Cache-Control": "no-store"})
        return False

    def _sent_by_the_page_itself(self) -> bool:
        """The page itself, by what the browser says the request comes from (Origin): 403 otherwise."""
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() == "https://" + self.headers.get("Host", "").lower():
            return True
        self._json(403, {"error": "not sent from this page"})
        return False

    def _chat_asked(self, path: str) -> None:
        if path == "/chat/pair":
            if self._sent_by_the_page_itself():
                self._chat_pair()
            return
        if path == "/chat/leave":
            if self._sent_by_the_page_itself():
                self.server.chat_stays.end(chat_token_given(self.headers.get("Cookie", "")))
                self._json(200, {"ok": True}, {**NOT_KEPT, "Set-Cookie": f"{CHAT_COOKIE}=; Max-Age=0; Path=/; Secure; "
                                                                        "HttpOnly; SameSite=Strict"})
            return
        if self._chat_authorized() and self._from_this_page():
            self._chat_typed()

    def _chat_pair(self) -> None:
        """POST /chat/pair {"passcode": "418205"}: her passcode lets this browser in to the chat. Wrong ones
        count with the ones typed at the screen, and are waited after as they are (boot/passcode.py)."""
        given, problem = self._read_json(CHAT_PASSCODE_BYTES)
        if problem:
            self._json(*problem)
            return
        code = given.get("passcode")
        passcode = self.server.passcode
        if not passcode.is_set():
            self._json(409, {"error": CHAT_NO_PASSCODE})
            return
        if not isinstance(code, str):
            self._json(400, {"error": "bad passcode"})
            return
        opens = passcode.opens(code)
        if opens is None:
            wait = max(1, round(passcode.wait_s()))
            self._json(429, {"error": f"Try again in {wait} seconds.", "wait_s": wait})
            return
        if not opens:
            print(f"[upload] A wrong passcode for the chat from {self._peer()} ({passcode.wrong} in a row)")
            self._json(403, {"error": CHAT_WRONG_PASSCODE})
            return
        token = self.server.chat_stays.let_in()
        print(f"[upload] {self._peer()} was let in to the chat by her passcode")
        self._json(200, {"ok": True}, {**NOT_KEPT, "Set-Cookie": f"{CHAT_COOKIE}={token}; Max-Age={CHAT_STAY_MOST_S}; "
                                                                "Path=/; Secure; HttpOnly; SameSite=Strict"})

    def _chat_since(self, after: str) -> None:
        """GET /chat?after=AT: the turns that changed since the page last asked (Chat.since). Locked too: the
        chat is for when nobody is at the puck, and she is locked then (the user, 31 December, 21:50)."""
        if not after.isdigit():
            self._json(400, {"error": "bad after"})
            return
        self._json(200, self.server.chat.since(int(after)), NOT_KEPT)

    def _chat_typed(self) -> None:
        """POST /chat {"text": "..."}: a line typed on the dashboard, passed on to her (Chat.typed). What she
        says of it, a refusal too, the page is given by GET /chat. Nothing of the words goes to the log."""
        given, problem = self._read_json(CHAT_LINE_CHARS * 4 + 1024)
        if problem:
            self._json(*problem)
            return
        text = given.get("text") if isinstance(given, dict) else None
        if not isinstance(text, str) or not text.strip() or len(text) > CHAT_LINE_CHARS:
            self._json(400, {"error": "bad line"})
            return
        code, answer = self.server.chat.typed(text.strip())
        if code == 200:
            print(f"[upload] A line typed on the dashboard was passed on to her (turn {answer['n']})")
        self._json(code, answer, NOT_KEPT)

    def _go_on_reading(self) -> None:
        """The reading through of the documents she was told to leave until she is asleep begins again now
        (llm/reads.py, Aura Latency/quality's). Locked: 423, as the folders are."""
        if self.server.pairing.locked:
            self._json(423, {"error": "locked"})
            return
        bus.emit("reading.go_on")
        print("[upload] The reading that was put off was asked to go on")
        self._json(200, {"ok": True})

    def _refuse(self, code: int, why: str, **more) -> None:
        self.server.drops.refused(self._peer(), "not room" if code == 507 else why)
        self._json(code, {"error": why, **more})

    def _skip(self, length: int) -> None:
        while length:
            chunk = self.rfile.read(min(COPY_CHUNK_BYTES, length))
            if not chunk:
                return
            length -= len(chunk)

    def _check(self) -> None:
        """Which of the files a browser is about to send are on Aura already with the same content, and
        whether the rest fit:

            {"files": [{"path": "Car/Engine/torque.pdf", "size": 48213, "sha256": "9f2c..."}, ...],
             "bytes": 734003200}
         -> {"same": ["Car/Engine/torque.pdf"],
             "room": {"fits": true, "free_bytes": ..., "kept_free_bytes": ..., "error": null}}

        "bytes" is all that would be sent; what is found the same is taken off it before the room is
        looked at. A file whose path or size is not Aura's is not hashed here."""
        given, problem = self._read_json(MAX_CHECK_BYTES)
        if problem:
            self._json(*problem)
            return
        files, total = given.get("files", []), given.get("bytes", 0)
        if (not isinstance(files, list) or len(files) > MAX_CHECK_FILES
                or not isinstance(total, int) or isinstance(total, bool) or total < 0):
            self._json(400, {"error": "bad check"})
            return
        same, saved = [], 0
        for one in files:
            if not isinstance(one, dict):
                continue
            path, size, sha256 = one.get("path"), one.get("size"), one.get("sha256")
            if not (isinstance(path, str) and isinstance(size, int) and isinstance(sha256, str)):
                continue
            where = inside(self.server.input_dir, path)
            try:
                if where is None or where.stat().st_size != size:
                    continue
            except OSError:
                continue
            if self.server.contents.of(path) == sha256.lower():
                same.append(path)
                saved += size
        self._json(200, {"same": same, "room": room(self.server.temp_dir, max(0, total - saved))})

    def _remove(self, name: str) -> None:
        """Take the document of that name off the device."""
        problem = remove_document(self.server.input_dir, name)
        if problem:
            self._json(400 if problem == "bad file name" else 404 if problem == "there is no such document" else 500,
                       {"error": problem})
            return
        print(f"[upload] {name} was removed, from {self.client_address[0]}")
        self._json(200, {"ok": True, "file": name})

    def _set_user(self) -> None:
        """Keep the name the request gives: {"name": "Elena Marsh"}, or "" for none."""
        length_text = self.headers.get("Content-Length", "")
        if not length_text.isdigit():
            self._json(411, {"error": "length required"})
            return
        if int(length_text) > MAX_USER_NAME_BYTES:
            self._json(413, {"error": f"longer than {MAX_USER_NAME_CHARS} characters"})
            return
        try:
            name = json.loads(self.rfile.read(int(length_text)))["name"]
        except (ValueError, KeyError, TypeError):       # not JSON, or not {"name": ...}
            name = None
        if isinstance(name, str):
            name = " ".join(name.split())               # on one line, without space around it
        problem = user_name_problem(name)
        if problem:
            self._json(400, {"error": problem})
            return
        self.server.settings.active_user_name = name or None
        print("[upload] The user's name was " + ("set" if name else "taken away"))
        self._json(200, {"name": name})

    def _take_code(self) -> None:
        """The six digits were typed on the page that asks for them: code=418205, as a form sends it."""
        length_text = self.headers.get("Content-Length", "")
        given = ""
        confirmed = False
        if length_text.isdigit() and int(length_text) <= MAX_CODE_BYTES:
            fields = parse_qs(self.rfile.read(int(length_text)).decode("latin-1"))
            given = "".join(sign for sign in fields.get("code", [""])[0] if sign in "0123456789")   # "418 205" is the same
            confirmed = fields.get("room", [""])[0] == "1"   # the knob has been slid to the right
        token, why = self.server.pairing.take_code(given, confirmed=confirmed)
        if token:
            print(f"[upload] {self.client_address[0]} was let in by the code on the screen")
            self._let_in(token)
            return
        if why == "wrong":
            print(f"[upload] wrong code from {self.client_address[0]}")
            time.sleep(FAILED_LOGIN_DELAY_S)
        self._page(429 if why == "wait" else 403, pair_html(why))

    def _take_code_asked(self) -> None:
        """POST /documents/pair {"room": true, "code": "418205"}: the page's own way of asking for the room and
        the code that Files on her screen shows, when the browser opens Documents. What it lets in to is what
        the form of /pair lets in to."""
        given, problem = self._read_json(MAX_CODE_BYTES)
        if problem:
            self._json(*problem)
            return
        code = given.get("code")
        code = "".join(sign for sign in code if sign in "0123456789") if isinstance(code, str) else ""
        token, why = self.server.pairing.take_code(code, confirmed=given.get("room") is True)
        if token:
            print(f"[upload] {self._peer()} was let in by the code on the screen")
            before = cookie_given(self.headers.get("Cookie", ""))
            if self.server.pairing.counts_once(token, before if before != token else "", self._peer()):
                print(f"[upload] {self._peer()} had been let in before, and counts once")
            self._json(200, {"ok": True}, self._cookie(token))
            return
        if why == "wrong":
            print(f"[upload] wrong code from {self._peer()}")
            time.sleep(FAILED_LOGIN_DELAY_S)
        status = {"room": 400, "wrong": 403, "wait": 429, "closed": 409, "locked": 423}.get(why, 403)
        self._json(status, {"error": NOT_LET_IN.get(why, NOT_LET_IN["wrong"]), "why": why}, {"Cache-Control": "no-store"})

    def _let_in(self, token: str) -> None:
        """Give the browser its token. One that shows the cookie of a stay it
        had before is the same browser let in again, and one at an address
        that has a stay is the same phone or computer: those stays are
        ended, so it counts once among what is let in."""
        before = cookie_given(self.headers.get("Cookie", ""))
        if self.server.pairing.counts_once(token, before if before != token else "", self._peer()):
            print(f"[upload] {self.client_address[0]} had been let in before, and counts once")
        self._page(200, _LET_IN_HTML, self._cookie(token))

    def _peer(self) -> str:
        """The address on the network that asks: what a phone or computer is told from another by."""
        return self.client_address[0]

    def _stay(self) -> None:
        """Whether the browser that asks is let in, and for how many seconds
        more if nothing is done. The page asks by itself, so this is nothing
        done with the stay; and it never answers with the password box."""
        token = cookie_given(self.headers.get("Cookie", ""))
        let_in = self.server.pairing.knows(token, used=False)
        answer = {"let_in": True, "ends_in": int(self.server.pairing.ends_in(token))} if let_in else {"let_in": False}
        if not let_in and self._by_password():
            answer = {"let_in": True}           # a browser that came with the password has no stay to end
        self._json(200, answer, {"Cache-Control": "no-store"})

    def _leave(self) -> None:
        """This browser's stay ends at its own word: its token is forgotten
        and its cookie taken away, locked or open. It is let in again only
        at the screen. A script that came with the password has no stay."""
        if not self.by_cookie:
            self._json(400, {"error": "not let in at the screen"})
            return
        self.server.pairing.forget(cookie_given(self.headers.get("Cookie", "")))
        print(f"[upload] {self.client_address[0]} was let out at its own word")
        self._json(200, {"ok": True}, {"Set-Cookie": f"{COOKIE}=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Strict",
                                       "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    def _read_json(self, limit: int):
        """The request's JSON object, or (code, answer) when it cannot be read."""
        length_text = self.headers.get("Content-Length", "")
        if not length_text.isdigit():
            return None, (411, {"error": "length required"})
        if int(length_text) > limit:
            return None, (413, {"error": "too long"})
        if int(length_text) == 0:
            return {}, None
        try:
            given = json.loads(self.rfile.read(int(length_text)))
        except ValueError:
            return None, (400, {"error": "not json"})
        if not isinstance(given, dict):
            return None, (400, {"error": "not json"})
        return given, None

    def _folder_of_now(self):
        """The folder of a summary asked for now: "" for every document. A request with no body is every document."""
        length_text = self.headers.get("Content-Length", "")
        if not length_text or length_text == "0":
            return "", None
        given, problem = self._read_json(MAX_FOLDER_JSON_BYTES)
        if problem:
            return "", problem
        folder = given.get("folder", "")
        if folder in (None, ""):
            return "", None
        if not isinstance(folder, str) or inside(self.server.input_dir, folder) is None:
            return "", (400, {"error": "bad folder"})
        target = inside(self.server.input_dir, folder)
        if target is None or not target.is_dir():
            return "", (404, {"error": "there is no such folder"})
        return folder, None

    def _folders_asked(self, path: str) -> None:
        """Make, rename or remove a folder, or move documents. Locked: 423, as the summaries are."""
        if self.server.pairing.locked:
            self._json(423, {"error": "locked"})
            return
        given, problem = self._read_json(MAX_FOLDER_JSON_BYTES)
        if problem:
            self._json(*problem)
            return
        if path == "/folders/make":
            self._folder_make(given.get("path"))
        elif path == "/folders/rename":
            self._folder_rename(given.get("path"), given.get("to"))
        elif path == "/folders/remove":
            self._folder_remove(given.get("path"), given.get("documents"))
        else:
            self._move(given.get("paths"), given.get("to"))

    def _folder_make(self, path: object) -> None:
        target = inside(self.server.input_dir, path)
        if target is None:
            self._json(400, {"error": "bad folder"})
            return
        if target.exists():
            self._json(409, {"error": "there is already something of that name"})
            return
        parent = target.parent
        try:
            if parent != self.server.input_dir.resolve() and not parent.is_dir():
                self._json(404, {"error": "there is no such folder"})
                return
            target.mkdir()
        except OSError:
            self._json(500, {"error": "it could not be made"})
            return
        print("[upload] A folder was made")
        self._json(200, {"ok": True, "path": path})

    def _folder_rename(self, path: object, to: object) -> None:
        target = inside(self.server.input_dir, path)
        if target is None or not isinstance(to, str) or not_a_part(to):
            self._json(400, {"error": "bad folder"})
            return
        if not target.is_dir() or target.is_symlink():
            self._json(404, {"error": "there is no such folder"})
            return
        dest = inside(self.server.input_dir, "/".join((parts_of(path) or [])[:-1] + [to]))
        if dest is None:
            self._json(400, {"error": "bad folder"})
            return
        if dest.exists():
            self._json(409, {"error": "there is already something of that name"})
            return
        try:
            target.rename(dest)
        except OSError:
            self._json(500, {"error": "it could not be renamed"})
            return
        print("[upload] A folder was renamed")
        new = "/".join((parts_of(path) or [])[:-1] + [to])
        self._json(200, {"ok": True, "path": new})

    def _folder_remove(self, path: object, documents: object) -> None:
        target = inside(self.server.input_dir, path)
        if target is None:
            self._json(400, {"error": "bad folder"})
            return
        if not target.is_dir() or target.is_symlink():
            self._json(404, {"error": "there is no such folder"})
            return
        has = any(True for _ in target.iterdir())
        if has and documents not in ("delete", "keep"):
            self._json(400, {"error": 'give "documents": "delete" or "keep"'})
            return
        try:
            if not has or documents == "delete":
                shutil.rmtree(target)
            else:
                parent = target.parent
                for child in list(target.iterdir()):
                    if child.name.startswith("."):
                        continue
                    dest = parent / free_name(parent, child.name)
                    child.rename(dest)
                target.rmdir()
        except OSError:
            self._json(500, {"error": "it could not be removed"})
            return
        print("[upload] A folder was removed")
        self._json(200, {"ok": True})

    def _move(self, paths: object, to: object) -> None:
        if not isinstance(paths, list) or not paths or not isinstance(to, str):
            self._json(400, {"error": "give paths and to"})
            return
        dest_dir = inside(self.server.input_dir, to, empty_ok=True)
        if dest_dir is None:
            self._json(400, {"error": "bad folder"})
            return
        if to and (not dest_dir.is_dir() or dest_dir.is_symlink()):
            self._json(404, {"error": "there is no such folder"})
            return
        moving = []
        for path in paths:
            target = inside(self.server.input_dir, path)
            if target is None:
                self._json(400, {"error": "bad file name"})
                return
            if not target.is_file() or target.is_symlink():
                self._json(404, {"error": "there is no such document"})
                return
            moving.append((path, target))
        for path, target in moving:
            if (dest_dir / target.name).exists() and (dest_dir / target.name).resolve() != target.resolve():
                self._json(409, {"error": "there is already something of that name"})
                return
        moved = []
        try:
            for path, target in moving:
                dest = dest_dir / target.name
                if dest.resolve() != target.resolve():
                    target.rename(dest)
                new = f"{to}/{target.name}" if to else target.name
                moved.append(new)
        except OSError:
            self._json(500, {"error": "it could not be moved"})
            return
        print(f"[upload] {len(moved)} document(s) were moved")
        self._json(200, {"ok": True, "paths": moved})

    # ----- The summary report (llm/digest.py) -----
    # For the first time a browser is given what the documents say, not only their names. Who is
    # let in is as for the documents' list. What she wrote is sent as plain text in JSON, and the
    # page puts it in as text. While she is locked nothing of it is listed, shown, set or begun.

    def _digest_settings(self) -> dict:
        settings = self.server.settings
        return {"on": bool(settings.get("digest_on", False)),
                "from": settings.get("digest_from", digest.FROM_HOUR),
                "to": settings.get("digest_to", digest.TO_HOUR)}

    def _digests(self) -> dict:
        """The schedule, the one being written, and every summary there is, newest first."""
        if self.server.pairing.locked:
            return {"locked": True, **self._digest_settings(), "now": None, "asks": False, "digests": []}
        documents = digest.documents_in(self.server.input_dir)
        rows = [digest.as_row(kept, digest.documents_in(self.server.input_dir, kept.get("folder") or ""))
                for kept in self.server.digests.every()]
        now = next((row for row in rows if row["state"] in (digest.WRITING, digest.STOPPED)), None)
        return {"locked": False, **self._digest_settings(), "now": now,
                "asks": self.server.digests.asks(documents), "digests": rows}

    def _digest(self, id: str) -> None:
        """One summary, to be read."""
        if self.server.pairing.locked:
            self._json(423, {"error": "locked"}, NOT_KEPT)
            return
        kept = self.server.digests.one(id)
        if kept is None:
            self._json(404, {"error": "there is no such summary"}, NOT_KEPT)
            return
        if kept.get("state") == digest.READY and not kept.get("seen"):
            self.server.digests.seen(id)
            bus.emit("digest.seen", id=id)      # the face's light goes out
        self._json(200, digest.as_read(kept), NOT_KEPT)

    def _digest_asked(self, path: str, id: str) -> None:
        """/digests/settings, /digests/now, /digests/not_now, /digests/remove?id=..."""
        if path not in ("/digests/settings", "/digests/now", "/digests/not_now", "/digests/remove"):
            self._json(404, {"error": "not found"})
            return
        if self.server.pairing.locked:
            self._json(423, {"error": "locked"})
            return
        if path == "/digests/now":
            folder, problem = self._folder_of_now()
            if problem:
                self._json(problem[0], problem[1])
                return
            if folder and not digest.documents_in(self.server.input_dir, folder):
                self._json(400, {"error": "there is no document in that folder"})
                return
            self.server.digests.want(folder=folder)      # he is asked nothing until it is done
            bus.emit("digest.now", folder=folder)
            print("[upload] A summary report was asked for now")
            self._json(200, {"ok": True})
            return
        if path == "/digests/not_now":
            self.server.digests.not_now(digest.documents_in(self.server.input_dir))
            bus.emit("digest.not_now")
            print("[upload] No new summary report is wanted of the documents as they are")
            self._json(200, {"ok": True})
            return
        if path == "/digests/remove":
            if self.server.digests.one(id) is None:
                self._json(404, {"error": "there is no such summary"})
                return
            bus.emit("digest.remove", id=id)        # the job lets go of one it is writing
            self.server.digests.remove(id)
            print(f"[upload] The summary report of {id} was removed")
            self._json(200, {"ok": True})
            return
        self._set_digest_settings()

    def _set_digest_settings(self) -> None:
        """Keep what the request gives: {"on": true, "from": 1, "to": 6}, each of them or all."""
        length_text = self.headers.get("Content-Length", "")
        if not length_text.isdigit():
            self._json(411, {"error": "length required"})
            return
        if int(length_text) > MAX_DIGEST_SETTINGS_BYTES:
            self._json(413, {"error": "too long"})
            return
        try:
            given = json.loads(self.rfile.read(int(length_text)))
        except ValueError:
            given = None
        if not isinstance(given, dict) or not given or set(given) - {"on", "from", "to"}:
            self._json(400, {"error": 'give "on", "from" or "to"'})
            return
        if "on" in given and not isinstance(given["on"], bool):
            self._json(400, {"error": '"on" is true or false'})
            return
        for key in ("from", "to"):
            problem = digest.hours_problem(given[key]) if key in given else ""
            if problem:
                self._json(400, {"error": problem})
                return
        for key, setting in (("on", "digest_on"), ("from", "digest_from"), ("to", "digest_to")):
            if key in given:
                self.server.settings.set(setting, given[key])
        said = self._digest_settings()
        print(f"[upload] The summary report is {'on' if said['on'] else 'off'}, from {said['from']}:00 to {said['to']}:00")
        self._json(200, self._digests(), NOT_KEPT)

    def _cookie(self, token: str) -> dict[str, str]:
        """The headers that have a browser keep `token`: sent over TLS only,
        out of a script's reach, and only with what this device's own pages
        ask for."""
        return {"Set-Cookie": f"{COOKIE}={token}; Max-Age={COOKIE_KEPT_S}; Path=/; Secure; HttpOnly; SameSite=Strict",
                "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

    def _let_in_before(self, used: bool) -> bool:
        """True if the request carries the cookie of a phone or computer that
        is let in. With `used` the request is something done with its stay,
        which then lasts a quarter of an hour from now."""
        return self.server.pairing.knows(cookie_given(self.headers.get("Cookie", "")), used=used)

    def _from_this_page(self) -> bool:
        """True if a request that changes something came from this device's
        own page; otherwise answers 403. A browser says where such a request
        comes from. One that says nothing is a script: it is taken with the
        password, and not with a cookie."""
        origin = self.headers.get("Origin")
        if origin is None:
            ours = not self.by_cookie
        else:
            ours = origin.lower() == "https://" + self.headers.get("Host", "").lower()
        if not ours:
            self._json(403, {"error": "not sent from this page"})
        return ours

    def _authorized(self, used: bool = True, box: bool = False) -> bool:
        """True if the request carries the cookie of a phone or computer that
        is let in, or the password; otherwise answers 401. With `used` the
        request is something done with the stay. A browser whose stay is
        over shows a cookie that is worth nothing: it is told so, and not
        asked for the password unless it asked for the box itself (`box`)."""
        self.by_cookie = self._let_in_before(used)
        if self.by_cookie:
            return True
        if self._by_password():
            return True
        if cookie_given(self.headers.get("Cookie", "")) and "Authorization" not in self.headers and not box:
            self._json(401, {"error": "not let in any more"}, {"Cache-Control": "no-store"})
            return False
        if not box and "Authorization" not in self.headers and self.headers.get("Sec-Fetch-Mode") in FETCHED:
            # The page asks, in a browser that has the page without the code: not the browser's password box.
            self._json(401, {"error": "code required"}, {"Cache-Control": "no-store"})
            return False
        self._json(401, {"error": "password required"},
                   {"WWW-Authenticate": 'Basic realm="Aura", charset="UTF-8"'})
        return False

    def _by_password(self) -> bool:
        """True if the request carries the password. A wrong one is in the log and answered slowly."""
        scheme, _, encoded = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            _user, _, given = base64.b64decode(encoded, validate=True).decode("utf-8").partition(":")
        except ValueError:      # not base64, or not text
            given = ""
        if hmac.compare_digest(given.encode(), self.server.password.encode()):
            return True
        print(f"[upload] wrong password from {self.client_address[0]}")
        time.sleep(FAILED_LOGIN_DELAY_S)
        return False

    def _page(self, code: int, text: str, extra_headers: dict[str, str] | None = None) -> None:
        page = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        for header, value in (extra_headers or {}).items():
            self.send_header(header, value)
        self.end_headers()
        self.wfile.write(page)

    def _kit_file(self, file: Path, kind: str) -> None:
        """One of the screen's files that the pages are drawn with."""
        try:
            sent = file.read_bytes()
        except OSError:
            self._json(404, {"error": "not found"})
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(sent)))
        self.send_header("Cache-Control", f"public, max-age={KIT_KEPT_S}")
        self.end_headers()
        self.wfile.write(sent)

    def _send_to(self, path: str) -> None:
        self.send_response(303)
        self.send_header("Location", path)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _json(self, code: int, obj: dict, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(obj).encode()
        if extra_headers is NOT_KEPT:
            # What she wrote: not one character of markup in it, even to a browser that opens it as a page.
            body = body.replace(b"&", b"\\u0026").replace(b"<", b"\\u003c").replace(b">", b"\\u003e")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for header, value in (extra_headers or {}).items():
            self.send_header(header, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        """Nothing per request; uploads, what was let in and what was refused are printed above."""


def own_address() -> str:
    """The device's address on the network it is on, or "" on none: the one
    it would send from to somewhere outside. Nothing is sent to find it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as outward:
        try:
            outward.connect(("192.0.2.1", 9))       # an address set aside for examples; no packet leaves
        except OSError:
            return ""
        return outward.getsockname()[0]


def tell_the_screen(listing: Callable[[], list], pairing: Pairing, input_dir: Path, port: int = PORT,
                    name: Callable[[], str] = lambda: "") -> None:
    """Answer the screen's files page from now on.

    The page says when it is opened ("files.opened") and closed
    ("files.closed"): only between the two is there a key and a code to be
    let in with (`pairing`). "files.forget" takes every phone and computer
    that was let in away again. "files.remove", with the `name` of a
    document, takes that document off the device (its file in `input_dir`),
    as the page in a browser does, and the answer that follows is without it.

    It asks with "files.look" and is told, with "files.listed":

        link        the address a browser opens, "" on no network
        name        the device's name on the network, to be typed in the
                    place of the address's numbers ("aura-k7m2.local"); ""
                    while none is announced (`name` says)
        qr          the QR code a phone is let in with, row by row ("1" is a
                    dark module); [] when the key is dead, or on no network
        code        the six digits a computer is let in with, or ""
        let_in      what was let in since the page was opened: "phone",
                    "computer" or ""
        paired      how many phones and computers are let in, in all
        documents   the documents there are, as `listing` gives them: a
                    document in a folder is named by its path ("Car/Engine/torque.pdf")
        folders     every folder's path, empty ones too, as GET /documents
                    gives them ("Car", "Car/Engine"), sorted
        locked      she is locked: there is nothing to be let in with, and
                    the documents and folders are not told

    **While she is locked** ("lock.state" with `locked`, from boot/lock.py)
    nobody is let in: the page may be opened and there is still no key and
    no code, `qr` is [], `code` "" and `documents` []. Nothing is forgotten
    and nothing removed for the screen either. The answer that says so is
    given at the moment she is locked, asked for or not, and another when
    she is opened: to be let in then, the page is opened anew.

    **A reset** ("reset.done", from boot/reset.py, when everything of the
    user's has been erased) forgets every phone and computer, locked or not,
    and writes nothing.

    The device's password is not among them: it is for a script, and is on
    no screen.

    Whoever asks is not kept waiting: the answer is worked out on a thread
    of its own, one at a time, and a question asked meanwhile adds nothing.
    But when the page was opened, the phones forgotten or a document removed
    while an answer was being worked out, another follows it: that one may
    not have it yet, and the QR code would come two seconds late. If an answer cannot be worked
    out (the index is read from its file each time), the log says why and
    the screen keeps what it had."""
    one_at_a_time = threading.Lock()
    anew = threading.Event()        # something changed that the answer being worked out may not have
    drawn = ["", []]        # the last address a QR code was worked out for, and the code: it is asked for every two seconds

    def qr_for(address: str) -> list:
        if drawn[0] != address:
            drawn[:] = [address, qr.modules(address)]
        return drawn[1]

    def answer() -> None:
        try:
            anew.clear()
            address = own_address()
            link = f"https://{address}:{port}" if address else ""
            shown, locked = pairing.shown(), pairing.locked
            bus.emit("files.listed", link=link, name=name() if link else "",
                     documents=[] if locked else listing(),
                     folders=[] if locked else walk_input(input_dir)[1],
                     qr=qr_for(link + KEY_PATH + shown["key"]) if link and shown["key"] and not locked else [],
                     code="" if locked else shown["code"], let_in=shown["let_in"], paired=shown["paired"],
                     locked=locked)
        except Exception as error:
            print(f"[upload] The screen could not be told the documents: {error}")
        finally:
            one_at_a_time.release()
            if anew.is_set():
                asked()

    def asked(**_said) -> None:
        if one_at_a_time.acquire(blocking=False):
            threading.Thread(target=answer, daemon=True, name="files").start()

    def asked_anew() -> None:
        anew.set()
        asked()

    def opened(**_said) -> None:
        pairing.open()
        asked_anew()

    def closed(**_said) -> None:
        pairing.close()

    def forget(**_said) -> None:
        if pairing.locked:
            print("[upload] She is locked: no phone or computer is forgotten at the screen")
            return
        print(f"[upload] Every phone and computer was forgotten at the screen ({pairing.forget_all()})")
        asked_anew()

    def remove(name: object = "", **_said) -> None:
        if pairing.locked:
            print("[upload] She is locked: no document is removed at the screen")
            return

        # On a thread of its own: the screen says it between two frames, and a disk can be slow.
        def removed() -> None:
            problem = remove_document(input_dir, name)
            if problem == "bad file name":
                print("[upload] The screen asked for a document to be removed by a name no document can have")
            else:
                print(f"[upload] {name} was not removed at the screen: {problem}" if problem
                      else f"[upload] {name} was removed at the screen")
            asked_anew()

        threading.Thread(target=removed, daemon=True, name="files-remove").start()

    def lock(locked: bool = False, **_said) -> None:
        # The lock says how it stands with every digit typed; only locked and opened matter here.
        if bool(locked) == pairing.locked:
            return
        pairing.she_is_locked(locked)
        print("[upload] She is locked: no phone or computer is let in until she is opened" if locked
              else "[upload] She is open: a phone or computer can be let in at the screen again")
        asked_anew()

    def reset(**_said) -> None:
        # Everything of the user's was erased, locked or not, and the app is about to end.
        print(f"[upload] A reset: every phone and computer is forgotten ({pairing.erased()})")

    bus.on("files.look", asked)
    bus.on("files.opened", opened)
    bus.on("files.closed", closed)
    bus.on("files.forget", forget)
    bus.on("files.remove", remove)
    bus.on("lock.state", lock)
    bus.on("reset.done", reset)


def start(listing: Callable[[], list], settings, passcode=None) -> None:
    """Start the upload server in a daemon thread. `listing` gives the
    documents on the device and what became of each; `settings` is the app's
    settings (core.state), which keep the user's name; `passcode` is the
    lock's (boot/passcode.py), which lets a browser in to the chat."""
    password = load_or_create_password(PASSWORD_FILE)
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    # Parts of uploads that a restart cut short; one sent with its SHA-256 is kept to go on with, for a day.
    for leftover in DATA_DIR.glob(TEMP_PREFIX + "*"):
        if not leftover.name.startswith(PART_PREFIX):
            leftover.unlink()
    Parts(DATA_DIR).sweep()
    pairing = Pairing(SESSIONS_FILE)
    called = getattr(settings, "puck_name", None) or ""
    server = UploadServer(("0.0.0.0", PORT), password, INPUT_DIR, DATA_DIR,
                          tls_settings(CERT_FILE, KEY_FILE, f"{called}.local" if called else own_name()),
                          listing, settings, pairing, passcode)
    server.chat.listen()
    # The reset erases data/chat_stays.json; what is in memory goes with it.
    bus.on("reset.done", lambda **_said: print(f"[upload] A reset: every browser let in to the chat is forgotten "
                                               f"({server.chat_stays.forget_all()})"))
    threading.Thread(target=server.serve_forever, daemon=True, name="upload-https").start()
    open_named_ports(server)
    announcer = LocalName(own_address)
    announcer.use(called)
    announcer.start()

    def named(name: str = "", **_said) -> None:
        if pairing.locked:
            print("[upload] She is locked: the device's name stays as it is")
            return
        settings.puck_name = name or None
        announcer.use(name or "")

    bus.on("puck.named", named)
    tell_the_screen(listing, pairing, INPUT_DIR, PORT, announcer.announced)
    print(f"[upload] Listening on port {PORT} (HTTPS); the password is in {PASSWORD_FILE}")
    print(f"[upload] Certificate fingerprint (SHA-256): {certificate_fingerprint(CERT_FILE)}")


def open_named_ports(server: UploadServer) -> None:
    """Also listen on 80 and 443, so a computer that types the puck's name
    with no port reaches this page. A browser asks 443 for https and 80 for
    http. 8080 stays, so a link that already names it keeps working. Binding
    those two needs CAP_NET_BIND_SERVICE on the unit; without it they are
    not opened and the log says so."""
    if server.server_address[1] != 8080:
        return
    https_port = 8080
    for named in (443, 80):
        try:
            extra = UploadServer(("0.0.0.0", named), server.password, server.input_dir, server.temp_dir,
                                 server.tls, server.listing, server.settings, server.pairing, server.passcode)
            extra.contents, extra.drops, extra.parts, extra.chat = server.contents, server.drops, server.parts, server.chat
            extra.chat_stays = server.chat_stays
        except OSError as error:
            print(f"[upload] Port {named} is not open ({error}); a name with no port does not reach the page there")
            continue
        extra.https_port = 443 if named == 443 else https_port
        if named == 443:
            https_port = 443
        threading.Thread(target=extra.serve_forever, daemon=True, name=f"upload-{named}").start()
        print(f"[upload] Listening on port {named}" + (" (HTTPS)" if named == 443 else ", sent on to https"))
