"""The Wi-Fi networks the device can hear, and joining one.

NetworkManager keeps the device on a network; this asks it with `nmcli`
which networks there are and has it join the one the user chose. The
screen's Wi-Fi page is what asks, over the bus.

    Wifi()

    listens: "wifi.look"                               which networks are there?
             "wifi.join"      name=str, password=str   join this one ("" for a network without a password)
             "wifi.forget"    name=str                 forget the one the device is on, and leave it
             "wifi.switch"    on=bool                  switch the Wi-Fi on or off
             "lock.state"     locked=bool              she is locked (boot/lock.py), or no longer
    emits:   "wifi.networks"  networks=[{"name": str, "signal": 0..100, "locked": bool, "joined": bool}, ...],
                              address=str, on=bool, cable=bool, more=bool
                                                       the networks, the one the device is on first and then
                                                       the strongest; the device's address on it, or ""; whether
                                                       the Wi-Fi is switched on; whether the device is on a
                                                       network by cable; and whether more is to come of this look
             "wifi.joined"    name=str
             "wifi.refused"   name=str, why=str        it was not joined, or not forgotten: why, in words for the user

Whoever asks is not kept waiting: nmcli is run on a thread of its own,
one thing after the other. A look says what NetworkManager knows already,
if it knows of any network (`more`), and then what it hears when it has
listened anew, which takes a few seconds; if that fails, what it knew
stands. With the Wi-Fi switched off there are no networks. After joining,
forgetting or switching, or failing to, it looks again.

**While she is locked nothing is joined, forgotten or switched**: whoever
cannot open her could otherwise put her on a network of their own, or take
her off hers. Her own page is over the Wi-Fi page then; this is for a page
that is reached all the same. A join or a forget is refused in words
("wifi.refused"), and looking goes on, which changes nothing. Opening her
takes no network.

**With the Wi-Fi switched off the device is reached by nothing but its
screen** (unless it has a cable): no upload page, no SSH. NetworkManager
keeps it off over a restart, until it is switched on again here.

Forgetting is for the network the device is on: what NetworkManager keeps
for it (its "profile": the password, and that it is joined by itself) is
deleted, so the device leaves it and does not go back.

A network is joined with the password that was typed, not with one
NetworkManager kept: what it kept for that network is forgotten first, or
it would go on trying the old password. So a wrong password for the
network the device is on leaves it on none until the right one is typed.

**That nmcli ends with 0 does not say the network was joined.** The boards'
nmcli (1.36.6) says a join that NetworkManager began and gave up, which
is what a wrong password comes to, where its answer goes ("Error:
Connection activation failed: (7) Secrets were required, but not
provided.") and ends as if all were well. So after nmcli, NetworkManager
is asked whether the Wi-Fi is on the network, and only then is it joined.

**A password that was refused is not kept.** nmcli makes a profile for the
network before it joins, and leaves it when the join fails: the refused
password, to be tried again by NetworkManager whenever it hears the
network. On 11 December one was left on the Orin Nano for a neighbour's
network. So when nmcli says a join with a password failed, the profile of
that name is deleted; it is this join's, since the one before was forgotten
first. Not when nmcli says the join was done and the Wi-Fi is not on the
network: if that is NetworkManager being slow to say so, the profile is a
good one.

**A join whose password was accepted is not given up on, nor its profile
deleted, while NetworkManager is still getting the device an address.** On
the new board on 23 December two joins of a network were cut off after 30 s,
the password accepted and the Wi-Fi on the network, while DHCP had been going
21 and 29 s of the 45 NetworkManager gives it; "Error: Timeout 30 sec
expired." was taken for a refused password and the profile deleted, and the
third try joined in 15 s. So nmcli is given JOIN_S, which is longer than
NetworkManager's own association and DHCP together, and a join that ran out
of time (TIMED_OUT) or got no address (NO_ADDRESS) keeps its profile:
NetworkManager goes on joining it by itself, and the page says which it was.

The password is given to nmcli on its command line, where the board's
other programs can see it while nmcli runs. It is never printed here.

nmcli is started without this process being copied first (speech/volume.py
says why and how). Zero Qt imports.
"""

from __future__ import annotations

import queue
import re
import shutil
import subprocess
import threading

from core.bus import bus

LIST_S = 20             # how long nmcli may take over the list, listening anew included
# How long nmcli is given to join a network: longer than NetworkManager's own wait for the network
# (association, some 10 to 25 s) and for an address from it (DHCP, 45 s), so that it is NetworkManager
# that says how a join ended.
JOIN_S = 90
# What nmcli says when a password was wrong, or cannot be one.
WRONG_PASSWORD = ("Secrets were required", "802-11-wireless-security.psk")
# What nmcli says, or this module, when a join ran out of time, and when the network gave no address:
# the password was not what failed, and the profile is kept.
TIMED_OUT = ("Timeout", "nmcli had not finished")
NO_ADDRESS = ("IP configuration could not be reserved",)
# Why a network is not joined or forgotten while she is locked, in words for the user.
LOCKED = "Aura is locked."


