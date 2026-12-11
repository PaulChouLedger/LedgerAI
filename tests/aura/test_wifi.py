"""The Wi-Fi networks the device hears, and joining one (aura/device/wifi.py).

The module is run for real, with a stand-in for `nmcli` first on PATH: a program that notes what it was
run with and writes what the test told it to. So what is held here is what the module asks of nmcli and what
it makes of the answers, as NetworkManager's manual has them.

Limit: nothing here shows that NetworkManager on the board answers so, or joins anything. Not run on a board.
"""

import importlib
import os
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

# What it writes for each thing it is asked is in the files beside it: `known` and `heard` for the list
# (without listening anew, and with), `devices`, and `refuses` (what it writes when it will not join).
NMCLI = '''#!{python}
import sys, time
from pathlib import Path
here, asked = Path(__file__).parent, " ".join(sys.argv[1:])
with open(here / "asked", "a") as kept:
    kept.write(asked + "\\n")
def wrote(name):
    return (here / name).read_text() if (here / name).exists() else ""
if "device wifi list" in asked:
    anew = asked.endswith("--rescan yes")
    time.sleep(float(wrote("listening_takes") or 0) if anew else 0)
    if anew and wrote("cannot_listen"):
        sys.exit(wrote("cannot_listen"))
    print(wrote("heard" if anew else "known"), end="")
elif "device show" in asked:
    print(wrote("devices"), end="")
elif "device wifi connect" in asked:
    time.sleep(float(wrote("joining_takes") or 0))
    if wrote("refuses"):
        sys.exit(wrote("refuses"))
    print("Device 'wlan0' successfully activated with '6f2c'.")
    (here / "heard").write_text(wrote("once_joined") or wrote("heard"))
    (here / "known").write_text(wrote("once_joined") or wrote("known"))
'''

HEARD = """no:82:WPA2:Alder Home
no:64:WPA2:Alder Home
no:71::AlderGuest
no:38:WPA1 WPA2:Number 9
no:55:WPA2:
"""
ONCE_JOINED = HEARD.replace("no:82:WPA2:Alder Home", "yes:82:WPA2:Alder Home")
DEVICES = """GENERAL.TYPE:ethernet
IP4.ADDRESS[1]:10.0.0.7/24

GENERAL.TYPE:wifi
IP4.ADDRESS[1]:192.168.1.20/24
IP4.ADDRESS[2]:192.168.1.21/24

GENERAL.TYPE:loopback
IP4.ADDRESS[1]:127.0.0.1/8
"""
ALDER_HOME = {"name": "Alder Home", "signal": 82, "locked": True, "joined": False}
ALDER_GUEST = {"name": "AlderGuest", "signal": 71, "locked": False, "joined": False}
NUMBER_9 = {"name": "Number 9", "signal": 38, "locked": True, "joined": False}
LIST = "-t -f ACTIVE,SIGNAL,SECURITY,SSID device wifi list --rescan "
SHOW = "-t -f GENERAL.TYPE,IP4.ADDRESS device show"


def until(happened, within_s=8.0):
    """Wait for `happened()`; whether it did."""
    give_up = time.monotonic() + within_s
    while not happened() and time.monotonic() < give_up:
        time.sleep(0.005)
    return happened()


@pytest.fixture
def app(monkeypatch, tmp_path, capsys):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    programs = tmp_path / "bin"
    programs.mkdir()
    (programs / "nmcli").write_text(NMCLI.format(python=sys.executable))
    (programs / "nmcli").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")

    class App:
        said: list = []

        def nmcli(self, **writes):
            """What the stand-in writes from now on."""
            for name, text in writes.items():
                (programs / name).write_text(str(text))
            return self

        def starts(self):
            for name in ("device.wifi", "core.bus"):
                sys.modules.pop(name, None)
            self.bus = importlib.import_module("core.bus").bus
            self.said = []
            for event in ("wifi.networks", "wifi.joined", "wifi.refused"):
                self.bus.on(event, lambda event=event, **said: self.said.append((event, said)))
            importlib.import_module("device.wifi").Wifi()
            return self

        def looks(self):
            self.bus.emit("wifi.look")
            return self

        def joins(self, name, password=""):
            self.bus.emit("wifi.join", name=name, password=password)
            return self

        def nmcli_was_asked(self):
            asked = programs / "asked"
            return asked.read_text().splitlines() if asked.exists() else []

        def was_said(self, *events):
            """Whether these were said, in this order and nothing else: each (event, what was said with it)."""
            until(lambda: len(self.said) >= len(events))
            time.sleep(0.15)        # and nothing follows
            assert self.said == list(events)
            return True

        def log(self):
            return capsys.readouterr().out

    yield App().nmcli(heard=HEARD, known="", devices=DEVICES)
    sys.modules["core.bus"].bus.clear()


