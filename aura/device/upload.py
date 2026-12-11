"""
device.upload -- password-protected page for sending documents to the puck.

A browser on the same network opens https://<puck>:8080, gives the device's
password and drops files. Each file is saved to data/input/, where the ingest
service (aura-ingest) picks it up. Under the drop area the page lists every
document on the device and what became of it: being read, ready to be asked
about, or that it cannot be read and why (it needs a password, say). What
became of them is the ingest's to know; the page is given a function that
tells it (rag.index.listing, by aura.py).

The device's screen has a files page, which tells the user the address to
open and the password, and lists the same documents (tell_the_screen).

At the bottom of the page the user can give their name. The documents name
people, so Aura has to know whose "my passport" is; typed here, the name is
spelled the way the documents spell it. It is kept in the app's settings
(core.state, which aura.py gives the page) and the model is told it with
every question (llm.engine). One name, for whoever speaks.

The password belongs to the device. It is made the first time the app starts
and kept in data/upload_password.txt, readable by the app's account only. It
is never in git and never printed in the log. The screen's files page shows
it, to whoever is at the device. To read it from the Mac:

    ops/run_remote.sh 'cat data/upload_password.txt'

To choose your own, write it to that file and restart the app. The browser
also asks for a user name; any name is accepted.

The page is HTTPS only, so the password and the files are encrypted on the
network; the port does not answer plain HTTP. The certificate also belongs to
the device: it is made the first time the app starts (data/upload_cert.pem,
with its key in data/upload_key.pem, readable by the app's account only).
No authority signed it, so a browser warns on the first visit. To be sure the
browser reached this device and not another one, compare the SHA-256
fingerprint the browser shows for the certificate with the one in the log:

    ops/logs.sh unit aura4.service 200 | grep fingerprint

Standard library, and the openssl program to make the certificate. Runs in a
daemon thread.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from core.bus import bus
from core.config import DATA_DIR

PORT = 8080
INPUT_DIR = DATA_DIR / "input"
PASSWORD_FILE = DATA_DIR / "upload_password.txt"
CERT_FILE = DATA_DIR / "upload_cert.pem"
KEY_FILE = DATA_DIR / "upload_key.pem"
CERT_DAYS = 3650                # how long a new certificate is valid

# The file types the ingest reads (FILE_TYPES in rag/documents.py; a test keeps the two in step).
# The page shows this list and the size limit below.
ALLOWED_SUFFIXES = {".pdf", ".txt", ".md", ".docx", ".xlsx"}
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_NAME_BYTES = 255            # the file system's limit
MAX_USER_NAME_CHARS = 60
MAX_USER_NAME_BYTES = 1024      # the most that is read of a request that gives the name
MIN_PASSWORD_LENGTH = 8
FAILED_LOGIN_DELAY_S = 1.0      # slows down guessing
REQUEST_TIMEOUT_S = 60          # a stalled connection is dropped after this
COPY_CHUNK_BYTES = 1024 * 1024

# A generated password: four groups of four, without the look-alikes l/1, o/0, i.
PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
PASSWORD_GROUPS = 4
PASSWORD_GROUP_LENGTH = 4

TEMP_PREFIX = ".upload-"        # unfinished uploads, in data/ next to input/

# How often the page asks what became of the documents while one of them is
# still being read, in milliseconds. The ingest looks every two seconds.
LISTING_EVERY_MS = 2000

_UPLOAD_HTML = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Aura</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;
    background: #06091a; color: #dac89b;
    display: flex; justify-content: center; align-items: center;
    min-height: 100vh;
  }
  .column { width: 420px; padding: 32px 0; }
  .drop {
    padding: 48px;
    border: 2px dashed rgba(218,200,155,0.3); border-radius: 24px;
    text-align: center; transition: all 0.2s ease;
    cursor: pointer;
  }
  .drop.over { border-color: #dac89b; background: rgba(218,200,155,0.05); }
  .drop h1 { font-size: 20px; font-weight: 400; letter-spacing: 1px; margin-bottom: 12px; }
  .drop p { font-size: 13px; color: rgba(218,200,155,0.5); }
  .status {
    margin-top: 20px; font-size: 13px; min-height: 18px;
    color: rgba(218,200,155,0.7);
  }
  .documents {
    margin-top: 28px; font-size: 13px; line-height: 1.8;
    color: rgba(218,200,155,0.7); overflow-wrap: anywhere;
  }
  .who { margin-top: 28px; font-size: 13px; color: rgba(218,200,155,0.7); }
  .who p { margin-top: 8px; color: rgba(218,200,155,0.5); }
  .who input, .who button {
    font: inherit; color: #dac89b; background: transparent; padding: 6px 10px;
    border: 1px solid rgba(218,200,155,0.3); border-radius: 8px;
  }
  .who input { width: 220px; margin: 0 8px; }
  .who button { cursor: pointer; }
  .ok { color: #50c8a5; }
  .err { color: #c88282; }
  input[type=file] { display: none; }
</style>
</head>
<body>
<div class="column">
<div class="drop" id="drop">
  <h1>Drop files for Aura</h1>
  <p>__TYPES_SHOWN__</p>
  <div class="status" id="status"></div>
</div>
<div class="documents" id="documents"></div>
<form class="who" id="who">
  <label for="name">Your name</label><input type="text" id="name" maxlength="__MAX_USER_NAME_CHARS__" autocomplete="off"><button>Save</button>
  <span id="saved"></span>
  <p>As your documents have it. Aura takes "I" and "my" in a question to mean this person.</p>
</form>
</div>
<input type="file" id="file" multiple
       accept="__TYPES_ACCEPTED__">
<script>
const drop = document.getElementById('drop');
const file = document.getElementById('file');
const status = document.getElementById('status');
const list = document.getElementById('documents');
const TYPES = '__TYPES_ACCEPTED__'.split(',');
const MAX_BYTES = __MAX_BYTES__;

drop.addEventListener('click', () => file.click());
drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', e => {
  e.preventDefault(); drop.classList.remove('over');
  upload(e.dataTransfer.files);
});
file.addEventListener('change', () => upload(file.files));

// One line per file, so an error is not hidden by the file after it.
async function upload(files) {
  status.replaceChildren();
  for (const f of files) {
    const line = document.createElement('div');
    status.appendChild(line);
    const show = (text, kind) => { line.textContent = text; line.className = kind; };
    // The puck checks type and size again; checking here gives the reason at once.
    if (!TYPES.some(t => f.name.toLowerCase().endsWith(t))) {
      show(f.name + ': file type not accepted', 'err');
      continue;
    }
    if (f.size > MAX_BYTES) {
      show(f.name + ': larger than ' + (MAX_BYTES / 1048576) + ' MB', 'err');
      continue;
    }
    show('Uploading ' + f.name + '...', '');
    try {
      const r = await fetch(location.origin + '/upload?name=' + encodeURIComponent(f.name), { method: 'POST', body: f });
      const j = await r.json();
      if (r.ok) show(f.name + ': received', 'ok');
      else show(f.name + ': ' + j.error, 'err');
    } catch(e) {
      show(f.name + ': connection error', 'err');
    }
    showDocuments();
  }
}

// Every document on the puck and what became of it. Receiving a file is not
// the end of it: the puck reads it afterwards, and a file it can make
// nothing of is said here. While one is still being read, ask again.
let asked = 0, again = null;
async function showDocuments() {
  const mine = ++asked;
  clearTimeout(again);
  let found;
  try {
    found = (await (await fetch(location.origin + '/documents')).json()).documents;
  } catch(e) {
    found = null;
  }
  if (mine !== asked) return;         // asked again meanwhile: that answer is the newer one
  if (found === null) {
    again = setTimeout(showDocuments, __LISTING_EVERY_MS__);
    return;
  }
  list.replaceChildren(...found.map(d => {
    const line = document.createElement('div');
    if ('error' in d) { line.textContent = d.name + ': cannot be read (' + d.error + ')'; line.className = 'err'; }
    else if ('passages' in d) { line.textContent = d.name + ': ready'; line.className = 'ok'; }
    else line.textContent = d.name + ': being read...';
    return line;
  }));
  if (found.some(d => !('error' in d) && !('passages' in d))) again = setTimeout(showDocuments, __LISTING_EVERY_MS__);
}
showDocuments();

// The user's name, as the puck has it.
const who = document.getElementById('name');
const saved = document.getElementById('saved');
fetch(location.origin + '/user').then(r => r.json()).then(j => { who.value = j.name; });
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
</script>
</body>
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


def create_certificate(cert_path: Path, key_path: Path) -> None:
    """Make this device's key and a certificate for its name, with and without ".local"."""
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    name = socket.gethostname().removesuffix(".local")
    key_path.unlink(missing_ok=True)        # a key whose certificate was never finished
    os.close(os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    _openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-out", str(key_path))
    unfinished = cert_path.with_name(cert_path.name + ".new")
    _openssl("req", "-x509", "-new", "-key", str(key_path), "-out", str(unfinished), "-days", str(CERT_DAYS),
             "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name},DNS:{name}.local")
    os.replace(unfinished, cert_path)       # the certificate appears last, so it never exists without its key


def tls_settings(cert_path: Path, key_path: Path) -> ssl.SSLContext:
    """TLS with the device's certificate, which is made the first time."""
    if not cert_path.exists():
        create_certificate(cert_path, key_path)
    settings = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)      # TLS 1.2 and 1.3
    settings.load_cert_chain(cert_path, key_path)
    return settings


