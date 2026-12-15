"""
The panel's light: setup/panel_light.py makes header pin 7 an output at every
start of the board and puts the line high, and aura-panel-light.service runs it.

The puck's panel is lit and put out by one line, wired to the Jetson's header
pin 7. As the board starts, that pin's pad does not drive, and the panel is
black. What makes it drive is a write to a register of the SoC, as root: so
these hold what is written, when nothing is written, and what is put back.

Nothing here has a board: the register is a file, the kernel's account of the
pad is a function that follows the file or does not, and `gpiofind` and
`gpioset` are stand-ins that keep what they were asked.
"""

from __future__ import annotations

import ast
import importlib.util
import re
import stat
import struct
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "setup" / "panel_light.py"
UNIT = REPO / "setup" / "units" / "aura-panel-light.service.in"
APP_UNIT = REPO / "setup" / "units" / "aura4.service.in"
INSTALL = REPO / "setup" / "install_board.sh"

AS_THE_BOARD_STARTS = 0x5A      # what the Orin NX's register read on 14 December: tristate, input, pull-up
DRIVES = 0x0A                   # and what was written there, after which the panel was lit

THE_ORIN_NX = b"nvidia,p3768-0000+p3767-0000\0nvidia,p3767-0000\0nvidia,tegra234\0"


def setting(name: str) -> str:
    result = subprocess.run(["bash", "-c", f'source "{INSTALL}"; printf "%s" "${name}"'],
                            capture_output=True, text=True, check=True)
    return result.stdout


