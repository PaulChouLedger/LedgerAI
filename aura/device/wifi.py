"""The Wi-Fi networks the device can hear, and joining one.

NetworkManager keeps the device on a network; this asks it with `nmcli`
which networks there are and has it join the one the user chose. The
screen's Wi-Fi page is what asks, over the bus.

    Wifi()

    listens: "wifi.look"                               which networks are there?
             "wifi.join"      name=str, password=str, user=str, hidden=bool
                                                       join this one ("" for a network without a password);
                                                       with user, as an office network (802.1X) asks; with
                                                       hidden, a network that does not say its name
             "wifi.check"                              does the network the device is on reach the internet?
             "wifi.forget"    name=str                 forget the one the device is on, and leave it
             "wifi.switch"    on=bool                  switch the Wi-Fi on or off
             "lock.state"     locked=bool              she is locked (boot/lock.py), or no longer
             "reset.done"                             a reset has erased what was the user's: every saved
                                                       Wi-Fi profile is forgotten, locked or not
    emits:   "wifi.networks"  networks=[{"name": str, "signal": 0..100, "locked": bool, "joined": bool,
                                          "office": bool, "hidden": bool}, ...],
                              address=str, on=bool, cable=bool, more=bool
                                                       the networks, the one the device is on first and then
                                                       the strongest; the device's address on it, or ""; whether
                                                       the Wi-Fi is switched on; whether the device is on a
                                                       network by cable; and whether more is to come of this look
             "wifi.joined"    name=str
             "wifi.refused"   name=str, why=str        it was not joined, or not forgotten: why, in words for the user
             "wifi.online"    name=str, state=str, url=str
                                                       after a join, and when asked: whether the network the device
                                                       is on reaches the internet, as NetworkManager has it: "full",
                                                       "portal" (it wants a confirmation in a browser first: url is
                                                       the page to open), "limited", "none" or "unknown"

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

**A reset forgets every saved Wi-Fi network**, locked or not: a reset is
asked for by whoever is at the screen, and its point is that nothing of
the last user is left. It hears "reset.done", which the reset says when
the erasing is done (boot/reset.py), and deletes every NetworkManager
profile whose type is Wi-Fi, the 5 GHz one and the 2.4 GHz one beside it.
A cable's profile is left. The forgetting is done on the Wi-Fi thread, after
whatever that thread was already doing, and "reset.done" does not return
until it is done, so the restart that follows finds the profiles already
gone. The log says how many were forgotten, and no name. After the restart
the puck is on no Wi-Fi, and the page asks as on a new device.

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

**A network that does not say its name** (it is not in the list) is joined
by the name typed, with nmcli's `hidden yes`; NetworkManager keeps it, and
joins it by itself from then on, as any other. In the list it has no name,
so the one the device is on is said with the name of its profile
(`"hidden": True`).

**An office network asks for a user name as well as a password** (WPA2/WPA3
Enterprise, 802.1X: "office" in the list). It is joined with a profile made
for it: PEAP with MSCHAPv2 inside, which is what most offices' user name and
password are. The server's certificate is not checked, because the puck has
no way to be given the office's own; so, as a phone does when it is told to
"not validate", a network that only looks like the office's could be given
the password. One that wants a certificate of the device's own (EAP-TLS), the
server's checked against a certificate or a domain, or a code from a token,
cannot be joined from the screen.

**A network may let the device on and then hold everything back until a page
is confirmed in a browser** (a hotel's, a café's: a "captive portal"). After
a join NetworkManager is asked to check (`nmcli networking connectivity
check`, which fetches its check address); "portal" is said with the page to
open ("wifi.online"), which is found by asking the check address without
following where it is sent (PORTAL_CHECK). The page is opened on the puck
itself: confirmed on a phone, it lets the phone through and not the puck.
Asked again ("wifi.check") once it was confirmed.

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
import urllib.error
import urllib.request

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
# How long NetworkManager may take over checking whether the internet is reached.
CHECK_S = 30
# What NetworkManager says of the internet, as nmcli writes it.
ONLINE_STATES = ("full", "portal", "limited", "none", "unknown")
# Asked over http, without following where it is sent: Ubuntu's own check, which NetworkManager on the boards
# asks too, answers 204 with nothing; a network that holds the device back sends it on to its page, or answers
# with the page itself.
PORTAL_CHECK = "http://connectivity-check.ubuntu.com/"
# An office network: what nmcli writes in SECURITY for one.
OFFICE = "802.1X"
# The name the list gives the network the device is on when that network does not say its name, until the
# name of its profile is put in its place (no network can be called this).
HIDDEN = "\0hidden"
# NetworkManager has no "prefer 5 GHz, else 2.4". A profile locked to 5 GHz (`802-11-wireless.band a`)
# will not join 2.4 at all. So when the scan hears the same name on 5 GHz, the join locks that profile
# to 5 GHz and leaves a second profile, of lower priority, locked to 2.4, for when 5 GHz is not there.
# The second profile's name is the network's with this after it. Forget deletes both.
FALLBACK = " (2.4 GHz)"
FIVE_GHZ = "a"
TWO_GHZ = "bg"
# Autoconnect tries the higher number first.
FIVE_PRIORITY = "10"


def networks_in(listed: str, hidden_on: str = "") -> list[dict]:
    """The networks in what `nmcli -t -f ACTIVE,SIGNAL,SECURITY,SSID device
    wifi list` wrote: one of each name, at the strength of its strongest
    access point. A name is the last field, so the colons in it are its own
    (nmcli writes them "\\:"). A network that hides its name is left out,
    but for the one the device is on, which is given `hidden_on`, the name
    of the profile it was joined by."""
    networks: dict[str, dict] = {}
    for line in listed.splitlines():
        fields = line.split(":", 3)
        if len(fields) < 4 or not fields[1].isdigit():
            continue
        name = re.sub(r"\\(.)", r"\1", fields[3])
        hidden = not name
        if hidden:
            if fields[0] != "yes" or not hidden_on:
                continue
            name = hidden_on
        heard = {"name": name, "signal": min(100, int(fields[1])), "locked": fields[2] not in ("", "--"),
                 "joined": fields[0] == "yes", "office": OFFICE in fields[2], "hidden": hidden}
        known = networks.setdefault(name, heard)
        known["signal"] = max(known["signal"], heard["signal"])
        known["joined"] = known["joined"] or heard["joined"]
        known["hidden"] = known["hidden"] and heard["hidden"]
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


def why_not(wrote: str, office: bool = False) -> str:
    """Why a network was not joined, from what nmcli wrote about it."""
    if "No network with SSID" in wrote:
        return "The network is no longer there."
    if any(words in wrote for words in WRONG_PASSWORD):
        return "The user name or password was not accepted." if office else "The password was not accepted."
    if any(words in wrote for words in TIMED_OUT):
        return "The network was slow to answer. Aura keeps trying it."
    if any(words in wrote for words in NO_ADDRESS):
        return "The network gave Aura no address. Aura keeps trying it."
    if office:
        return "It could not be joined with that user name and password."
    return "It could not be joined."


class _NotFollowed(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_ASK = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NotFollowed)


def portal_at(check: str = PORTAL_CHECK, within_s: float = 10) -> tuple[str, str]:
    """Whether the network lets the device through to the internet, asked of the check address over http:
    ("full", "") when it answers as itself; ("portal", the page to open) when the network answers in its
    place; ("none", "") when nothing answers."""
    try:
        answer = _ASK.open(urllib.request.Request(check, headers={"Cache-Control": "no-cache"}), timeout=within_s)
        answer.read(64 * 1024)
        status = answer.status
    except urllib.error.HTTPError as error:
        sent_to = error.headers.get("Location", "") if 300 <= error.code < 400 else ""
        return "portal", sent_to if re.fullmatch(r"https?://\S+", sent_to or "") else check
    except (OSError, ValueError):
        return "none", ""
    return ("full", "") if status == 204 else ("portal", check)


def bands_in(listed: str, name: str) -> set[str]:
    """Which bands `name` is heard on, from `nmcli -t -f FREQ,SSID device wifi list`.
    5 GHz is 4900 MHz up to 5900; 2.4 GHz is under 3000. Anything else is left out."""
    found = set()
    for line in listed.splitlines():
        freq, _, raw = line.partition(":")
        ssid = re.sub(r"\\(.)", r"\1", raw)
        digits = freq.split()[0] if freq else ""
        if ssid != name or not digits.isdigit():
            continue
        mhz = int(digits)
        if 4900 <= mhz < 5900:
            found.add(FIVE_GHZ)
        elif 0 < mhz < 3000:
            found.add(TWO_GHZ)
    return found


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
        bus.on("wifi.check", self._on_check)
        bus.on("lock.state", self._on_lock)
        bus.on("reset.done", self._on_reset)
        threading.Thread(target=self._work, daemon=True, name="wifi").start()

    def _on_look(self, **_kw) -> None:
        if not self._look_waits.is_set():
            self._look_waits.set()
            self._to_do.put(self._look)

    def _on_lock(self, locked: bool = False, **_kw) -> None:
        self._locked = bool(locked)

    def _on_reset(self, **_kw) -> None:
        """Forget every saved Wi-Fi profile. On the Wi-Fi thread, so a join already under way cannot put
        a profile back after this; waited for, because the reset restarts the board once "reset.done"
        has been heard, and a profile still there would be joined again."""
        done = threading.Event()

        def forget() -> None:
            try:
                self._forget_every_saved()
            finally:
                done.set()

        self._to_do.put(forget)
        done.wait()

    def _stays(self, asked: str, name: str = "") -> bool:
        """Whether the Wi-Fi stays as it is because she is locked, said in the log and, of a network, to the screen."""
        if not self._locked:
            return False
        print(f"[wifi] She is locked: the Wi-Fi is not {asked}")
        if name:
            bus.emit("wifi.refused", name=name, why=LOCKED)
        return True

    def _on_join(self, name: str = "", password: str = "", user: str = "", hidden: bool = False, **_kw) -> None:
        if name and not self._stays("put on another network", name):
            self._to_do.put(lambda: self._join(name, password, user, bool(hidden)))

    def _on_check(self, **_kw) -> None:
        self._to_do.put(lambda: self._online(self._devices()["profile"]))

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
        # Said before listening anew, which took 9.1 s on the Orin NX: the networks it knows, of which the one it
        # is on is always one, or that there is a cable, with none known. The setup goes on from either at once.
        devices = self._devices()
        if known or devices["cable"]:
            self._say(known or [], more=True, devices=devices)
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
        return networks_in(wrote, hidden_on=HIDDEN)

    def _devices(self) -> dict:
        shown, wrote = self._run("-t", "-f", "GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS",
                                 "device", "show", within_s=LIST_S)
        return devices_in(wrote if shown else "")

    def _say(self, networks: list[dict], on: bool = True, more: bool = False, devices: dict | None = None) -> None:
        devices = self._devices() if devices is None else devices
        # The hidden network the device is on has no name in the list: it is the one of its profile.
        networks = [{**network, "name": devices["profile"]} if network["name"] == HIDDEN else network
                    for network in networks if network["name"] != HIDDEN or devices["profile"]]
        bus.emit("wifi.networks", networks=networks, on=on, cable=devices["cable"], more=more,
                 address=devices["address"] if any(network["joined"] for network in networks) else "")

    def _join(self, name: str, password: str, user: str = "", hidden: bool = False) -> None:
        office = bool(user)
        if office or hidden:
            # Without the name: what is sent in a report has the names of networks struck out by these lines' shapes.
            kind = ("a hidden " if hidden else "an ") + ("office network" if office else "network")
            print(f"[wifi] Joining {kind}")
        if password or office:
            self._forget_profiles(name)      # there may be nothing to forget
        # A hidden network is not in the scan under its name, so its band is not known: joined as before.
        five = (not hidden) and FIVE_GHZ in self._bands(name)
        if five:
            print("[wifi] The network is heard on 5 GHz; that band is tried first")
        if office:
            made, wrote = self._run("connection", "add", "type", "wifi", "con-name", name, "ssid", name,
                                    "wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap",
                                    "802-1x.phase2-auth", "mschapv2", "802-1x.identity", user,
                                    "802-1x.password", password,
                                    *(["802-11-wireless.band", FIVE_GHZ,
                                       "connection.autoconnect-priority", FIVE_PRIORITY] if five else []),
                                    *(["802-11-wireless.hidden", "yes"] if hidden else []), within_s=LIST_S)
            joined, wrote = self._run("--wait", str(JOIN_S), "connection", "up", "id", name,
                                      within_s=JOIN_S + 10) if made else (False, wrote)
        elif five:
            joined, wrote = self._join_on(name, password, FIVE_GHZ)
        else:
            joined, wrote = self._run("--wait", str(JOIN_S), "device", "wifi", "connect", name,
                                      *(["password", password] if password else []),
                                      *(["hidden", "yes"] if hidden else []), within_s=JOIN_S + 10)
        if five and not joined and not keeps_profile(wrote):
            print("[wifi] 5 GHz did not join; 2.4 GHz is tried")
            self._forget_profiles(name)
            if office:
                made, wrote = self._run("connection", "add", "type", "wifi", "con-name", name, "ssid", name,
                                        "wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap",
                                        "802-1x.phase2-auth", "mschapv2", "802-1x.identity", user,
                                        "802-1x.password", password,
                                        "802-11-wireless.band", TWO_GHZ, within_s=LIST_S)
                joined, wrote = self._run("--wait", str(JOIN_S), "connection", "up", "id", name,
                                          within_s=JOIN_S + 10) if made else (False, wrote)
            else:
                joined, wrote = self._join_on(name, password, TWO_GHZ)
        if joined and not self._is_on(name):
            joined = False
            if not wrote.startswith("Error"):
                wrote = f"the Wi-Fi is not on it, and nmcli wrote: {wrote}"
        elif not joined and keeps_profile(wrote) and self._is_on(name):
            joined = True                   # NetworkManager finished as nmcli gave up
        if joined:
            if five:
                self._keep_the_fallback(name, password, user)
            print(f"[wifi] Joined {name}")
            bus.emit("wifi.joined", name=name)
        else:
            why = why_not(wrote, office)
            print(f"[wifi] Could not join {name}: " + (wrote.replace(password, "(the password)") if password else wrote))
            bus.emit("wifi.refused", name=name, why=why)
            if (password or office) and wrote.startswith("Error") and not keeps_profile(wrote):
                self._run("connection", "delete", "id", name, within_s=LIST_S)   # what nmcli kept of the join
        self._look()
        if joined:
            self._online(name)

    def _online(self, name: str) -> None:
        """Whether the network the device is on reaches the internet, said to the screen ("wifi.online")."""
        if not name:
            bus.emit("wifi.online", name="", state="none", url="")
            return
        checked, wrote = self._run("networking", "connectivity", "check", within_s=CHECK_S)
        state = wrote.strip() if checked and wrote.strip() in ONLINE_STATES else "unknown"
        url = ""
        if state in ("portal", "unknown"):
            found, url = portal_at()
            if state == "unknown":
                state = found
            elif found != "portal":
                url = PORTAL_CHECK     # NetworkManager saw the page and the check here did not: open the check address
        # Neither the name nor the page's address, which may name the place: a report sends this line.
        print(f"[wifi] The internet is {state}" + (", and the network has a page to confirm" if url else ""))
        bus.emit("wifi.online", name=name, state=state, url=url)

    def _is_on(self, name: str) -> bool:
        """Whether the Wi-Fi is on this network, as NetworkManager has it."""
        listed = self._networks(anew=False) or []
        if any(network["joined"] and network["name"] == name for network in listed):
            return True
        return any(network["joined"] and network["name"] == HIDDEN for network in listed) \
            and self._devices()["profile"] == name

    def _bands(self, name: str) -> set[str]:
        """The bands this name is heard on, from what NetworkManager already knows."""
        listed, wrote = self._run("-t", "-f", "FREQ,SSID", "device", "wifi", "list", "--rescan", "no",
                                  within_s=LIST_S)
        return bands_in(wrote, name) if listed else set()

    def _join_on(self, name: str, password: str, band: str) -> tuple[bool, str]:
        """Join `name` locked to one band. A profile of that name is made, then brought up."""
        priority = FIVE_PRIORITY if band == FIVE_GHZ else "0"
        made, wrote = self._run("connection", "add", "type", "wifi", "con-name", name, "ssid", name,
                                "802-11-wireless.band", band, "connection.autoconnect-priority", priority,
                                *(["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password] if password else []),
                                within_s=LIST_S)
        if not made:
            return False, wrote
        return self._run("--wait", str(JOIN_S), "connection", "up", "id", name, within_s=JOIN_S + 10)

    def _keep_the_fallback(self, name: str, password: str, user: str) -> None:
        """A second profile, locked to 2.4 GHz, so the network can still be joined when 5 GHz is gone."""
        other = name + FALLBACK
        self._run("connection", "delete", "id", other, within_s=LIST_S)
        if user:
            self._run("connection", "add", "type", "wifi", "con-name", other, "ssid", name,
                      "wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap",
                      "802-1x.phase2-auth", "mschapv2", "802-1x.identity", user,
                      "802-1x.password", password,
                      "802-11-wireless.band", TWO_GHZ, "connection.autoconnect-priority", "0",
                      within_s=LIST_S)
        else:
            self._run("connection", "add", "type", "wifi", "con-name", other, "ssid", name,
                      "802-11-wireless.band", TWO_GHZ, "connection.autoconnect-priority", "0",
                      *(["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password] if password else []),
                      within_s=LIST_S)

    def _forget_every_saved(self) -> None:
        """Delete every saved Wi-Fi profile. A cable's is left. The log says how many, and no name."""
        shown, wrote = self._run("-t", "-f", "UUID,TYPE", "connection", "show", within_s=LIST_S)
        if not shown:
            print("[wifi] A reset could not read the saved networks")
            return
        forgotten = failed = 0
        for line in wrote.splitlines():
            uuid, _, kind = line.partition(":")
            if kind != "802-11-wireless" or not uuid:
                continue
            deleted, _ = self._run("connection", "delete", "uuid", uuid, within_s=LIST_S)
            if deleted:
                forgotten += 1
            else:
                failed += 1
        print(f"[wifi] A reset forgot {forgotten} saved networks")
        if failed:
            print(f"[wifi] A reset could not forget {failed} saved networks")

    def _forget_profiles(self, name: str) -> None:
        self._run("connection", "delete", "id", name, within_s=LIST_S)
        self._run("connection", "delete", "id", name + FALLBACK, within_s=LIST_S)

    def _forget(self, name: str) -> None:
        """Delete what NetworkManager keeps for the network the Wi-Fi is on."""
        profile = self._devices()["profile"]
        forgot, wrote = self._run("connection", "delete", "id", profile, within_s=LIST_S) if profile else (
            False, "the Wi-Fi is on no network")
        # The 2.4 GHz profile kept beside a 5 GHz one, if it is there. Its name is the network's.
        if profile:
            base = profile[:-len(FALLBACK)] if profile.endswith(FALLBACK) else profile
            self._run("connection", "delete", "id", base + FALLBACK, within_s=LIST_S)
            if base != profile:
                self._run("connection", "delete", "id", base, within_s=LIST_S)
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