def networks(*found, address=""):
    return ("wifi.networks", {"networks": list(found), "address": address})


# --- Which networks there are ---------------------------------------------------------

def test_a_look_says_the_networks_it_hears_the_strongest_first(app):
    """One of each name, at its strongest; a network that hides its name is not one the user can choose."""
    assert app.starts().looks().was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert app.nmcli_was_asked() == [LIST + "no", LIST + "yes"]


def test_the_network_the_device_is_on_comes_first_with_the_devices_address_on_the_wifi(app):
    app.nmcli(heard=HEARD.replace("no:38:WPA1 WPA2:Number 9", "yes:38:WPA1 WPA2:Number 9"))
    assert app.starts().looks().was_said(
        networks({**NUMBER_9, "joined": True}, ALDER_HOME, ALDER_GUEST, address="192.168.1.20"))
    assert app.nmcli_was_asked()[-1] == SHOW, "asked only when it is on one"


def test_what_networkmanager_knows_already_is_said_at_once_and_what_it_hears_then_after(app):
    app.nmcli(known="no:60:WPA2:Alder Home\n", listening_takes=0.6).starts().looks()
    assert until(lambda: app.said == [networks({**ALDER_HOME, "signal": 60})], within_s=0.5), "before it has listened anew"
    assert app.was_said(networks({**ALDER_HOME, "signal": 60}), networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))


def test_when_it_hears_none_it_says_so_once(app):
    assert app.nmcli(heard="").starts().looks().was_said(networks())


def test_when_listening_anew_fails_what_it_knew_stands(app):
    app.nmcli(known="no:60:WPA2:Alder Home\n", cannot_listen="Error: Scanning not allowed immediately following previous scan.")
    assert app.starts().looks().was_said(networks({**ALDER_HOME, "signal": 60}))
    assert "[wifi] The networks could not be listed: Error: Scanning not allowed" in app.log()


def test_when_the_networks_cannot_be_listed_at_all_it_says_there_are_none_and_the_log_says_why(app):
    app.nmcli(cannot_listen="Error: NetworkManager is not running.")
    assert app.starts().looks().was_said(networks())
    assert "[wifi] The networks could not be listed: Error: NetworkManager is not running." in app.log()


def test_without_nmcli_there_are_no_networks_and_the_log_says_so(app, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path / "nothing here"))
    assert app.starts().looks().was_said(networks())
    assert "[wifi] The networks could not be listed: there is no nmcli here" in app.log()


def test_looks_asked_for_while_one_is_under_way_come_to_one_more(app):
    app.nmcli(listening_takes=0.4).starts()
    for _ in range(5):
        app.looks()
        time.sleep(0.05)
    assert app.was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9), networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert app.nmcli_was_asked() == [LIST + "no", LIST + "yes"] * 2


@pytest.mark.parametrize("listed, found", [
    ("no:70:WPA2:Cafe\\: upstairs\n", [{"name": "Cafe: upstairs", "signal": 70, "locked": True, "joined": False}]),
    ("no:70:WPA2:back\\\\slash\n", [{"name": "back\\slash", "signal": 70, "locked": True, "joined": False}]),
    ("no:70:--:Open one\n", [{"name": "Open one", "signal": 70, "locked": False, "joined": False}]),
    ("no:70:WPA3:  spaces kept \n", [{"name": "  spaces kept ", "signal": 70, "locked": True, "joined": False}]),
    ("no:120:WPA2:Loud\n", [{"name": "Loud", "signal": 100, "locked": True, "joined": False}]),
    # Two access points of one network: on one of them, and the other is the stronger.
    ("no:90:WPA2:Home\nyes:40:WPA2:Home\n", [{"name": "Home", "signal": 90, "locked": True, "joined": True}]),
    ("no:50:WPA2:b\nno:50:WPA2:a\nno:60:WPA2:c\n", [{"name": n, "signal": s, "locked": True, "joined": False}
                                                    for n, s in (("c", 60), ("a", 50), ("b", 50))]),
    ("IN-USE:SIGNAL:SECURITY:SSID\nnot a line of the list\n\n", []),
])
def test_the_list_as_nmcli_writes_it(listed, found):
    sys.path.insert(0, str(REPO / "aura"))
    try:
        assert importlib.import_module("device.wifi").networks_in(listed) == found
    finally:
        sys.path.remove(str(REPO / "aura"))


