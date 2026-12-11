"""The Wi-Fi networks the device can hear, and joining one.

NetworkManager keeps the device on a network; this asks it with `nmcli`
which networks there are and has it join the one the user chose. The
screen's Wi-Fi page is what asks, over the bus.

    Wifi()

    listens: "wifi.look"                               which networks are there?
             "wifi.join"      name=str, password=str   join this one ("" for a network without a password)
    emits:   "wifi.networks"  networks=[{"name": str, "signal": 0..100, "locked": bool, "joined": bool}, ...],
                              address=str              the networks, the one the device is on first and then
                                                       the strongest; and the device's address on it, or ""
             "wifi.joined"    name=str
             "wifi.refused"   name=str, why=str        why, in words for the user

Whoever asks is not kept waiting: nmcli is run on a thread of its own,
one thing after the other. A look says what NetworkManager knows already,
if it knows of any network, and again when it has listened anew, which
takes a few seconds; if that fails, what it knew stands. After joining, or
failing to, it looks again.

A network is joined with the password that was typed, not with one
NetworkManager kept: what it kept for that network is forgotten first, or
it would go on trying the old password. So a wrong password for the
network the device is on leaves it on none until the right one is typed.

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
JOIN_S = 30             # how long NetworkManager is given to join a network
# What nmcli says when a password was wrong, or cannot be one.
WRONG_PASSWORD = ("Secrets were required", "802-11-wireless-security.psk")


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


def address_in(shown: str) -> str:
    """The device's address on the Wi-Fi, in what `nmcli -t -f
    GENERAL.TYPE,IP4.ADDRESS device show` wrote; "" if it has none."""
    of_the_wifi = False
    for line in shown.splitlines():
        field, _, value = line.partition(":")
        if field == "GENERAL.TYPE":
            of_the_wifi = value == "wifi"
        elif field.startswith("IP4.ADDRESS") and of_the_wifi:
            return value.split("/")[0]
    return ""


def why_not(wrote: str) -> str:
    """Why a network was not joined, from what nmcli wrote about it."""
    if "No network with SSID" in wrote:
        return "The network is no longer there."
    if any(words in wrote for words in WRONG_PASSWORD):
        return "The password was not accepted."
    return "It could not be joined."


class Wifi:
    def __init__(self) -> None:
        self._nmcli = shutil.which("nmcli")
        self._to_do: queue.Queue = queue.Queue()
        self._look_waits = threading.Event()        # a look is waiting its turn: another need not be added
        bus.on("wifi.look", self._on_look)
        bus.on("wifi.join", self._on_join)
        threading.Thread(target=self._work, daemon=True, name="wifi").start()

    def _on_look(self, **_kw) -> None:
        if not self._look_waits.is_set():
            self._look_waits.set()
            self._to_do.put(self._look)

    def _on_join(self, name: str = "", password: str = "", **_kw) -> None:
        if name:
            self._to_do.put(lambda: self._join(name, password))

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
        known = self._networks(anew=False)
        if known:
            self._say(known)
        heard = self._networks(anew=True)
        if heard is not None or not known:
            self._say(heard or [])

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

    def _say(self, networks: list[dict]) -> None:
        address = ""
        if any(network["joined"] for network in networks):
            shown, wrote = self._run("-t", "-f", "GENERAL.TYPE,IP4.ADDRESS", "device", "show", within_s=LIST_S)
            address = address_in(wrote) if shown else ""
        bus.emit("wifi.networks", networks=networks, address=address)

    def _join(self, name: str, password: str) -> None:
        if password:
            self._run("connection", "delete", "id", name, within_s=LIST_S)      # there may be nothing to forget
        joined, wrote = self._run("--wait", str(JOIN_S), "device", "wifi", "connect", name,
                                  *(["password", password] if password else []), within_s=JOIN_S + 10)
        if joined:
            print(f"[wifi] Joined {name}")
            bus.emit("wifi.joined", name=name)
        else:
            why = why_not(wrote)
            print(f"[wifi] Could not join {name}: " + (wrote.replace(password, "(the password)") if password else wrote))
            bus.emit("wifi.refused", name=name, why=why)
        self._look()
