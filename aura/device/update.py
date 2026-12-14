"""An update the puck fetches itself: one signed pack, checked, then the previous tree kept.

A small file, the manifest, says the commit of a pack, when it was made, its
size, its checksum and its address. Beside it is its signature. The address
of the manifest is one line in data/update_url, and it has to be https.

**Only a manifest signed with our key is believed.** The key that signs
stays on the machine that makes packs (ops/pack_update.sh); the half that
checks is update_key.pub, beside this file. The checksum is in the signed
manifest, so a pack that matches it is the pack that was signed for. Without
the signature, whoever answers at the address would decide what code the
puck runs. A puck with no update_key.pub takes no pack at all.

**A pack is offered when it was made after what runs was put here**, by a
pack or by ops/deploy.sh (the stamp says when), and is another commit. So an
old manifest, signed once and served again, is not taken for an update.
Both times were written by the machine that made them. The puck's own clock,
which is wrong after a power cut, is not asked.

When Settings opens, the manifest is read. A tap downloads the pack beside
the tree, checks its size and checksum, and swaps. .env, data/ and models/
stay with whichever tree is running. The boot puts the previous tree back if
this one does not finish starting (boot/rollback_update.sh).

    listens: "update.look"             settings opened: is there a newer pack
             "update.apply"            the user tapped Update
    emits:   "update.status"  state    where the update stands, for the screen:
                 "off"           this puck has no address to look at
                 "looking"
                 "current"       it looked, and nothing newer is published
                 "ready"         commit, size: a newer pack is there
                 "unreachable"   the manifest could not be fetched
                 "refused"       why: what is there is not taken (not signed by us, say)
                 "downloading"   done, of: bytes of the pack so far
                 "installing"
                 "restarting"
                 "failed"        why: a tap did not end with the pack in place
             "update.ready"  commit    the commit of a pack that is ready, or "" (as before)
             "update.failed"           a tap did not end with the pack in place (as before)

The puck does not run git, and the token is not in the pack.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from core.bus import bus
from core.config import DATA_DIR, WORKSPACE_ROOT

URL_FILE = DATA_DIR / "update_url"
PUBLIC_KEY = Path(__file__).with_name("update_key.pub")     # what a manifest's signature is checked with
SIGNATURE_SUFFIX = ".sig"       # the signature is at the manifest's address with this after it
PENDING = ".update_pending"     # this tree came by a pack and has not finished a start yet
TRIED = ".update_tried"         # it was started once: started again with this still there, it failed
# What a pack does not carry, and what has to move with the tree that runs.
KEPT = (".env", "data", "models")

MANIFEST_MAX_BYTES = 64 * 1024
SIGNATURE_MAX_BYTES = 1024
PACK_MAX_BYTES = 1024 ** 3
FETCH_TIMEOUT_S = 60


class Off(Exception):
    """This puck has no address to look for an update at."""


class Unreachable(Exception):
    """What is published could not be fetched."""


class Refused(Exception):
    """What is published is not taken. The words say why, for the log and the screen."""


@dataclass(frozen=True)
class Offer:
    """What a manifest says of the pack it is for."""
    commit: str
    made: int       # when the pack was made, in seconds, by the clock of the machine that made it
    sha256: str
    size: int
    url: str


def url_in(path: Path) -> str:
    """The address of the manifest, one line in `path`, or "" when it is missing or is not https."""
    try:
        line = path.read_text().strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return ""
    return line if line.startswith("https://") else ""


def commit_of(stamp: str) -> str:
    """The commit recorded in a deploy stamp, or "" when the line is not there."""
    return _line_of(stamp, "commit")


def since_of(stamp: str) -> int:
    """When what runs was put here, in seconds: when its pack was made, or when
    ops/deploy.sh copied it. 0 when the stamp says neither."""
    made = _line_of(stamp, "made")
    if made.isdigit():
        return int(made)
    try:
        copied = datetime.strptime(_line_of(stamp, "deployed_at"), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return 0
    return int(copied.replace(tzinfo=timezone.utc).timestamp())


def _line_of(stamp: str, name: str) -> str:
    for line in stamp.splitlines():
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip()
    return ""


def is_newer(running: str, since: int, offered: str, made: int) -> bool:
    """A pack is worth offering when it is another commit than the one running
    and was made after that one was put here."""
    return bool(offered) and offered != running and made > since


def signed(manifest: bytes, signature: bytes, key: Path = PUBLIC_KEY) -> bool:
    """Whether `signature` is ours over exactly these bytes. With no key in
    the tree, or no openssl program, nothing is."""
    if not signature or not key.is_file():
        return False
    with tempfile.TemporaryDirectory(prefix="aura-update-") as folder:
        said, mark = Path(folder) / "manifest.json", Path(folder) / "manifest.json.sig"
        said.write_bytes(manifest)
        mark.write_bytes(signature)
        try:
            checked = subprocess.run(
                ["openssl", "dgst", "-sha256", "-verify", str(key), "-signature", str(mark), str(said)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return False
    return checked.returncode == 0


def offer_in(manifest: bytes) -> Offer:
    """What a manifest offers. Raises Refused when something in it is missing
    or is not what it has to be."""
    try:
        said = json.loads(manifest)
        offer = Offer(commit=str(said["commit"]), made=int(said["made"]), sha256=str(said["sha256"]),
                      size=int(said["size"]), url=str(said["url"]))
    except (ValueError, KeyError, TypeError):
        raise Refused("the update file cannot be read") from None
    if not re.fullmatch(r"[0-9a-f]{40}", offer.commit) or not re.fullmatch(r"[0-9a-f]{64}", offer.sha256):
        raise Refused("the update file names no commit or no checksum")
    if offer.made <= 0 or not 0 < offer.size <= PACK_MAX_BYTES:
        raise Refused("the update file gives no time or no size a pack can have")
    if not offer.url.startswith("https://"):
        raise Refused("the pack's address is not https")
    return offer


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
        if not parts and member.isdir():
            continue                    # the folder itself, which tar writes as "."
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


def install(pack: Path, root: Path, checksum: str, commit: str = "", made: int = 0) -> None:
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
        (nxt / ".deploy_stamp").write_text(f"commit: {commit}\nmade: {made}\nput_here_by: a pack the device fetched\n")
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

    def __init__(self, root: Path = WORKSPACE_ROOT, url_file: Path = URL_FILE,
                 fetch: Callable[[str, int], bytes] | None = None,
                 download: Callable[[str, Path, int, Callable[[int], None]], None] | None = None,
                 restart: Callable[[], None] | None = None, key: Path = PUBLIC_KEY) -> None:
        self._root = root
        self._url_file = url_file
        self._fetch = fetch or _fetch
        self._download = download or _download
        self._restart = restart or _restart
        self._key = key
        self._busy = threading.Lock()       # held while a pack is put in place
        bus.on("update.look", self._on_look)
        bus.on("update.apply", self._on_apply)

    def close(self) -> None:
        bus.off("update.look", self._on_look)
        bus.off("update.apply", self._on_apply)

    def start(self) -> None:
        self._on_look()

    def _on_look(self, **_kw) -> None:
        threading.Thread(target=self._look, daemon=True, name="update").start()

    def _offered(self) -> Offer:
        """The pack that is published, as its signed manifest says."""
        url = url_in(self._url_file)
        if not url:
            raise Off()
        try:
            manifest = self._fetch(url, MANIFEST_MAX_BYTES)
            signature = self._fetch(url + SIGNATURE_SUFFIX, SIGNATURE_MAX_BYTES)
        except (OSError, http.client.HTTPException) as error:
            raise Unreachable(str(error)) from None
        # The bytes that were checked are the bytes that are read.
        if not signed(manifest, signature, self._key):
            raise Refused("the update file is not signed by us")
        return offer_in(manifest)

    def _running(self) -> tuple[str, int]:
        """The commit that runs, and when it was put here."""
        try:
            stamp = (self._root / ".deploy_stamp").read_text()
        except OSError:
            return "", 0
        return commit_of(stamp), since_of(stamp)

    def _look(self) -> None:
        if self._busy.locked():
            return                          # a pack is being put in place: the screen is told of that
        try:
            if url_in(self._url_file):
                _say("looking")
            offer = self._offered()
        except Off:
            self._nothing("off")
            return
        except Unreachable as why:
            print(f"[update] The update file could not be fetched: {why}")
            self._nothing("unreachable")
            return
        except Refused as why:
            print(f"[update] What is published is not taken: {why}")
            self._nothing("refused", why=str(why))
            return
        if is_newer(*self._running(), offer.commit, offer.made):
            print(f"[update] A pack is ready ({offer.commit[:8]})")
            _say("ready", commit=offer.commit, size=offer.size)
            bus.emit("update.ready", commit=offer.commit)
        else:
            self._nothing("current")

    @staticmethod
    def _nothing(state: str, **more) -> None:
        """Nothing is offered, and why."""
        _say(state, **more)
        bus.emit("update.ready", commit="")

    def _on_apply(self, **_kw) -> None:
        threading.Thread(target=self._apply, daemon=True, name="update-apply").start()

    def _apply(self) -> None:
        if not self._busy.acquire(blocking=False):
            return                          # a second tap, while the first is being done
        try:
            why = self._put_in_place()
        finally:
            self._busy.release()
        if why:
            print(f"[update] The pack was not put in place: {why}")
            _say("failed", why=why)
            bus.emit("update.failed")
            return
        print("[update] The pack is in place — restarting")
        _say("restarting")
        self._restart()

    def _put_in_place(self) -> str:
        """Fetch the pack that is published and swap it in. "" when it is in
        place; otherwise why it is not, and the tree is as it was."""
        dest = self._root.parent / f"{self._root.name}.pack"
        try:
            # Read anew, and checked anew: what was looked at when Settings opened may be gone.
            offer = self._offered()
            if not is_newer(*self._running(), offer.commit, offer.made):
                return "what is published is not newer than what runs"
            shown = -1

            def told(done: int) -> None:
                nonlocal shown
                if done * 100 // offer.size != shown:
                    shown = done * 100 // offer.size
                    _say("downloading", done=done, of=offer.size)

            told(0)
            self._download(offer.url, dest, offer.size, told)
            if dest.stat().st_size != offer.size:
                return "the pack is not the size the update file says"
            _say("installing")
            install(dest, self._root, offer.sha256, commit=offer.commit, made=offer.made)
        except Off:
            return "this device has no address to look for an update at"
        except Unreachable as why:
            return f"the update file could not be fetched ({why})"
        except Refused as why:
            return str(why)
        except (ValueError, tarfile.TarError) as why:
            return str(why)
        except (OSError, http.client.HTTPException) as why:
            return f"the pack could not be fetched or put in place ({why})"
        finally:
            try:
                dest.unlink()
            except OSError:
                pass
        return ""


def _say(state: str, **more) -> None:
    bus.emit("update.status", state=state, **more)


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """An address that sends on to one that is not https is not followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.HTTPError(newurl, code, "sent on to an address that is not https", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# No proxy is taken from the environment: where a pack comes from is one line in data/update_url.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HttpsOnly)


def _open(url: str):
    if not url.startswith("https://"):
        raise Refused("the address is not https")
    return _OPENER.open(url, timeout=FETCH_TIMEOUT_S)


def _fetch(url: str, limit: int) -> bytes:
    """What is at an https address, `limit` bytes of it at the most."""
    with _open(url) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise Refused("what is at the address is larger than such a file is")
    return body


def _download(url: str, dest: Path, limit: int, told: Callable[[int], None]) -> None:
    """Write what is at an https address to `dest`, `limit` bytes at the
    most, and say how many are there after each piece."""
    done = 0
    with _open(url) as response, dest.open("wb") as out:
        for block in iter(lambda: response.read(1024 * 1024), b""):
            done += len(block)
            if done > limit:
                raise Refused("the pack is larger than the update file says")
            out.write(block)
            told(done)


def _restart() -> None:
    """End the app, as systemd does when it stops the unit. The unit starts
    it again ten seconds later (Restart=always in aura4.service), from the
    tree that is in place by then. The app's account has no sudo rule for
    `systemctl restart`, and needs none for this."""
    os.kill(os.getpid(), signal.SIGTERM)
