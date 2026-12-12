"""
device.local_name -- the name a computer's browser is given for the device.

A phone is let in to the upload page by a QR code, which has the device's
address in it as numbers. On a computer the address is typed. The name in it
is the one set for the puck ("kitchen.local"; the settings keep it, and
`use` announces it). Until one is set, it is worked out from the serial
number of the Jetson module so two pucks do not share a name: "aura-k7m2.local".
The four signs after "aura-" come from that number
(/proc/device-tree/serial-number, which any account may read), so they are
the same after every start and differ from one device to the next. (The
boards all call themselves "ubuntu", and the Orin Nano's avahi had been
through 46 names by 11 December for it: "ubuntu-46.local".)

**Not from /etc/machine-id, which is on the disk and so is whatever the
disk was copied from.** Until 12 December the name was made from it, and
the Orin Nano and the Orin NX both called themselves "aura-ckzz.local":
the two have the same machine id, a file dated August 2025 on both, months
before either was installed, so most likely it came in the image they were
flashed with, and every board flashed with it has it (and so has every
puck whose disk is a copy of a finished one, tools/clone_factory/). The
module's number is the hardware's and is not on the disk. The machine's id
is still what the name is made from where there is no such number, a
development machine; two of those could have one name.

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
    # [name] aura-k7m2.local is not announced: another device on this network has that name (avahi-publish: ...)

**When another device holds the name, the program stops on an assertion**
("avahi_entry_group_add_address: Assertion `name' failed"), which is what
the two boards with one name wrote in turn. As avahi's source reads: told of
the collision, the program asks avahi for another name, avahi makes one only
of a name without a dot, and the program goes on with none. That it is the
collision was not tried with two devices on purpose; the log says it in
words and keeps what the program wrote.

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

SERIAL = Path("/proc/device-tree/serial-number")   # the Jetson module's own number; it is not on the disk
MACHINE_ID = Path("/etc/machine-id")               # what a machine without that number has; a copied disk has the same
SIGNS = 4                                       # of the name, after "aura-"
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"    # without the look-alikes l/1, o/0, i
PROGRAM = "avahi-publish"
ESTABLISHED = "Established under name"          # what the program writes once the name holds
LOOKS_EVERY_S = 5.0                             # how often the device's address is looked at
TRIES_AGAIN_AFTER_S = 60.0                      # after the program ended by itself
ENDS_WITHIN_S = 2.0                             # the program, told to end
# What the program writes when another device has the name (the module's text says how it comes to this).
# "Local name collision" is another thing: this machine's own avahi has the name already.
TAKEN = ("Assertion `name' failed", "Name collision, picking new name")


def name_of(number: str) -> str:
    """The device's name on the network, from a number that is the device's
    own (the module's serial number, or the machine's id); "" without one."""
    number = number.replace("\0", "").strip()
    if not number:
        return ""
    digest = hashlib.sha256(number.encode()).digest()
    return "aura-" + "".join(ALPHABET[byte % len(ALPHABET)] for byte in digest[:SIGNS]) + ".local"


def own_name(machine_id: Optional[Path] = None, serial: Optional[Path] = None) -> str:
    """This device's name: from the module's serial number, and where there
    is none from the machine's id; "" on a machine that has neither."""
    for number in (serial or SERIAL, machine_id or MACHINE_ID):
        try:
            name = name_of(number.read_text(errors="replace"))
        except OSError:
            continue
        if name:
            return name
    return ""


def in_words(wrote: str) -> str:
    """Why the name is not announced, from what the program wrote."""
    if any(words in wrote for words in TAKEN):
        return f"another device on this network has that name ({wrote})"
    return wrote


class LocalName:
    """Keeps the device's name announced at the address it has. `address`
    gives that address, "" on no network."""

    def __init__(self, address: Callable[[], str], machine_id: Optional[Path] = None,
                 timer: Callable[[], float] = time.monotonic, serial: Optional[Path] = None) -> None:
        self._machine_id, self._serial = machine_id, serial
        self.name = own_name(machine_id, serial)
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
            print(f"[name] This device has no name on the network: neither {SERIAL} nor {MACHINE_ID} can be read")
        elif self._path is None:
            print(f"[name] {self.name} is not announced: there is no {PROGRAM} here")
        else:
            atexit.register(self.stop)
            threading.Thread(target=self._keep, daemon=True, name="local-name").start()

    def use(self, called: str) -> None:
        """Announce `called`.local, the name set on the puck. With none, the
        name is the one from the module's number, as before. The program is
        started again with it, at the next look."""
        name = f"{called}.local" if called else own_name(self._machine_id, self._serial)
        with self._lock:
            if name == self.name:
                return
            self.name = name
            self._at = ""               # look() ends the program and starts it with the new name
            self._holds = False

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
            print(f"[name] {self.name} is not announced: {in_words(why)}")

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
