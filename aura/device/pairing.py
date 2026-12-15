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

What is let in is given a token, which its browser keeps as a cookie, and
has a stay from then on. **A stay ends by itself** (the user, 15 December,
of a page that was still let in the morning after: "file upload dashboard
needs to timeout and exit back to screen requesting code"):

    STAY_UNUSED_S     a quarter of an hour after the last thing that was
                      done with it. What a page asks by itself, to see
                      whether it is still let in or how far a document is,
                      is not something done (`used=False`): a page left
                      open keeps no stay alive.
    STAY_AT_MOST_S    two hours after it began, whatever is done with it:
                      whoever had the cookie of a stay could otherwise keep
                      it for ever by using it.

It also ends when the browser leaves at its own word (forget), when
everything is forgotten at the screen (forget_all), **when the same address
on the network is let in again** (counts_once: one computer in two browsers,
or by the device's two names, is one computer to the person who counts
them, and the stay of before is the one that ends), and when the app ends:
**the stays are in this process's memory and nowhere else.** They used to be
in data/upload_sessions.json, good for 30 days from the last use by the
board's clock; a file of that name left by the app of before is removed
when this starts. So "paired", which the screen's files page shows, is the
number of phones and computers that can send documents at that moment.

The times are counted with the clock nothing sets (`timer`), as the five
minutes of the key and the code are.

Neither the key, the code nor a token is ever printed, and of a token only
its SHA-256 is kept. No HTTP here; device/upload.py asks.
"""

from __future__ import annotations

import hashlib
import hmac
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
STAY_UNUSED_S = 15 * 60.0       # a stay ends when nothing has been done with it for this long,
STAY_AT_MOST_S = 2 * 3600.0     # and this long after it began, whatever is done with it

BY_KEY, BY_CODE = "phone", "computer"       # what was let in last, as the screen says it


class _Stay:
    """One phone or computer that is let in: when its stay began, when
    something was last done with it, and the address it was let in from."""
    __slots__ = ("began", "used", "peer")

    def __init__(self, now: float, peer: str = ""):
        self.began = self.used = now
        self.peer = peer


class Pairing:
    def __init__(self, left_from_before: Path | None = None, timer=time.monotonic):
        """`timer` counts the five minutes of a key and a code and how long
        a stay has lasted. `left_from_before` is the file the app of before
        kept the stays in: it is removed, and nothing is kept in it."""
        self._timer = timer
        self._lock = threading.Lock()
        self._key = ""
        self._code = ""
        self._ends_at = 0.0
        self._wrong = 0
        self._paused_until = 0.0
        self._let_in = ""                               # BY_KEY or BY_CODE, since the page was opened
        self._locked = False                            # she is locked: there is no key and no code, and none is made
        self._stays: dict[str, _Stay] = {}              # by each token's hash
        if left_from_before is not None:
            try:
                left_from_before.unlink()
                print(f"[upload] {left_from_before.name} of the app before was removed: "
                      f"every phone and computer has to be let in anew, and none is kept across a start")
            except FileNotFoundError:
                pass
            except OSError as error:
                print(f"[upload] {left_from_before.name} of the app before could not be removed "
                      f"({type(error).__name__}); nothing is read from it")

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
            self._end_what_is_over()
            return {"key": self._key, "code": self._code, "let_in": self._let_in, "paired": len(self._stays)}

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

    # --- the stays --------------------------------------------------------------

    def knows(self, token: str, used: bool = True) -> bool:
        """True if `token` was given out here and its stay is not over. With
        `used`, something is done with it now, and the quarter of an hour
        begins again; without, it is only asked after."""
        if not token:
            return False
        with self._lock:
            self._end_what_is_over()
            stay = self._stays.get(_hash(token))
            if stay is None:
                return False
            if used:
                stay.used = self._timer()
            return True

    def ends_in(self, token: str) -> float:
        """How many seconds `token`'s stay has left if nothing more is done
        with it; 0 for one that is not let in. Asking does nothing to it."""
        if not token:
            return 0.0
        with self._lock:
            self._end_what_is_over()
            stay = self._stays.get(_hash(token))
            return max(0.0, self._ends_at_for(stay) - self._timer()) if stay is not None else 0.0

    def counts_once(self, token: str, before: str = "", peer: str = "") -> bool:
        """`token` was just given to a browser at the address `peer`, which
        showed the token `before` if it had one. The stay of that token and
        every other stay of that address end: it is the same phone or
        computer let in again, and counts once. True if one ended."""
        with self._lock:
            mine = _hash(token) if token else ""
            stay = self._stays.get(mine)
            if stay is None:
                return False
            stay.peer = peer
            again = [name for name, other in self._stays.items()
                     if name != mine and ((before and name == _hash(before)) or (peer and other.peer == peer))]
            for name in again:
                del self._stays[name]
            return bool(again)

    def forget(self, token: str) -> bool:
        """The phone or computer that holds `token` has to be let in anew;
        the others stay. True if it was let in."""
        if not token:
            return False
        with self._lock:
            return self._stays.pop(_hash(token), None) is not None

    def forget_all(self) -> int:
        """Every phone and computer has to be let in anew. Returns how many there were."""
        with self._lock:
            self._end_what_is_over()
            there_were = len(self._stays)
            self._stays = {}
            self._let_in = ""
            return there_were

    def erased(self) -> int:
        """Everything of the user's was erased (boot/reset.py): nobody is
        let in any more, locked or not, and there is no key and no code.
        Returns how many there were."""
        with self._lock:
            self._end_what_is_over()
            there_were = len(self._stays)
            self._stays = {}
            self._key = self._code = self._let_in = ""
            return there_were

    def _ends_at_for(self, stay: _Stay) -> float:
        return min(stay.used + STAY_UNUSED_S, stay.began + STAY_AT_MOST_S)

    def _end_what_is_over(self) -> None:
        """The stays whose time is up end, and the log says of each why."""
        now = self._timer()
        for name, stay in list(self._stays.items()):
            if now < self._ends_at_for(stay):
                continue
            del self._stays[name]
            whose = stay.peer or "A phone or computer"
            if stay.began + STAY_AT_MOST_S <= stay.used + STAY_UNUSED_S:     # whichever was over first
                print(f"[upload] {whose} has to be let in anew: it was let in {_spoken(STAY_AT_MOST_S)} ago")
            else:
                print(f"[upload] {whose} has to be let in anew: nothing was done from it for {_spoken(STAY_UNUSED_S)}")

    def _new_token(self) -> str:
        token = secrets.token_urlsafe(TOKEN_BYTES)
        self._end_what_is_over()
        self._stays[_hash(token)] = _Stay(self._timer())
        return token


def _spoken(seconds: float) -> str:
    """A length of time as the log says it: "15 minutes", "2 hours"."""
    minutes = round(seconds / 60)
    if minutes >= 120 and minutes % 60 == 0:
        return f"{minutes // 60} hours"
    return f"{minutes} minute" + ("" if minutes == 1 else "s")


def _new_code() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(CODE_DIGITS))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _same(given: str, kept: str) -> bool:
    """Compared in the same time whatever is given."""
    return hmac.compare_digest(given.encode(), kept.encode())
