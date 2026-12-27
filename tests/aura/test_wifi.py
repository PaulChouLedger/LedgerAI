"""The Wi-Fi networks the device hears, and joining one (aura/device/wifi.py).

The module is run for real, with a stand-in for `nmcli` first on PATH: a program that notes what it was
run with and writes what the test told it to. So what is held here is what the module asks of nmcli and what
it makes of the answers, as NetworkManager's manual has them, and for a join that NetworkManager gives
up, as the boards' nmcli (1.36.6) has it: the error where the answer goes, and an end as if all were well.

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
# (without listening anew, and with), `devices`, `refuses` (what it writes when it will not join),
# `gives_up` (what it writes when it began to join and NetworkManager gave it up), `radio` (whether the
# Wi-Fi is switched on), and `keeps` and `stuck` (what it writes when it will not delete a profile, or
# switch). Once it has joined a network, the lists have the Wi-Fi on it (or are `once_joined`).
NMCLI = '''#!{python}
import sys, time
from pathlib import Path
here, asked = Path(__file__).parent, " ".join(sys.argv[1:])
with open(here / "asked", "a") as kept:
    kept.write(asked + "\\n")
def wrote(name):
    return (here / name).read_text() if (here / name).exists() else ""
if asked == "radio wifi":
    print(wrote("radio") or "enabled")
elif asked.startswith("radio wifi "):
    if wrote("stuck"):
        sys.exit(wrote("stuck"))
    (here / "radio").write_text("enabled" if asked.endswith(" on") else "disabled")
elif asked == "-t -f UUID,TYPE connection show":
    if wrote("cannot_show"):
        sys.exit(wrote("cannot_show"))
    print(wrote("saved"), end="")
elif asked.startswith("connection delete uuid "):
    if wrote("keeps"):
        sys.exit(wrote("keeps"))
    print("Connection successfully deleted.")
elif asked.startswith("connection delete id ") and wrote("once_forgotten"):
    if wrote("keeps"):
        sys.exit(wrote("keeps"))
    for name in ("heard", "known"):
        (here / name).write_text(wrote("once_forgotten"))
    (here / "devices").write_text("")
    print("Connection 'x' (6f2c) successfully deleted.")
elif "FREQ,SSID" in asked:
    print(wrote("bands"), end="")
elif "device wifi list" in asked:
    anew = asked.endswith("--rescan yes")
    time.sleep(float(wrote("listening_takes") or 0) if anew else 0)
    if anew and wrote("cannot_listen"):
        sys.exit(wrote("cannot_listen"))
    print(wrote("heard" if anew else "known"), end="")
elif "device show" in asked:
    print(wrote("devices"), end="")
elif asked.startswith("networking connectivity"):
    print(wrote("connectivity") or "full")
elif asked.startswith("connection add "):
    if wrote("cannot_add"):
        sys.exit(wrote("cannot_add"))
    print("Connection 'x' (7a1b) successfully added.")
elif "device wifi connect" in asked or " connection up id " in asked:
    time.sleep(float(wrote("joining_takes") or 0))
    if wrote("refuses"):
        sys.exit(wrote("refuses"))
    if wrote("gives_up"):
        print(wrote("gives_up"))
        sys.exit(0)
    print("Device 'wlan0' successfully activated with '6f2c'.")
    if " connection up id " in asked:
        name = asked.split(" connection up id ", 1)[1]
    else:
        name = asked.split(" connect ", 1)[1].split(" password ")[0].split(" hidden yes")[0]
    on_it = "".join(("yes:" if line.split(":", 3)[3] == name else "no:") + line.split(":", 1)[1] + "\\n"
                    for line in wrote("heard").splitlines())
    (here / "heard").write_text(wrote("once_joined") or on_it)
    (here / "known").write_text(wrote("once_joined") or on_it)
'''

HEARD = """no:82:WPA2:Alder Home
no:64:WPA2:Alder Home
no:71::AlderGuest
no:38:WPA1 WPA2:Number 9
no:55:WPA2:
"""
ONCE_JOINED = HEARD.replace("no:82:WPA2:Alder Home", "yes:82:WPA2:Alder Home")
DEVICES = """GENERAL.TYPE:ethernet
GENERAL.STATE:20 (unavailable)
GENERAL.CONNECTION:
IP4.ADDRESS[1]:10.0.0.7/24

GENERAL.TYPE:wifi
GENERAL.STATE:100 (connected)
GENERAL.CONNECTION:Alder Home 1
IP4.ADDRESS[1]:192.168.1.20/24
IP4.ADDRESS[2]:192.168.1.21/24

GENERAL.TYPE:wifi-p2p
GENERAL.STATE:30 (disconnected)
GENERAL.CONNECTION:

GENERAL.TYPE:loopback
GENERAL.STATE:100 (connected (externally))
GENERAL.CONNECTION:lo
IP4.ADDRESS[1]:127.0.0.1/8
"""
ON_A_CABLE = DEVICES.replace("20 (unavailable)\nGENERAL.CONNECTION:", "100 (connected)\nGENERAL.CONNECTION:Wired connection 1")
PLAIN = {"office": False, "hidden": False}
ALDER_HOME = {"name": "Alder Home", "signal": 82, "locked": True, "joined": False, **PLAIN}
ALDER_GUEST = {"name": "AlderGuest", "signal": 71, "locked": False, "joined": False, **PLAIN}
NUMBER_9 = {"name": "Number 9", "signal": 38, "locked": True, "joined": False, **PLAIN}
LIST = "-t -f ACTIVE,SIGNAL,SECURITY,SSID device wifi list --rescan "
SHOW = "-t -f GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS device show"
RADIO = "radio wifi"
# What a look asks of nmcli when NetworkManager knew of none: whether there is a cable is asked before it listens anew.
A_LOOK = [RADIO, LIST + "no", SHOW, LIST + "yes", SHOW]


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
        listens_also: tuple = ()
        check_answers: tuple = ("full", "")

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
            for event in ("wifi.networks", "wifi.joined", "wifi.refused") + self.listens_also:
                self.bus.on(event, lambda event=event, **said: self.said.append((event, said)))
            wifi = importlib.import_module("device.wifi")
            # Nothing here asks the internet: what the check address would answer is the test's.
            wifi.portal_at = lambda *_a, **_k: self.check_answers
            wifi.Wifi()
            return self

        def looks(self):
            self.bus.emit("wifi.look")
            return self

        def joins(self, name, password="", **more):
            self.bus.emit("wifi.join", name=name, password=password, **more)
            return self

        def forgets(self, name):
            self.bus.emit("wifi.forget", name=name)
            return self

        def switches(self, on):
            self.bus.emit("wifi.switch", on=on)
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


def networks(*found, address="", on=True, cable=False, more=False):
    return ("wifi.networks", {"networks": list(found), "address": address, "on": on, "cable": cable, "more": more})


# --- Which networks there are ---------------------------------------------------------

def test_a_look_says_the_networks_it_hears_the_strongest_first(app):
    """One of each name, at its strongest; a network that hides its name is not one the user can choose."""
    assert app.starts().looks().was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert app.nmcli_was_asked() == A_LOOK


def test_the_network_the_device_is_on_comes_first_with_the_devices_address_on_the_wifi(app):
    app.nmcli(heard=HEARD.replace("no:38:WPA1 WPA2:Number 9", "yes:38:WPA1 WPA2:Number 9"))
    assert app.starts().looks().was_said(
        networks({**NUMBER_9, "joined": True}, ALDER_HOME, ALDER_GUEST, address="192.168.1.20"))


def test_on_no_network_it_has_no_address_whatever_the_wifi_had_a_moment_ago(app):
    """The list and the devices are asked for one after the other, and the device may leave a network between."""
    assert app.starts().looks().was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9, address=""))


def test_it_says_when_the_device_is_on_a_network_by_cable(app):
    assert app.nmcli(devices=ON_A_CABLE).starts().looks().was_said(networks(cable=True, more=True),
                                                                   networks(ALDER_HOME, ALDER_GUEST, NUMBER_9, cable=True))


def test_a_cable_is_said_at_once_though_networkmanager_knows_no_network(app):
    """The lead, 27 December, 16:50: with no network known, the only answer came after listening anew, 9.1 s on the
    Orin NX, and the setup, which goes on at once on a cable, said "Looking for networks" all that while."""
    app.nmcli(devices=ON_A_CABLE, listening_takes=0.8).starts().looks()
    assert until(lambda: app.said == [networks(cable=True, more=True)], within_s=0.5), "before it has listened anew"
    assert app.was_said(networks(cable=True, more=True), networks(ALDER_HOME, ALDER_GUEST, NUMBER_9, cable=True))


def test_with_no_network_known_and_no_cable_the_one_answer_is_after_listening(app):
    """Nothing is to be said before it: the page says that it looks until the networks come."""
    app.nmcli(listening_takes=0.6).starts().looks()
    time.sleep(0.3)
    assert app.said == []
    assert app.was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))


def test_what_networkmanager_knows_already_is_said_at_once_and_what_it_hears_then_after(app):
    app.nmcli(known="no:60:WPA2:Alder Home\n", listening_takes=0.6).starts().looks()
    knew = networks({**ALDER_HOME, "signal": 60}, more=True)
    assert until(lambda: app.said == [knew], within_s=0.5), "before it has listened anew, and it says more is to come"
    assert app.was_said(knew, networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))


def test_when_it_hears_none_it_says_so_once(app):
    assert app.nmcli(heard="").starts().looks().was_said(networks())


def test_when_listening_anew_fails_what_it_knew_stands(app):
    app.nmcli(known="no:60:WPA2:Alder Home\n", cannot_listen="Error: Scanning not allowed immediately following previous scan.")
    knew = {**ALDER_HOME, "signal": 60}
    assert app.starts().looks().was_said(networks(knew, more=True), networks(knew)), "and no more is to come"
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
    assert app.nmcli_was_asked() == A_LOOK * 2


@pytest.mark.parametrize("listed, found", [
    ("no:70:WPA2:Cafe\\: upstairs\n", [{"name": "Cafe: upstairs", "signal": 70, "locked": True, "joined": False, **PLAIN}]),
    ("no:70:WPA2:back\\\\slash\n", [{"name": "back\\slash", "signal": 70, "locked": True, "joined": False, **PLAIN}]),
    ("no:70:--:Open one\n", [{"name": "Open one", "signal": 70, "locked": False, "joined": False, **PLAIN}]),
    ("no:70:WPA3:  spaces kept \n", [{"name": "  spaces kept ", "signal": 70, "locked": True, "joined": False, **PLAIN}]),
    ("no:120:WPA2:Loud\n", [{"name": "Loud", "signal": 100, "locked": True, "joined": False, **PLAIN}]),
    # Two access points of one network: on one of them, and the other is the stronger.
    ("no:90:WPA2:Home\nyes:40:WPA2:Home\n", [{"name": "Home", "signal": 90, "locked": True, "joined": True, **PLAIN}]),
    ("no:50:WPA2:b\nno:50:WPA2:a\nno:60:WPA2:c\n", [{"name": n, "signal": s, "locked": True, "joined": False, **PLAIN}
                                                    for n, s in (("c", 60), ("a", 50), ("b", 50))]),
    ("IN-USE:SIGNAL:SECURITY:SSID\nnot a line of the list\n\n", []),
])
def test_the_list_as_nmcli_writes_it(listed, found):
    sys.path.insert(0, str(REPO / "aura"))
    try:
        assert importlib.import_module("device.wifi").networks_in(listed) == found
    finally:
        sys.path.remove(str(REPO / "aura"))


@pytest.mark.parametrize("shown, found", [
    (DEVICES, {"address": "192.168.1.20", "profile": "Alder Home 1", "cable": False}),
    (ON_A_CABLE, {"address": "192.168.1.20", "profile": "Alder Home 1", "cable": True}),
    # On the cable only. NetworkManager writes "--" for nothing where it does not write nothing.
    ("GENERAL.TYPE:wifi\nGENERAL.STATE:30 (disconnected)\nGENERAL.CONNECTION:--\n\n"
     "GENERAL.TYPE:ethernet\nGENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:Wired\nIP4.ADDRESS[1]:10.0.0.7/24\n",
     {"address": "", "profile": "", "cable": True}),
    # A profile's name has its colons written "\:", as a network's has. A cable NetworkManager did not plug
    # in itself (the board's USB socket for a computer) is not a network the device is on.
    ("GENERAL.TYPE:wifi\nGENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:Cafe\\: upstairs\n\n"
     "GENERAL.TYPE:ethernet\nGENERAL.STATE:100 (connected (externally))\nGENERAL.CONNECTION:usb0\n",
     {"address": "", "profile": "Cafe: upstairs", "cable": False}),
    ("", {"address": "", "profile": "", "cable": False}),
])
def test_the_devices_as_nmcli_writes_them(shown, found):
    sys.path.insert(0, str(REPO / "aura"))
    try:
        assert importlib.import_module("device.wifi").devices_in(shown) == found
    finally:
        sys.path.remove(str(REPO / "aura"))


# --- Joining one ----------------------------------------------------------------------

JOINED = networks({**ALDER_HOME, "joined": True}, ALDER_GUEST, NUMBER_9, address="192.168.1.20")


def test_a_network_is_joined_with_the_password_typed_and_then_it_looks_again(app):
    app.nmcli(once_joined=ONCE_JOINED).starts().joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.joined", {"name": "Alder Home"}), (JOINED[0], {**JOINED[1], "more": True}), JOINED)
    assert app.nmcli_was_asked()[:4] == ["connection delete id Alder Home",
                                     "connection delete id Alder Home (2.4 GHz)",
                                     "-t -f FREQ,SSID device wifi list --rescan no",
                                     "--wait 90 device wifi connect Alder Home password plum-tree-42"]
    assert app.nmcli_was_asked()[4:] == [
                                     LIST + "no", RADIO, LIST + "no", SHOW, LIST + "yes", SHOW,
                                     "networking connectivity check"]
    assert "[wifi] Joined Alder Home" in app.log()


def test_a_network_without_a_password_is_joined_without_one_and_nothing_is_forgotten(app):
    app.starts().joins("AlderGuest")
    assert until(lambda: ("wifi.joined", {"name": "AlderGuest"}) in app.said)
    assert "--wait 90 device wifi connect AlderGuest" in app.nmcli_was_asked()
    assert not any(line.startswith("connection delete") for line in app.nmcli_was_asked())


@pytest.mark.parametrize("nmcli_wrote, why", [
    ("Error: Connection activation failed: (7) Secrets were required, but not provided.", "The password was not accepted."),
    ("Error: 802-11-wireless-security.psk: property is invalid.", "The password was not accepted."),
    ("Error: No network with SSID 'Alder Home' found.", "The network is no longer there."),
    ("Error: No network with SSID 'no password here' found.", "The network is no longer there."),
    ("Error: Connection activation failed: (5) IP configuration could not be reserved.",
     "The network gave Aura no address. Aura keeps trying it."),
    ("Error: Timeout 90 sec expired.", "The network was slow to answer. Aura keeps trying it."),
    ("Error: Connection activation failed: (1) Unknown error.", "It could not be joined."),
])
def test_a_network_that_is_not_joined_is_refused_with_the_reason_in_the_users_words(app, nmcli_wrote, why):
    app.nmcli(refuses=nmcli_wrote).starts().joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", "why": why}),
                        networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert f"[wifi] Could not join Alder Home: {nmcli_wrote}" in app.log()


GAVE_UP = "Error: Connection activation failed: (7) Secrets were required, but not provided."


def test_a_join_networkmanager_gave_up_is_refused_though_nmcli_ends_as_if_all_were_well(app):
    """The boards' nmcli (1.36.6) writes the error of a join that failed part way where its answer goes, and
    ends with 0. On the Orin Nano a wrong password was answered "Joined" (11 December). So NetworkManager
    is asked whether the Wi-Fi is on the network."""
    app.nmcli(gives_up=GAVE_UP).starts().joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", "why": "The password was not accepted."}),
                        networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    asked = app.nmcli_was_asked()
    assert "--wait 90 device wifi connect Alder Home password plum-tree-42" in asked
    assert asked[asked.index("--wait 90 device wifi connect Alder Home password plum-tree-42") + 1] == LIST + "no"
    log = app.log()
    assert f"[wifi] Could not join Alder Home: {GAVE_UP}" in log and "Joined" not in log


def test_a_join_nmcli_calls_done_is_not_one_until_the_wifi_is_on_the_network(app):
    app.nmcli(once_joined=HEARD).starts().joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", "why": "It could not be joined."}),
                        (networks(ALDER_HOME, ALDER_GUEST, NUMBER_9)[0], {**networks(ALDER_HOME, ALDER_GUEST, NUMBER_9)[1], "more": True}),
                        networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    log = app.log()
    assert "[wifi] Could not join Alder Home: the Wi-Fi is not on it, and nmcli wrote: Device 'wlan0' successfully activated" in log
    assert "Joined" not in log


DELETE = "connection delete id Alder Home"
FALLBACK_ID = "Alder Home (2.4 GHz)"
CONNECT = "--wait 90 device wifi connect Alder Home password plum-tree-42"


@pytest.mark.parametrize("nmcli", [{"gives_up": GAVE_UP}, {"refuses": GAVE_UP},
                                   {"refuses": "Error: Connection activation failed: (1) Unknown error."}])
def test_a_password_that_was_refused_is_not_kept(app, nmcli):
    """nmcli leaves the profile it made for a join that failed, with the password that was refused: on the
    Orin Nano one was left for a neighbour's network (11 December). It is deleted once the user is told."""
    app.nmcli(**nmcli).starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.networks" for event, _ in app.said))
    asked = app.nmcli_was_asked()
    assert [line for line in asked if ("delete" in line or "connect" in line) and FALLBACK_ID not in line] == [DELETE, CONNECT, DELETE]
    assert asked.index(RADIO) > len(asked) - 1 - asked[::-1].index(DELETE), "it looks at the networks after that"
    assert app.said[0][0] == "wifi.refused"


