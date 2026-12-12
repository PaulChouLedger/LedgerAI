"""The name a computer's browser is given for the device, and keeping it announced (aura/device/local_name.py).

The module is run for real, with a stand-in for `avahi-publish` first on PATH: a program that notes what it
was run with, writes what avahi's writes once the name holds (or what the test told it to write instead) and
then stays, as avahi's does. What avahi's own program writes and how it ends was looked at in a Linux
container with the board's version (0.8); the module's own text says what was seen.

Limit: nothing here shows that a name is announced on a network, or that a computer finds it. Not run on a board.
"""

import os
import re
import signal
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MACHINE_ID = "3f6c1d0e9a7b4c52b8e4a1f0d2c3b4a5"

# What it writes instead, and how it then ends, is in the files beside it: `fails` and `exit`. `takes` is
# how long it is about establishing the name.
AVAHI_PUBLISH = '''#!{python}
import os, sys, time
from pathlib import Path
here = Path(__file__).parent
def wrote(name):
    return (here / name).read_text() if (here / name).exists() else ""
with open(here / "ran", "a") as kept:
    kept.write(" ".join(sys.argv[1:]) + "\\n")
with open(here / "pids", "a") as kept:
    kept.write(str(os.getpid()) + "\\n")
if wrote("fails"):
    print(wrote("fails"), file=sys.stderr, flush=True)
    sys.exit(int(wrote("exit") or 0))
time.sleep(float(wrote("takes") or 0))
print("Established under name '" + sys.argv[3] + "'", file=sys.stderr, flush=True)
time.sleep(3600)
'''


def until(happened, within_s=5.0):
    give_up = time.monotonic() + within_s
    while not happened() and time.monotonic() < give_up:
        time.sleep(0.01)
    return happened()