@pytest.mark.parametrize("shown, address", [
    (DEVICES, "192.168.1.20"),
    ("GENERAL.TYPE:wifi\n\nGENERAL.TYPE:ethernet\nIP4.ADDRESS[1]:10.0.0.7/24\n", ""),     # on the cable only
    ("", ""),
])
def test_the_address_is_the_one_the_wifi_has(shown, address):
    sys.path.insert(0, str(REPO / "aura"))
    try:
        assert importlib.import_module("device.wifi").address_in(shown) == address
    finally:
        sys.path.remove(str(REPO / "aura"))


# --- Joining one ----------------------------------------------------------------------

JOINED = networks({**ALDER_HOME, "joined": True}, ALDER_GUEST, NUMBER_9, address="192.168.1.20")


def test_a_network_is_joined_with_the_password_typed_and_then_it_looks_again(app):
    app.nmcli(once_joined=ONCE_JOINED).starts().joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.joined", {"name": "Alder Home"}), JOINED, JOINED)
    assert app.nmcli_was_asked() == ["connection delete id Alder Home",
                                     "--wait 30 device wifi connect Alder Home password plum-tree-42",
                                     LIST + "no", SHOW, LIST + "yes", SHOW]
    assert "[wifi] Joined Alder Home" in app.log()


def test_a_network_without_a_password_is_joined_without_one_and_nothing_is_forgotten(app):
    app.starts().joins("AlderGuest")
    assert until(lambda: ("wifi.joined", {"name": "AlderGuest"}) in app.said)
    assert app.nmcli_was_asked()[0] == "--wait 30 device wifi connect AlderGuest"


@pytest.mark.parametrize("nmcli_wrote, why", [
    ("Error: Connection activation failed: (7) Secrets were required, but not provided.", "The password was not accepted."),
    ("Error: 802-11-wireless-security.psk: property is invalid.", "The password was not accepted."),
    ("Error: No network with SSID 'Alder Home' found.", "The network is no longer there."),
    ("Error: No network with SSID 'no password here' found.", "The network is no longer there."),
    ("Error: Connection activation failed: (5) IP configuration could not be reserved.", "It could not be joined."),
])
def test_a_network_that_is_not_joined_is_refused_with_the_reason_in_the_users_words(app, nmcli_wrote, why):
    app.nmcli(refuses=nmcli_wrote).starts().joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", "why": why}),
                        networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert f"[wifi] Could not join Alder Home: {nmcli_wrote}" in app.log()


def test_the_password_is_never_in_the_log(app):
    app.nmcli(refuses="Error: the secret 'plum-tree-42' was refused: Secrets were required").starts()
    app.joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.refused" for event, _ in app.said))
    app.nmcli(refuses="").joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.joined" for event, _ in app.said))
    log = app.log()
    assert "Could not join Alder Home: Error: the secret '(the password)' was refused" in log and "Joined Alder Home" in log
    assert "plum-tree-42" not in log


def test_a_join_that_networkmanager_does_not_finish_is_given_up(app, monkeypatch):
    app.nmcli(joining_takes=1.5).starts()
    monkeypatch.setattr(sys.modules["device.wifi"], "JOIN_S", -9.7)      # nmcli is given 10 s more than NetworkManager
    app.joins("AlderGuest")
    assert app.was_said(("wifi.refused", {"name": "AlderGuest", "why": "It could not be joined."}),
                        networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert "[wifi] Could not join AlderGuest: nmcli had not finished after 0 s" in app.log()


def test_a_join_with_no_network_named_is_not_tried(app):
    app.starts().joins("", "plum-tree-42")
    time.sleep(0.3)
    assert app.said == [] and app.nmcli_was_asked() == []


def test_whoever_asks_is_not_kept_waiting(app):
    app.nmcli(listening_takes=1.0, joining_takes=1.0).starts()
    began = time.monotonic()
    app.looks().joins("AlderGuest").looks()
    assert time.monotonic() - began < 0.2


def test_nmcli_is_started_without_the_apps_process_being_copied(app, monkeypatch):
    """As the volume starts amixer (tests/aura/test_volume.py says why). Here a fork fails."""
    import subprocess

    def fork(*_, **__):
        raise AssertionError("the app's process was copied to start a program")

    monkeypatch.setattr(subprocess, "_fork_exec", fork)
    assert app.starts().looks().was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))


# --- In the app -----------------------------------------------------------------------

def test_the_app_has_the_wifi_and_the_board_lets_it_ask_networkmanager():
    aura = (REPO / "aura" / "aura.py").read_text()
    assert "from device.wifi import Wifi" in aura and "\n        Wifi()" in aura
    # The install gives the app's account leave for everything of NetworkManager's (tests/setup/ holds the rule).
    install = (REPO / "setup" / "install_board.sh").read_text()
    assert 'POLKIT_ACTIONS="org.freedesktop.NetworkManager.*"' in install
