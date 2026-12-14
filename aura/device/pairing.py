"""
device.pairing -- which phones and computers may use the upload page.

A phone or computer is let in by somebody at the device. While the screen's
files page is open there is one key and one code:

    the key     128 random bits, in the address the screen shows as a QR
                code. The first browser that asks for that address is let
                in, and the key is dead: a photograph of the screen is worth
                nothing afterwards.
    the code    six digits, for a computer, where the address is typed.
                Five wrong ones make a new code, and none is taken for half
                a minute after.

Both are made when the page opens and die when it closes, and five minutes
after it opened whatever happens. So nothing gets in unless somebody at the
device has that page open.

**While she is locked nobody is let in** (boot/lock.py; `she_is_locked`):
the key and the code die, none is made though the page is opened, and the
code is refused as "locked". Whoever cannot open her can then not have a
phone of theirs let in, to list her documents, remove them or send others.
Opened, the page has to be opened anew for a key and a code. What was let
in before goes on working, locked or not.

What is let in is given a token, which its browser keeps as a cookie. The
device keeps the token's SHA-256 and when it was last used, in
data/upload_sessions.json, readable by the app's account only: whoever reads
that file cannot make a cookie from it. A token is good while it is used at
least once in 30 days. forget_all() takes every one away, and forget() the
one a browser shows: when it leaves at its own word, and when it is let in
again while it still has the token of before, so that it counts once.

Neither the key, the code nor a token is ever printed. No HTTP here;
device/upload.py asks.

The 30 days are counted by the board's clock, which is wrong after a power
cut until the network sets it (it starts where it stopped). Slow, it keeps a
token a little longer; that is all.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

KEY_BYTES = 16                  # 128 bits
CODE_DIGITS = 6
LASTS_S = 300.0                 # how long a key and a code live at the most
WRONG_CODES = 5                 # this many wrong codes make a new one
PAUSE_S = 30.0                  # and no code is taken for this long after
TOKEN_BYTES = 32
TOKEN_LASTS_S = 30 * 24 * 3600  # from its last use
# A token's last use is written down when the one on file is older than this,
# so the file is not written with every request.
NOTED_AFTER_S = 3600.0

BY_KEY, BY_CODE = "phone", "computer"       # what was let in last, as the screen says it


class Pairing:
    def __init__(self, path: Path, clock=time.time, timer=time.monotonic):
        """`path` is the file the tokens' hashes are kept in. `clock` is the
        time of day, for the 30 days; `timer` counts the five minutes."""
        self._path = path
        self._clock = clock
        self._timer = timer
        self._lock = threading.Lock()
        self._key = ""
        self._code = ""
        self._ends_at = 0.0
        self._wrong = 0
        self._paused_until = 0.0
        self._let_in = ""                               # BY_KEY or BY_CODE, since the page was opened
        self._locked = False                            # she is locked: there is no key and no code, and none is made
        self._used: dict[str, float] = self._read()     # each token's hash, and when it was last used

    # --- the key and the code ------------------------------------------------

    def open(self) -> None:
        """The files page was opened: a new key and a new code. None while she is locked."""
        with self._lock:
            if self._locked:
                return
            self._key = secrets.token_urlsafe(KEY_BYTES)
            self._code = _new_code()
            self._ends_at = self._timer() + LASTS_S
            self._wrong = 0
            self._let_in = ""

    def close(self) -> None:
        """The files page was closed: the key and the code are dead."""
        with self._lock:
            self._key = self._code = self._let_in = ""

    def she_is_locked(self, locked: bool) -> None:
        """She is locked, or no longer. Locked, the key and the code are
        dead and none is made. Opened, there is none until the page is
        opened anew."""
        with self._lock:
            self._locked = bool(locked)
            if self._locked:
                self._key = self._code = self._let_in = ""

    @property
    def locked(self) -> bool:
        return self._locked

    def shown(self) -> dict:
        """What the screen shows: the `key` and the `code` (each "" when
        there is none), what was `let_in` since the page was opened ("phone",
        "computer" or ""), and how many phones and computers are `paired`."""
        with self._lock:
            self._expire()
            return {"key": self._key, "code": self._code, "let_in": self._let_in, "paired": len(self._used)}

    def spoil(self, given: str) -> None:
        """`given` crossed the network where anybody could read it. If it is
        the key, the key is dead."""
        with self._lock:
            self._expire()
            if self._key and _same(given, self._key):
                self._key = ""

    def take_key(self, given: str) -> str:
        """A token for whoever gives the key, once; "" for anything else."""
        with self._lock:
            self._expire()
            if not self._key or not _same(given, self._key):       # locked, there is no key
                return ""
            self._key, self._let_in = "", BY_KEY
            return self._new_token()

    def take_code(self, given: str, confirmed: bool = True) -> tuple[str, str]:
        """A token for whoever gives the code, once: (the token, ""). For
        anything else ("", why): "locked" while she is locked, "closed" when
        there is no code to give, "wait" during the pause after too many
        wrong ones, "room" when the code is right and the room has not been
        confirmed, "wrong"."""
        with self._lock:
            self._expire()
            if self._locked:
                return "", "locked"
            if self._timer() < self._paused_until:
                return "", "wait"
            if not self._code:
                return "", "closed"
            if _same(given, self._code):
                if not confirmed:
                    return "", "room"
                self._code, self._let_in = "", BY_CODE
                return self._new_token(), ""
            self._wrong += 1
            if self._wrong >= WRONG_CODES:
                self._code, self._wrong = _new_code(), 0
                self._paused_until = self._timer() + PAUSE_S
            return "", "wrong"

    def _expire(self) -> None:
        if (self._key or self._code) and self._timer() >= self._ends_at:
            self._key = self._code = ""

    # --- the tokens ------------------------------------------------------------

    def knows(self, token: str) -> bool:
        """True if `token` was given out here and has been used in the last 30 days."""
        if not token:
            return False
        name = _hash(token)
        with self._lock:
            used = self._used.get(name)
            if used is None:
                return False
            now = self._clock()
            if now - used > TOKEN_LASTS_S:
                del self._used[name]
                self._write()
                return False
            if now - used > NOTED_AFTER_S:
                self._used[name] = now
                self._write()
            return True

    def forget(self, token: str) -> bool:
        """The phone or computer that holds `token` has to be let in anew;
        the others stay. True if it was let in."""
        if not token:
            return False
        with self._lock:
            if self._used.pop(_hash(token), None) is None:
                return False
            self._write()
            return True

    def forget_all(self) -> int:
        """Every phone and computer has to be let in anew. Returns how many there were."""
        with self._lock:
            there_were = len(self._used)
            self._used = {}
            self._let_in = ""
            self._write()
            return there_were

    def erased(self) -> int:
        """Everything of the user's was erased, this part's file with it
        (boot/reset.py): nobody is let in any more, locked or not, and there
        is no key and no code. Nothing is written: a file put there now
        would be one the reset has to erase again. Returns how many there
        were."""
        with self._lock:
            there_were = len(self._used)
            self._used = {}
            self._key = self._code = self._let_in = ""
            return there_were

    def _new_token(self) -> str:
        token = secrets.token_urlsafe(TOKEN_BYTES)
        now = self._clock()
        self._used = {name: used for name, used in self._used.items() if now - used <= TOKEN_LASTS_S}
        self._used[_hash(token)] = now
        self._write()
        return token

    def _read(self) -> dict[str, float]:
        try:
            kept = json.loads(self._path.read_text())["tokens"]
            return {str(name): float(used) for name, used in kept.items()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            # Nothing is let in on the strength of a file that cannot be read.
            print(f"[upload] {self._path.name} cannot be read ({type(error).__name__}); "
                  f"every phone and computer has to be let in anew")
            return {}

    def _write(self) -> None:
        """The file is written beside itself and put in place whole, and is
        the app's account's alone from the moment it exists."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        unfinished = self._path.with_name(self._path.name + ".new")
        unfinished.unlink(missing_ok=True)
        descriptor = os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            json.dump({"tokens": self._used}, handle)
        os.replace(unfinished, self._path)


def _new_code() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(CODE_DIGITS))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _same(given: str, kept: str) -> bool:
    """Compared in the same time whatever is given."""
    return hmac.compare_digest(given.encode(), kept.encode())
