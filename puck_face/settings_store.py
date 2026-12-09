#!/usr/bin/env python3
"""
settings_store — the settings pages' disk and shell, kept OFF the frame loop.

Two halves, both owned by dj_face's settings mode:

    SettingsStore   the owner's choices — contact info, alert toggles, the
                    time-zone confirmation — at
                    /home/ledger/aura_face/settings.json. NOT /tmp: this
                    must survive a reboot, and the dj_face unit already
                    writes logs into that directory so it is known
                    writable for user ledger. Writes are atomic
                    (part+rename), and a save that fails SAYS so: it
                    returns False and keeps the error string, so the page
                    that asked can show red instead of a state the disk
                    does not hold (PRINCIPLES §1 — visible failure over
                    silent success).

    SettingsBackend every fact that needs a subprocess — nmcli, amixer,
                    systemctl, timedatectl — gathered on a background
                    thread and published as a snapshot dict that is
                    REPLACED wholesale, never mutated, so the render loop
                    reads it without locks and without ever blocking.
                    dj_face's frame-loop rule stands: no subprocess in the
                    draw path, ever.

Permissions were verified live on the puck (2026-08-02, user ledger, group
nm-authed): `nmcli general permissions` grants network-control, wifi.scan
and settings.modify.system, and `nmcli dev wifi rescan` returns rc=0 — no
sudo anywhere in this file.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

#: Overridable so the module can be exercised on the RTX dev box, where
#: /home/ledger does not exist and every save honestly fails.
SETTINGS_PATH = Path(os.environ.get("AURA_SETTINGS_PATH",
                                    "/home/ledger/aura_face/settings.json"))

DEFAULTS = {
    "contact": {"phone": "", "email": ""},
    "alerts": {"text": True, "call": False, "email": True},
    "timezone_confirmed": None,
}


def _merge(base: dict, over: dict) -> dict:
    """Defaults under, file over — a settings.json from an older schema
    keeps working, and new keys appear with their defaults."""
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class SettingsStore:
    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = Path(path)
        self.error: str | None = None
        self.data: dict = json.loads(json.dumps(DEFAULTS))
        try:
            raw = self.path.read_text()
        except FileNotFoundError:
            # First open anywhere: the defaults become the file NOW, so
            # the voice side (phase 2) never has to guess whether it
            # exists.
            self.save()
            return
        except Exception as e:
            self.error = f"read failed: {e}"
            print(f"settings_store: {self.error}", flush=True)
            return
        try:
            loaded = json.loads(raw)
            if not isinstance(loaded, dict):
                raise ValueError("not a json object")
            self.data = _merge(DEFAULTS, loaded)
        except Exception as e:
            # Corrupt file: keep the evidence, then start clean. Silently
            # overwriting it would destroy the one artifact that shows how
            # it broke (PRINCIPLES §12 — record the failure).
            bad = self.path.with_suffix(f".bad-{int(time.time())}")
            try:
                self.path.replace(bad)
                print(f"settings_store: corrupt json ({e}) — kept at {bad}",
                      flush=True)
            except Exception:
                print(f"settings_store: corrupt json ({e}), "
                      "could not preserve the old file", flush=True)
            self.save()

    def save(self) -> bool:
        """Atomic write. False (with self.error set) on any failure — the
        caller shows that on the glass rather than pretending."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".part")
            tmp.write_text(json.dumps(self.data, indent=2) + "\n")
            tmp.replace(self.path)
            self.error = None
            return True
        except Exception as e:
            self.error = f"save failed: {e}"
            print(f"settings_store: {self.error}", flush=True)
            return False


# ---------------------------------------------------------------------------
# Fact gathering
# ---------------------------------------------------------------------------

def _split(line: str) -> list[str]:
    """nmcli -t fields: ':'-separated, with ':' and '\\' inside values
    escaped by a backslash (an SSID may legally contain either)."""
    out: list[str] = []
    cur: list[str] = []
    esc = False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def _sh(args: list[str], timeout: float = 10.0, env=None):
    return subprocess.run(args, capture_output=True, text=True,
                          timeout=timeout, env=env)


