#!/usr/bin/python3
"""
The panel's light: header pin 7 is made an output at every start, and lit.

The puck's panel (Waveshare, 5 inch, 1080 by 1080) cannot be put out by
software: DPMS darkens it and it comes back by itself, and it has no
backlight the kernel knows. Waveshare's hardware change gives it one line:
the 2K resistor off the panel's board, and a wire from its pad to the
Jetson's header pin 7. High is lit, low is dark; there is no dimming.

Pin 7 is the pad soc_gpio59_pac6, the line PAC.06 (gpiochip0, line 144).
**As the board starts that pad does not drive**: the firmware leaves it an
input with its output switched off (tristate), `gpioset` is accepted and
nothing happens, and with the wire on pin 7 the panel is black. JetPack 6
gives no way to change that from a program but the pad's own register;
NVIDIA's other way is to flash the board with another pinmux ("Changing the
Pinmux" in the Jetson Linux Developer Guide, which is also where the bits
are from).

    panel_light output    as root, once at every start (aura-panel-light.service):
                          the pad is made an output, and the line put high
    panel_light lit       the line put high: by the app's unit, before the app
                          starts and whenever it has ended, so the panel is lit
                          when nothing of ours runs
    panel_light dark      the line put low (for a try by hand)

**The register is written only when it reads as the kernel says pin 7 is
set, and is put back when the kernel does not see pin 7 change**: then it
was not pin 7's, and nothing stays changed. The address is the SoC's
(Tegra234: PADCTL_A24 at 0x02448000, PADCTL_G7_SOC_GPIO59_0 at 0x30), so it
is tried on that SoC only, and on the carrier whose header has that pad on
pin 7 (P3768, the developer kit's).

What `output` found is kept in /run/aura-panel-light for the install's
--check, which is not root and cannot ask the kernel (its account of the
pads is root's to read).

A line that is let go keeps what it was last put at, on the kernel the Orin
NX has (L4T 36.5). On an earlier JetPack 6 the kernel gave a line that was
let go to the pad's other function (NVIDIA's forum, "bit 10 been set by
gpiod"); --check warns there.

A board without the wire is not harmed: pin 7 is then driven high into
nothing. The pad's other function is the audio master clock, which nothing
of the puck uses (its microphone and loudspeaker are on USB).

The install copies this file to /usr/local/lib/aura/panel_light, root's: it
runs as root, so it is not run from the tree, which the app's account owns.
The system's Python and its standard library, and the `gpiod` programs.
"""

from __future__ import annotations

import ctypes
import mmap
import os
import re
import subprocess
import sys

LINE = "PAC.06"                 # header pin 7, as the kernel names the line
PAD = "soc_gpio59_pac6"         # and its pad
REGISTER = 0x02448030           # PADCTL_G7_SOC_GPIO59_0
TRISTATE = 1 << 4               # the pad's output is switched off
INPUT = 1 << 6                  # the pad is read
OTHER_FUNCTION = 1 << 10        # the pad is the audio clock's, not a GPIO's
SOC = "nvidia,tegra234"         # the register's address is this SoC's
CARRIER = "nvidia,p3768-"       # and pin 7 is that pad on this carrier's header

MEMORY = "/dev/mem"
PINCONF = "/sys/kernel/debug/pinctrl/2430000.pinmux/pinconf-groups"
COMPATIBLE = "/proc/device-tree/compatible"
UPTIME = "/proc/uptime"
NOTE = "/run/aura-panel-light"


def the_kernel_says(pinconf: str, pad: str = PAD) -> dict[str, int]:
    """What the kernel's list of pads says of `pad`: {"pull": 2, "tristate": 1, "enable-input": 1, ...}.
    {} if it is not in the list."""
    said: dict[str, int] = {}
    ours = False
    for line in pinconf.splitlines():
        if re.match(r"\s*\d+\s*\(", line):          # "123 (soc_gpio59_pac6):" begins a pad
            if ours:
                break
            ours = f"({pad})" in line
            line = line.split(")", 1)[1]
        if ours:
            for name, value in re.findall(r"([a-z][a-z0-9-]*)=(-?\d+)", line):
                said[name] = int(value)
    return said


def as_the_register_reads(value: int) -> dict[str, int]:
    return {"pull": (value >> 2) & 3, "tristate": (value >> 4) & 1, "enable-input": (value >> 6) & 1}


class Register:
    """One 32-bit register of the SoC, read and written whole."""

    def __init__(self, memory: str = "", address: int = REGISTER):
        memory = memory or MEMORY
        page = address & ~(mmap.ALLOCATIONGRANULARITY - 1)
        self._file = os.open(memory, os.O_RDWR | os.O_SYNC)
        self._mapped = mmap.mmap(self._file, mmap.ALLOCATIONGRANULARITY, mmap.MAP_SHARED,
                                 mmap.PROT_READ | mmap.PROT_WRITE, offset=page)
        self._word = ctypes.c_uint32.from_buffer(self._mapped, address - page)

    @property
    def value(self) -> int:
        return self._word.value

    @value.setter
    def value(self, value: int) -> None:
        self._word.value = value

    def close(self) -> None:
        del self._word
        self._mapped.close()
        os.close(self._file)