@pytest.mark.parametrize("wrote, why", [
    ("Error: Timeout 90 sec expired.", "The network was slow to answer. Aura keeps trying it."),
    ("Error: Connection activation failed: (5) IP configuration could not be reserved.",
     "The network gave Aura no address. Aura keeps trying it."),
])
def test_a_join_that_ran_out_of_time_or_got_no_address_keeps_its_profile(app, wrote, why):
    """The new board, 23 December, 06:47 and 06:48: the password accepted, the Wi-Fi on the network, DHCP
    still going, and the join given up at 30 s and its profile deleted. NetworkManager goes on with it."""
    app.nmcli(refuses=wrote).starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.networks" for event, _ in app.said))
    assert [line for line in app.nmcli_was_asked() if ("delete" in line or "connect" in line) and FALLBACK_ID not in line] == [DELETE, CONNECT]
    assert app.said[0] == ("wifi.refused", {"name": "Alder Home", "why": why})


def test_a_join_nmcli_gave_up_on_as_networkmanager_finished_it_is_joined(app):
    app.nmcli(refuses="Error: Timeout 90 sec expired.", known=ONCE_JOINED).starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: ("wifi.joined", {"name": "Alder Home"}) in app.said)
    assert app.nmcli_was_asked().count(DELETE) == 1, "only what was kept before the join is forgotten"