def runs(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from device import local_name
    monkeypatch.setattr(local_name, "SERIAL", Path("/there/is/no/such/number"))     # a development machine has none
    return local_name


@pytest.fixture
def device(module, monkeypatch, tmp_path, capsys):
    """A machine with an id, an address and avahi's program, and the name the app keeps for it."""
    import sys
    programs = tmp_path / "bin"
    programs.mkdir()
    (programs / "avahi-publish").write_text(AVAHI_PUBLISH.format(python=sys.executable))
    (programs / "avahi-publish").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    (tmp_path / "machine-id").write_text(MACHINE_ID + "\n")

    class Device:
        address = "10.0.0.2"
        clock = Clock()
        made = []

        def name(self):
            """The app's name for it, not yet announced."""
            self.made.append(module.LocalName(lambda: self.address, tmp_path / "machine-id", timer=self.clock))
            return self.made[-1]

        def announced(self):
            """The app's name for it, announced."""
            name = self.name()
            name.look()
            assert until(lambda: name.announced() == name.name)
            return name

        def avahi(self, **files):
            for file, text in files.items():
                (programs / file).write_text(str(text))
            return self

        def avahi_is_well(self):
            for file in ("fails", "exit"):
                (programs / file).unlink(missing_ok=True)

        def without_avahi(self):
            (programs / "avahi-publish").unlink()

        def ran(self):
            return (programs / "ran").read_text().splitlines() if (programs / "ran").exists() else []

        def pids(self):
            return [int(pid) for pid in (programs / "pids").read_text().split()] if (programs / "pids").exists() else []

        def log(self):
            self.logged = getattr(self, "logged", "") + capsys.readouterr().out
            return self.logged

    device = Device()
    yield device
    for name in device.made:
        name.stop()


# --- The name --------------------------------------------------------------------------

def test_the_name_is_aura_and_four_signs_that_are_not_mistaken_for_one_another(module):
    name = module.name_of(MACHINE_ID)
    assert re.fullmatch(r"aura-[a-hjkmnp-z2-9]{4}\.local", name), name


def test_the_name_is_the_same_every_time_and_another_for_another_machine(module):
    assert module.name_of(MACHINE_ID) == module.name_of(MACHINE_ID + "\n")
    others = {module.name_of(f"{number:032x}") for number in range(200)}
    assert len(others) >= 199, "of 200 machines, two with one name would be a rare thing"
    assert module.name_of(MACHINE_ID) not in others


def test_a_machine_without_an_id_has_no_name(module, tmp_path):
    assert module.name_of("") == "" and module.name_of("\n") == ""
    assert module.own_name(tmp_path / "there is none") == ""


SERIAL = b"1421624039558\x00"         # as the board has it: thirteen digits and a zero byte


def test_the_name_is_made_from_the_modules_serial_number_where_there_is_one(module, tmp_path):
    """Both boards called themselves aura-ckzz.local on 11 December: they have one machine id, which is on
    the disk and so is whatever the disk was copied from. The module's number is the hardware's."""
    (tmp_path / "machine-id").write_text(MACHINE_ID + "\n")
    (tmp_path / "serial").write_bytes(SERIAL)
    (tmp_path / "another").write_bytes(b"1421624039559\x00")
    name = module.own_name(tmp_path / "machine-id", tmp_path / "serial")
    assert name == module.name_of("1421624039558") != module.name_of(MACHINE_ID)
    assert module.own_name(tmp_path / "machine-id", tmp_path / "another") != name, "one disk in two devices"
    assert module.LocalName(lambda: "10.0.0.2", tmp_path / "machine-id", serial=tmp_path / "serial").name == name


def test_a_machine_without_such_a_number_makes_the_name_from_its_id(module, tmp_path):
    (tmp_path / "machine-id").write_text(MACHINE_ID + "\n")
    (tmp_path / "serial").write_bytes(b"\x00")
    assert module.own_name(tmp_path / "machine-id", tmp_path / "there is none") == module.name_of(MACHINE_ID)
    assert module.own_name(tmp_path / "machine-id", tmp_path / "serial") == module.name_of(MACHINE_ID), "an empty one"
    assert module.own_name(tmp_path / "there is none", tmp_path / "nor this") == ""


def test_the_name_is_made_from_the_machines_id_and_nothing_of_the_id_is_in_it(module, device):
    name = device.name().name
    assert name == module.name_of(MACHINE_ID)
    assert name[5:9] not in MACHINE_ID


# --- Announcing it ---------------------------------------------------------------------

def test_the_name_is_announced_at_the_devices_address_without_a_name_for_the_address(device):
    name = device.announced()
    assert device.ran() == [f"-a -R {name.name} 10.0.0.2"], "-R: the address has the board's own name already"
    assert until(lambda: f"[name] {name.name} is 10.0.0.2 on this network" in device.log())


def test_the_name_is_not_said_before_avahi_has_established_it(device):
    name = device.avahi(takes=0.5).name()
    name.look()
    assert until(lambda: device.ran() != []) and name.announced() == ""
    assert until(lambda: name.announced() == name.name)


def test_looked_at_again_with_the_same_address_nothing_more_is_started(device):
    name = device.announced()
    for _ in range(3):
        name.look()
    assert len(device.ran()) == 1 and name.announced() == name.name


def test_a_name_set_for_the_puck_is_announced_in_place_of_the_one_from_its_number(device):
    name = device.announced()
    own = name.name
    name.use("kitchen")
    name.look()
    assert name.name == "kitchen.local" and not runs(device.pids()[0]), "the old name is given up"
    assert until(lambda: name.announced() == "kitchen.local")
    assert device.ran()[-1] == "-a -R kitchen.local 10.0.0.2"
    name.use("")
    name.look()
    assert name.name == own, "with the name taken away, the one from the module's number"
    assert until(lambda: name.announced() == own)


def test_on_another_network_the_name_is_announced_at_the_new_address_and_no_longer_at_the_old(device):
    name = device.announced()
    device.address = "192.168.1.20"
    name.look()
    assert not runs(device.pids()[0]), "one name at two addresses: avahi would announce both"
    assert name.announced() == "", "not until the new one is established"
    assert until(lambda: name.announced() == name.name)
    assert device.ran()[1] == f"-a -R {name.name} 192.168.1.20"


def test_on_no_network_nothing_is_announced(device):
    device.address = ""
    name = device.name()
    name.look()
    time.sleep(0.2)
    assert device.ran() == [] and name.announced() == "" and device.log() == ""


def test_when_the_network_goes_the_name_goes_and_comes_back_with_it(device):
    name = device.announced()
    device.address = ""
    name.look()
    assert name.announced() == "" and not runs(device.pids()[0])
    device.address = "10.0.0.2"
    name.look()
    assert until(lambda: name.announced() == name.name), "at once: it was the network that went, not avahi"


def test_when_the_app_ends_the_name_is_announced_no_longer(device):
    name = device.announced()
    name.stop()
    assert name.announced() == "" and not runs(device.pids()[0])


def test_the_app_keeps_looking_by_itself(module, device, monkeypatch):
    monkeypatch.setattr(module, "LOOKS_EVERY_S", 0.05)
    name = device.name()
    name.start()
    assert until(lambda: name.announced() == name.name)
    device.address = "192.168.1.20"
    assert until(lambda: len(device.ran()) == 2 and name.announced() == name.name)


# --- When it cannot be ------------------------------------------------------------------

NO_DAEMON = "Failed to create client object: Daemon not running"


def gave_up(device, name, times=1, why="is not announced: "):
    """The app has seen that the program ended (it looks every few seconds), and the log has why."""
    def seen():
        name.look()
        return device.log().count(why) >= times
    return until(seen)


@pytest.mark.parametrize("wrote, ended", [("Failed to add address: Local name collision", 0),      # as avahi's does: with 0
                                          (NO_DAEMON, 1)])
def test_a_name_that_cannot_be_announced_is_not_said_and_the_log_has_why_once(device, wrote, ended):
    name = device.avahi(fails=wrote, exit=ended).name()
    assert gave_up(device, name)
    for _ in range(3):
        name.look()
    assert name.announced() == ""
    assert device.log().count(f"[name] {name.name} is not announced: {wrote}") == 1
    assert len(device.ran()) == 1, "and it is not tried again at every look"


TAKEN = "avahi-publish: entrygroup.c:738: avahi_entry_group_add_address: Assertion `name' failed."


def test_a_name_another_device_has_is_said_so_in_words_with_what_the_program_wrote(device):
    """What the Orin NX's log had while the Orin Nano held the name both had made for themselves."""
    name = device.avahi(fails=TAKEN, exit=-6).name()
    assert gave_up(device, name)
    assert name.announced() == ""
    assert f"[name] {name.name} is not announced: another device on this network has that name ({TAKEN})" in device.log()


def test_it_is_tried_again_a_minute_later(module, device):
    name = device.avahi(fails=NO_DAEMON, exit=1).name()
    assert gave_up(device, name)
    device.avahi_is_well()
    device.clock.now += module.TRIES_AGAIN_AFTER_S - 1
    name.look()
    assert len(device.ran()) == 1
    device.clock.now += 1
    name.look()
    assert until(lambda: name.announced() == name.name) and len(device.ran()) == 2


def test_if_the_program_is_ended_by_something_else_the_log_says_so_and_it_is_started_again(module, device):
    name = device.announced()
    os.kill(device.pids()[0], signal.SIGKILL)
    assert until(lambda: name.announced() == "")
    name.look()
    assert f"[name] {name.name} is not announced: avahi-publish ended (exit -9)" in device.log()
    device.clock.now += module.TRIES_AGAIN_AFTER_S
    name.look()
    assert until(lambda: name.announced() == name.name)


def test_the_same_failure_after_the_name_held_is_in_the_log_again(module, device):
    name = device.avahi(fails=NO_DAEMON, exit=1).name()
    assert gave_up(device, name)
    device.avahi_is_well()
    device.clock.now += module.TRIES_AGAIN_AFTER_S
    name.look()
    assert until(lambda: name.announced() == name.name)
    device.avahi(fails=NO_DAEMON, exit=1)
    os.kill(device.pids()[-1], signal.SIGKILL)          # the daemon went, and the program with it
    assert gave_up(device, name, why="avahi-publish ended (exit -9)")
    device.clock.now += module.TRIES_AGAIN_AFTER_S
    assert gave_up(device, name, times=2, why=NO_DAEMON)
    assert device.log().count(NO_DAEMON) == 2


def test_without_avahis_program_the_app_goes_on_and_the_log_says_so(device):
    device.without_avahi()
    name = device.name()
    name.start()
    name.look()
    assert name.announced() == ""
    assert f"[name] {name.name} is not announced: there is no avahi-publish here" in device.log()


def test_on_a_machine_without_an_id_nothing_is_announced_and_the_log_says_so(module, device, tmp_path):
    name = module.LocalName(lambda: "10.0.0.2", tmp_path / "there is none")
    name.start()
    name.look()
    assert name.name == "" and name.announced() == "" and device.ran() == []
    assert "[name] This device has no name on the network" in device.log()


def test_avahis_program_is_started_without_the_apps_process_being_copied(device, monkeypatch):
    """As the volume starts amixer (tests/aura/test_volume.py says why). Here a fork fails."""
    def fork(*_, **__):
        raise AssertionError("the app's process was copied to start a program")

    if hasattr(subprocess, "_fork_exec"):
        monkeypatch.setattr(subprocess, "_fork_exec", fork)
    else:
        monkeypatch.setattr(subprocess._posixsubprocess, "fork_exec", fork)
    device.announced()
    with pytest.raises(AssertionError):
        subprocess.run(["avahi-publish", "-a", "-R", "x.local", "10.0.0.3"])     # started the usual way, it would have been


# --- What it needs of the board -----------------------------------------------------------

def test_the_install_brings_avahi_and_its_program():
    script = (REPO / "setup" / "install_board.sh").read_text()
    packages = re.search(r'^APT_PACKAGES="(.*?)"', script, re.MULTILINE | re.DOTALL).group(1).split()
    assert {"avahi-daemon", "avahi-utils"} <= set(packages)