def make_an_output(register, kernel) -> tuple[bool, str]:
    """Have pin 7's pad drive. `kernel()` is what the kernel says of the pad
    now. Returns (it drives, what was done or why not)."""
    before = kernel()
    if "tristate" not in before:
        return False, f"the kernel's list of pads has no {PAD}: nothing changed"
    if before["tristate"] == 0:
        return True, "it drove already: nothing changed"
    old = register.value
    read = as_the_register_reads(old)
    if any(before.get(name) != value for name, value in read.items()):
        return False, (f"the register at 0x{REGISTER:08x} reads 0x{old:08x}, which is not how the kernel says "
                       f"{PAD} is set: it is not that pad's, and nothing changed")
    new = old & ~(TRISTATE | INPUT | OTHER_FUNCTION)
    register.value = new
    after = kernel()
    if after.get("tristate") != 0 or after.get("enable-input") != 0:
        register.value = old
        return False, (f"the kernel did not see {PAD} change when 0x{new:08x} was written at 0x{REGISTER:08x}: "
                       f"0x{old:08x} is put back")
    return True, f"0x{new:08x} written at 0x{REGISTER:08x}, where 0x{old:08x} was"


def this_board(compatible: bytes) -> str:
    """"" if this is the SoC and the carrier the register and the pin are known for, or why it is not."""
    names = [name.decode("ascii", "replace") for name in compatible.split(b"\0") if name]
    if SOC not in names:
        return f"this is not the SoC the register is known for ({SOC}): {', '.join(names) or 'no name'}"
    if not any(name.startswith(CARRIER) for name in names):
        return f"this is not the carrier whose pin 7 is {PAD} ({CARRIER}...): {', '.join(names)}"
    return ""


def put(level: int) -> tuple[str, str]:
    """Put the line high or low and let it go. ("yes", "") when it was done;
    ("held", why) when another program holds the line, which then decides;
    ("no", why) otherwise."""
    try:
        found = subprocess.run(["gpiofind", LINE], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as error:
        return "no", f"gpiofind could not be run: {error}"
    where = found.stdout.split()
    if found.returncode != 0 or len(where) != 2:
        return "no", f"there is no line {LINE} here"
    try:
        done = subprocess.run(["gpioset", where[0], f"{where[1]}={level}"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as error:
        return "no", f"gpioset could not be run: {error}"
    if done.returncode == 0:
        return "yes", ""
    why = " ".join(done.stderr.split())
    return ("held" if "busy" in why.lower() else "no"), why


def note(path: str, **said: object) -> None:
    """Keep what was found, for whoever is not root. Written beside itself and put in place whole."""
    text = "".join(f"{name}={' '.join(str(value).split())}\n" for name, value in said.items())
    try:
        with open(path + ".new", "w") as out:
            out.write(text)
        os.chmod(path + ".new", 0o644)
        os.replace(path + ".new", path)
    except OSError as error:
        print(f"[panel] {path} could not be written: {error}")


def uptime() -> str:
    try:
        with open(UPTIME) as file:
            return file.read().split()[0]
    except (OSError, IndexError):
        return ""


def output() -> int:
    """Once at every start, as root."""
    def kernel() -> dict[str, int]:
        with open(PINCONF) as file:
            return the_kernel_says(file.read())

    try:
        with open(COMPATIBLE, "rb") as file:
            why_not = this_board(file.read())
        if why_not:
            drives, what = False, why_not + ": nothing changed"
        else:
            register = Register()
            try:
                drives, what = make_an_output(register, kernel)
            finally:
                register.close()
        said = " ".join(f"{name}={value}" for name, value in sorted(kernel().items())) if not why_not else ""
    except OSError as error:
        drives, what, said = False, f"{error}: nothing changed", ""
    lit, why = put(1) if drives else ("no", "the pad does not drive")
    print(f"[panel] Header pin 7 ({PAD}) " + ("drives" if drives else "does NOT drive") + f": {what}")
    print("[panel] " + {"yes": "The line is put high: the panel is lit",
                        "held": f"The line is another program's, which decides whether the panel is lit ({why})",
                        "no": f"The line is not put high: {why}"}[lit])
    note(NOTE, drives="yes" if drives else "no", what=what, kernel=said, lit=lit, uptime=uptime())
    return 0 if drives else 1


def main(arguments: list[str]) -> int:
    if arguments == ["output"]:
        return output()
    if arguments in (["lit"], ["dark"]):
        done, why = put(1 if arguments == ["lit"] else 0)
        if done != "yes":
            # Never a failure: the app's unit runs this before every start and after every end.
            print(f"[panel] The panel's light is left as it is: {why}")
        return 0
    print(__doc__.split("\n\n")[0].strip() + "\n\nusage: panel_light output|lit|dark", file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