#: systemctl --user needs the runtime dir; same trick as dj_face's _PW_ENV.
_USER_ENV = {**os.environ, "XDG_RUNTIME_DIR": "/run/user/1000"}


class SettingsBackend:
    """Runs only while the settings book is open; open() starts the
    gatherer, close() lets it park. A wifi connect keeps running to its
    honest conclusion even if the book closes mid-attempt — the result is
    published either way and shown on the next open."""

    REFRESH_S = 10.0

    def __init__(self, store: SettingsStore) -> None:
        self.store = store
        self._wake = threading.Event()
        self._active = False
        self._thread: threading.Thread | None = None
        self._rescan = False
        self._tz: str | None = None
        #: The snapshot. Replaced wholesale by _publish, never mutated in
        #: place — the render thread may hold last frame's reference.
        self.facts: dict = {"at": 0.0, "connect": {"state": "idle"}}

    # -- render-thread API --------------------------------------------------

    def snapshot(self) -> dict:
        return self.facts

    def open(self) -> None:
        self._active = True
        if not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._run, daemon=True,
                                            name="settings-facts")
            self._thread.start()
        else:
            self._wake.set()

    def close(self) -> None:
        self._active = False
        self._wake.set()

    def request_rescan(self) -> None:
        self._rescan = True
        self._publish(scanning=True)
        self._wake.set()

    def connect(self, ssid: str, known: bool = False, password: str = None) -> None:
        if self.facts.get("connect", {}).get("state") == "working":
            print("settings_store: connect already in flight — ignored",
                  flush=True)
            return
        self._publish(connect={"state": "working", "ssid": ssid,
                               "detail": "", "at": time.time()})
        threading.Thread(target=self._connect_worker, args=(ssid, known, password),
                         daemon=True, name="wifi-connect").start()

    # -- workers -------------------------------------------------------------

    def _publish(self, **kv) -> None:
        self.facts = {**self.facts, **kv}

    def _connect_worker(self, ssid: str, known: bool, password: str = None) -> None:
        # `connection up` for a saved profile, `dev wifi connect` for a
        # fresh open network: `dev wifi connect` on an already-known ssid
        # mints duplicate profiles ("JPandLuna 1") on some nmcli builds.
        # With a typed password (owner joined a secured net on the keyboard),
        # forget any stale profile first so a rotated/new secret actually applies.
        if password:
            _sh(["nmcli", "connection", "delete", ssid], timeout=15.0)
            args = ["nmcli", "dev", "wifi", "connect", ssid, "password", password]
        elif known:
            args = ["nmcli", "connection", "up", "id", ssid]
        else:
            args = ["nmcli", "dev", "wifi", "connect", ssid]
        try:
            p = _sh(args, timeout=45.0)
            ok = p.returncode == 0
            detail = ""
            if not ok:
                msg = (p.stderr or p.stdout).strip()
                detail = (msg.splitlines()[-1][:64] if msg
                          else f"rc={p.returncode}")
        except subprocess.TimeoutExpired:
            ok, detail = False, "timed out after 45s"
        except Exception as e:
            ok, detail = False, repr(e)[:64]
        self._publish(connect={"state": "ok" if ok else "fail", "ssid": ssid,
                               "detail": detail, "at": time.time()})
        print(f"settings_store: connect {ssid!r} -> "
              f"{'ok' if ok else 'FAIL: ' + detail}", flush=True)
        self._wake.set()      # re-gather soon so the header shows the truth

    def _run(self) -> None:
        while self._active:
            rescan, self._rescan = self._rescan, False
            try:
                self._refresh(rescan)
            except Exception as e:
                # The thread must outlive any one bad gather.
                print(f"settings_store: refresh failed {e!r}", flush=True)
            self._wake.wait(self.REFRESH_S)
            self._wake.clear()

    def _refresh(self, rescan: bool) -> None:
        f: dict = {}
        wifi_dev = None
        try:
            for ln in _sh(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE",
                           "dev"]).stdout.splitlines():
                p = _split(ln)
                if len(p) >= 2 and p[1] == "wifi":
                    wifi_dev = p[0]
                    break
        except Exception:
            pass
        f["wifi_dev"] = wifi_dev

        active_name = None
        try:
            for ln in _sh(["nmcli", "-t", "-f", "NAME,DEVICE", "connection",
                           "show", "--active"]).stdout.splitlines():
                p = _split(ln)
                if len(p) >= 2 and wifi_dev and p[1] == wifi_dev:
                    active_name = p[0]
        except Exception:
            pass

        ip = None
        if wifi_dev:
            try:
                for ln in _sh(["nmcli", "-t", "-f", "IP4.ADDRESS", "dev",
                               "show", wifi_dev]).stdout.splitlines():
                    p = _split(ln)
                    if len(p) >= 2 and p[1]:
                        ip = p[1].split("/")[0]
                        break
            except Exception:
                pass

        known: set[str] = set()
        try:
            for ln in _sh(["nmcli", "-t", "-f", "NAME,TYPE", "connection",
                           "show"]).stdout.splitlines():
                p = _split(ln)
                if len(p) >= 2 and p[1] == "802-11-wireless":
                    known.add(p[0])
        except Exception:
            pass

        nets: dict[str, dict] = {}
        cur_ssid = cur_sig = None
        try:
            args = ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY",
                    "dev", "wifi", "list"]
            if rescan:
                args += ["--rescan", "yes"]     # a real scan, 5-10s — which
                                                # is exactly why we are on a
                                                # thread and not in a frame
            for ln in _sh(args, timeout=25.0).stdout.splitlines():
                p = _split(ln)
                if len(p) < 4 or not p[1]:
                    continue                    # hidden ssid — nothing to tap
                try:
                    sig = int(p[2])
                except ValueError:
                    sig = 0
                sec = p[3].strip()
                row = {"ssid": p[1], "signal": sig,
                       "sec": "" if sec in ("", "--") else sec,
                       "known": p[1] in known,
                       "in_use": p[0].strip() == "*"}
                e = nets.get(p[1])
                if e is None:
                    nets[p[1]] = row
                else:                           # same ssid on two bands
                    e["in_use"] = e["in_use"] or row["in_use"]
                    if row["signal"] > e["signal"]:
                        e["signal"], e["sec"] = row["signal"], row["sec"]
            for e in nets.values():
                if e["in_use"]:
                    cur_ssid, cur_sig = e["ssid"], e["signal"]
        except Exception as e:
            print(f"settings_store: wifi list failed {e!r}", flush=True)
        f["networks"] = sorted(nets.values(),
                               key=lambda n: (not n["in_use"], -n["signal"]))
        f["ssid"] = cur_ssid or active_name
        f["signal"] = cur_sig
        f["ip"] = ip

        # -- diagnostics -----------------------------------------------------
        try:
            secs = int(float(Path("/proc/uptime").read_text().split()[0]))
            days, rem = divmod(secs, 86400)
            h, m = rem // 3600, rem % 3600 // 60
            f["uptime"] = f"{days}d {h}h {m:02d}m" if days else f"{h}h {m:02d}m"
        except Exception:
            f["uptime"] = None
        try:
            out = _sh(["amixer", "-c", "0", "sget", "PCM"], timeout=4.0).stdout
            mm = re.search(r"\[(\d+)%\]", out)
            f["volume"] = int(mm.group(1)) if mm else None
        except Exception:
            f["volume"] = None
        try:
            p = _sh(["systemctl", "--user", "is-active", "pipewire"],
                    timeout=4.0, env=_USER_ENV)
            f["pipewire"] = p.stdout.strip() or p.stderr.strip() or "unknown"
        except Exception:
            f["pipewire"] = "unknown"

        if self._tz is None:
            self._tz = self._read_tz()
        f["tz"] = self._tz
        f["scanning"] = False
        f["at"] = time.time()
        self._publish(**f)

    @staticmethod
    def _read_tz() -> str | None:
        try:
            tz = Path("/etc/timezone").read_text().strip()
            if tz:
                return tz
        except Exception:
            pass
        try:
            tz = _sh(["timedatectl", "show", "-p", "Timezone", "--value"],
                     timeout=4.0).stdout.strip()
            if tz:
                return tz
        except Exception:
            pass
        return None