def certificate_fingerprint(cert_path: Path) -> str:
    """SHA-256 of the certificate, written the way browsers show it."""
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert_path.read_text().strip())).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


def name_problem(name: str) -> str | None:
    """Why a file name is refused, or None if it is acceptable."""
    if not name or len(name.encode()) > MAX_NAME_BYTES:
        return "bad file name"
    if name != os.path.basename(name) or name.startswith("."):
        return "bad file name"
    if any(ord(character) < 32 for character in name):
        return "bad file name"
    if Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
        return "file type not accepted"
    return None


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
                 tls: ssl.SSLContext, listing: Callable[[], list], settings):
        super().__init__(address, _Handler)
        self.password = password
        self.input_dir = input_dir
        self.temp_dir = temp_dir
        self.tls = tls
        self.listing = listing      # the documents and what became of each, as rag.index.listing gives them
        self.settings = settings    # the app's settings (core.state); the user's name is one of them

    def get_request(self):
        # The TLS handshake is left to the connection's own thread
        # (_Handler.setup), so a client that connects and then says nothing
        # does not hold up the others.
        connection, address = super().get_request()
        return self.tls.wrap_socket(connection, server_side=True, do_handshake_on_connect=False), address

    def handle_error(self, request, client_address):
        """One line for a connection that failed; the full report for a fault in this code."""
        error = sys.exc_info()[1]
        if isinstance(error, OSError):      # includes TLS errors and timeouts
            print(f"[upload] connection from {client_address[0]} ended: {error}")
        else:
            super().handle_error(request, client_address)