def networks_in(listed: str) -> list[dict]:
    """The networks in what `nmcli -t -f ACTIVE,SIGNAL,SECURITY,SSID device
    wifi list` wrote: one of each name, at the strength of its strongest
    access point. A name is the last field, so the colons in it are its own
    (nmcli writes them "\\:"). A network that hides its name is left out."""
    networks: dict[str, dict] = {}
    for line in listed.splitlines():
        fields = line.split(":", 3)
        if len(fields) < 4 or not fields[1].isdigit():
            continue
        name = re.sub(r"\\(.)", r"\1", fields[3])
        if not name:
            continue
        heard = {"name": name, "signal": min(100, int(fields[1])), "locked": fields[2] not in ("", "--"),
                 "joined": fields[0] == "yes"}
        known = networks.setdefault(name, heard)
        known["signal"] = max(known["signal"], heard["signal"])
        known["joined"] = known["joined"] or heard["joined"]
    return sorted(networks.values(), key=lambda network: (not network["joined"], -network["signal"], network["name"]))


def devices_in(shown: str) -> dict:
    """What `nmcli -t -f GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS
    device show` wrote, as far as it matters here: the device's "address" on
    the Wi-Fi ("" if it has none), the name of the "profile" NetworkManager
    keeps for the network the Wi-Fi is on ("" if it is on none), and whether
    the device is on a network by "cable"."""
    found, kind = {"address": "", "profile": "", "cable": False}, ""
    for line in shown.splitlines():
        field, _, value = line.partition(":")
        if field == "GENERAL.TYPE":
            kind = value
        elif field == "GENERAL.STATE" and kind == "ethernet" and value == "100 (connected)":
            found["cable"] = True
        elif field == "GENERAL.CONNECTION" and kind == "wifi" and value != "--":
            found["profile"] = found["profile"] or re.sub(r"\\(.)", r"\1", value)
        elif field.startswith("IP4.ADDRESS") and kind == "wifi":
            found["address"] = found["address"] or value.split("/")[0]
    return found


def why_not(wrote: str) -> str:
    """Why a network was not joined, from what nmcli wrote about it."""
    if "No network with SSID" in wrote:
        return "The network is no longer there."
    if any(words in wrote for words in WRONG_PASSWORD):
        return "The password was not accepted."
    if any(words in wrote for words in TIMED_OUT):
        return "The network was slow to answer. Aura keeps trying it."
    if any(words in wrote for words in NO_ADDRESS):
        return "The network gave Aura no address. Aura keeps trying it."
    return "It could not be joined."


def keeps_profile(wrote: str) -> bool:
    """Whether what nmcli kept of a join that failed is kept: when the password was not what failed."""
    return not any(words in wrote for words in WRONG_PASSWORD) and any(
        words in wrote for words in TIMED_OUT + NO_ADDRESS)


