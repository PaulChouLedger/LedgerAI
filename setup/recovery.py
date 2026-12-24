"""Restore a puck from the latest signed pack, without the app.

The app's own updater lives in the tree. A pack that breaks that tree, or a
tree that never starts, cannot be asked to look or to install. This file is
copied out of the tree by the install, to /usr/local/lib/aura/, root's, and
the restore page runs that copy.

It reads the same signed manifest a tap reads, from every https line in
data/update_url and from any backup addresses in data/update_url.backup.
The first address that gives a manifest signed with the puck's own key is
the one used. A restore takes that pack even when it is the commit already
named in the stamp: the tree that is there may be broken.

The pack is checked, unpacked and put in place as a tap puts one in place.
data/, .env and models/ stay. The next start of the app's unit runs apply
from the pack that was kept, as after a tap.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MANIFEST_MAX_BYTES = 64 * 1024
SIGNATURE_MAX_BYTES = 1024
PACK_MAX_BYTES = 1024 ** 3
FETCH_TIMEOUT_S = 60
FETCH_TRIES = 4
FETCH_PAUSE_S = 2
KEPT = (".env", "data", "models")
PENDING = ".update_pending"

HERE = Path(__file__).resolve().parent
DEFAULT_KEY = Path("/usr/local/lib/aura/update_key.pub")
# Kept outside the tree, so a restore still has an address when data/ is gone.
DEFAULT_URL_FILE = Path("/usr/local/lib/aura/update_url")
# The release channel the install writes when a puck has no address of its own.
DEFAULT_URL = "https://github.com/PaulChouLedger/LedgerAI/releases/download/aura-release/manifest.json"


class Refused(Exception):
    """What is published is not taken."""


class Unreachable(Exception):
    """The address could not be read."""


@dataclass(frozen=True)
class Offer:
    commit: str
    made: int
    sha256: str
    size: int
    url: str
    manifest: bytes
    signature: bytes


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.HTTPError(newurl, code, "sent on to an address that is not https", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HttpsOnly)


def key_file() -> Path:
    named = os.environ.get("AURA_RECOVERY_KEY")
    if named:
        return Path(named)
    beside = HERE / "update_key.pub"
    if beside.is_file():
        return beside
    return DEFAULT_KEY


def urls_in(root: Path) -> list[str]:
    """Every https address a restore may look at, in order, each once."""
    found: list[str] = []
    outside = Path(os.environ.get("AURA_RECOVERY_URL_FILE", str(DEFAULT_URL_FILE)))
    for path in (root / "data" / "update_url", root / "data" / "update_url.backup", outside):
        try:
            lines = path.read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            url = line.strip()
            if url.startswith("https://") and url not in found:
                found.append(url)
    extra = os.environ.get("AURA_RECOVERY_URLS", "")
    for url in extra.split():
        if url.startswith("https://") and url not in found:
            found.append(url)
    if DEFAULT_URL not in found:
        found.append(DEFAULT_URL)
    return found


def signed(manifest: bytes, signature: bytes, key: Path) -> bool:
    if not signature or not key.is_file():
        return False
    with tempfile.TemporaryDirectory(prefix="aura-recovery-") as folder:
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


def offer_in(manifest: bytes, signature: bytes) -> Offer:
    try:
        said = json.loads(manifest)
        offer = Offer(commit=str(said["commit"]), made=int(said["made"]), sha256=str(said["sha256"]),
                      size=int(said["size"]), url=str(said["url"]), manifest=manifest, signature=signature)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise Refused("the update file cannot be read") from None
    if not re.fullmatch(r"[0-9a-f]{40}", offer.commit) or not re.fullmatch(r"[0-9a-f]{64}", offer.sha256):
        raise Refused("the update file names no commit or no checksum")
    if offer.made <= 0 or not 0 < offer.size <= PACK_MAX_BYTES:
        raise Refused("the update file gives no time or no size a pack can have")
    if not offer.url.startswith("https://"):
        raise Refused("the pack's address is not https")
    return offer


def _open(url: str, start: int = 0):
    if not url.startswith("https://"):
        raise Refused("the address is not https")
    try:
        if start:
            asked = urllib.request.Request(url, headers={"Range": f"bytes={start}-"})
            return _OPENER.open(asked, timeout=FETCH_TIMEOUT_S)
        return _OPENER.open(url, timeout=FETCH_TIMEOUT_S)
    except (urllib.error.URLError, TimeoutError, ssl.SSLError, http.client.HTTPException, OSError) as why:
        raise Unreachable(str(why)) from None


def fetch(url: str, limit: int) -> bytes:
    with _open(url) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise Refused("what is at the address is larger than such a file is")
    return body


def _note_of(dest: Path) -> Path:
    return dest.with_name(dest.name + ".of")


def _drop_download(dest: Path) -> None:
    for path in (dest, _note_of(dest)):
        try:
            path.unlink()
        except OSError:
            pass


def _half_is_this_pack(dest: Path, size: int, checksum: str) -> bool:
    if not checksum or not dest.is_file() or not size:
        return False
    try:
        said = _note_of(dest).read_text()
    except OSError:
        return False
    have = dest.stat().st_size
    return f"sha256: {checksum}\n" in said and f"size: {size}\n" in said and 0 < have < size


def _write_note(dest: Path, size: int, checksum: str) -> None:
    if checksum:
        _note_of(dest).write_text(f"sha256: {checksum}\nsize: {size}\n")


def _range_starts_at(response, start: int) -> bool:
    said = response.headers.get("Content-Range", "")
    try:
        return said.split()[1].split("-", 1)[0] == str(start)
    except (IndexError, AttributeError):
        return False


def _worth_another_try(why: BaseException) -> bool:
    if isinstance(why, Refused):
        return False
    if isinstance(why, urllib.error.HTTPError) and why.code < 500:
        return False
    return isinstance(why, (Unreachable, TimeoutError, urllib.error.URLError, OSError, http.client.HTTPException))


def _one_go(url: str, dest: Path, limit: int, told: Callable[[int], None] | None, have: int) -> int:
    with _open(url, have) as response:
        status = getattr(response, "status", None) or response.getcode()
        if have and status == 416 and dest.is_file() and dest.stat().st_size == limit:
            return limit
        if have and (status == 200 or (status == 206 and not _range_starts_at(response, have))):
            have = 0
        mode = "ab" if have else "wb"
        done = have
        expected = response.headers.get("Content-Length")
        got = 0
        with dest.open(mode) as out:
            for block in iter(lambda: response.read(1024 * 1024), b""):
                done += len(block)
                got += len(block)
                if done > limit:
                    raise Refused("the pack is larger than the update file says")
                out.write(block)
                if told:
                    told(done)
            out.flush()
        if expected is not None and got < int(expected):
            raise OSError("the connection closed before the pack was whole")
        return done


def download(url: str, dest: Path, limit: int, told: Callable[[int], None] | None = None,
             checksum: str = "") -> None:
    """The pack, retried and resumed as a tap's download is, and a half of this pack kept when every try fails."""
    began = time.monotonic()
    have = dest.stat().st_size if _half_is_this_pack(dest, limit, checksum) else 0
    if not have:
        _drop_download(dest)
    _write_note(dest, limit, checksum)
    if have and told:
        told(have)
    last: BaseException | None = None
    for attempt in range(1, FETCH_TRIES + 1):
        try:
            have = _one_go(url, dest, limit, told, have)
            print(f"[recovery] The pack was fetched: {have} bytes in {time.monotonic() - began:.1f} s")
            try:
                _note_of(dest).unlink()
            except OSError:
                pass
            return
        except Refused:
            _drop_download(dest)
            raise
        except (Unreachable, TimeoutError, urllib.error.URLError, OSError, http.client.HTTPException) as why:
            last = why
            have = dest.stat().st_size if dest.is_file() else 0
            if attempt < FETCH_TRIES and _worth_another_try(why):
                print(f"[recovery] The fetch stopped after {have} of {limit} bytes ({why}); trying again from there")
                time.sleep(FETCH_PAUSE_S)
                continue
            break
    took = time.monotonic() - began
    if checksum and 0 < have < limit:
        print(f"[recovery] The pack stopped at {have} of {limit} bytes after {took:.1f} s ({last}); kept for the next restore")
    else:
        _drop_download(dest)
        print(f"[recovery] The pack was not fetched: {have} of {limit} bytes in {took:.1f} s ({last})")
    assert last is not None
    raise last