def page_html() -> str:
    types = sorted(ALLOWED_SUFFIXES)
    return (_UPLOAD_HTML
            .replace("__TYPES_SHOWN__", ", ".join(suffix[1:] for suffix in types))
            .replace("__TYPES_ACCEPTED__", ",".join(types))
            .replace("__MAX_BYTES__", str(MAX_UPLOAD_BYTES))
            .replace("__MAX_USER_NAME_CHARS__", str(MAX_USER_NAME_CHARS))
            .replace("__LISTING_EVERY_MS__", str(LISTING_EVERY_MS)))


class _Handler(BaseHTTPRequestHandler):
    timeout = REQUEST_TIMEOUT_S

    def setup(self):
        self.request.settimeout(self.timeout)
        self.request.do_handshake()         # anything that is not TLS ends here
        super().setup()

    def do_GET(self):
        if not self._authorized():
            return
        path = urlsplit(self.path).path
        if path == "/documents":
            self._json(200, {"documents": self.server.listing()})
            return
        if path == "/user":
            self._json(200, {"name": self.server.settings.active_user_name or ""})
            return
        if path != "/":
            self._json(404, {"error": "not found"})
            return
        page = page_html().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def do_POST(self):
        if not self._authorized():
            return
        url = urlsplit(self.path)
        if url.path == "/user":
            self._set_user()
            return
        if url.path != "/upload":
            self._json(404, {"error": "not found"})
            return

        name = parse_qs(url.query).get("name", [""])[0]
        problem = name_problem(name)
        if problem:
            self._json(400, {"error": problem})
            return

        length_text = self.headers.get("Content-Length", "")
        if not length_text.isdigit():
            self._json(411, {"error": "length required"})
            return
        length = int(length_text)
        if length == 0:
            self._json(400, {"error": "empty file"})
            return
        if length > MAX_UPLOAD_BYTES:
            self._json(413, {"error": f"larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"})
            return

        # The body is the file. It is written next to the input folder and
        # moved in when complete, so the ingest service never sees part of one.
        descriptor, temp_name = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=self.server.temp_dir)
        try:
            with os.fdopen(descriptor, "wb") as out:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(COPY_CHUNK_BYTES, remaining))
                    if not chunk:
                        raise ConnectionError("the upload stopped before the end of the file")
                    out.write(chunk)
                    remaining -= len(chunk)
            os.replace(temp_name, self.server.input_dir / name)
        except BaseException:
            os.unlink(temp_name)
            raise
        print(f"[upload] {name} ({length} bytes) → {self.server.input_dir / name}")
        self._json(200, {"ok": True, "file": name, "bytes": length})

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

    def _authorized(self) -> bool:
        """True if the request carries the password; otherwise answers 401."""
        scheme, _, encoded = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() == "basic":
            try:
                _user, _, given = base64.b64decode(encoded, validate=True).decode("utf-8").partition(":")
            except ValueError:      # not base64, or not text
                given = ""
            if hmac.compare_digest(given.encode(), self.server.password.encode()):
                return True
            print(f"[upload] wrong password from {self.client_address[0]}")
            time.sleep(FAILED_LOGIN_DELAY_S)
        self._json(401, {"error": "password required"},
                   {"WWW-Authenticate": 'Basic realm="Aura", charset="UTF-8"'})
        return False

    def _json(self, code: int, obj: dict, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for header, value in (extra_headers or {}).items():
            self.send_header(header, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        """Nothing per request; uploads and wrong passwords are printed above."""


def own_address() -> str:
    """The device's address on the network it is on, or "" on none: the one
    it would send from to somewhere outside. Nothing is sent to find it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as outward:
        try:
            outward.connect(("192.0.2.1", 9))       # an address set aside for examples; no packet leaves
        except OSError:
            return ""
        return outward.getsockname()[0]


def tell_the_screen(listing: Callable[[], list], password: str, port: int = PORT) -> None:
    """Answer the screen's files page from now on. It asks with "files.look"
    and is told, with "files.listed", what its user needs to send a
    document (`link`, the address a browser opens, "" on no network; and
    `password`) and the `documents` there are, as `listing` gives them.
    Whoever asks is not kept waiting: the answer is worked out on a thread
    of its own, one at a time. If it cannot be (the index is read from its
    file each time), the log says why and the screen keeps what it had."""
    one_at_a_time = threading.Lock()

    def answer() -> None:
        try:
            address = own_address()
            bus.emit("files.listed", link=f"https://{address}:{port}" if address else "", password=password,
                     documents=listing())
        except Exception as error:
            print(f"[upload] The screen could not be told the documents: {error}")
        finally:
            one_at_a_time.release()

    def asked(**_said) -> None:
        if one_at_a_time.acquire(blocking=False):
            threading.Thread(target=answer, daemon=True, name="files").start()

    bus.on("files.look", asked)


def start(listing: Callable[[], list], settings) -> None:
    """Start the upload server in a daemon thread. `listing` gives the
    documents on the device and what became of each; `settings` is the app's
    settings (core.state), which keep the user's name."""
    password = load_or_create_password(PASSWORD_FILE)
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    # Parts of uploads that a restart cut short.
    for leftover in DATA_DIR.glob(TEMP_PREFIX + "*"):
        leftover.unlink()
    server = UploadServer(("0.0.0.0", PORT), password, INPUT_DIR, DATA_DIR, tls_settings(CERT_FILE, KEY_FILE), listing,
                          settings)
    threading.Thread(target=server.serve_forever, daemon=True, name="upload-https").start()
    tell_the_screen(listing, password)
    print(f"[upload] Listening on port {PORT} (HTTPS); the password is in {PASSWORD_FILE}")
    print(f"[upload] Certificate fingerprint (SHA-256): {certificate_fingerprint(CERT_FILE)}")