def test_the_wait_is_longer_than_networkmanagers_own_for_the_network_and_an_address():
    """NetworkManager gives DHCP 45 s, after an association of 10 to 25 s: nmcli must not cut it off first."""
    text = (REPO / "aura" / "device" / "wifi.py").read_text()
    assert int(text.split("\nJOIN_S = ", 1)[1].split()[0]) >= 45 + 25


def test_a_profile_is_kept_when_nmcli_calls_the_join_done_though_the_wifi_is_not_on_the_network(app):
    """If that is NetworkManager being slow to list it as joined, the profile is a good one."""
    app.nmcli(once_joined=HEARD).starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.networks" for event, _ in app.said))
    assert app.nmcli_was_asked().count(DELETE) == 1, "only what was kept before the join is forgotten"


def test_nothing_is_deleted_for_a_network_without_a_password_that_is_not_joined(app):
    app.nmcli(refuses="Error: Connection activation failed: (5) IP configuration could not be reserved.").starts().joins("AlderGuest")
    assert until(lambda: any(event == "wifi.networks" for event, _ in app.said))
    assert not any("delete" in asked for asked in app.nmcli_was_asked())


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
    assert app.was_said(("wifi.refused", {"name": "AlderGuest", "why": "The network was slow to answer. Aura keeps trying it."}),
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

    if hasattr(subprocess, "_fork_exec"):
        monkeypatch.setattr(subprocess, "_fork_exec", fork)
    else:                               # Python 3.10, the board's
        monkeypatch.setattr(subprocess._posixsubprocess, "fork_exec", fork)
    assert app.starts().looks().was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))