@pytest.fixture
def light():
    spec = importlib.util.spec_from_file_location("panel_light_under_test", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pads(pull: int, tristate: int, enable_input: int) -> str:
    """The kernel's list of pads as its file has it: a line that names the pad, then one line a setting."""
    return ("Pin config settings per pin group\nFormat: group (name): configs\n"
            "143 (soc_gpio58_pac5):\n\tpull=1\n\ttristate=0\n\tenable-input=0\n\topen-drain=0\n"
            f"144 (soc_gpio59_pac6):\n\tpull={pull}\n\ttristate={tristate}\n\tenable-input={enable_input}\n\topen-drain=0\n"
            "145 (soc_gpio60_pac7):\n\tpull=0\n\ttristate=1\n\tenable-input=1\n\topen-drain=1\n")


class Pad:
    """A register, and a kernel that reads the pad from it (`its_own`) or from somewhere else."""

    def __init__(self, value: int, its_own: bool = True, kernel: dict | None = None):
        self.value = value
        self.written: list[int] = []
        self._its_own = its_own
        self._kernel = kernel

    def __setattr__(self, name, value):
        if name == "value" and "written" in self.__dict__:
            self.written.append(value)
        object.__setattr__(self, name, value)

    def kernel(self) -> dict:
        if self._kernel is not None:
            return dict(self._kernel)
        value = self.value if self._its_own else AS_THE_BOARD_STARTS
        return {"pull": (value >> 2) & 3, "tristate": (value >> 4) & 1, "enable-input": (value >> 6) & 1}


# --- The kernel's account of the pad -----------------------------------------------

def test_the_kernels_words_are_read_for_that_pad_and_no_other(light):
    assert light.the_kernel_says(pads(2, 1, 1)) == {"pull": 2, "tristate": 1, "enable-input": 1, "open-drain": 0}
    assert light.the_kernel_says(pads(2, 0, 0))["tristate"] == 0
    # The last pad of the list, with nothing after it.
    assert light.the_kernel_says(pads(2, 1, 1), "soc_gpio60_pac7") == \
        {"pull": 0, "tristate": 1, "enable-input": 1, "open-drain": 1}
    assert light.the_kernel_says(pads(2, 1, 1), "soc_gpio59") == {}, "a name that is the beginning of the pad's is not it"
    assert light.the_kernel_says("") == {}


def test_the_bits_are_where_nvidia_says_they_are(light):
    """"Changing the Pinmux", Jetson Linux Developer Guide: bit 4 the tristate, bit 6 the input, bit 10 the other function."""
    assert (light.TRISTATE, light.INPUT, light.OTHER_FUNCTION) == (0x10, 0x40, 0x400)
    assert light.as_the_register_reads(AS_THE_BOARD_STARTS) == {"pull": 2, "tristate": 1, "enable-input": 1}
    assert light.as_the_register_reads(DRIVES) == {"pull": 2, "tristate": 0, "enable-input": 0}
    # PADCTL_A24 is at 0x02448000, and PADCTL_G7_SOC_GPIO59_0 0x30 into it.
    assert light.REGISTER == 0x02448000 + 0x30
    assert (light.LINE, light.PAD) == ("PAC.06", "soc_gpio59_pac6")


# --- What is written, and when nothing is --------------------------------------------

def test_a_pad_that_does_not_drive_is_made_an_output(light):
    pad = Pad(AS_THE_BOARD_STARTS)
    drives, what = light.make_an_output(pad, pad.kernel)
    assert drives and pad.value == DRIVES and pad.written == [DRIVES]
    assert what == "0x0000000a written at 0x02448030, where 0x0000005a was"


def test_only_the_three_bits_are_cleared(light):
    """The pull, the drive strength and everything else of the register stay as the firmware left them."""
    for old in (0x45A, 0xFFFFFFFF, 0x0000F05E, 0x10):
        pad = Pad(old)
        assert light.make_an_output(pad, pad.kernel)[0]
        assert pad.value == old & ~0x450, hex(old)
        assert pad.value | 0x450 == old | 0x450


def test_a_pad_that_drives_already_is_left_alone(light):
    """The second run in one start of the board (the install's), or a board flashed with pin 7 an output."""
    pad = Pad(DRIVES)
    drives, what = light.make_an_output(pad, pad.kernel)
    assert drives and pad.written == [] and "nothing changed" in what


def test_a_register_that_does_not_read_as_the_kernel_says_is_not_written(light):
    """Then the address is not this pad's: another SoC, or a kernel that names another pad so."""
    for value in (0x00000000, 0x1A, 0x4A, 0x52):        # no tristate and input; no input; no tristate; another pull
        pad = Pad(value, kernel={"pull": 2, "tristate": 1, "enable-input": 1})
        drives, what = light.make_an_output(pad, pad.kernel)
        assert not drives and pad.written == [], hex(value)
        assert "is not how the kernel says soc_gpio59_pac6 is set" in what and "nothing changed" in what


def test_what_was_written_is_put_back_when_the_kernel_does_not_see_the_pad_change(light):
    """A register that reads the same by chance and is another pad's: the kernel reads the pad itself."""
    pad = Pad(AS_THE_BOARD_STARTS, its_own=False)
    drives, what = light.make_an_output(pad, pad.kernel)
    assert not drives
    assert pad.written == [DRIVES, AS_THE_BOARD_STARTS] and pad.value == AS_THE_BOARD_STARTS
    assert "0x0000005a is put back" in what


def test_it_is_put_back_when_only_one_of_the_two_changed(light):
    class HalfAPad(Pad):
        def kernel(self):
            said = super().kernel()
            said["enable-input"] = 1
            return said
    pad = HalfAPad(AS_THE_BOARD_STARTS)
    assert not light.make_an_output(pad, pad.kernel)[0]
    assert pad.value == AS_THE_BOARD_STARTS


def test_a_kernel_that_does_not_list_the_pad_changes_nothing(light):
    pad = Pad(AS_THE_BOARD_STARTS, kernel={})
    drives, what = light.make_an_output(pad, pad.kernel)
    assert not drives and pad.written == [] and "has no soc_gpio59_pac6" in what


def test_it_is_tried_on_the_soc_and_the_carrier_it_is_known_for_and_no_other(light):
    assert light.this_board(THE_ORIN_NX) == ""
    assert light.this_board(b"nvidia,p3768-0000+p3767-0005-super\0nvidia,p3767-0005\0nvidia,tegra234\0") == ""
    # The same module on another carrier, whose pin 7 may be anything.
    assert "not the carrier" in light.this_board(b"acme,carrier+p3767-0000\0nvidia,p3767-0000\0nvidia,tegra234\0")
    # Another SoC, whose memory has something else at the address.
    assert "not the SoC" in light.this_board(b"nvidia,p3509-0000+p3668-0001\0nvidia,jetson-xavier-nx\0nvidia,tegra194\0")
    assert "not the SoC" in light.this_board(b"")


# --- The register itself ---------------------------------------------------------

def memory_file(tmp_path: Path, value: int, register: int) -> Path:
    """A stand-in for /dev/mem: nothing but holes, and the register's four bytes."""
    memory = tmp_path / "mem"
    with open(memory, "wb") as file:
        file.truncate((register | 0xFFFF) + 1)      # whole pages after it, whatever this machine's page is
        file.seek(register - 4)
        file.write(struct.pack("<III", 0x11111111, value, 0x22222222))
    return memory


def test_the_register_is_four_bytes_at_its_address_and_its_neighbours_are_not_touched(light, tmp_path):
    memory = memory_file(tmp_path, AS_THE_BOARD_STARTS, light.REGISTER)
    register = light.Register(str(memory))
    assert register.value == AS_THE_BOARD_STARTS
    register.value = DRIVES
    assert register.value == DRIVES
    register.close()
    with open(memory, "rb") as file:
        file.seek(light.REGISTER - 4)
        assert struct.unpack("<III", file.read(12)) == (0x11111111, DRIVES, 0x22222222)


# --- The whole of it, as the unit runs it ----------------------------------------------

class Board:
    def __init__(self, light, tmp_path: Path, monkeypatch, value: int = AS_THE_BOARD_STARTS,
                 compatible: bytes = THE_ORIN_NX, its_own: bool = True):
        self.light = light
        self.memory = memory_file(tmp_path, value, light.REGISTER)
        self.note = tmp_path / "run" / "aura-panel-light"
        self.note.parent.mkdir()
        self.calls = tmp_path / "calls.log"
        self.state = tmp_path
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for name, body in (
            ("gpiofind", f'echo "gpiofind $*" >> "{self.calls}"\n'
                         f'[ -e "{tmp_path}/no_such_line" ] && exit 1\n'
                         'echo "gpiochip0 144"\n'),
            ("gpioset", f'echo "gpioset $*" >> "{self.calls}"\n'
                        f'if [ -e "{tmp_path}/line_is_held" ]; then\n'
                        '  echo "gpioset: error setting the GPIO line values: Device or resource busy" >&2; exit 1\n'
                        'fi\n'
                        f'if [ -e "{tmp_path}/not_in_the_group" ]; then\n'
                        '  echo "gpioset: error setting the GPIO line values: Permission denied" >&2; exit 1\n'
                        'fi\n'),
        ):
            path = bin_dir / name
            path.write_text("#!/bin/bash\n" + body)
            path.chmod(path.stat().st_mode | stat.S_IEXEC)
        (tmp_path / "compatible").write_bytes(compatible)
        (tmp_path / "pinconf").write_text("read by the stand-in below\n")
        (tmp_path / "uptime").write_text("9.02 61.40\n")
        monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
        monkeypatch.setattr(light, "MEMORY", str(self.memory))
        monkeypatch.setattr(light, "PINCONF", str(tmp_path / "pinconf"))
        monkeypatch.setattr(light, "COMPATIBLE", str(tmp_path / "compatible"))
        monkeypatch.setattr(light, "UPTIME", str(tmp_path / "uptime"))
        monkeypatch.setattr(light, "NOTE", str(self.note))
        # The kernel reads the pad's own register: this one's, or (not its own) another that never changes.
        monkeypatch.setattr(light, "the_kernel_says", lambda text, pad=light.PAD: light.as_the_register_reads(
            self.register() if its_own else AS_THE_BOARD_STARTS))

    def register(self) -> int:
        with open(self.memory, "rb") as file:
            file.seek(self.light.REGISTER)
            return struct.unpack("<I", file.read(4))[0]

    def flag(self, name: str) -> None:
        (self.state / name).write_text("")

    def asked(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def noted(self) -> dict[str, str]:
        return dict(line.split("=", 1) for line in self.note.read_text().splitlines())


def test_at_a_start_the_pad_is_made_an_output_the_line_put_high_and_a_note_left(light, tmp_path, monkeypatch, capsys):
    board = Board(light, tmp_path, monkeypatch)
    assert light.main(["output"]) == 0
    assert board.register() == DRIVES
    assert board.asked() == ["gpiofind PAC.06", "gpioset gpiochip0 144=1"]
    assert board.noted() == {"drives": "yes", "what": "0x0000000a written at 0x02448030, where 0x0000005a was",
                             "kernel": "enable-input=0 pull=2 tristate=0", "lit": "yes", "uptime": "9.02"}
    # For whoever is not root: the install's --check reads it as the app's account.
    assert stat.S_IMODE(board.note.stat().st_mode) == 0o644
    assert not Path(str(board.note) + ".new").exists()
    said = capsys.readouterr().out
    assert "[panel] Header pin 7 (soc_gpio59_pac6) drives: 0x0000000a written" in said
    assert "[panel] The line is put high: the panel is lit" in said


def test_a_second_run_in_one_start_writes_nothing_and_puts_the_line_high_again(light, tmp_path, monkeypatch):
    board = Board(light, tmp_path, monkeypatch, value=DRIVES)
    assert light.main(["output"]) == 0
    assert board.register() == DRIVES
    assert board.noted()["drives"] == "yes" and "it drove already" in board.noted()["what"]
    assert board.asked()[-1] == "gpioset gpiochip0 144=1"


def test_a_line_another_program_holds_is_left_to_it(light, tmp_path, monkeypatch, capsys):
    """The app's screen holds it while she runs, and the install runs the unit beside her."""
    board = Board(light, tmp_path, monkeypatch, value=DRIVES)
    board.flag("line_is_held")
    assert light.main(["output"]) == 0
    assert board.noted()["lit"] == "held"
    assert "another program's, which decides whether the panel is lit" in capsys.readouterr().out


def test_a_pad_that_cannot_be_made_to_drive_fails_the_unit_and_says_why(light, tmp_path, monkeypatch, capsys):
    board = Board(light, tmp_path, monkeypatch, its_own=False)
    assert light.main(["output"]) == 1
    assert board.register() == AS_THE_BOARD_STARTS, "put back"
    assert board.noted()["drives"] == "no" and "0x0000005a is put back" in board.noted()["what"]
    assert board.noted()["lit"] == "no"
    assert board.asked() == [], "a line whose pad does not drive is not asked for"
    assert "[panel] Header pin 7 (soc_gpio59_pac6) does NOT drive" in capsys.readouterr().out


def test_on_another_board_the_memory_is_not_opened(light, tmp_path, monkeypatch):
    board = Board(light, tmp_path, monkeypatch,
                  compatible=b"nvidia,p3509-0000+p3668-0001\0nvidia,jetson-xavier-nx\0nvidia,tegra194\0")
    monkeypatch.setattr(light, "Register", lambda *a, **k: pytest.fail("the memory was opened"))
    assert light.main(["output"]) == 1
    assert board.register() == AS_THE_BOARD_STARTS
    assert board.noted()["drives"] == "no" and "not the SoC" in board.noted()["what"]
    assert board.asked() == []


def test_a_board_whose_memory_or_list_of_pads_cannot_be_read_says_so_and_does_not_fall_over(light, tmp_path, monkeypatch):
    board = Board(light, tmp_path, monkeypatch)
    monkeypatch.setattr(light, "MEMORY", str(tmp_path / "not there"))
    assert light.main(["output"]) == 1
    assert board.noted()["drives"] == "no" and "nothing changed" in board.noted()["what"]


def test_lit_puts_the_line_high_and_dark_puts_it_low(light, tmp_path, monkeypatch):
    board = Board(light, tmp_path, monkeypatch, value=DRIVES)
    assert light.main(["lit"]) == 0 and light.main(["dark"]) == 0
    assert board.asked() == ["gpiofind PAC.06", "gpioset gpiochip0 144=1", "gpiofind PAC.06", "gpioset gpiochip0 144=0"]
    assert board.register() == DRIVES and not board.note.exists(), "the app's account writes no register and no note"


@pytest.mark.parametrize("what", ["line_is_held", "not_in_the_group", "no_such_line"])
def test_lit_never_fails_the_apps_unit(light, tmp_path, monkeypatch, capsys, what):
    """Run before every start of the app and after every end: a board without the group, the line
    or the programs starts the app all the same."""
    board = Board(light, tmp_path, monkeypatch)
    board.flag(what)
    assert light.main(["lit"]) == 0
    assert "[panel] The panel's light is left as it is" in capsys.readouterr().out


def test_lit_without_the_gpiod_programs_does_not_fail_either(light, tmp_path, monkeypatch, capsys):
    Board(light, tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert light.main(["lit"]) == 0
    assert "gpiofind could not be run" in capsys.readouterr().out


def test_anything_else_is_refused_and_changes_nothing(light, tmp_path, monkeypatch):
    board = Board(light, tmp_path, monkeypatch)
    for arguments in ([], ["on"], ["output", "now"], ["--read"]):
        assert light.main(arguments) == 64
    assert board.register() == AS_THE_BOARD_STARTS and board.asked() == []


# --- The file, and the units that run it ---------------------------------------------

def test_it_runs_on_the_systems_python_with_nothing_installed():
    """It is run as root at the start of the board, before the app's environment is anybody's concern."""
    assert SOURCE.read_text().startswith("#!/usr/bin/python3\n") and SOURCE.stat().st_mode & stat.S_IXUSR
    imported = set()
    for node in ast.walk(ast.parse(SOURCE.read_text())):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "ctypes", "mmap", "os", "re", "subprocess", "sys"}
    # Nothing is taken from the environment: what it does is in the file.
    assert "environ" not in SOURCE.read_text()


def test_the_note_is_where_the_install_looks_for_it(light):
    assert light.NOTE == setting("PANEL_LIGHT_NOTE")
    assert Path(setting("PANEL_LIGHT_SOURCE")) == SOURCE.relative_to(REPO)


def test_the_unit_runs_it_as_root_once_a_start_before_anything_of_ours_is_seen():
    unit = UNIT.read_text()
    lines = [line for line in unit.splitlines() if line and not line.startswith("#")]
    assert not [line for line in lines if line.startswith(("User=", "Group="))], "the register is root's to write"
    for line in ("Type=oneshot", "RemainAfterExit=yes", "ExecStart=@AURA_PANEL_LIGHT@ output",
                 # As early as systemd runs anything: it waits for nothing but the kernel's list of pads.
                 "DefaultDependencies=no", "After=sys-kernel-debug.mount", "Wants=sys-kernel-debug.mount",
                 "WantedBy=sysinit.target"):
        assert line in lines, line
    before = next(line for line in lines if line.startswith("Before=")).split("=", 1)[1].split()
    # The login paints the picture of her start, and the app's window follows it.
    assert {"display-manager.service", "aura4.service"} <= set(before)
    # The board's own start does not wait for it, and one that hangs is ended.
    assert "sysinit.target" not in before
    assert re.search(r"^TimeoutStartSec=\d+$", unit, re.M)
    assert not [line for line in lines if line.startswith(("Requires=", "BindsTo=", "OnFailure="))]


def test_the_apps_unit_lights_the_panel_before_every_start_and_after_every_end():
    lines = [line for line in APP_UNIT.read_text().splitlines() if line and not line.startswith("#")]
    lit = "@AURA_PANEL_LIGHT@ lit"
    # With "-": a board where it fails starts the app all the same. Without "+": as the app's
    # account, which is who drives the line while she runs.
    assert f"ExecStartPre=-{lit}" in lines and f"ExecStopPost=-{lit}" in lines
    assert lines.index(f"ExecStartPre=-{lit}") < lines.index("ExecStart=@AURA_REPO_DIR@/boot/start_aura.sh")
    assert [line for line in lines if line.startswith("ExecStopPost=")][-1] == f"ExecStopPost=-{lit}"
    # The app's unit does not need the pad's unit: a board where that failed still starts her.
    for line in lines:
        if line.startswith(("Requires=", "BindsTo=")):
            assert "aura-panel-light" not in line


def test_the_install_brings_the_programs_and_the_group_the_line_is_driven_with():
    assert {"gpiod", "jetson-gpio-common"} <= set(setting("APT_PACKAGES").split())
    assert setting("PANEL_LIGHT_GROUP") == "gpio" and "gpio" in setting("ACCOUNT_GROUPS").split()
    # Root's, and where the app's account cannot write: it is run as root.
    place = Path(setting("PANEL_LIGHT_FILE"))
    assert place.is_absolute() and place.parts[1] == "usr" and not {"home", "tmp", "var", "opt"} & set(place.parts)
    assert place.parent == Path(setting("GUARD_FILE")).parent
    assert setting("PANEL_LIGHT_UNIT") in [pair.split(":")[0] for pair in setting("BOOT_UNITS").split()]