def look(root: Path, key: Path | None = None,
         fetch_bytes: Callable[[str, int], bytes] | None = None) -> Offer:
    """The signed pack the first reachable address offers."""
    key = key or key_file()
    asked = fetch_bytes or fetch
    addresses = urls_in(root)
    if not addresses:
        raise Refused("this device has no address to look for an update at")
    last = "the update file could not be fetched"
    for address in addresses:
        try:
            manifest = asked(address, MANIFEST_MAX_BYTES)
            signature = asked(address + ".sig", SIGNATURE_MAX_BYTES)
        except (Unreachable, Refused, OSError) as why:
            last = str(why)
            continue
        if not signed(manifest, signature, key):
            last = "what is there is not signed by us"
            continue
        return offer_in(manifest, signature)
    raise Unreachable(last)


def digest_of(path: Path) -> str:
    total = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            total.update(block)
    return total.hexdigest()


def _safe_members(pack: tarfile.TarFile):
    for member in pack.getmembers():
        parts = Path(member.name).parts
        if not parts and member.isdir():
            continue
        if member.issym() or member.islnk() or not parts or ".." in parts or Path(member.name).is_absolute():
            raise ValueError("the pack has a path that is not kept")
        if member.isfile() or member.isdir():
            yield member


def take_kept(leaving: Path, staying: Path) -> None:
    for name in KEPT:
        source, dest = leaving / name, staying / name
        if source.exists() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(dest))


