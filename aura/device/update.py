"""An update the puck fetches itself: one pack, checked, then the previous tree kept.

A small file says the commit and the checksum of the pack. The address of
that file is one line in data/update_url. When Settings opens, the commit is
compared with .deploy_stamp. A newer one is offered. A tap downloads the
pack beside the tree, checks the checksum, and swaps. .env, data/ and
models/ stay with whichever tree is running. The boot puts the previous
tree back if this one does not finish starting (boot/rollback_update.sh).

    listens: "update.look"             settings opened: is there a newer pack
             "update.apply"            the user tapped Update
    emits:   "update.ready"  commit    a newer pack is there
             "update.failed"           it could not be fetched or did not match

The puck does not run git, and the token is not in the pack.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import tarfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from core.bus import bus
from core.config import DATA_DIR, WORKSPACE_ROOT

URL_FILE = DATA_DIR / "update_url"
STAMP = WORKSPACE_ROOT / ".deploy_stamp"
PENDING = ".update_pending"
TRIED = ".update_tried"
# What a pack does not carry, and what has to move with the tree that runs.
KEPT = (".env", "data", "models")


def url_in(path: Path) -> str:
    """The address of the update file, one line in `path`, or "" when it is missing."""
    try:
        line = path.read_text().strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return ""
    if line.startswith("https://") or line.startswith("http://"):
        return line
    return ""


def commit_of(stamp: str) -> str:
    """The commit recorded in a deploy stamp, or "" when the line is not there."""
    for line in stamp.splitlines():
        if line.startswith("commit:"):
            return line.split(":", 1)[1].strip()
    return ""


def is_newer(running: str, offered: str) -> bool:
    """A pack is worth offering when its commit is there and is not the one running."""
    return bool(offered) and offered != running


def digest_of(path: Path) -> str:
    """The SHA-256 of a file, in hex."""
    total = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            total.update(block)
    return total.hexdigest()


def _safe_members(pack: tarfile.TarFile):
    """The files in `pack`. A name that would write outside the tree is refused."""
    for member in pack.getmembers():
        parts = Path(member.name).parts
        if member.issym() or member.islnk() or not parts or ".." in parts or Path(member.name).is_absolute():
            raise ValueError("the pack has a path that is not kept")
        if member.isfile() or member.isdir():
            yield member


def take_kept(leaving: Path, staying: Path) -> None:
    """Move .env, data and models from `leaving` onto `staying` when staying has none."""
    for name in KEPT:
        source, dest = leaving / name, staying / name
        if source.exists() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(dest))


def install(pack: Path, root: Path, checksum: str, commit: str = "") -> None:
    """Put the pack in `root`'s place. `root` is renamed beside it, so it can be put back.
    Raises when the checksum does not match: `root` is left as it was."""
    if digest_of(pack) != checksum:
        raise ValueError("the pack does not match")
    parent = root.parent
    nxt = parent / f"{root.name}.next"
    previous = parent / f"{root.name}.previous"
    if nxt.exists():
        shutil.rmtree(nxt)
    nxt.mkdir(parents=True)
    with tarfile.open(pack) as archive:
        archive.extractall(nxt, members=_safe_members(archive))
    (nxt / PENDING).write_text(checksum + "\n")
    if commit:
        (nxt / ".deploy_stamp").write_text(f"commit: {commit}\n")
    if previous.exists():
        shutil.rmtree(previous)
    root.rename(previous)
    take_kept(previous, nxt)
    try:
        nxt.rename(root)
    except OSError:
        take_kept(nxt, previous)
        previous.rename(root)
        raise


def mark_booted(root: Path) -> bool:
    """The tree finished starting. The boot will not put the previous one
    back. True when this was the first start from a new pack."""
    was_new = (root / PENDING).exists()
    for name in (PENDING, TRIED):
        try:
            (root / name).unlink()
        except OSError:
            pass
    return was_new


class Updater:
    """Looks for a pack when Settings opens, and puts it in place when the user taps."""

    def __init__(self, root: Path = WORKSPACE_ROOT, url_file: Path = URL_FILE, fetch=None, restart=None) -> None:
        self._root = root
        self._url_file = url_file
        self._fetch = fetch or _fetch
        self._restart = restart or _restart
        self._lock = threading.Lock()
        bus.on("update.look", self._on_look)
        bus.on("update.apply", self._on_apply)

    def close(self) -> None:
        bus.off("update.look", self._on_look)
        bus.off("update.apply", self._on_apply)

    def start(self) -> None:
        self._on_look()

    def _on_look(self, **_kw) -> None:
        threading.Thread(target=self._look, daemon=True, name="update").start()

    def _look(self) -> None:
        url = url_in(self._url_file)
        if not url:
            return
        try:
            offered = json.loads(self._fetch(url))
            commit = str(offered["commit"])
        except (OSError, urllib.error.URLError, ValueError, KeyError, TypeError):
            print("[update] The update file could not be read")
            return
        running = ""
        try:
            running = commit_of((self._root / ".deploy_stamp").read_text())
        except OSError:
            pass
        if is_newer(running, commit):
            print(f"[update] A pack is ready ({commit[:8]})")
            bus.emit("update.ready", commit=commit)
        else:
            bus.emit("update.ready", commit="")

    def _on_apply(self, **_kw) -> None:
        threading.Thread(target=self._apply, daemon=True, name="update-apply").start()

    def _apply(self) -> None:
        with self._lock:
            url = url_in(self._url_file)
            try:
                offered = json.loads(self._fetch(url))
                pack_url, checksum = str(offered["url"]), str(offered["sha256"])
                dest = self._root.parent / f"{self._root.name}.pack"
                dest.write_bytes(self._fetch(pack_url, raw=True))
                install(dest, self._root, checksum, commit=str(offered["commit"]))
            except (OSError, urllib.error.URLError, ValueError, KeyError, tarfile.TarError, TypeError):
                print("[update] The pack was not put in place")
                bus.emit("update.failed")
                return
            print("[update] The pack is in place — restarting")
            self._restart()


def _fetch(url: str, raw: bool = False):
    with urllib.request.urlopen(url, timeout=60) as response:
        body = response.read()
    return body if raw else body.decode()


def _restart() -> None:
    """End the app, as systemd does when it stops the unit. The unit starts
    it again ten seconds later (Restart=always in aura4.service), from the
    tree that is in place by then. The app's account has no sudo rule for
    `systemctl restart`, and needs none for this."""
    os.kill(os.getpid(), signal.SIGTERM)