# --- A network that does not say its name ----------------------------------------------

HIDDEN_JOINED = HEARD.replace("no:55:WPA2:\n", "yes:55:WPA2:\n")
ON_BACK_ROOM = DEVICES.replace("GENERAL.CONNECTION:Alder Home 1", "GENERAL.CONNECTION:Back Room")
BACK_ROOM = {"name": "Back Room", "signal": 55, "locked": True, "joined": True, "office": False, "hidden": True}


def test_a_hidden_network_is_joined_by_the_name_typed_and_is_then_listed_under_it(app):
    app.nmcli(once_joined=HIDDEN_JOINED, devices=ON_BACK_ROOM).starts().joins("Back Room", "plum-tree-42", hidden=True)
    on_it = networks(BACK_ROOM, ALDER_HOME, ALDER_GUEST, NUMBER_9, address="192.168.1.20")
    assert app.was_said(("wifi.joined", {"name": "Back Room"}), (on_it[0], {**on_it[1], "more": True}), on_it)
    assert "--wait 90 device wifi connect Back Room password plum-tree-42 hidden yes" in app.nmcli_was_asked()
    log = app.log()
    assert "[wifi] Joining a hidden network\n" in log and "[wifi] Joined Back Room\n" in log


def test_a_hidden_network_without_a_password_is_joined_without_one(app):
    app.nmcli(once_joined=HIDDEN_JOINED, devices=ON_BACK_ROOM).starts().joins("Back Room", hidden=True)
    assert until(lambda: ("wifi.joined", {"name": "Back Room"}) in app.said)
    assert "--wait 90 device wifi connect Back Room hidden yes" in app.nmcli_was_asked()


def test_a_hidden_network_the_wifi_did_not_get_on_is_refused(app):
    app.nmcli(once_joined=HEARD, devices=DEVICES).starts().joins("Back Room", "plum-tree-42", hidden=True)
    assert until(lambda: any(event == "wifi.refused" for event, _ in app.said))
    assert app.said[0] == ("wifi.refused", {"name": "Back Room", "why": "It could not be joined."})


def test_a_network_that_hides_its_name_is_listed_only_when_the_device_is_on_it():
    sys.path.insert(0, str(REPO / "aura"))
    try:
        wifi = importlib.import_module("device.wifi")
        assert wifi.networks_in("no:55:WPA2:\n", hidden_on="Back Room") == []
        assert wifi.networks_in("yes:55:WPA2:\nno:70:WPA2:\n", hidden_on="Back Room") == [{**BACK_ROOM}]
        assert wifi.networks_in("yes:55:WPA2:\n") == [], "with no profile's name it has none"
    finally:
        sys.path.remove(str(REPO / "aura"))


# --- An office network: a user name and a password ------------------------------------

OFFICE_HEARD = HEARD + "no:66:WPA2 802.1X:Alder Office\n"
ALDER_OFFICE = {"name": "Alder Office", "signal": 66, "locked": True, "joined": False, "office": True, "hidden": False}
ADD = ("connection add type wifi con-name Alder Office ssid Alder Office wifi-sec.key-mgmt wpa-eap "
       "802-1x.eap peap 802-1x.phase2-auth mschapv2 802-1x.identity j.marsh 802-1x.password plum-tree-42")
UP = "--wait 90 connection up id Alder Office"


def test_an_office_network_is_said_to_want_a_user_name(app):
    assert app.nmcli(heard=OFFICE_HEARD).starts().looks().was_said(
        networks(ALDER_HOME, ALDER_GUEST, ALDER_OFFICE, NUMBER_9))


def test_an_office_network_is_joined_with_a_profile_made_for_the_user_name_and_password(app):
    app.nmcli(heard=OFFICE_HEARD).starts().joins("Alder Office", "plum-tree-42", user="j.marsh")
    assert until(lambda: ("wifi.joined", {"name": "Alder Office"}) in app.said)
    assert until(lambda: "networking connectivity check" in app.nmcli_was_asked())
    asked = app.nmcli_was_asked()
    assert ADD in asked and UP in asked and asked.index(ADD) < asked.index(UP)
    log = app.log()
    assert "[wifi] Joining an office network\n" in log and "[wifi] Joined Alder Office\n" in log
    assert "plum-tree-42" not in log and "j.marsh" not in log


def test_a_hidden_office_network_has_its_profile_say_so(app):
    app.nmcli(heard=OFFICE_HEARD).starts().joins("Alder Office", "plum-tree-42", user="j.marsh", hidden=True)
    assert until(lambda: len(app.nmcli_was_asked()) >= 3)
    assert ADD + " 802-11-wireless.hidden yes" in app.nmcli_was_asked()