def _prepare(tree: Path, models: Path) -> str:
    script = tree / "setup" / "install_board.sh"
    if not script.is_file():
        return "the pack has no install script"
    env = {"HOME": str(Path.home()), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
           "AURA_MODELS_DIR": str(models)}
    try:
        ran = subprocess.run(["bash", str(script), "--prepare"], env=env, cwd=tree,
                             stdin=subprocess.DEVNULL, timeout=75 * 60)
    except (OSError, subprocess.TimeoutExpired) as why:
        return f"its environment or its models could not be made ({type(why).__name__})"
    if ran.returncode != 0:
        return "its environment or its models could not be made"
    return ""


def keep_pack(pack: Path, offer: Offer, kept: Path) -> None:
    kept.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pack, kept / f"{offer.sha256}.tar.part")
    (kept / f"{offer.sha256}.tar.part").rename(kept / f"{offer.sha256}.tar")
    (kept / f"{offer.sha256}.json").write_bytes(offer.manifest)
    (kept / f"{offer.sha256}.json.sig").write_bytes(offer.signature)


def install(pack: Path, root: Path, offer: Offer, prepare: Callable[[Path], str] | None = None) -> None:
    if digest_of(pack) != offer.sha256:
        raise ValueError("the pack does not match")
    parent = root.parent
    nxt = parent / f"{root.name}.next"
    previous = parent / f"{root.name}.previous"
    if nxt.exists():
        shutil.rmtree(nxt)
    nxt.mkdir(parents=True)
    with tarfile.open(pack) as archive:
        archive.extractall(nxt, members=_safe_members(archive))
    why = prepare(nxt) if prepare else ""
    if why:
        shutil.rmtree(nxt, ignore_errors=True)
        raise ValueError(why)
    (nxt / PENDING).write_text(offer.sha256 + "\n")
    (nxt / ".deploy_stamp").write_text(
        f"commit: {offer.commit}\nmade: {offer.made}\nsha256: {offer.sha256}\n"
        "put_here_by: a pack the recovery page fetched\n")
    if previous.exists():
        shutil.rmtree(previous)
    if root.exists():
        root.rename(previous)
        take_kept(previous, nxt)
    try:
        nxt.rename(root)
    except OSError:
        if previous.exists() and not root.exists():
            take_kept(nxt, previous)
            previous.rename(root)
        raise
    keep_pack(pack, offer, root / "data" / "update")


def restore(root: Path, told: Callable[[str], None] | None = None,
            fetch_bytes: Callable[[str, int], bytes] | None = None,
            download_pack: Callable[[str, Path, int, Callable[[int], None] | None], None] | None = None,
            prepare: Callable[[Path], str] | None = _prepare) -> Offer:
    """Fetch the latest signed pack and put it in place. Raises on failure;
    the tree is then as it was, or the tree before is back if the swap broke."""
    say = told or (lambda _line: None)
    say("Looking for the signed update")
    offer = look(root, fetch_bytes=fetch_bytes)
    say(f"Installing {offer.commit[:8]}")
    dest = root.parent / f"{root.name}.pack"
    whole = False
    try:
        (download_pack or download)(offer.url, dest, offer.size,
                                    lambda done: say(f"Downloading {done * 100 // offer.size}%"), offer.sha256)
        whole = True
        if dest.stat().st_size != offer.size:
            raise Refused("the pack is not the size the update file says")
        models = root / "models" if (root / "models").exists() else root.parent / f"{root.name}.previous" / "models"
        def prepared(tree: Path) -> str:
            if prepare is None:
                return ""
            return prepare(tree) if prepare is not _prepare else _prepare(tree, models)
        install(dest, root, offer, prepare=prepared)
    finally:
        if whole:
            _drop_download(dest)
    say("The signed pack is in place")
    return offer
