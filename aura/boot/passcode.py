"""
boot.passcode -- The passcode that opens her: six digits, typed on the screen.

    passcode = Passcode()
    passcode.set("418205")          # ValueError when it is not six digits
    passcode.opens("418205")        # True, False, or None when it was not looked at

The digits are kept nowhere. What is kept (data/passcode.json, on the device
only, readable by the app's account alone) is what they come to with a salt
after ROUNDS of PBKDF2, and how many wrong ones were typed in a row. Six
digits are a million passcodes, so the file does not keep a passcode from
somebody who has the file: what keeps it is that it is typed by hand at the
screen, and that wrong ones are waited after. FREE_TRIES wrong in a row are
looked at as they come; after that the next is not looked at for WAITS_S,
longer each time, and the count is kept over a restart.

Nothing here prints a passcode, and nothing that is given one may.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Optional

from core.config import DATA_DIR

DIGITS = 6
ROUNDS = 200_000
FREE_TRIES = 5
WAITS_S = (30.0, 60.0, 120.0, 300.0)       # after the fifth wrong one, the sixth, the seventh, and every one from then on


def is_one(code: str) -> bool:
    """Whether `code` is what a passcode is: DIGITS digits and nothing else."""
    return isinstance(code, str) and len(code) == DIGITS and code.isascii() and code.isdigit()


class Passcode:
    def __init__(self, path: Optional[Path] = None, rounds: int = ROUNDS) -> None:
        self._path = Path(path) if path else Path(DATA_DIR) / "passcode.json"
        self._rounds = rounds
        self._kept = self._read()
        # A wait that a restart cut short begins again: the clock that
        # counts it (time.monotonic) begins again with the board.
        self._not_before = time.monotonic() + self._wait_after(self.wrong)

    # ----- What is kept -----

    def _read(self) -> dict:
        try:
            kept = json.loads(self._path.read_text())
            return kept if isinstance(kept, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            print(f"[passcode] What is kept of the passcode cannot be read, so there is none: {error}")
            return {}

    def _write(self) -> None:
        """Beside the file and put in its place whole, so it is never half
        written; for the app's account alone."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        being_written = self._path.with_name(self._path.name + ".new")
        with open(os.open(being_written, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            json.dump(self._kept, file)
        os.replace(being_written, self._path)

    def _comes_to(self, code: str, salt: bytes, rounds: int) -> str:
        return hashlib.pbkdf2_hmac("sha256", code.encode(), salt, rounds).hex()

    # ----- Asked of it -----

    def is_set(self) -> bool:
        return bool(self._kept.get("hash") and self._kept.get("salt"))

    @property
    def wrong(self) -> int:
        """How many wrong passcodes were typed in a row."""
        return int(self._kept.get("wrong", 0))

    def set(self, code: str) -> None:
        """She has this passcode from now on, and no wrong ones are counted against it."""
        if not is_one(code):
            raise ValueError(f"a passcode is {DIGITS} digits")
        salt = secrets.token_bytes(16)
        self._kept = {"salt": salt.hex(), "rounds": self._rounds, "hash": self._comes_to(code, salt, self._rounds), "wrong": 0}
        self._not_before = 0.0
        self._write()

    def forget(self) -> None:
        """She has no passcode."""
        self._kept = {}
        self._not_before = 0.0
        try:
            self._path.unlink()
        except FileNotFoundError:
            pass

    @staticmethod
    def _wait_after(wrong: int) -> float:
        """How long the next passcode is not looked at, after that many wrong ones in a row."""
        if wrong < FREE_TRIES:
            return 0.0
        return WAITS_S[min(wrong - FREE_TRIES, len(WAITS_S) - 1)]

    def wait_s(self) -> float:
        """How long until a passcode is looked at again; 0 when one is now."""
        return max(0.0, self._not_before - time.monotonic())

    def opens(self, code: str) -> Optional[bool]:
        """Whether `code` is her passcode. None when it was not looked at:
        she has none, or too many wrong ones were typed and the wait after
        them is not over (`wait_s`)."""
        if not self.is_set() or self.wait_s() > 0:
            return None
        try:
            salt, rounds = bytes.fromhex(self._kept["salt"]), int(self._kept["rounds"])
        except (KeyError, ValueError):
            return None
        right = is_one(code) and hmac.compare_digest(self._comes_to(code, salt, rounds), str(self._kept["hash"]))
        if right:
            if self.wrong:
                self._kept["wrong"] = 0
                self._write()
            return True
        self._kept["wrong"] = self.wrong + 1
        self._not_before = time.monotonic() + self._wait_after(self.wrong)
        self._write()
        return False