@pytest.mark.parametrize("nmcli, why", [
    ({"refuses": GAVE_UP}, "The user name or password was not accepted."),
    ({"gives_up": GAVE_UP}, "The user name or password was not accepted."),
    ({"cannot_add": "Error: failed to modify 802-1x.identity: property is empty."},
     "It could not be joined with that user name and password."),
])
def test_an_office_network_that_is_not_joined_is_refused_and_its_profile_not_kept(app, nmcli, why):
    app.nmcli(heard=OFFICE_HEARD, **nmcli).starts().joins("Alder Office", "plum-tree-42", user="j.marsh")
    assert until(lambda: any(event == "wifi.networks" for event, _ in app.said))
    assert app.said[0] == ("wifi.refused", {"name": "Alder Office", "why": why})
    asked = app.nmcli_was_asked()
    assert asked.count("connection delete id Alder Office") == 2, "the one it had, and the one made for the join"
    assert (UP in asked) == ("cannot_add" not in nmcli), "a profile that was not made is not tried"
    assert "plum-tree-42" not in app.log()


# --- A network that wants a confirmation in a browser -----------------------------------

ONLINE = ("wifi.online",)


@pytest.mark.parametrize("networkmanager, check, said", [
    ("full", ("portal", "http://never.asked/"), {"state": "full", "url": ""}),
    ("portal", ("portal", "http://portal.alder.example/login?x=1"),
     {"state": "portal", "url": "http://portal.alder.example/login?x=1"}),
    ("portal", ("full", ""), {"state": "portal", "url": "http://connectivity-check.ubuntu.com/"}),
    ("unknown", ("portal", "http://portal.alder.example/"), {"state": "portal", "url": "http://portal.alder.example/"}),
    ("unknown", ("none", ""), {"state": "none", "url": ""}),
    ("limited", ("portal", "http://never.asked/"), {"state": "limited", "url": ""}),
])
def test_after_a_join_it_says_whether_the_internet_is_reached_and_which_page_confirms_it(app, networkmanager, check, said):
    app.listens_also, app.check_answers = ONLINE, check
    app.nmcli(once_joined=ONCE_JOINED, connectivity=networkmanager).starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.online" for event, _ in app.said))
    assert app.said[-1] == ("wifi.online", {"name": "Alder Home", **said})
    assert app.nmcli_was_asked()[-1] == "networking connectivity check"
    log = app.log()
    assert f"[wifi] The internet is {said['state']}" in log and "alder.example" not in log
    assert log.count("Alder Home") == 1, "the line of the join, which a report strikes the name out of"


def test_asked_again_once_the_page_was_confirmed_it_checks_the_network_the_device_is_on(app):
    app.listens_also = ONLINE
    app.nmcli(heard=ONCE_JOINED, connectivity="full").starts()
    app.bus.emit("lock.state", **LOCKED)
    app.bus.emit("wifi.check")
    assert app.was_said(("wifi.online", {"name": "Alder Home 1", "state": "full", "url": ""})), "locked as well"
    assert app.nmcli_was_asked() == [SHOW, "networking connectivity check"]


def test_asked_on_no_network_it_says_there_is_none(app):
    app.listens_also = ONLINE
    app.nmcli(devices="GENERAL.TYPE:wifi\nGENERAL.STATE:30 (disconnected)\nGENERAL.CONNECTION:\n").starts()
    app.bus.emit("wifi.check")
    assert app.was_said(("wifi.online", {"name": "", "state": "none", "url": ""}))


def test_a_refused_join_is_not_checked(app):
    app.listens_also = ONLINE
    app.nmcli(refuses=GAVE_UP).starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.networks" for event, _ in app.said))
    time.sleep(0.2)
    assert "networking connectivity check" not in app.nmcli_was_asked()


@pytest.fixture
def check_address():
    """An http server on this machine that answers as it is told: (status, headers)."""
    import http.server
    import threading

    answer = {"status": 204, "headers": {}}

    class Answers(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(answer["status"])
            for key, value in answer["headers"].items():
                self.send_header(key, value)
            body = b"" if answer["status"] in (204, 302) else b"<html>Sign in</html>"
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield answer, f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


@pytest.mark.parametrize("status, headers, found", [
    (204, {}, ("full", "")),
    (302, {"Location": "https://portal.alder.example/login"}, ("portal", "https://portal.alder.example/login")),
    (302, {"Location": "javascript:alert(1)"}, ("portal", "THE CHECK")),
    (200, {}, ("portal", "THE CHECK")),
    (511, {}, ("portal", "THE CHECK")),
])
def test_the_page_to_confirm_is_where_the_network_sends_the_check(check_address, status, headers, found):
    answer, check = check_address
    answer.update(status=status, headers=headers)
    sys.path.insert(0, str(REPO / "aura"))
    try:
        sys.modules.pop("device.wifi", None)          # not an app's, whose check is stood in for
        assert importlib.import_module("device.wifi").portal_at(check, within_s=5) == \
            tuple(check if part == "THE CHECK" else part for part in found)
    finally:
        sys.path.remove(str(REPO / "aura"))


def test_where_nothing_answers_the_check_the_internet_is_not_reached():
    import socket
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    sys.path.insert(0, str(REPO / "aura"))
    try:
        sys.modules.pop("device.wifi", None)          # not an app's, whose check is stood in for
        assert importlib.import_module("device.wifi").portal_at(f"http://127.0.0.1:{port}/", within_s=2) == ("none", "")
    finally:
        sys.path.remove(str(REPO / "aura"))


# --- Forgetting the one the device is on ----------------------------------------------

def test_the_network_the_device_is_on_is_forgotten_by_the_name_networkmanager_keeps_it_under(app):
    """Which need not be the network's own: NetworkManager numbers a second profile for one name."""
    app.nmcli(heard=ONCE_JOINED, once_forgotten=HEARD).starts().forgets("Alder Home")
    left = networks(ALDER_HOME, ALDER_GUEST, NUMBER_9)
    assert app.was_said((left[0], {**left[1], "more": True}), left)
    assert app.nmcli_was_asked() == [SHOW, "connection delete id Alder Home 1",
                                     "connection delete id Alder Home 1 (2.4 GHz)",
                                     RADIO, LIST + "no", SHOW, LIST + "yes", SHOW]
    assert "[wifi] Forgot Alder Home" in app.log()


def test_a_network_networkmanager_will_not_forget_is_said_so_and_the_log_says_why(app):
    app.nmcli(heard=ONCE_JOINED, once_forgotten=HEARD, keeps="Error: not authorized to delete.").starts().forgets("Alder Home")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", "why": "It could not be forgotten."}),
                        networks({**ALDER_HOME, "joined": True}, ALDER_GUEST, NUMBER_9, address="192.168.1.20"))
    assert "[wifi] Could not forget Alder Home: Error: not authorized to delete." in app.log()