class Wifi:
    def __init__(self) -> None:
        self._nmcli = shutil.which("nmcli")
        self._to_do: queue.Queue = queue.Queue()
        self._look_waits = threading.Event()        # a look is waiting its turn: another need not be added
        self._locked = False                        # she is locked: the Wi-Fi stays as it is
        bus.on("wifi.look", self._on_look)
        bus.on("wifi.join", self._on_join)
        bus.on("wifi.forget", self._on_forget)
        bus.on("wifi.switch", self._on_switch)
        bus.on("lock.state", self._on_lock)
        threading.Thread(target=self._work, daemon=True, name="wifi").start()

    def _on_look(self, **_kw) -> None:
        if not self._look_waits.is_set():
            self._look_waits.set()
            self._to_do.put(self._look)

    def _on_lock(self, locked: bool = False, **_kw) -> None:
        self._locked = bool(locked)

    def _stays(self, asked: str, name: str = "") -> bool:
        """Whether the Wi-Fi stays as it is because she is locked, said in the log and, of a network, to the screen."""
        if not self._locked:
            return False
        print(f"[wifi] She is locked: the Wi-Fi is not {asked}")
        if name:
            bus.emit("wifi.refused", name=name, why=LOCKED)
        return True

    def _on_join(self, name: str = "", password: str = "", **_kw) -> None:
        if name and not self._stays("put on another network", name):
            self._to_do.put(lambda: self._join(name, password))

    def _on_forget(self, name: str = "", **_kw) -> None:
        if name and not self._stays("taken off its network", name):
            self._to_do.put(lambda: self._forget(name))

    def _on_switch(self, on: bool = True, **_kw) -> None:
        if not self._stays("switched"):
            self._to_do.put(lambda: self._switch(bool(on)))

    def _work(self) -> None:
        while True:
            self._to_do.get()()

    def _run(self, *arguments: str, within_s: float) -> tuple[bool, str]:
        """Run nmcli: whether it did what it was asked, and what it wrote."""
        if self._nmcli is None:
            return False, "there is no nmcli here"
        try:
            ran = subprocess.run([self._nmcli, *arguments], close_fds=False, capture_output=True, text=True,
                                 timeout=within_s)
        except subprocess.TimeoutExpired:
            return False, f"nmcli had not finished after {within_s:.0f} s"
        except OSError as error:
            return False, str(error)
        return ran.returncode == 0, (ran.stdout if ran.returncode == 0 else ran.stderr or ran.stdout).strip()

    def _look(self) -> None:
        self._look_waits.clear()
        switched_on, wrote = self._run("radio", "wifi", within_s=LIST_S)
        if switched_on and wrote == "disabled":
            self._say([], on=False)
            return
        known = self._networks(anew=False)
        if known:
            self._say(known, more=True)
        heard = self._networks(anew=True)
        self._say(known or [] if heard is None else heard)

    def _networks(self, anew: bool) -> list[dict] | None:
        """The networks NetworkManager knows of, or with `anew` those it
        hears when it listens again; None if it could not be asked."""
        listed, wrote = self._run("-t", "-f", "ACTIVE,SIGNAL,SECURITY,SSID", "device", "wifi", "list",
                                  "--rescan", "yes" if anew else "no", within_s=LIST_S)
        if not listed:
            if anew:
                print(f"[wifi] The networks could not be listed: {wrote}")
            return None
        return networks_in(wrote)

    def _devices(self) -> dict:
        shown, wrote = self._run("-t", "-f", "GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS",
                                 "device", "show", within_s=LIST_S)
        return devices_in(wrote if shown else "")

    def _say(self, networks: list[dict], on: bool = True, more: bool = False) -> None:
        devices = self._devices()
        bus.emit("wifi.networks", networks=networks, on=on, cable=devices["cable"], more=more,
                 address=devices["address"] if any(network["joined"] for network in networks) else "")

    def _join(self, name: str, password: str) -> None:
        if password:
            self._run("connection", "delete", "id", name, within_s=LIST_S)      # there may be nothing to forget
        joined, wrote = self._run("--wait", str(JOIN_S), "device", "wifi", "connect", name,
                                  *(["password", password] if password else []), within_s=JOIN_S + 10)
        if joined and not self._is_on(name):
            joined = False
            if not wrote.startswith("Error"):
                wrote = f"the Wi-Fi is not on it, and nmcli wrote: {wrote}"
        elif not joined and keeps_profile(wrote) and self._is_on(name):
            joined = True                   # NetworkManager finished as nmcli gave up
        if joined:
            print(f"[wifi] Joined {name}")
            bus.emit("wifi.joined", name=name)
        else:
            why = why_not(wrote)
            print(f"[wifi] Could not join {name}: " + (wrote.replace(password, "(the password)") if password else wrote))
            bus.emit("wifi.refused", name=name, why=why)
            if password and wrote.startswith("Error") and not keeps_profile(wrote):
                self._run("connection", "delete", "id", name, within_s=LIST_S)   # what nmcli kept of the join
        self._look()

    def _is_on(self, name: str) -> bool:
        """Whether the Wi-Fi is on this network, as NetworkManager has it."""
        return any(network["joined"] and network["name"] == name for network in self._networks(anew=False) or [])

    def _forget(self, name: str) -> None:
        """Delete what NetworkManager keeps for the network the Wi-Fi is on."""
        profile = self._devices()["profile"]
        forgot, wrote = self._run("connection", "delete", "id", profile, within_s=LIST_S) if profile else (
            False, "the Wi-Fi is on no network")
        if forgot:
            print(f"[wifi] Forgot {name}")
        else:
            print(f"[wifi] Could not forget {name}: {wrote}")
            bus.emit("wifi.refused", name=name, why="It could not be forgotten.")
        self._look()

    def _switch(self, on: bool) -> None:
        switched, wrote = self._run("radio", "wifi", "on" if on else "off", within_s=LIST_S)
        print(f"[wifi] Switched {'on' if on else 'off'}" if switched
              else f"[wifi] Could not be switched {'on' if on else 'off'}: {wrote}")
        self._look()
