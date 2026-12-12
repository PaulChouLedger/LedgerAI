"""
device.local_name -- the name a computer's browser is given for the device.

A phone is let in to the upload page by a QR code, which has the device's
address in it as numbers. On a computer the address is typed, and a name is
typed more easily than numbers: "aura-k7m2.local". The four signs after
"aura-" are worked out from the machine's id (/etc/machine-id), so they are
the same after every start and differ from one device to the next. (The
boards all call themselves "ubuntu", and the Orin Nano's avahi had been
through 46 names by 11 December for it: "ubuntu-46.local".)

The name is announced on the network (mDNS) by avahi, which the board runs:

    avahi-publish -a -R aura-k7m2.local 10.0.0.2

a program started beside the app, which any account may run. The name holds
while that program runs, and is the app's to say only once the program has
written that it is established. When the device's address changes (another
network), the program is ended and started again with the new one; on no
network it is not run. If it ends by itself, or cannot announce the name,
the log says why, once, and it is tried again a minute later.

    ops/logs.sh unit aura4.service 200 | grep '\\[name\\]'
    # [name] aura-k7m2.local is 10.0.0.2 on this network
    # [name] aura-k7m2.local is not announced: Failed to create client object: Daemon not running

What avahi-publish does was looked at in a Linux container with the board's
version of it (0.8), not on a board: it says "Established under name" on its
standard error about a second after it starts, an ordinary account may run
it, and killed, the name is gone at once. When it cannot add the name it
says why and may still end with 0, so how it ended says nothing.

Not known: whether a Windows computer or an Android phone finds a ".local"
name (the QR code does not need it).

Standard library.
"""

from __future__ import annotations

import atexit
import hashlib
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

MACHINE_ID = Path("/etc/machine-id")
SIGNS = 4                                       # of the name, after "aura-"
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"    # without the look-alikes l/1, o/0, i
PROGRAM = "avahi-publish"
ESTABLISHED = "Established under name"          # what the program writes once the name holds
LOOKS_EVERY_S = 5.0                             # how often the device's address is looked at
TRIES_AGAIN_AFTER_S = 60.0                      # after the program ended by itself
ENDS_WITHIN_S = 2.0                             # the program, told to end


def name_of(machine_id: str) -> str:
    """The device's name on the network, from the machine's id; "" without one."""
    if not machine_id.strip():
        return ""
    digest = hashlib.sha256(machine_id.strip().encode()).digest()
    return "aura-" + "".join(ALPHABET[byte % len(ALPHABET)] for byte in digest[:SIGNS]) + ".local"


def own_name(machine_id: Path = MACHINE_ID) -> str:
    """This device's name; "" on a machine that has no id to make one from."""
    try:
        return name_of(machine_id.read_text())
    except OSError:
        return ""


class LocalName:
    """Keeps the device's name announced at the address it has. `address`
    gives that address, "" on no network."""

    def __init__(self, address: Callable[[], str], machine_id: Path = MACHINE_ID,
                 timer: Callable[[], float] = time.monotonic) -> None:
        self.name = own_name(machine_id)
        self._address = address
        self._timer = timer
        self._path = shutil.which(PROGRAM)
        self._lock = threading.Lock()
        self._program: Optional[subprocess.Popen] = None
        self._reads: Optional[threading.Thread] = None
        self._at = ""                   # the address the program was started with
        self._holds = False             # the program has said the name is established
        self._wrote = ""                # the last other thing it wrote
        self._not_before = 0.0          # when it may next be started, after it ended by itself
        self._said = ""                 # why it is not announced, as the log last had it

    def start(self) -> None:
        """Announce the name from now on, on a thread of its own."""
        if not self.name:
            print(f"[name] This device has no name on the network: {MACHINE_ID} cannot be read")
        elif self._path is None:
            print(f"[name] {self.name} is not announced: there is no {PROGRAM} here")
        else:
            atexit.register(self.stop)
            threading.Thread(target=self._keep, daemon=True, name="local-name").start()

    def announced(self) -> str:
        """The name, while it holds on the network; "" otherwise."""
        with self._lock:
            program = self._program
            return self.name if program is not None and program.poll() is None and self._holds else ""

    def look(self) -> None:
        """Have the name announced at the address the device has now."""
        if not self.name or self._path is None:
            return
        address = self._address()
        program, reads = self._program, self._reads
        if program is not None and program.poll() is not None and reads is not None:
            reads.join(ENDS_WITHIN_S)                                       # for its last words to be read
        with self._lock:
            program = self._program
            if program is not None and program.poll() is not None:         # it ended by itself
                self._gave_up(self._wrote or f"{PROGRAM} ended (exit {program.returncode})")
                program = None
            if program is not None and address == self._at:
                return
            self._end()
            if not address or self._timer() < self._not_before:
                return
            self._at, self._holds, self._wrote = address, False, ""
            try:
                # close_fds=False: the app's process is not copied to start it (tests/aura/test_volume.py says why).
                self._program = subprocess.Popen([self._path, "-a", "-R", self.name, address], close_fds=False,
                                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                 stderr=subprocess.STDOUT, text=True, errors="replace")
            except OSError as error:
                self._gave_up(str(error))
                return
            self._reads = threading.Thread(target=self._read, args=(self._program, address), daemon=True,
                                           name="local-name-program")
            self._reads.start()

    def stop(self) -> None:
        """End the program: the name is announced no longer."""
        with self._lock:
            self._end()

    def _keep(self) -> None:
        while True:
            try:
                self.look()
            except Exception as error:      # whatever it is, the name is looked after again
                print(f"[name] {self.name} could not be looked after: {error}")
            time.sleep(LOOKS_EVERY_S)

    def _read(self, program: subprocess.Popen, address: str) -> None:
        for line in program.stdout:
            line = line.strip()
            if line.startswith(ESTABLISHED):
                with self._lock:
                    if program is self._program:
                        self._holds, self._said = True, ""
                print(f"[name] {self.name} is {address} on this network")
            elif line:
                with self._lock:
                    if program is self._program:
                        self._wrote = line
        program.stdout.close()

    def _gave_up(self, why: str) -> None:
        self._program, self._holds = None, False
        self._not_before = self._timer() + TRIES_AGAIN_AFTER_S
        if why != self._said:
            self._said = why
            print(f"[name] {self.name} is not announced: {why}")

    def _end(self) -> None:
        program, self._program, self._holds = self._program, None, False
        if program is None or program.poll() is not None:
            return
        program.terminate()
        try:
            program.wait(ENDS_WITHIN_S)
        except subprocess.TimeoutExpired:
            program.kill()
            program.wait()