def test_on_no_network_there_is_nothing_to_forget_and_nothing_is_deleted(app):
    app.nmcli(devices="GENERAL.TYPE:wifi\nGENERAL.STATE:30 (disconnected)\nGENERAL.CONNECTION:\n").starts().forgets("Alder Home")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", "why": "It could not be forgotten."}),
                        networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert not any("delete" in asked for asked in app.nmcli_was_asked())
    assert "[wifi] Could not forget Alder Home: the Wi-Fi is on no network" in app.log()


def test_forgetting_with_no_network_named_is_not_tried(app):
    app.starts().forgets("")
    time.sleep(0.3)
    assert app.said == [] and app.nmcli_was_asked() == []


# --- Switching the Wi-Fi off and on ---------------------------------------------------

OFF = networks(on=False)


def test_switched_off_there_are_no_networks_and_it_does_not_listen_for_any(app):
    assert app.starts().switches(False).was_said(OFF)
    assert app.nmcli_was_asked() == ["radio wifi off", RADIO, SHOW]
    assert "[wifi] Switched off" in app.log()
    assert app.looks().was_said(OFF, OFF), "and it stays off until it is switched on"


def test_switched_on_again_it_says_the_networks_it_hears(app):
    app.nmcli(radio="disabled").starts().looks()
    assert app.was_said(OFF)
    assert app.switches(True).was_said(OFF, networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))
    assert app.nmcli_was_asked()[2:] == ["radio wifi on", *A_LOOK]
    assert "[wifi] Switched on" in app.log()


def test_switched_off_it_still_says_when_the_device_is_on_a_cable(app):
    assert app.nmcli(radio="disabled", devices=ON_A_CABLE).starts().looks().was_said(networks(on=False, cable=True))


def test_a_wifi_that_will_not_be_switched_is_said_to_be_as_it_is_and_the_log_says_why(app):
    app.nmcli(stuck="Error: not authorized to control the radio.").starts().switches(False)
    assert app.was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9)), "still on"
    assert "[wifi] Could not be switched off: Error: not authorized to control the radio." in app.log()


# --- In the app -----------------------------------------------------------------------

# --- While she is locked ----------------------------------------------------------------

LOCKED = {"locked": True, "asked": False, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}
REFUSED = {"why": "Aura is locked."}


def test_locked_no_network_is_joined_or_forgotten_and_the_wifi_is_not_switched(app):
    """Whoever cannot open her could otherwise put her on a network of their own, or take her off hers."""
    app.nmcli(heard=ONCE_JOINED, once_forgotten=HEARD).starts()
    app.bus.emit("lock.state", **LOCKED)
    app.joins("AlderGuest").joins("Number 9", "plum-tree-42").forgets("Alder Home").switches(False)
    app.joins("Alder Office", "plum-tree-42", user="j.marsh").joins("Back Room", "plum-tree-42", hidden=True)
    assert app.was_said(("wifi.refused", {"name": "AlderGuest", **REFUSED}),
                        ("wifi.refused", {"name": "Number 9", **REFUSED}),
                        ("wifi.refused", {"name": "Alder Home", **REFUSED}),
                        ("wifi.refused", {"name": "Alder Office", **REFUSED}),
                        ("wifi.refused", {"name": "Back Room", **REFUSED}))
    assert app.nmcli_was_asked() == [], "NetworkManager is asked nothing"
    log = app.log()
    assert log.count("[wifi] She is locked: the Wi-Fi is not put on another network\n") == 4
    assert "[wifi] She is locked: the Wi-Fi is not taken off its network\n" in log
    assert "[wifi] She is locked: the Wi-Fi is not switched\n" in log
    assert "plum-tree-42" not in log and "j.marsh" not in log


def test_locked_it_still_says_which_networks_there_are(app):
    app.starts()
    app.bus.emit("lock.state", **LOCKED)
    assert app.looks().was_said(networks(ALDER_HOME, ALDER_GUEST, NUMBER_9))


def test_opened_a_network_is_joined_again(app):
    app.nmcli(once_joined=ONCE_JOINED).starts()
    app.bus.emit("lock.state", **LOCKED)
    app.joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", **REFUSED}))
    app.bus.emit("lock.state", **{**LOCKED, "locked": False})
    app.joins("Alder Home", "plum-tree-42")
    assert app.was_said(("wifi.refused", {"name": "Alder Home", **REFUSED}),
                        ("wifi.joined", {"name": "Alder Home"}), (JOINED[0], {**JOINED[1], "more": True}), JOINED)
    app.switches(False)
    assert until(lambda: "radio wifi off" in app.nmcli_was_asked()), "and it is switched"


BANDS = "5220 MHz:Alder Home\n2412 MHz:Alder Home\n2412 MHz:AlderGuest\n"
JOIN_5 = ("connection add type wifi con-name Alder Home ssid Alder Home 802-11-wireless.band a "
          "connection.autoconnect-priority 10 wifi-sec.key-mgmt wpa-psk wifi-sec.psk plum-tree-42")
FALLBACK = ("connection add type wifi con-name Alder Home (2.4 GHz) ssid Alder Home 802-11-wireless.band bg "
            "connection.autoconnect-priority 0 wifi-sec.key-mgmt wpa-psk wifi-sec.psk plum-tree-42")


def test_a_network_heard_on_5_ghz_is_joined_on_that_band_and_2_4_is_kept_for_later(app):
    app.nmcli(bands=BANDS, once_joined=ONCE_JOINED).starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: ("wifi.joined", {"name": "Alder Home"}) in app.said)
    asked = app.nmcli_was_asked()
    assert JOIN_5 in asked and "--wait 90 connection up id Alder Home" in asked
    assert FALLBACK in asked
    assert "device wifi connect" not in " ".join(asked)
    assert "[wifi] The network is heard on 5 GHz" in app.log()


def test_when_5_ghz_will_not_join_2_4_ghz_is_tried(app):
    app.nmcli(bands=BANDS, once_joined=ONCE_JOINED, refuses="Error: Connection activation failed: (1) Unknown error.")
    # The stand-in refuses every up. Let the first fail and the second succeed: refused only while band a is tried.
    app.starts().joins("Alder Home", "plum-tree-42")
    assert until(lambda: any(event == "wifi.refused" for event, _ in app.said))
    assert "[wifi] 5 GHz did not join; 2.4 GHz is tried" in app.log()


def test_a_network_heard_only_on_2_4_ghz_is_joined_as_before(app):
    app.nmcli(bands="2412 MHz:AlderGuest\n", once_joined=HEARD.replace("no:71::AlderGuest", "yes:71::AlderGuest"))
    app.starts().joins("AlderGuest")
    assert until(lambda: ("wifi.joined", {"name": "AlderGuest"}) in app.said)
    assert "--wait 90 device wifi connect AlderGuest" in app.nmcli_was_asked()


def test_the_bands_a_name_is_heard_on(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    bands_in = importlib.import_module("device.wifi").bands_in
    listed = "5220 MHz:Alder Home\n2412 MHz:Alder Home\n5180 MHz:Other\n"
    assert bands_in(listed, "Alder Home") == {"a", "bg"}
    assert bands_in("2412 MHz:AlderGuest\n", "AlderGuest") == {"bg"}
    assert bands_in("no:82:WPA2:Alder Home\n", "Alder Home") == set()


SAVED = """11111111-1111-1111-1111-111111111111:802-11-wireless
22222222-2222-2222-2222-222222222222:802-3-ethernet
33333333-3333-3333-3333-333333333333:802-11-wireless
"""


def test_a_reset_forgets_every_saved_wifi_and_leaves_a_cable(app):
    app.nmcli(saved=SAVED).starts()
    app.bus.emit("lock.state", **LOCKED)
    app.bus.emit("reset.done")
    asked = app.nmcli_was_asked()
    assert asked == ["-t -f UUID,TYPE connection show",
                     "connection delete uuid 11111111-1111-1111-1111-111111111111",
                     "connection delete uuid 33333333-3333-3333-3333-333333333333"]
    log = app.log()
    assert "[wifi] A reset forgot 2 saved networks" in log
    assert "Alder" not in log and "11111111" not in log


def test_a_reset_with_no_saved_wifi_forgets_none(app):
    app.starts()
    app.bus.emit("reset.done")
    assert app.nmcli_was_asked() == ["-t -f UUID,TYPE connection show"]
    assert "[wifi] A reset forgot 0 saved networks" in app.log()


def test_a_reset_that_cannot_read_the_saved_networks_says_so_and_deletes_none(app):
    app.nmcli(cannot_show="Error: NetworkManager is not running.").starts()
    app.bus.emit("reset.done")
    assert app.nmcli_was_asked() == ["-t -f UUID,TYPE connection show"]
    log = app.log()
    assert "[wifi] A reset could not read the saved networks" in log
    assert "A reset forgot" not in log


def test_the_app_has_the_wifi_and_the_board_lets_it_ask_networkmanager():
    aura = (REPO / "aura" / "aura.py").read_text()
    assert "from device.wifi import Wifi" in aura and "\n    Wifi()\n" in aura
    assert aura.index("\n    Wifi()\n") < aura.index("BootOrchestrator()"), \
        "the face asks which networks there are the moment she has started"
    # The install gives the app's account leave for everything of NetworkManager's (tests/setup/ holds the rule).
    install = (REPO / "setup" / "install_board.sh").read_text()
    assert 'POLKIT_ACTIONS="org.freedesktop.NetworkManager.*"' in install
