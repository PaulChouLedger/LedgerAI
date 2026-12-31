"""A pack is put in place only when its manifest is signed by us and the pack
matches it, and one that is not proven is put back: it has to finish a start
and read the signed update file itself.

The tests stand in for the network. The signatures are real: made and
checked by the openssl program, with a key made for the tests. What puts a
tree back is the script the install copies outside the tree
(setup/update_guard.sh), run as the unit runs it, with the kernel's two
files and systemctl stood in for and a real process in the app's place.
"""

import base64
import hashlib
import http.server
import importlib
import io
import json
import os
import re
import shutil
import signal
import ssl
import subprocess
import sys
import tarfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from core.bus import bus                                    # noqa: E402
from device import update                                   # noqa: E402
from device.update import (Refused, Updater, commit_of,     # noqa: E402
                           install, is_newer, mark_booted, not_again,
                           offer_in, put_back_in, signed, since_of, url_in)

OLD, NEW = "a" * 40, "b" * 40
ADDRESS = "https://updates.example/aura/manifest.json"
PACK_AT = "https://updates.example/aura/pack.tar"
GUARD = REPO / "setup" / "update_guard.sh"


def new_key(folder: Path) -> tuple[Path, Path]:
    """A key to sign with and its public half, as ops/pack_update.sh --new-key makes them."""
    private, public = folder / "key.pem", folder / "key.pub"
    subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-out", str(private)], check=True, capture_output=True)
    subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)],
                   check=True, capture_output=True)
    return private, public


@pytest.fixture(scope="module")
def ours(tmp_path_factory):
    return new_key(tmp_path_factory.mktemp("ours"))


@pytest.fixture(scope="module")
def somebody_elses(tmp_path_factory):
    return new_key(tmp_path_factory.mktemp("theirs"))


def signature_of(manifest: bytes, private: Path, folder: Path) -> bytes:
    (folder / "to_sign").write_bytes(manifest)
    subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private), "-out", str(folder / "signature"),
                    str(folder / "to_sign")], check=True, capture_output=True)
    return (folder / "signature").read_bytes()


def _pack(tmp_path: Path, name: str, body: str) -> tuple[Path, str]:
    """A tar of one file, and its checksum."""
    path = tmp_path / name
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        data = body.encode()
        info = tarfile.TarInfo("aura/marker.txt")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    path.write_bytes(buffer.getvalue())
    return path, hashlib.sha256(buffer.getvalue()).hexdigest()


class Published:
    """What is served at the update's address, in place of the network."""

    def __init__(self, tmp_path: Path, private: Path, pack: Path, checksum: str, **changed):
        self.tmp, self.private, self.pack = tmp_path, private, pack
        self.says = {"commit": NEW, "made": 2_000, "sha256": checksum, "size": pack.stat().st_size, "url": PACK_AT}
        self.says.update(changed)
        self.at = {}
        self.asked = []
        self.sign()

    def sign(self, private: Path | None = None) -> None:
        manifest = (json.dumps(self.says) + "\n").encode()
        self.at = {ADDRESS: manifest, ADDRESS + ".sig": signature_of(manifest, private or self.private, self.tmp),
                   self.says["url"]: self.pack.read_bytes()}

    def fetch(self, url: str, limit: int) -> bytes:
        self.asked.append(url)
        if url not in self.at:
            raise urllib.error.URLError("no route to host")
        return self.at[url]

    def download(self, url: str, dest: Path, limit: int, told, checksum: str = "") -> None:
        body = self.fetch(url, limit)
        dest.write_bytes(body)
        told(len(body) // 2)
        told(len(body))


@pytest.fixture(autouse=True)
def can_hear_answer_and_speak(monkeypatch):
    """The start these tests are of has its models and its voice, unless a test says otherwise:
    what `lacks` asks is the app's engines, which are not loaded here."""
    monkeypatch.setattr(update, "lacks", lambda: "")


@pytest.fixture(autouse=True)
def no_systemd_is_asked(monkeypatch):
    """What runs beside the app is asked of systemd at every start of an Updater: here nothing runs
    beside it, unless a test says otherwise, and the machine's own systemd is never asked."""
    monkeypatch.setattr(update, "_asked_of_systemd", lambda unit: (0, ""))


@pytest.fixture(autouse=True)
def tidied(monkeypatch):
    """Each tree the install script was asked to tidy for, once its pack was proven; none is run."""
    trees, called = [], threading.Event()

    def tidy(tree):
        trees.append(tree)
        called.set()
    monkeypatch.setattr(update, "_tidy", tidy)
    return type("Tidied", (), {"trees": trees, "called": called})()


@pytest.fixture
def puck(tmp_path, ours):
    """A tree that runs OLD, put there at 1000, with an address to look at, and what the bus heard."""
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("old")
    (root / ".deploy_stamp").write_text(f"commit: {OLD}\nmade: 1000\n")
    (root / ".env").write_text("TELEGRAM_BOT_TOKEN=123:abc\n")
    (tmp_path / "url").write_text(ADDRESS + "\n")
    pack, checksum = _pack(tmp_path, "pack.tar", "new")
    published = Published(tmp_path, ours[0], pack, checksum)
    heard = []
    bus.clear()
    bus.on("update.status", lambda state="", **more: heard.append((state, more)))
    bus.on("update.ready", lambda commit="", **_kw: heard.append(("update.ready", commit)))
    bus.on("update.failed", lambda **_kw: heard.append(("update.failed", "")))
    bus.on("update.installed", lambda commit="", **_kw: heard.append(("update.installed", commit)))
    prepared = []       # each tree the install script was asked to make ready, what it had in it then, and the models' folder
    making = {"why": ""}

    def prepare(tree, models):
        prepared.append((tree, (tree / "aura" / "marker.txt").read_text(), models))
        return making["why"]

    updater = Updater(root=root, url_file=tmp_path / "url", fetch=published.fetch, download=published.download,
                      restart=lambda: heard.append(("restart", "")), key=ours[1], prepare=prepare,
                      apply_file=tmp_path / "apply", restart_note=tmp_path / "run" / "restart", staged=tmp_path / "staged")
    yield type("Puck", (), {"root": root, "published": published, "heard": heard, "updater": updater,
                            "staged": tmp_path / "staged", "tmp": tmp_path,
                            "prepared": prepared, "making": making, "apply_file": tmp_path / "apply",
                            "restart_note": tmp_path / "run" / "restart",
                            "url": tmp_path / "url", "states": lambda self: [state for state, _ in heard]})()
    updater.close()
    bus.clear()


# --- what is read ---------------------------------------------------------------

def test_an_address_is_taken_only_when_it_is_https(tmp_path):
    assert url_in(tmp_path / "missing") == ""
    for line, taken in (("not a url", ""), ("http://updates.example/manifest.json", ""),
                        ("https://updates.example/manifest.json", "https://updates.example/manifest.json")):
        (tmp_path / "url").write_text(line + "\n")
        assert url_in(tmp_path / "url") == taken


def test_a_stamp_says_which_commit_runs_and_when_it_was_put_here():
    by_deploy = f"commit: {OLD}\nbranch: puck-MVP\ndeployed_at: 2026-12-13T20:34:41Z\n"
    assert commit_of(by_deploy) == OLD
    assert since_of(by_deploy) == 1797194081, "ops/deploy.sh writes the time in UTC"
    assert since_of(f"commit: {OLD}\nmade: 1797200000\nput_here_by: a pack the device fetched\n") == 1797200000
    assert since_of(f"commit: {OLD}\n") == 0 and since_of("deployed_at: yesterday\n") == 0


def test_a_pack_is_newer_when_it_is_another_commit_made_after_what_runs_was_put_here():
    assert is_newer(OLD, 1000, NEW, 2000)
    assert not is_newer(OLD, 1000, OLD, 2000), "the commit that runs"
    assert not is_newer(OLD, 1000, NEW, 1000) and not is_newer(OLD, 1000, NEW, 999), "made before what runs was put here"
    assert not is_newer(OLD, 1000, "", 2000)
    assert is_newer("", 0, NEW, 2000), "a tree with no stamp"


def test_only_our_signature_over_exactly_these_bytes_is_ours(tmp_path, ours, somebody_elses):
    manifest = b'{"commit": "b"}\n'
    good = signature_of(manifest, ours[0], tmp_path)
    assert signed(manifest, good, ours[1])
    assert not signed(manifest + b" ", good, ours[1]), "one more sign in the file"
    assert not signed(manifest.replace(b"b", b"c"), good, ours[1])
    assert not signed(manifest, signature_of(manifest, somebody_elses[0], tmp_path), ours[1]), "signed, but not by us"
    assert not signed(manifest, b"", ours[1]) and not signed(manifest, b"not a signature", ours[1])
    assert not signed(manifest, good, tmp_path / "no_key_here"), "a puck with no key takes nothing"


def test_without_the_openssl_program_nothing_is_ours(tmp_path, ours, monkeypatch):
    manifest = b"{}"
    good = signature_of(manifest, ours[0], tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert not signed(manifest, good, ours[1])


def manifest_with(**changed) -> bytes:
    said = {"commit": NEW, "made": 2000, "sha256": "c" * 64, "size": 10, "url": PACK_AT}
    said.update(changed)
    return json.dumps({name: value for name, value in said.items() if value is not None}).encode()


def test_a_manifest_says_the_commit_when_it_was_made_and_what_the_pack_must_match():
    offer = offer_in(manifest_with())
    assert (offer.commit, offer.made, offer.sha256, offer.size, offer.url) == (NEW, 2000, "c" * 64, 10, PACK_AT)


@pytest.mark.parametrize("manifest", [
    b"not json", b"[]", b'"a word"',
    manifest_with(commit=None), manifest_with(made=None), manifest_with(sha256=None),
    manifest_with(size=None), manifest_with(url=None),
    manifest_with(commit="newcommit"), manifest_with(commit=NEW + "\nmade: 9"),
    manifest_with(sha256="c" * 63), manifest_with(made=0), manifest_with(made="soon"),
    manifest_with(size=0), manifest_with(size=update.PACK_MAX_BYTES + 1),
    manifest_with(url="http://updates.example/aura/pack.tar"), manifest_with(url="file:///etc/passwd"),
])
def test_a_manifest_that_lacks_something_or_is_not_https_is_refused(manifest):
    with pytest.raises(Refused):
        offer_in(manifest)


# --- the pack in the tree's place -----------------------------------------------

def test_a_pack_that_matches_takes_the_trees_place_and_keeps_what_the_pack_does_not_carry(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("old")
    (root / ".env").write_text("TELEGRAM_BOT_TOKEN=123:abc\n")
    (root / "data").mkdir()
    (root / "data" / "note").write_text("kept")
    pack, checksum = _pack(tmp_path, "pack.tar", "new")
    install(pack, root, checksum, commit=NEW, made=2000)
    assert (root / "aura" / "marker.txt").read_text() == "new"
    stamp = (root / ".deploy_stamp").read_text()
    assert (commit_of(stamp), since_of(stamp)) == (NEW, 2000), "what runs now, and when it was made"
    assert (root / ".env").read_text().startswith("TELEGRAM_BOT_TOKEN=")
    assert (root / "data" / "note").read_text() == "kept"
    assert (root / ".update_pending").read_text() == checksum + "\n", "which pack this is, for whoever puts it back"
    assert (tmp_path / "LedgerAI.previous" / "aura" / "marker.txt").read_text() == "old"
    with pytest.raises(ValueError):
        install(pack, root, "0" * 64)
    assert (root / "aura" / "marker.txt").read_text() == "new", "a pack that does not match is not put in place"


def tar_of(tmp_path: Path, *members: tarfile.TarInfo) -> tuple[Path, str]:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for info in members:
            archive.addfile(info, io.BytesIO(b"x" * info.size) if info.isfile() else None)
    pack = tmp_path / "made.tar"
    pack.write_bytes(buffer.getvalue())
    return pack, hashlib.sha256(buffer.getvalue()).hexdigest()


def member(name: str, kind: bytes = tarfile.REGTYPE, linkname: str = "") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type, info.linkname, info.size = kind, linkname, 1 if kind == tarfile.REGTYPE else 0
    return info


@pytest.mark.parametrize("bad", [
    member("../outside.txt"), member("/etc/outside.txt"), member("aura/../../outside.txt"),
    member("aura/link", tarfile.SYMTYPE, "/etc/passwd"), member("aura/hard", tarfile.LNKTYPE, "aura/marker.txt"),
], ids=["a path that leads out", "a path from the root", "a path that leads out further in", "a link", "a hard link"])
def test_a_pack_with_a_path_outside_the_tree_or_a_link_is_refused(tmp_path, bad):
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("old")
    pack, checksum = tar_of(tmp_path, member("aura/marker.txt"), bad)
    with pytest.raises(ValueError):
        install(pack, root, checksum)
    assert (root / "aura" / "marker.txt").read_text() == "old"
    assert not (tmp_path / "outside.txt").exists()


def test_a_pack_that_names_its_own_folder_as_tar_does_is_unpacked(tmp_path):
    """`tar -C folder -cf pack.tar .` writes "./" first and "./aura/..." after it."""
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    pack, checksum = tar_of(tmp_path, member("./", tarfile.DIRTYPE), member("./aura", tarfile.DIRTYPE),
                            member("./aura/marker.txt"))
    install(pack, root, checksum)
    assert (root / "aura" / "marker.txt").read_text() == "x"


# --- a pack that is not proven is put back, by a script outside the tree --------

CHECKSUM = "c" * 64


def a_new_tree_beside_the_previous(tmp_path: Path) -> Path:
    """What install() leaves: the pack's tree with what is kept, and the tree before beside it."""
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("new")
    (root / ".deploy_stamp").write_text(f"commit: {NEW}\nmade: 2000\n")
    (root / ".env").write_text("token\n")
    (root / "data").mkdir()
    (root / "data" / "note").write_text("kept")
    (root / ".update_pending").write_text(CHECKSUM + "\n")
    previous = tmp_path / "LedgerAI.previous"
    (previous / "aura").mkdir(parents=True)
    (previous / "aura" / "marker.txt").write_text("old")
    (previous / ".deploy_stamp").write_text(f"commit: {OLD}\ndeployed_at: 2026-12-13T20:34:41Z\n")
    return root


def the_board(tmp_path: Path, uptime: float = 100.0, boot: str = "first-boot") -> None:
    """What the kernel says: which start of the board this is, and how long it has run."""
    folder = tmp_path / "proc" / "sys" / "kernel" / "random"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "boot_id").write_text(boot + "\n")
    (tmp_path / "proc" / "uptime").write_text(f"{uptime:.2f} 54321.00\n")


def guard(tmp_path: Path, *args: str, complains: bool = False, invocation: str = "") -> str:
    """The script the install puts outside the tree, with the kernel's files and systemctl stood in for.
    It ends with 0 whatever it found, and says nothing of an error unless it was run wrongly."""
    if not (tmp_path / "proc").exists():
        the_board(tmp_path)
    env = {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "AURA_GUARD_PROC": str(tmp_path / "proc")}
    if invocation:
        env["INVOCATION_ID"] = invocation       # systemd's number for one start of a unit
    # In a session of its own, as a unit's process is: it sends signals, and one sent to "0" goes to
    # everything in the sender's group, which would here be the tests and whoever runs them.
    done = subprocess.run(["bash", str(GUARD), *args], capture_output=True, text=True, env=env, timeout=60,
                          start_new_session=True)
    assert done.returncode == 0, f"the guard ended with {done.returncode}: {done.stderr}"
    assert bool(done.stderr) == complains, done.stderr
    return done.stdout


def start(root: Path) -> str:
    """What the app's unit does before every start."""
    return guard(root.parent, "start", str(root))


def runs(root: Path) -> str:
    return (root / "aura" / "marker.txt").read_text()


def marks(root: Path) -> list[str]:
    return sorted(path.name for path in root.glob(".update_*"))


def put_back_lines(root: Path) -> list[list[str]]:
    kept = root / "data" / "update_put_back"
    return [line.split("\t") for line in kept.read_text().splitlines()] if kept.exists() else []


def test_a_start_that_does_not_finish_puts_the_previous_tree_back(tmp_path):
    root = a_new_tree_beside_the_previous(tmp_path)
    assert start(root) == "" and runs(root) == "new", "the first start from the pack"
    assert marks(root) == [".update_pending", ".update_tried"]
    said = start(root)
    assert said == f"[update] The pack {NEW[:8]} is put back: it did not finish starting. {OLD[:8]} runs again\n"
    assert runs(root) == "old" and marks(root) == []
    assert (root / ".env").read_text() == "token\n" and (root / "data" / "note").read_text() == "kept"
    failed = tmp_path / "LedgerAI.failed"
    assert (failed / "aura" / "marker.txt").read_text() == "new", "kept to be looked at"
    assert marks(failed) == [] and not (failed / "data").exists() and not (failed / ".env").exists()
    assert not (tmp_path / "LedgerAI.previous").exists()
    # What the app reads: which pack, what runs again, when and why.
    [[checksum, pack, back, when, why]] = put_back_lines(root)
    assert (checksum, pack, back, why) == (CHECKSUM, NEW, OLD, "it did not finish starting")
    assert re.fullmatch(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ", when)
    assert [(line.sha256, line.commit, line.runs, line.why) for line in put_back_in(root / "data" / "update_put_back")] == \
        [(CHECKSUM, NEW, OLD, "it did not finish starting")]
    # And the tree that is back starts like any other.
    assert start(root) == "" and runs(root) == "old" and len(put_back_lines(root)) == 1


def test_a_start_that_finished_is_not_put_back_and_the_pack_waits_to_be_proven(tmp_path):
    root = a_new_tree_beside_the_previous(tmp_path)
    start(root)
    assert mark_booted(root) is True, "this start came by a pack that is not proven yet"
    assert marks(root) == [".update_pending", ".update_started", ".update_tried"]
    # Started again before the proof (the board was switched off, say): this start has to finish too.
    assert start(root) == "" and runs(root) == "new"
    assert marks(root) == [".update_pending", ".update_tried"]
    assert "starts=2" in (root / ".update_tried").read_text()
    assert "did not finish starting" in start(root) and runs(root) == "old"


def test_a_pack_that_is_started_again_and_again_without_the_proof_is_put_back(tmp_path):
    root = a_new_tree_beside_the_previous(tmp_path)
    for number in (1, 2, 3):
        assert start(root) == "" and runs(root) == "new"
        assert f"starts={number}\n" in (root / ".update_tried").read_text()
        mark_booted(root)
    assert "it could not look for an update" in start(root)
    assert runs(root) == "old" and put_back_lines(root)[0][4] == update.COULD_NOT_LOOK


def test_a_pack_that_is_proven_is_never_put_back(tmp_path, ours):
    """The app's half and the script's, one after the other as on a puck."""
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("old")
    (root / ".deploy_stamp").write_text(f"commit: {OLD}\nmade: 1000\n")
    (tmp_path / "url").write_text(ADDRESS + "\n")
    pack, checksum = _pack(tmp_path, "pack.tar", "new")
    published = Published(tmp_path, ours[0], pack, checksum)
    heard = []
    bus.clear()
    bus.on("update.installed", lambda commit="", **_kw: heard.append(commit))
    updater = Updater(root=root, url_file=tmp_path / "url", fetch=published.fetch, download=published.download,
                      restart=lambda: None, key=ours[1], prepare=lambda tree, models: "", apply_file=tmp_path / "apply")
    try:
        updater._apply()
        assert runs(root) == "new" and (root / ".update_pending").read_text() == checksum + "\n"
        start(root)
        updater._look()
        assert heard == [] and marks(root) == [".update_pending", ".update_tried"], "it has looked, and has not finished starting"
        mark_booted(root)
        updater._look()
        assert heard == [NEW] and marks(root) == []
        updater._look()
        assert heard == [NEW], "said once"
    finally:
        updater.close()
        bus.clear()
    for _ in range(5):
        assert start(root) == "" and runs(root) == "new"
    the_board(tmp_path, uptime=5000)
    assert guard(tmp_path, "watch", str(root), "aura4.service") == ""
    assert put_back_lines(root) == [] and marks(root) == []


def test_a_tree_that_did_not_come_by_a_pack_has_stray_marks_taken_away(tmp_path):
    root = a_new_tree_beside_the_previous(tmp_path)
    (root / ".update_pending").unlink()
    for name in (".update_tried", ".update_started", ".update_give_up"):
        (root / name).write_text("")
    assert start(root) == "" and marks(root) == [] and runs(root) == "new"
    (root / ".update_tried").write_text("")
    assert mark_booted(root) is False and marks(root) == []


def test_a_pack_with_no_tree_before_it_is_never_put_back(tmp_path):
    """Nothing to go back to: this tree is all there is."""
    root = a_new_tree_beside_the_previous(tmp_path)
    shutil.rmtree(tmp_path / "LedgerAI.previous")
    (tmp_path / "LedgerAI.failed").mkdir()          # a tree that was put back another time, kept to be looked at
    for _ in range(5):
        assert start(root) == "" and runs(root) == "new"
        assert (tmp_path / "LedgerAI.failed").is_dir() and (root / ".env").is_file()
    the_board(tmp_path, uptime=5000)
    assert guard(tmp_path, "watch", str(root), "aura4.service") == ""
    assert not (root / ".update_give_up").exists()


def test_the_power_going_while_a_pack_is_put_in_place_leaves_the_tree_before(tmp_path):
    """install() renames the tree, moves what is kept and renames the pack's tree: between the first
    and the last there is no tree at the place the unit starts."""
    root = a_new_tree_beside_the_previous(tmp_path)
    root.rename(tmp_path / "LedgerAI.next")
    assert "the power went while a pack was being put in place" in start(root)
    assert runs(root) == "old" and (root / ".env").read_text() == "token\n"
    assert (root / "data" / "note").read_text() == "kept"
    assert not (tmp_path / "LedgerAI.next").exists() and not (tmp_path / "LedgerAI.previous").exists()
    assert put_back_lines(root) == [], "the pack was never started: it may be fetched again"
    assert start(root) == ""


def test_the_power_going_before_anything_was_moved_leaves_the_tree_before(tmp_path):
    root = a_new_tree_beside_the_previous(tmp_path)
    shutil.rmtree(root)
    (tmp_path / "LedgerAI.previous" / ".env").write_text("token\n")
    start(root)
    assert runs(root) == "old" and (root / ".env").read_text() == "token\n"


@pytest.mark.parametrize("args", [(), ("start",), ("watch",), ("something", "/nowhere"), ("start", "/nowhere/at/all"),
                                  ("watch", "/nowhere/at/all", "aura4.service")])
def test_the_guard_never_fails_a_start(tmp_path, args):
    assert guard(tmp_path, *args, complains=len(args) < 2 or args[0] == "something") == ""


# --- a pack that starts and then stands still ------------------------------------

class App:
    """A process in the app's place, and a systemctl that says it is the unit's."""

    def __init__(self, tmp_path: Path, hears_term: bool = True):
        program = "import signal, sys, time\n"
        if not hears_term:
            program += "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        program += "print('up', flush=True)\ntime.sleep(300)\n"
        self.process = subprocess.Popen([sys.executable, "-c", program], stdout=subprocess.PIPE, text=True)
        assert self.process.stdout.readline() == "up\n"
        # systemd takes an ended process away at once. One that nobody waits for is still there to
        # be signalled, and the guard would wait its twenty seconds for it to go.
        self.reaper = threading.Thread(target=self.process.wait, daemon=True)
        self.reaper.start()
        (tmp_path / "bin").mkdir(exist_ok=True)
        systemctl = tmp_path / "bin" / "systemctl"
        systemctl.write_text(f'#!/bin/bash\necho "$*" >> "{tmp_path}/systemctl_asked"\necho {self.process.pid}\n')
        systemctl.chmod(0o755)
        self.asked = tmp_path / "systemctl_asked"

    def ended_by(self) -> int | None:
        """The signal that ended it, or None while it runs."""
        self.reaper.join(timeout=0.5)
        return None if self.reaper.is_alive() else -self.process.returncode

    def close(self) -> None:
        if self.reaper.is_alive():
            self.process.kill()
        self.reaper.join()
        self.process.stdout.close()


@pytest.fixture
def app(tmp_path):
    made = App(tmp_path)
    yield made
    made.close()


def watch(root: Path, *more: str) -> str:
    return guard(root.parent, "watch", str(root), "aura4.service", *more)


@pytest.mark.parametrize("finished, why", [
    (False, "it stood still while it started"), (True, "it could not look for an update"),
], ids=["a start that stands still", "a start that finished and cannot look"])
def test_a_pack_that_is_not_proven_a_quarter_of_an_hour_after_its_start_is_given_up(tmp_path, app, finished, why):
    root = a_new_tree_beside_the_previous(tmp_path)
    the_board(tmp_path, uptime=100)
    start(root)
    if finished:
        mark_booted(root)
    the_board(tmp_path, uptime=999)
    assert watch(root) == "" and app.ended_by() is None, "899 s after its start"
    assert not (root / ".update_give_up").exists()
    the_board(tmp_path, uptime=1000)
    said = watch(root)
    assert said.startswith(f"[update] The pack is not proven 900 s after its start ({why})")
    assert app.ended_by() == signal.SIGTERM, "the app is ended, and the unit starts it again"
    assert app.asked.read_text().splitlines() == ["show -p MainPID --value aura4.service"], \
        "asked of systemd once the time is up, and not before"
    assert (root / ".update_give_up").read_text() == why + "\n" and runs(root) == "new", "the start puts it back, not the watch"
    assert f"is put back: {why}. {OLD[:8]} runs again" in start(root)
    assert runs(root) == "old" and put_back_lines(root)[0][4] == why


def test_an_app_that_does_not_hear_that_it_is_to_end_is_ended_all_the_same(tmp_path):
    """Python hears a signal between two of its own steps: an app that stands still inside a library hears nothing."""
    app = App(tmp_path, hears_term=False)
    try:
        root = a_new_tree_beside_the_previous(tmp_path)
        the_board(tmp_path, uptime=100)
        start(root)
        the_board(tmp_path, uptime=1000)
        watch(root, "900")
        assert app.ended_by() == signal.SIGKILL
    finally:
        app.close()


def test_the_time_is_counted_by_the_clock_that_nothing_sets_and_within_one_start_of_the_board(tmp_path, app):
    root = a_new_tree_beside_the_previous(tmp_path)
    the_board(tmp_path, uptime=100, boot="first-boot")
    start(root)
    mark_booted(root)
    tried = (root / ".update_tried").read_text()
    assert "boot=first-boot\n" in tried and "uptime=100\n" in tried
    # The board was switched off and on: its uptime begins again, and says nothing of the start before.
    the_board(tmp_path, uptime=5000, boot="second-boot")
    assert watch(root) == "" and app.ended_by() is None
    # The app's start after that is a start of the pack again, and the quarter of an hour begins anew.
    the_board(tmp_path, uptime=30, boot="second-boot")
    assert start(root) == "" and runs(root) == "new"
    the_board(tmp_path, uptime=929, boot="second-boot")
    assert watch(root) == "" and app.ended_by() is None
    the_board(tmp_path, uptime=930, boot="second-boot")
    assert "is not proven 900 s after its start" in watch(root) and app.ended_by() == signal.SIGTERM
    script = GUARD.read_text()
    assert "date +%s" not in script, "the board's clock is wrong after a power cut, and is set while she runs"


def test_nothing_is_given_up_while_the_app_does_not_run_or_once_it_was(tmp_path, app):
    root = a_new_tree_beside_the_previous(tmp_path)
    the_board(tmp_path, uptime=100)
    start(root)
    the_board(tmp_path, uptime=5000)
    systemctl = tmp_path / "bin" / "systemctl"
    kept = systemctl.read_text()
    systemctl.write_text("#!/bin/bash\necho 0\n")       # what systemd says of a unit that is stopped
    assert watch(root) == "" and not (root / ".update_give_up").exists(), "somebody stopped it: it is not judged meanwhile"
    systemctl.write_text(kept)
    assert watch(root) != "" and app.ended_by() == signal.SIGTERM
    # Asked again before the unit has started her again: once is enough.
    asked = len(app.asked.read_text().splitlines())
    assert watch(root) == "" and len(app.asked.read_text().splitlines()) == asked


@pytest.mark.parametrize("says", ["", "0", "1", "-1", "not a number", "12 34"])
def test_nothing_is_sent_a_signal_when_systemd_names_no_process_of_the_units(tmp_path, app, says):
    """0 is what systemd says of a unit that is stopped, and a signal to 0 goes to the sender's whole group."""
    root = a_new_tree_beside_the_previous(tmp_path)
    the_board(tmp_path, uptime=100)
    start(root)
    the_board(tmp_path, uptime=5000)
    (tmp_path / "bin" / "systemctl").write_text(f"#!/bin/bash\necho '{says}'\n")
    assert watch(root) == "" and not (root / ".update_give_up").exists()
    assert app.ended_by() is None


# --- what the app and the guard say to each other --------------------------------

def test_the_app_and_the_guard_speak_through_the_same_files_and_words():
    """A puck that is out keeps the guard it was installed with, and gets a new update.py with every pack."""
    script = GUARD.read_text()
    for name in (update.PENDING, update.TRIED, update.STARTED, update.GIVE_UP):
        assert f'"$root/{name}"' in script
    assert f'>> "$root/data/{update.PUT_BACK.name}"' in script
    assert f'COULD_NOT_LOOK="{update.COULD_NOT_LOOK}"' in script
    assert tuple(re.search(r"for name in ([^;]+); do", script).group(1).split()) == update.KEPT
    # The app is given more than the guard's quarter of an hour needs.
    within = int(re.search(r'within="\$\{4:-(\d+)\}"', script).group(1))
    assert update.PROVE_AT_S[-1] < within - 60 and update.PROVE_AT_S[0] <= 60
    assert int(re.search(r"^STARTS_AT_MOST=(\d+)$", script, re.M).group(1)) == update.FORGIVEN_TIMES == 3


def test_the_guard_that_runs_second_in_one_start_of_the_unit_does_nothing(tmp_path):
    """The unit runs the one outside the tree, and then the tree's boot script runs the tree's own, which is
    all a board with an older unit has. Taken for two starts, the second would put every pack back at once."""
    root = a_new_tree_beside_the_previous(tmp_path)
    for _ in (1, 2):
        assert guard(tmp_path, "start", str(root), invocation="the-first-start") == "" and runs(root) == "new"
    assert "starts=1\n" in (root / ".update_tried").read_text()
    assert "invocation=the-first-start\n" in (root / ".update_tried").read_text()
    mark_booted(root)
    # The unit starts her again: another number, and a start like any other.
    for _ in (1, 2):
        assert guard(tmp_path, "start", str(root), invocation="the-second-start") == "" and runs(root) == "new"
    assert "starts=2\n" in (root / ".update_tried").read_text() and not (root / ".update_started").exists()
    # And that one does not finish: the unit's guard puts the pack back, and the tree's own finds nothing to do.
    assert "did not finish starting" in guard(tmp_path, "start", str(root), invocation="the-third-start")
    assert guard(tmp_path, "start", str(root), invocation="the-third-start") == "" and runs(root) == "old"
    assert len(put_back_lines(root)) == 1


def test_the_unit_runs_the_guard_outside_the_tree_and_the_boot_script_the_trees_own():
    unit = (REPO / "setup" / "units" / "aura4.service.in").read_text().splitlines()
    assert unit.index("ExecStartPre=-@AURA_GUARD@ start @AURA_REPO_DIR@") < \
        unit.index("ExecStart=@AURA_START@ @AURA_REPO_DIR@")
    boot = (REPO / "boot" / "start_aura.sh").read_text()
    assert 'bash "$AURA_REPO_DIR/setup/update_guard.sh" start "$AURA_REPO_DIR" || true' in boot.splitlines()
    assert 'exec bash /usr/local/lib/aura/start "$AURA_REPO_DIR"' in boot
    assert boot.index("update_guard.sh") < boot.index("exec python3 -u aura.py")
    assert not (REPO / "boot" / "rollback_update.sh").exists(), "one script puts a pack back"
    assert not [line for line in boot.splitlines() if "rollback_update" in line and not line.startswith("#")]
    assert os.access(GUARD, os.X_OK)
    excluded = (REPO / "ops" / "deploy.exclude").read_text()
    assert "update_guard" not in excluded and "setup/" not in excluded.split(), "a board and a pack are given it"


def test_a_start_is_finished_when_everything_is_loaded_and_before_anybody_is_waited_for():
    """A start counts as finished from boot.complete on. One that then waits to be opened by its
    person (the lock) is a finished one: turned off and on while it waits, the puck is not put back
    for a start that did not finish. With the lock inside the boot, as it was on 14 December
    (`df30b639`), it was."""
    app = (REPO / "aura" / "aura.py").read_text()
    assert 'bus.once("boot.complete", _on_boot_complete)' in app
    finished = app[app.index("def _on_boot_complete"):]
    assert "mark_booted(config.WORKSPACE_ROOT)" in finished
    if "lock.start(" in finished:
        assert finished.index("mark_booted(") < finished.index("lock.start(")
    # Whoever tells the group is listening before the updater can say that the pack is proven.
    assert finished.index("mark_booted(") < finished.index("Reporter().start()") < finished.index("Updater(speaker=speaker).start()")


# --- the proof, and a pack that was put back -------------------------------------

def unproven(puck) -> None:
    """The puck's tree as it is after a start from a pack: what runs is NEW, the tree before is beside it."""
    (puck.root / ".deploy_stamp").write_text(f"commit: {NEW}\nmade: 2000\n")
    (puck.root / ".update_pending").write_text(puck.published.says["sha256"] + "\n")
    (puck.root / ".update_tried").write_text("boot=first-boot\nuptime=100\nstarts=1\n")
    (puck.root / ".update_started").write_text("")


def test_a_pack_is_proven_when_it_has_started_and_has_read_the_signed_update_file(puck, tidied):
    unproven(puck)
    puck.updater._look()
    assert puck.heard == [("looking", {}), ("update.installed", NEW), ("current", {}), ("update.ready", "")]
    assert marks(puck.root) == []
    puck.updater._look()
    assert puck.states().count("update.installed") == 1
    # Proven, what the pack before ran with goes, once: one environment is left.
    assert tidied.called.wait(5) and tidied.trees == [puck.root]


def test_nothing_is_tidied_while_a_pack_is_not_proven(puck, tidied):
    unproven(puck)
    (puck.root / ".update_started").unlink()
    puck.updater._look()
    assert not tidied.called.wait(0.3) and tidied.trees == []


@pytest.mark.parametrize("what", ["unreachable", "not ours", "changed", "not started"])
def test_a_pack_is_not_proven_by_a_look_that_could_not_check_the_update_file(puck, somebody_elses, what):
    unproven(puck)
    if what == "unreachable":
        del puck.published.at[ADDRESS]
    elif what == "not ours":
        puck.published.sign(somebody_elses[0])
    elif what == "changed":
        puck.published.at[ADDRESS] += b" "
    else:
        (puck.root / ".update_started").unlink()
    puck.updater._look()
    assert "update.installed" not in puck.states()
    assert (puck.root / ".update_pending").is_file() and (puck.root / ".update_tried").is_file()


def test_a_pack_that_cannot_hear_answer_or_speak_is_not_proven_by_being_able_to_look(puck, capsys):
    """The Orin NX, 14 December: "[boot] Complete (66.8s)" with neither model loaded, and two seconds
    later "[update] The pack 44d79392 stays: it started, and it fetched the update file and checked
    its signature". A pack whose models never load would have stayed."""
    unproven(puck)
    cannot = ["Whisper is not loaded, the LLM is not loaded"]
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key,
                      lacks=lambda: cannot[0])
    try:
        updater._look()
        updater._look()
        assert "update.installed" not in puck.states() and puck.states().count("current") == 2, "it looked, twice"
        assert marks(puck.root) == [".update_pending", ".update_started", ".update_tried"], "what the guard judges by is as it was"
        said = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[update] The pack is not proven")]
        assert said == ["[update] The pack is not proven: it fetched the update file and checked its signature, "
                        "but Whisper is not loaded, the LLM is not loaded"], "said once for the same thing"
        cannot[0] = "the LLM is not loaded"
        updater._look()
        assert "but the LLM is not loaded" in capsys.readouterr().out and "update.installed" not in puck.states()
        # The models are loaded after all: the next look proves it.
        cannot[0] = ""
        updater._look()
        assert puck.states().count("update.installed") == 1 and marks(puck.root) == []
    finally:
        updater.close()


def test_a_pack_with_no_address_to_look_at_is_not_proven_while_it_cannot_hear_either(puck):
    unproven(puck)
    puck.url.write_text("off\n")
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key,
                      lacks=lambda: "the voice's program does not run")
    try:
        updater._look()
    finally:
        updater.close()
    assert "update.installed" not in puck.states() and (puck.root / ".update_pending").is_file()


def test_a_start_that_is_slow_to_be_able_is_asked_again_and_proven_when_it_is(puck):
    """Nothing puts a good pack back for a start that took long: it is asked again one, two and
    four minutes after the start, within the guard's quarter of an hour."""
    unproven(puck)
    waits, cannot = [], ["the voice's program does not run"]

    def wait(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            cannot[0] = ""

    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key, wait=wait,
                      lacks=lambda: cannot[0])
    try:
        updater._look()
        updater._look_until_proven()
    finally:
        updater.close()
    assert waits == [60, 60] and puck.states().count("update.installed") == 1
    assert sum(waits) < 900


@pytest.mark.parametrize("whisper, llm, voice, says", [
    (True, True, True, ""),
    (False, True, True, "Whisper is not loaded"),
    (True, False, True, "the LLM is not loaded"),
    (False, False, True, "Whisper is not loaded, the LLM is not loaded"),
    (True, True, False, "the voice's program does not run"),
    (True, True, None, "the voice cannot be asked (RuntimeError)"),
    (False, False, False, "Whisper is not loaded, the LLM is not loaded, the voice's program does not run"),
])
def test_what_a_start_lacks_is_its_models_and_its_voice(monkeypatch, whisper, llm, voice, says):
    """The module's own `lacks`, with the engines and the voice's program stood in for."""
    monkeypatch.undo()                      # the fixture's stand-in for it
    health = importlib.import_module("device.health")      # the one `lacks` asks, whichever a test before left there

    def is_running():
        if voice is None:
            raise RuntimeError("no such program")
        return voice

    monkeypatch.setattr(health, "check_service", lambda name: {"whisper": whisper, "llm": llm}[name])
    stand_in = type(sys)("speech.voice")
    stand_in.voice = type("Voice", (), {"is_running": staticmethod(is_running)})()
    monkeypatch.setitem(sys.modules, "speech.voice", stand_in)
    if "speech" in sys.modules:
        monkeypatch.setattr(sys.modules["speech"], "voice", stand_in, raising=False)
    assert update.lacks() == says


def test_a_pack_on_a_puck_that_has_no_address_any_more_is_proven_by_having_started(puck):
    """There is nothing to look at, so nothing it could fail to look at."""
    unproven(puck)
    puck.url.write_text("off\n")
    puck.updater._look()
    assert puck.heard == [("update.installed", NEW), ("off", {}), ("update.ready", "")] and marks(puck.root) == []


def test_after_a_start_from_a_pack_the_update_file_is_asked_for_until_it_has_been_read(puck):
    unproven(puck)
    kept = dict(puck.published.at)
    puck.published.at.clear()
    waits = []

    def wait(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            puck.published.at.update(kept)          # the Wi-Fi is back four minutes after the start

    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key, wait=wait)
    try:
        updater._look_until_proven()
    finally:
        updater.close()
    assert waits == [60, 60, 120], "one, two and four minutes after the start, and no more once it is proven"
    assert puck.states() == ["looking", "unreachable", "update.ready"] * 2 + \
        ["looking", "update.installed", "current", "update.ready"]
    assert sum(update.PROVE_AT_S[:1]) == 60 and list(update.PROVE_AT_S) == sorted(update.PROVE_AT_S)


def test_a_pack_proven_meanwhile_by_a_look_from_the_settings_is_not_asked_for_again(puck):
    unproven(puck)
    waits = []

    def wait(seconds):
        waits.append(seconds)
        puck.updater._look()            # the user opened the settings in that minute

    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key, wait=wait)
    try:
        updater._look_until_proven()
    finally:
        updater.close()
    assert waits == [60] and puck.states() == ["looking", "update.installed", "current", "update.ready"], "the one look"


def waited_for(puck, state, times):
    for _ in range(200):
        if puck.states().count(state) >= times:
            return True
        threading.Event().wait(0.02)
    return False


def test_a_pack_published_since_the_start_is_found_by_the_hourly_look(puck):
    """The user, 29 December: the home screen's badge did not show after a wake, and did once Settings was
    opened. The puck looked once at its start and then only when Settings opened."""
    assert update.LOOK_EVERY_S == 3600
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key,
                      every=0.05)
    try:
        updater.start()
        assert waited_for(puck, "ready", 3), "at the start, and again at each turn of the hour"
        assert ("update.ready", NEW) in puck.heard, "the badge"
    finally:
        updater.close()
    threading.Event().wait(0.2)
    looked = puck.states().count("looking")
    threading.Event().wait(0.3)
    assert puck.states().count("looking") == looked, "closed, it looks no more"


def test_she_looks_for_a_pack_when_she_wakes(puck):
    bus.emit("sleep.wake")
    assert waited_for(puck, "update.ready", 1)
    assert ("update.ready", NEW) in puck.heard and "ready" in puck.states()


class Voice:
    """Her voice, as far as the update asks it: what she was given to say."""

    def __init__(self):
        self.said, self.playing = [], 0

    def enqueue(self, text):
        self.said.append(text)

    def is_playing(self):
        self.playing = max(0, self.playing - 1)
        return self.playing > 0


@pytest.fixture
def unused(puck):
    """An updater whose clock the test moves, with her voice, and what the screen is told of a start."""
    clock, voice, starting = [1000.0], Voice(), []
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, download=puck.published.download,
                      restart=lambda: puck.heard.append(("restart", "")), key=puck.updater._key,
                      prepare=lambda tree, models: "", apply_file=puck.apply_file, restart_note=puck.restart_note,
                      staged=puck.staged, speaker=voice, now=lambda: clock[0])
    bus.on("update.starting", lambda **said: starting.append(said))
    yield type("Unused", (), {"updater": updater, "clock": clock, "voice": voice, "starting": starting})()
    updater.close()


def later(unused, seconds):
    unused.clock[0] += seconds


def test_a_ready_pack_starts_by_itself_after_an_hour_unused_and_says_so(puck, unused, capsys):
    """The user, 31 December, 16:11: "automatically triggers after 1 hour of not being used. updated starting
    should be announced and screen switched to general where where active update is visualized"."""
    assert update.UNUSED_S == 3600
    unused.updater._look()
    assert "[update] It is put in place by itself once she has not been used for 60 min" in capsys.readouterr().out
    later(unused, 3599)
    assert not unused.updater._start_if_unused() and runs(puck.root) == "old"
    later(unused, 1)
    assert unused.updater._start_if_unused()
    assert unused.starting == [{"commit": NEW, "by": "itself"}], "the screen opens General"
    assert unused.voice.said == [update.STARTING_SAYS] and "update is starting" in update.STARTING_SAYS
    assert runs(puck.root) == "new" and puck.heard[-2:] == [("restarting", {}), ("restart", "")]
    assert "[update] Not used for 60 min: the pack " + NEW[:8] + " is put in place by itself" in capsys.readouterr().out


def test_used_inside_the_hour_the_hour_begins_again(puck, unused):
    unused.updater._look()
    for event, said in (("screen.touched", {}), ("listener.wake", {}), ("sleep.wake", {}),
                        ("listener.state", {"state": "listening"}), ("llm.started", {"text": "hi"})):
        later(unused, 3000)
        bus.emit(event, **said)
        later(unused, 1000)
        assert not unused.updater._start_if_unused(), event
        bus.emit("llm.finished")
        bus.emit("listener.state", state="waiting")
    later(unused, 3600)
    assert unused.updater._start_if_unused() and runs(puck.root) == "new"


def test_asleep_and_what_she_says_by_herself_are_not_use(puck, unused):
    unused.updater._look()
    later(unused, 1800)
    for event in ("sleep.begin", "tts.started", "tts.finished", "reading.begin"):
        bus.emit(event)
    bus.emit("listener.state", state="waiting")
    later(unused, 1800)
    assert unused.updater._start_if_unused()


def test_while_she_speaks_it_waits_until_she_is_done(puck, unused, capsys):
    unused.updater._look()
    later(unused, 3600)
    bus.emit("tts.started")
    assert not unused.updater._start_if_unused() and runs(puck.root) == "old"
    assert f"[update] The pack {NEW[:8]} waits until she is done to start by itself" in capsys.readouterr().out
    bus.emit("tts.finished")
    assert unused.updater._start_if_unused()


def test_an_end_that_was_not_heard_does_not_keep_the_update_away_for_ever(puck, unused):
    unused.updater._look()
    later(unused, 3600)
    bus.emit("tts.started")
    later(unused, update.TALKING_AT_MOST_S)
    assert unused.updater._start_if_unused()


def test_nothing_starts_by_itself_with_no_pack_ready_or_one_being_put_in_place(puck, unused):
    later(unused, 7200)
    assert not unused.updater._start_if_unused(), "not looked yet"
    unused.updater._look()
    assert unused.updater._busy.acquire(blocking=False)
    try:
        assert not unused.updater._start_if_unused(), "a tap is being done"
    finally:
        unused.updater._busy.release()
    (puck.root / ".deploy_stamp").write_text(f"commit: {NEW}\nmade: 2000\n")
    unused.updater._look()
    assert not unused.updater._start_if_unused() and unused.starting == [], "what runs is the newest"


def test_a_pack_that_needs_a_service_visit_or_a_restart_does_not_start_by_itself(puck, unused):
    unused.updater._look()
    unused.updater._nothing("service", why=update.SERVICE_WHY, commit=NEW)
    later(unused, 7200)
    assert not unused.updater._start_if_unused()
    unused.updater._look()
    unused.updater._nothing("restart")
    assert not unused.updater._start_if_unused() and unused.starting == []


def test_she_says_it_before_the_app_ends(puck, unused):
    unused.voice.playing = 4
    unused.updater._look()
    later(unused, 3600)
    assert unused.updater._start_if_unused()
    assert unused.voice.playing == 0, "the restart waited for her words"


def test_only_a_start_from_a_pack_goes_on_asking(puck):
    waits = []
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key,
                      wait=waits.append)
    try:
        updater.start()
        for _ in range(100):
            if "update.ready" in puck.states():
                break
            threading.Event().wait(0.05)
        assert not [thread for thread in threading.enumerate() if thread.name == "update-prove"] and waits == []
        puck.heard.clear()
        unproven(puck)
        updater.start()
        for _ in range(100):
            if "update.installed" in puck.states() and not [t for t in threading.enumerate() if t.name == "update-prove"]:
                break
            threading.Event().wait(0.05)
    finally:
        updater.close()
    assert puck.states().count("update.installed") == 1 and waits[:1] == [60]


def put_back_here(puck, why: str = "it did not finish starting", times: int = 1, sha256: str = "") -> None:
    kept = puck.root / "data" / "update_put_back"
    kept.parent.mkdir(exist_ok=True)
    with kept.open("a") as out:
        for _ in range(times):
            out.write("\t".join([sha256 or puck.published.says["sha256"], NEW, OLD, "2026-12-14T21:03:00Z", why]) + "\n")


def test_a_pack_that_was_put_back_here_is_not_offered_again(puck):
    put_back_here(puck)
    puck.updater._look()
    assert puck.heard == [("looking", {}),
                          ("refused", {"why": "it did not start here and was put back", "put_back": True,
                                       "commit": NEW, "when": "2026-12-14T21:03:00Z"}),
                          ("update.ready", "")]


def test_a_tap_does_not_fetch_a_pack_that_was_put_back_here(puck):
    put_back_here(puck)
    puck.updater._apply()
    assert puck.heard == [("failed", {"why": "it did not start here and was put back"}), ("update.failed", "")]
    assert runs(puck.root) == "old" and PACK_AT not in puck.published.asked


def test_another_pack_than_the_one_that_was_put_back_is_offered(puck):
    put_back_here(puck, sha256="d" * 64)
    puck.updater._look()
    assert puck.states() == ["looking", "ready", "update.ready"]


@pytest.mark.parametrize("why, times, taken", [
    ("it could not look for an update", 1, True), ("it could not look for an update", 2, True),
    ("it could not look for an update", 3, False), ("it stood still while it started", 1, False),
    ("it did not finish starting", 1, False),
])
def test_a_pack_that_could_not_look_is_forgiven_twice_because_a_network_that_is_down_does_that_too(puck, why, times, taken):
    put_back_here(puck, why, times)
    puck.updater._look()
    assert puck.states() == ["looking", "ready" if taken else "refused", "update.ready"]


def test_a_pack_that_once_failed_its_start_is_not_forgiven_for_the_times_it_could_not_look(puck):
    put_back_here(puck, "it could not look for an update")
    put_back_here(puck, "it did not finish starting")
    put_back_here(puck, "it could not look for an update")
    assert not_again(puck.published.says["sha256"], put_back_in(puck.root / "data" / "update_put_back")).why == \
        "it could not look for an update"
    puck.updater._look()
    assert puck.states() == ["looking", "refused", "update.ready"]


def test_a_line_of_the_put_back_file_that_cannot_be_read_is_left_out(tmp_path):
    kept = tmp_path / "update_put_back"
    assert put_back_in(kept) == []
    kept.write_text(f"{CHECKSUM}\t{NEW}\t{OLD}\t2026-12-14T21:03:00Z\tit did not finish starting\n"
                    "half a line\n\n"
                    f"not-a-checksum\t{NEW}\t{OLD}\t2026-12-14T21:03:00Z\twhy\n"
                    f"{CHECKSUM}\t\t\t\tit could not look for an update\n")
    assert [(line.commit, line.why) for line in put_back_in(kept)] == \
        [(NEW, "it did not finish starting"), ("", "it could not look for an update")]


def test_what_was_put_back_is_kept_with_the_tree_that_runs():
    """In data/, which goes with whichever tree runs and which a reset erases with everything else."""
    assert update.PUT_BACK.parent == update.DATA_DIR and "data" in update.KEPT


# --- looking, and a tap ---------------------------------------------------------

def test_a_newer_pack_that_is_signed_by_us_is_offered(puck):
    puck.updater._look()
    assert puck.heard == [("looking", {}), ("ready", {"commit": NEW, "size": puck.published.says["size"]}),
                          ("update.ready", NEW)]
    assert puck.published.asked == [ADDRESS, ADDRESS + ".sig"], "the pack is not fetched to look"


def test_a_puck_with_no_address_says_so_and_asks_nobody(puck):
    puck.url.unlink()
    puck.updater._look()
    assert puck.heard == [("off", {}), ("update.ready", "")] and puck.published.asked == []
    puck.url.write_text("http://updates.example/aura/manifest.json\n")
    puck.heard.clear()
    puck.updater._look()
    assert puck.heard == [("off", {}), ("update.ready", "")] and puck.published.asked == [], "an address that is not https"


def test_what_runs_already_or_was_made_before_it_is_not_offered(puck):
    puck.published.says["made"] = 1000
    puck.published.sign()
    puck.updater._look()
    assert puck.heard[1:] == [("current", {}), ("update.ready", "")], "an old manifest, served again"
    puck.published.says.update(commit=OLD, made=2000)
    puck.published.sign()
    puck.heard.clear()
    puck.updater._look()
    assert puck.heard[1:] == [("current", {}), ("update.ready", "")]


def test_a_manifest_that_cannot_be_fetched_is_said_to_be_out_of_reach(puck):
    del puck.published.at[ADDRESS + ".sig"]
    puck.updater._look()
    assert puck.heard == [("looking", {}), ("unreachable", {}), ("update.ready", "")]


def test_a_manifest_that_is_not_signed_by_us_is_not_offered(puck, somebody_elses):
    puck.published.sign(somebody_elses[0])
    puck.updater._look()
    assert puck.heard == [("looking", {}), ("refused", {"why": "the update file is not signed by us"}),
                          ("update.ready", "")]


def test_a_manifest_changed_after_it_was_signed_is_not_offered(puck):
    """Somebody who answers at the address, with our old manifest and signature to hand."""
    manifest = puck.published.at[ADDRESS]
    puck.published.at[ADDRESS] = manifest.replace(PACK_AT.encode(), b"https://elsewhere.example/their.tar")
    puck.updater._look()
    assert puck.states() == ["looking", "refused", "update.ready"]
    puck.heard.clear()
    puck.updater._apply()
    assert puck.states() == ["failed", "update.failed"] and "restart" not in puck.states()
    assert runs(puck.root) == "old" and puck.published.asked.count(PACK_AT) == 0, "their pack is not even fetched"


def test_a_tap_fetches_the_pack_puts_it_in_place_and_starts_the_app_again(puck):
    puck.updater._apply()
    size = puck.published.says["size"]
    assert puck.heard == [("downloading", {"done": 0, "of": size}), ("downloading", {"done": size // 2, "of": size}),
                          ("downloading", {"done": size, "of": size}), ("installing", {}), ("preparing", {}),
                          ("restarting", {}), ("restart", "")]
    assert runs(puck.root) == "new"
    stamp = (puck.root / ".deploy_stamp").read_text()
    assert (commit_of(stamp), since_of(stamp)) == (NEW, 2000)
    # The pack's tree was made ready before it was put in place, with the models where the running tree's are.
    assert [(tree.name, marker, models) for tree, marker, models in puck.prepared] == \
        [("LedgerAI.next", "new", puck.root / "models")]
    # And it is kept for apply, by its checksum, with the manifest and signature it was taken by.
    checksum = puck.published.says["sha256"]
    assert f"sha256: {checksum}" in stamp.splitlines()
    kept = puck.root / "data" / "update"
    assert sorted(path.name for path in kept.iterdir()) == [f"{checksum}.json", f"{checksum}.json.sig", f"{checksum}.tar"]
    assert update.digest_of(kept / f"{checksum}.tar") == checksum
    assert update.signed((kept / f"{checksum}.json").read_bytes(), (kept / f"{checksum}.json.sig").read_bytes(), puck.updater._key)
    assert (puck.root / ".env").read_text().startswith("TELEGRAM_BOT_TOKEN="), "what the pack does not carry"
    assert (puck.root / ".update_pending").is_file()
    assert (puck.root.parent / "LedgerAI.previous" / "aura" / "marker.txt").read_text() == "old"
    assert not (puck.root.parent / "LedgerAI.pack").exists(), "what was downloaded is not left beside the tree"
    # Looked at again from the new tree, the same pack is what runs.
    puck.heard.clear()
    puck.updater._look()
    assert puck.states() == ["looking", "current", "update.ready"]


def test_a_pack_whose_environment_or_models_cannot_be_made_is_not_put_in_place(puck):
    """The making is done before the swap, so a puck without the network for it goes on as it was,
    and the pack is not burnt: nothing was put back, and a tap later takes it."""
    puck.making["why"] = "its environment or its models could not be made"
    puck.updater._apply()
    assert puck.heard[-2:] == [("failed", {"why": "its environment or its models could not be made"}), ("update.failed", "")]
    assert runs(puck.root) == "old" and not (puck.root / ".update_pending").exists()
    assert not (puck.root.parent / "LedgerAI.next").exists() and not (puck.root.parent / "LedgerAI.previous").exists()
    assert not (puck.root / "data" / "update").exists() and put_back_lines(puck.root) == []
    puck.making["why"] = ""
    puck.updater._apply()
    assert runs(puck.root) == "new"


def test_a_pack_that_needs_a_newer_apply_needs_a_service_visit(puck):
    """A pack says which version of setup/apply.sh it needs; a puck whose own is older (or has none,
    as the Orin NX before its one password) does not take it, by a look or by a tap."""
    puck.published.says["needs_apply"] = 1
    puck.published.sign()
    puck.updater._look()
    assert puck.heard[-2:] == [("service", {"why": update.SERVICE_WHY, "commit": NEW}), ("update.ready", "")]
    puck.updater._apply()
    assert puck.heard[-2:] == [("failed", {"why": update.SERVICE_WHY}), ("update.failed", "")]
    assert runs(puck.root) == "old"
    puck.apply_file.write_text("#!/bin/bash\nset -u\nAPPLY_VERSION=1\n")
    puck.heard.clear()
    puck.updater._look()
    assert puck.states()[-2:] == ["ready", "update.ready"]


MID = "c" * 40
BRIDGE_AT = "https://updates.example/aura/pack-bridge.tar"


def with_a_bridge(puck, ours, needs_apply: int = 1, made: int = 1_500, signer: Path | None = None) -> str:
    """The published pack needs apply 2, and carries the pack of MID that brings it: that pack's own signed
    manifest and signature, as ops/pack_update.sh --bridge puts them in. The bridge's checksum."""
    bridge, checksum = _pack(puck.tmp, "bridge.tar", "bridge")
    said = {"commit": MID, "made": made, "sha256": checksum, "size": bridge.stat().st_size, "url": BRIDGE_AT,
            "needs_apply": needs_apply}
    manifest = (json.dumps(said) + "\n").encode()
    signature = signature_of(manifest, signer or ours[0], puck.tmp)
    puck.published.says.update(needs_apply=2, bridge={"manifest": base64.b64encode(manifest).decode(),
                                                     "signature": base64.b64encode(signature).decode()})
    puck.published.sign()
    puck.published.at[BRIDGE_AT] = bridge.read_bytes()
    puck.apply_file.write_text("#!/bin/bash\nAPPLY_VERSION=1\n")
    return checksum


def test_a_pack_that_needs_a_newer_apply_brings_the_pack_that_brings_it_and_is_taken_after_a_restart(puck, ours):
    """No hand at the board: the bridge is taken by a tap, its apply is put in place by promote at the
    first start after it was proven, and the pack itself is taken by the next tap."""
    checksum = with_a_bridge(puck, ours)
    puck.updater._look()
    assert puck.heard[-2:] == [("ready", {"commit": MID, "size": (puck.tmp / "bridge.tar").stat().st_size}), ("update.ready", MID)]
    puck.updater._apply()
    assert runs(puck.root) == "bridge" and ("restart", "") in puck.heard
    assert f"commit: {MID}\n" in (puck.root / ".deploy_stamp").read_text()
    # What apply checks the kept pack with is the bridge's own signed manifest, which names it.
    kept = puck.root / "data" / "update"
    said = json.loads((kept / f"{checksum}.json").read_bytes())
    assert said["commit"] == MID and said["sha256"] == checksum
    assert update.signed((kept / f"{checksum}.json").read_bytes(), (kept / f"{checksum}.json.sig").read_bytes(), ours[1])
    # Proven, its install left its apply staged: the pack is not taken before the start that puts it in place.
    (puck.root / ".update_pending").unlink()
    puck.staged.mkdir()
    (puck.staged / "pack").write_text(checksum + "\n")
    (puck.staged / "apply").write_text("#!/bin/bash\nAPPLY_VERSION=2\n")
    puck.heard.clear()
    puck.updater._look()
    assert puck.states() == ["looking", "restart", "update.ready"]
    puck.updater._apply()
    assert puck.heard[-2:] == [("failed", {"why": "the device has to be started again first, to finish the update before"}),
                               ("update.failed", "")]
    # Started again: promote put the apply in place.
    shutil.move(puck.staged / "apply", puck.apply_file)
    shutil.rmtree(puck.staged)
    puck.heard.clear()
    puck.updater._look()
    assert puck.states()[-2:] == ["ready", "update.ready"] and puck.heard[-1] == ("update.ready", NEW)
    puck.updater._apply()
    assert runs(puck.root) == "new"


@pytest.mark.parametrize("spoil", ["not ours", "needs more itself", "older than what runs"])
def test_a_bridge_that_cannot_be_taken_is_a_service_visit(puck, ours, somebody_elses, spoil):
    with_a_bridge(puck, ours, signer=somebody_elses[0] if spoil == "not ours" else None,
                  needs_apply=2 if spoil == "needs more itself" else 1, made=900 if spoil == "older than what runs" else 1_500)
    puck.updater._look()
    assert puck.heard[-2:] == [("service", {"why": update.SERVICE_WHY, "commit": NEW}), ("update.ready", "")]
    puck.updater._apply()
    assert puck.heard[-2:] == [("failed", {"why": update.SERVICE_WHY}), ("update.failed", "")]
    assert runs(puck.root) == "old"


def test_restart_to_finish_is_said_while_a_proven_packs_way_back_waits_for_promote(puck):
    (puck.root / ".deploy_stamp").write_text(f"commit: {OLD}\nmade: 1000\nsha256: {'d' * 64}\n")
    puck.published.says["made"] = 1000
    puck.published.sign()
    puck.staged.mkdir()
    (puck.staged / "pack").write_text("d" * 64 + "\n")
    puck.updater._look()
    assert puck.states()[-2:] == ["restart", "update.ready"]
    (puck.root / ".update_pending").write_text("d" * 64 + "\n")
    puck.heard.clear()
    puck.updater._look()
    assert "restart" not in puck.states(), "a pack that is not proven: promote lets go of what it staged if it is put back"
    (puck.root / ".update_pending").unlink()
    (puck.staged / "pack").write_text("e" * 64 + "\n")
    puck.heard.clear()
    puck.updater._look()
    assert "restart" not in puck.states(), "staged by a pack that does not run here"


def test_no_restart_is_asked_for_where_the_timer_puts_a_proven_packs_way_back_in_place(puck):
    """aura-promote.timer runs promote every minute while the app runs: what is staged needs no restart."""
    (puck.root / ".deploy_stamp").write_text(f"commit: {OLD}\nmade: 1000\nsha256: {'d' * 64}\n")
    puck.published.says["made"] = 1000
    puck.published.sign()
    puck.staged.mkdir()
    (puck.staged / "pack").write_text("d" * 64 + "\n")
    puck.updater._promote_timer = puck.tmp / "aura-promote.timer"
    puck.updater._promote_timer.write_text("[Timer]\n")
    puck.updater._look()
    assert puck.states()[-2:] == ["current", "update.ready"]
    puck.restart_note.parent.mkdir(parents=True)
    puck.restart_note.write_text("the kernel's command line changed\n")
    puck.heard.clear()
    puck.updater._look()
    assert puck.states()[-2:] == ["restart", "update.ready"], "a new kernel line still needs the board started again"


MOVED = "https://elsewhere.example/aura/manifest.json"


def published_at(puck, address: str, private: Path, **says) -> None:
    """A signed update file at another address too, as the place the update moved to serves it."""
    manifest = (json.dumps({**puck.published.says, **says}) + "\n").encode()
    puck.published.at[address] = manifest
    puck.published.at[address + ".sig"] = signature_of(manifest, private, puck.tmp)


def test_a_signed_update_file_that_moved_is_followed_and_the_address_before_kept(puck, ours):
    puck.published.says["moved_to"] = MOVED
    puck.published.sign()
    published_at(puck, MOVED, ours[0], commit="c" * 40, made=3_000)
    puck.updater._look()
    assert puck.url.read_text() == MOVED + "\n"
    assert (puck.tmp / "url.backup").read_text() == ADDRESS + "\n"
    assert puck.heard[-1] == ("update.ready", "c" * 40), "the pack offered is the one where it moved to"
    puck.heard.clear()
    puck.updater._look()
    assert puck.published.asked[-2:] == [MOVED, MOVED + ".sig"] and puck.heard[-1] == ("update.ready", "c" * 40)
    assert (puck.tmp / "url.backup").read_text() == ADDRESS + "\n"


@pytest.mark.parametrize("there", ["nothing", "not signed by us", "unreadable"])
def test_a_move_to_where_no_good_update_file_is_is_not_followed(puck, ours, somebody_elses, there):
    puck.published.says["moved_to"] = MOVED
    puck.published.sign()
    if there == "not signed by us":
        published_at(puck, MOVED, somebody_elses[0])
    if there == "unreadable":
        published_at(puck, MOVED, ours[0], url="http://elsewhere.example/pack.tar")
    puck.updater._look()
    assert puck.url.read_text() == ADDRESS + "\n" and not (puck.tmp / "url.backup").exists()
    assert puck.heard[-1] == ("update.ready", NEW), "the pack where it is still is offered"


def test_an_address_moved_to_that_is_not_https_refuses_the_update_file(ours):
    said = {"commit": NEW, "made": 2000, "sha256": "a" * 64, "size": 10, "url": "https://example.org/p.tar"}
    assert update.offer_in(json.dumps(said).encode()).moved_to == ""
    assert update.offer_in(json.dumps(dict(said, moved_to=MOVED)).encode()).moved_to == MOVED
    for spoilt in ("http://elsewhere.example/m.json", "https://a b", "ftp://x"):
        with pytest.raises(update.Refused):
            update.offer_in(json.dumps(dict(said, moved_to=spoilt)).encode())


def test_a_bridge_in_a_manifest_is_read_or_the_manifest_is_refused():
    said = {"commit": NEW, "made": 2000, "sha256": "a" * 64, "size": 10, "url": "https://example.org/p.tar"}
    assert update.offer_in(json.dumps(said).encode()).bridge is None
    bridge = {"manifest": base64.b64encode(b"{}").decode(), "signature": base64.b64encode(b"sig").decode()}
    assert update.offer_in(json.dumps(dict(said, bridge=bridge)).encode()).bridge == (b"{}", b"sig")
    for spoilt in ({"manifest": "not base64!", "signature": ""}, {"manifest": ""}, "a string"):
        with pytest.raises(update.Refused):
            update.offer_in(json.dumps(dict(said, bridge=spoilt)).encode())


def test_the_version_of_apply_is_read_from_the_file_the_install_puts_there(tmp_path):
    assert update.apply_version(tmp_path / "none") == 0
    assert update.apply_version(REPO / "setup" / "apply.sh") >= 1
    (tmp_path / "other").write_text("APPLY_VERSION=x\n")
    assert update.apply_version(tmp_path / "other") == 0


def test_a_manifest_of_before_needs_no_apply(ours):
    said = {"commit": NEW, "made": 2000, "sha256": "a" * 64, "size": 10, "url": "https://example.org/p.tar"}
    assert update.offer_in(json.dumps(said).encode()).needs_apply == 0
    assert update.offer_in(json.dumps(dict(said, needs_apply=2)).encode()).needs_apply == 2
    with pytest.raises(update.Refused):
        update.offer_in(json.dumps(dict(said, needs_apply="two")).encode())


def test_restart_to_finish_is_said_until_the_board_is_started_again(puck):
    """apply leaves a note in /run when the kernel's command line changed; /run is new at each start of the board."""
    puck.published.says["made"] = 1000
    puck.published.sign()
    puck.updater._look()
    assert puck.states()[-2:] == ["current", "update.ready"]
    puck.restart_note.parent.mkdir(parents=True)
    puck.restart_note.write_text("the kernel's command line changed\n")
    puck.heard.clear()
    puck.updater._look()
    assert puck.states() == ["looking", "restart", "update.ready"]


def test_the_pack_that_runs_is_kept_beside_the_new_one_and_no_other(tmp_path):
    kept = tmp_path / "data" / "update"
    pack = tmp_path / "pack.tar"
    for checksum in ("a" * 64, "b" * 64, "c" * 64):
        pack.write_bytes(checksum.encode())
        update.keep_pack(pack, b"{}", b"sig", checksum, kept, also="b" * 64 if checksum == "c" * 64 else "")
    assert sorted(path.name for path in kept.iterdir()) == sorted(
        f"{checksum}{end}" for checksum in ("b" * 64, "c" * 64) for end in (".tar", ".json", ".json.sig"))
    assert (kept / f"{'c' * 64}.tar").read_bytes() == b"c" * 64


@pytest.mark.parametrize("changed, why", [
    ({"sha256": "0" * 64}, "the pack does not match"),
    ({"size": 5}, "the pack is not the size the update file says"),
    ({"made": 1000}, "what is published is not newer than what runs"),
], ids=["another checksum", "another size", "not newer"])
def test_a_pack_that_is_not_what_the_signed_manifest_says_is_not_put_in_place(puck, changed, why):
    puck.published.says.update(changed)
    puck.published.sign()
    puck.updater._apply()
    assert puck.heard[-2:] == [("failed", {"why": why}), ("update.failed", "")]
    assert runs(puck.root) == "old" and not (puck.root.parent / "LedgerAI.previous").exists()
    assert not (puck.root.parent / "LedgerAI.pack").exists()


def test_a_pack_that_cannot_be_fetched_leaves_the_tree_as_it_was(puck):
    del puck.published.at[PACK_AT]
    puck.updater._apply()
    assert puck.states()[-2:] == ["failed", "update.failed"] and runs(puck.root) == "old"


def test_a_second_tap_while_a_pack_is_put_in_place_does_nothing(puck):
    assert puck.updater._busy.acquire(blocking=False)
    try:
        puck.updater._apply()
        puck.updater._look()
    finally:
        puck.updater._busy.release()
    assert puck.heard == [] and puck.published.asked == []


# --- the network ----------------------------------------------------------------

@pytest.mark.parametrize("address", ["http://updates.example/pack.tar", "file:///etc/passwd", "ftp://updates.example/x"])
def test_nothing_is_asked_of_an_address_that_is_not_https(tmp_path, address):
    with pytest.raises(Refused):
        update._fetch(address, 10)
    with pytest.raises(Refused):
        update._download(address, tmp_path / "pack", 10, lambda done: None)
    assert not (tmp_path / "pack").exists()


def test_an_https_address_that_sends_on_to_one_that_is_not_is_not_followed():
    asked = urllib.request.Request(PACK_AT)
    with pytest.raises(urllib.error.HTTPError):
        update._HttpsOnly().redirect_request(asked, None, 302, "Found", {}, "http://elsewhere.example/pack.tar")
    on = update._HttpsOnly().redirect_request(asked, None, 302, "Found", {}, "https://elsewhere.example/pack.tar")
    assert on.full_url == "https://elsewhere.example/pack.tar"
    assert any(isinstance(handler, update._HttpsOnly) for handler in update._OPENER.handlers)


def test_no_proxy_is_taken_from_the_environment():
    proxies = [handler for handler in update._OPENER.handlers if isinstance(handler, urllib.request.ProxyHandler)]
    assert [handler.proxies for handler in proxies] in ([], [{}])


class _Served(http.server.BaseHTTPRequestHandler):
    """A server of three things: a file, a file of 5000 bytes, and an address that sends on to http."""

    def do_GET(self):
        if self.path == "/sent_on":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/manifest.json")
            self.end_headers()
            return
        body = b"0123456789" * (500 if self.path == "/large" else 1)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def https_server(tmp_path):
    """A server on this machine that speaks TLS with a certificate made for the test, and its address."""
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-keyout", str(tmp_path / "tls.key"), "-out", str(tmp_path / "tls.crt"), "-days", "2",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, capture_output=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Served)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "tls.crt", tmp_path / "tls.key")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"https://127.0.0.1:{server.server_address[1]}", tmp_path / "tls.crt"
    server.shutdown()
    server.server_close()


@pytest.fixture
def trusted(https_server, monkeypatch):
    """The same server, with its certificate trusted as a real one is."""
    address, certificate = https_server
    context = ssl.create_default_context(cafile=str(certificate))
    monkeypatch.setattr(update, "_OPENER", urllib.request.build_opener(
        urllib.request.ProxyHandler({}), update._HttpsOnly, urllib.request.HTTPSHandler(context=context)))
    return address


def test_a_server_whose_certificate_nobody_vouches_for_is_asked_nothing(https_server, tmp_path):
    """Https with any certificate would be http: whoever stands between could answer."""
    address, _certificate = https_server
    with pytest.raises(urllib.error.URLError) as refused:
        update._fetch(address + "/manifest.json", 100)
    assert isinstance(refused.value.reason, ssl.SSLCertVerificationError)
    with pytest.raises(urllib.error.URLError):
        update._download(address + "/manifest.json", tmp_path / "pack", 100, lambda done: None)


def test_what_is_at_an_address_is_fetched_as_far_as_such_a_file_may_be_long(trusted, tmp_path):
    assert update._fetch(trusted + "/manifest.json", 10) == b"0123456789"
    with pytest.raises(Refused):
        update._fetch(trusted + "/manifest.json", 9)
    told = []
    update._download(trusted + "/large", tmp_path / "pack", 5000, told.append)
    assert (tmp_path / "pack").read_bytes() == b"0123456789" * 500 and told[-1] == 5000
    with pytest.raises(Refused):
        update._download(trusted + "/large", tmp_path / "pack", 4999, lambda done: None)


def test_an_address_that_sends_on_to_http_is_not_followed_on_the_wire(trusted):
    with pytest.raises(urllib.error.HTTPError) as refused:
        update._fetch(trusted + "/sent_on", 100)
    assert "not https" in str(refused.value)


class _Cuts(http.server.BaseHTTPRequestHandler):
    """A pack of 5000 bytes. The first request for /cut sends 2000 and closes. Later requests, and
    a Range request, send the rest. /moved sends the reader on to /cut, as a release does."""

    body = b"0123456789" * 500
    cuts = {"left": 1}

    def do_GET(self):
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/cut")
            self.end_headers()
            return
        start = 0
        asked = self.headers.get("Range", "")
        if asked.startswith("bytes="):
            start = int(asked.split("=", 1)[1].split("-", 1)[0] or 0)
        piece = self.body[start:]
        if self.path == "/cut" and self.cuts["left"] and not asked:
            self.cuts["left"] -= 1
            self.send_response(200)
            self.send_header("Content-Length", str(len(self.body)))
            self.end_headers()
            self.wfile.write(self.body[:2000])
            return
        if asked:
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(self.body) - 1}/{len(self.body)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(piece)))
        self.end_headers()
        self.wfile.write(piece)

    def log_message(self, *_args):
        pass


@pytest.fixture
def cutting(tmp_path, monkeypatch):
    """The cutting server, trusted, and the pauses between tries taken out."""
    _Cuts.cuts = {"left": 1}
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-keyout", str(tmp_path / "tls.key"), "-out", str(tmp_path / "tls.crt"), "-days", "2",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, capture_output=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Cuts)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "tls.crt", tmp_path / "tls.key")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    trust = ssl.create_default_context(cafile=str(tmp_path / "tls.crt"))
    monkeypatch.setattr(update, "_OPENER", urllib.request.build_opener(
        urllib.request.ProxyHandler({}), update._HttpsOnly, urllib.request.HTTPSHandler(context=trust)))
    monkeypatch.setattr(update, "FETCH_PAUSE_S", 0)
    yield f"https://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_a_download_that_is_cut_is_tried_again_in_the_same_tap_and_resumed(cutting, tmp_path, capsys):
    told = []
    update._download(cutting + "/cut", tmp_path / "pack", 5000, told.append, "a" * 64)
    assert (tmp_path / "pack").read_bytes() == _Cuts.body
    assert told[-1] == 5000
    said = capsys.readouterr().out
    assert "trying again from there" in said
    assert "The pack was fetched: 5000 bytes in" in said
    assert not (tmp_path / "pack.of").exists()


def test_a_range_resume_holds_after_the_address_sends_the_reader_on(cutting, tmp_path):
    """GitHub answers a release's address with a redirect, and the place it sends to with 206."""
    (tmp_path / "pack").write_bytes(_Cuts.body[:2000])
    (tmp_path / "pack.of").write_text(f"sha256: {'b' * 64}\nsize: 5000\n")
    update._download(cutting + "/moved", tmp_path / "pack", 5000, lambda done: None, "b" * 64)
    assert (tmp_path / "pack").read_bytes() == _Cuts.body


def test_a_half_is_kept_when_every_try_fails_and_the_next_call_continues_it(cutting, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(update, "FETCH_TRIES", 1)
    _Cuts.cuts = {"left": 4}
    with pytest.raises(OSError):
        update._download(cutting + "/cut", tmp_path / "pack", 5000, lambda done: None, "c" * 64)
    assert (tmp_path / "pack").read_bytes() == _Cuts.body[:2000]
    assert "kept for the next tap" in capsys.readouterr().out
    _Cuts.cuts = {"left": 0}
    update._download(cutting + "/cut", tmp_path / "pack", 5000, lambda done: None, "c" * 64)
    assert (tmp_path / "pack").read_bytes() == _Cuts.body


def test_a_half_of_another_pack_is_not_resumed(cutting, tmp_path):
    (tmp_path / "pack").write_bytes(b"not this pack")
    (tmp_path / "pack.of").write_text(f"sha256: {'d' * 64}\nsize: 5000\n")
    _Cuts.cuts = {"left": 0}
    update._download(cutting + "/cut", tmp_path / "pack", 5000, lambda done: None, "e" * 64)
    assert (tmp_path / "pack").read_bytes() == _Cuts.body


def test_a_tap_whose_fetch_stops_keeps_the_half_for_the_next_tap(puck, cutting, monkeypatch):
    monkeypatch.setattr(update, "FETCH_TRIES", 1)
    _Cuts.cuts = {"left": 4}
    puck.published.says.update(url=cutting + "/cut", size=5000,
                               sha256=__import__("hashlib").sha256(_Cuts.body).hexdigest())
    puck.published.sign()
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch,
                      restart=lambda: puck.heard.append(("restart", "")), key=puck.updater._key,
                      prepare=lambda tree, models: "", apply_file=puck.apply_file)
    try:
        updater._apply()
    finally:
        updater.close()
    half = puck.root.parent / "LedgerAI.pack"
    assert half.read_bytes() == _Cuts.body[:2000]
    assert puck.states()[-2:] == ["failed", "update.failed"] and runs(puck.root) == "old"


def test_a_pack_larger_than_its_signed_size_is_not_put_in_place(puck, trusted, tmp_path):
    """The real download, from a server that sends more than the manifest was signed for."""
    puck.published.says.update(url=trusted + "/large", size=4000)
    puck.published.sign()
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch,
                      restart=lambda: puck.heard.append(("restart", "")), key=puck.updater._key,
                      prepare=lambda tree, models: "", apply_file=puck.apply_file)
    try:
        updater._apply()
    finally:
        updater.close()
    assert puck.heard[-2:] == [("failed", {"why": "the pack is larger than the update file says"}),
                               ("update.failed", "")]
    assert runs(puck.root) == "old" and not (puck.root.parent / "LedgerAI.pack").exists()


# --- what runs beside the app, in a unit of its own --------------------------------

INGEST = "aura-ingest.service"


def beside(root: Path, runs_from: Path | None, pid: int = 4242, again: str = "always", end=None) -> tuple[list, list]:
    """What the app does at its start with the ingest, systemd and the kernel stood in for: the unit
    runs as `pid` from the folder `runs_from` (None: the kernel does not say). Returns the units it
    ended and the signals it sent."""
    proc = root.parent / "proc"
    (proc / str(pid)).mkdir(parents=True, exist_ok=True)
    link = proc / str(pid) / "cwd"
    if link.is_symlink():
        link.unlink()
    if runs_from is not None:
        link.symlink_to(runs_from)
    sent = []
    ended = update.start_again_what_runs_another_tree(
        root, asked=lambda unit: (pid, again), proc=proc, end=end or (lambda pid, sign: sent.append((pid, sign))))
    return ended, sent


def test_an_ingest_that_runs_from_the_tree_before_is_ended_and_one_that_runs_from_this_tree_is_left(tmp_path, capsys):
    """The Orin NX, 15 December: the pack that brought the reading of web pages was put in place at
    22:16 and the app started from it; the ingest had run since 10:58. The page took a web page at
    22:30, and the ingest wrote "Cannot use ...: .html is not a kind of file that is read"."""
    root = a_new_tree_beside_the_previous(tmp_path)
    assert beside(root, runs_from=root) == ([], []), "started from the tree in place: it has this tree's code"
    assert capsys.readouterr().out == ""
    assert beside(root, runs_from=tmp_path / "LedgerAI.previous") == ([INGEST], [(4242, signal.SIGTERM)])
    assert capsys.readouterr().out == (f"[update] {INGEST} ran from another tree than the one in place, and was ended: "
                                       "its unit starts it again from this one\n")
    # ... and so is one that runs from a pack that was put back, on the start of the tree that is back.
    (tmp_path / "LedgerAI.failed").mkdir()
    assert beside(root, runs_from=tmp_path / "LedgerAI.failed") == ([INGEST], [(4242, signal.SIGTERM)])
    assert update.RUN_BESIDE == (INGEST,)


@pytest.mark.parametrize("pid", [0, 1])
def test_an_ingest_that_is_not_running_is_left_to_its_unit(tmp_path, capsys, pid):
    """Stopped by hand, or between two starts: whenever it starts, it starts from the tree in place.
    And 1 is systemd itself, whatever anything says."""
    root = a_new_tree_beside_the_previous(tmp_path)
    assert beside(root, runs_from=tmp_path / "LedgerAI.previous", pid=pid) == ([], [])
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("again", ["no", "on-failure", ""])
def test_an_ingest_that_its_unit_would_not_start_again_is_not_ended(tmp_path, capsys, again):
    """Old code that reads the documents is better than none: a unit that was installed otherwise is left."""
    root = a_new_tree_beside_the_previous(tmp_path)
    assert beside(root, runs_from=tmp_path / "LedgerAI.previous", again=again) == ([], [])
    assert capsys.readouterr().out == (f"[update] {INGEST} runs from another tree than the one in place, and is left: "
                                       f"its unit would not start it again (Restart={again or 'unknown'})\n")


def test_an_ingest_whose_folder_the_kernel_does_not_say_is_left(tmp_path, capsys):
    root = a_new_tree_beside_the_previous(tmp_path)
    assert beside(root, runs_from=None) == ([], [])
    assert capsys.readouterr().out == (f"[update] Which tree {INGEST} runs from could not be told (FileNotFoundError): "
                                       "it is left as it is\n")


def test_an_ingest_that_ended_by_itself_meanwhile_or_cannot_be_ended_fails_nothing(tmp_path, capsys):
    root = a_new_tree_beside_the_previous(tmp_path)

    def gone(pid, sign):
        raise ProcessLookupError(pid)

    def not_allowed(pid, sign):
        raise PermissionError(pid)

    assert beside(root, runs_from=tmp_path / "LedgerAI.previous", end=gone) == ([], [])
    assert capsys.readouterr().out == "", "its unit starts it from this tree: nothing to say"
    assert beside(root, runs_from=tmp_path / "LedgerAI.previous", end=not_allowed) == ([], [])
    assert capsys.readouterr().out == (f"[update] {INGEST} runs from another tree than the one in place, "
                                       "and could not be ended (PermissionError)\n")


@pytest.mark.skipif(not Path("/proc/self/cwd").exists(), reason="the kernel says no process's folder here (not Linux)")
def test_a_process_started_before_a_pack_is_found_by_the_kernels_word_and_ended(tmp_path):
    """With the real install(), the real guard and real processes: a pack is put in place by renaming
    folders, and a process keeps the folder it was started in, whatever that is called by then."""
    def ingest(folder: Path) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], cwd=folder)

    def at_the_apps_start(process: subprocess.Popen) -> list:
        return update.start_again_what_runs_another_tree(root, asked=lambda unit: (process.pid, "always"))

    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("old")
    pack, checksum = _pack(tmp_path, "pack.tar", "new")
    running = []
    try:
        running.append(ingest(root))
        assert at_the_apps_start(running[0]) == [] and running[0].poll() is None, "no pack: it is left"
        update.install(pack, root, checksum)
        assert runs(root) == "new"
        assert at_the_apps_start(running[0]) == [INGEST]
        assert running[0].wait(timeout=10) == -signal.SIGTERM, "ended as systemd ends it"
        # Its unit starts it from the pack's tree. The pack does not finish its start and is put back ...
        running.append(ingest(root))
        assert at_the_apps_start(running[1]) == [] and running[1].poll() is None
        start(root)
        assert "is put back" in start(root) and runs(root) == "old"
        # ... and the ingest of the pack is not left to read the documents of the tree that is back.
        assert at_the_apps_start(running[1]) == [INGEST]
        assert running[1].wait(timeout=10) == -signal.SIGTERM
        # A tree that was removed since is another tree all the same.
        running.append(ingest(root))
        root.rename(tmp_path / "gone")
        shutil.rmtree(tmp_path / "gone")
        root.mkdir()
        assert at_the_apps_start(running[2]) == [INGEST]
        assert running[2].wait(timeout=10) == -signal.SIGTERM
    finally:
        for process in running:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def test_what_systemd_says_of_a_unit_is_read(monkeypatch):
    monkeypatch.undo()          # the real one, with systemctl stood in for
    asked = []

    def systemctl(command, **how):
        asked.append((command, how))
        return subprocess.CompletedProcess(command, 0, stdout=says, stderr="")

    monkeypatch.setattr(update.subprocess, "run", systemctl)
    says = "MainPID=79618\nRestart=always\n"
    assert update._asked_of_systemd(INGEST) == (79618, "always")
    assert asked[0][0] == ["systemctl", "show", "-p", "MainPID", "-p", "Restart", INGEST], "asking needs no leave"
    assert asked[0][1]["timeout"] == update.SYSTEMD_ANSWERS_S
    says = "Restart=on-failure\nMainPID=0\n"
    assert update._asked_of_systemd(INGEST) == (0, "on-failure")
    for says in ("", "MainPID=\n", "Failed to connect to bus: No such file or directory\n", "MainPID=-1\nRestart=always\n"):
        assert update._asked_of_systemd(INGEST)[0] == 0, says

    def no_systemctl(command, **how):
        raise FileNotFoundError(command[0])

    def systemd_does_not_answer(command, **how):
        raise subprocess.TimeoutExpired(command, how["timeout"])

    for cannot in (no_systemctl, systemd_does_not_answer):
        monkeypatch.setattr(update.subprocess, "run", cannot)
        assert update._asked_of_systemd(INGEST) == (0, ""), "a machine without systemd: nothing runs beside the app"


def test_every_start_of_the_app_has_the_ingest_run_from_its_tree(puck, capsys):
    """At the start, and not when a pack is put in place: the app that puts a pack in place is the
    one before, so only the pack's own start can do what the pack brings; and a start is also what
    follows a pack that was put back."""
    looked = threading.Event()
    seen = []

    def beside_the_app(root):
        seen.append((root, threading.current_thread() is threading.main_thread()))
        looked.set()

    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch, key=puck.updater._key, beside=beside_the_app)
    updater._on_look = puck.updater._on_look = lambda **_kw: None      # the look for a pack is other tests'
    try:
        assert seen == [], "not before the start"
        updater.start()
        assert looked.wait(5) and seen == [(puck.root, False)], "systemd is asked, which may take: not on the thread that starts her"
    finally:
        updater.close()
    # Without one given it is the module's own, which asks systemd (here: nothing runs beside the app).
    asked = []
    looked.clear()
    import device.update as module
    real = module._asked_of_systemd
    module._asked_of_systemd = lambda unit: (asked.append(unit), looked.set(), (0, ""))[2]
    try:
        puck.updater.start()
        assert looked.wait(5) and asked == [INGEST]
    finally:
        module._asked_of_systemd = real
    assert "aura-ingest" not in capsys.readouterr().out


def test_the_ingests_unit_is_one_the_app_can_end_and_systemd_starts_again():
    """What ending it rests on: it runs as the app's account (no leave is needed to end one's own
    process), systemd starts it again whenever it ends, and its folder is the tree, which is how it
    is told from which tree it was started. And it ends in order when it is told to."""
    unit = (REPO / "setup" / "units" / "aura-ingest.service.in").read_text()
    app = (REPO / "setup" / "units" / "aura4.service.in").read_text()
    for line in ("\nUser=@AURA_USER@\n", "\nRestart=always\n", "\nWorkingDirectory=@AURA_REPO_DIR@\n"):
        assert line in unit, line.strip()
    assert "\nUser=@AURA_USER@\n" in app
    assert "aura-ingest.service" in (REPO / "ops" / "jetson.conf").read_text(), "the unit's name, as the board has it"
    # The ingest the unit runs, found as the unit finds it: by the script of the tree it names.
    assert "\nExecStart=@AURA_REPO_DIR@/boot/start_ingest.sh\n" in unit
    script = (REPO / "boot" / "start_ingest.sh").read_text()
    named = re.findall(r'^exec "\$AURA_VENV_DIR/bin/python3" -u "\$AURA_REPO_DIR/(aura/\S+\.py)"$', script, re.M)
    assert len(named) == 1, "the script becomes the ingest, so the process systemd names is the one that is ended"
    ingest = (REPO / named[0]).read_text()
    assert "signal.signal(signal.SIGTERM, on_signal)" in ingest
    source = (REPO / "aura" / "device" / "update.py").read_text()
    assert "sudo" not in source.replace("no sudo rule", "") and "systemctl restart" not in source.replace("`systemctl restart`", "")


# --- what must stay true in the source ------------------------------------------

def test_the_key_in_the_tree_is_the_half_that_checks():
    """The half that signs is never in the repo: whoever has it can put code on every puck."""
    key = REPO / "aura" / "device" / "update_key.pub"
    assert key == update.PUBLIC_KEY
    text = key.read_text()
    assert text.startswith("-----BEGIN PUBLIC KEY-----") and "PRIVATE" not in text
    excluded = (REPO / "ops" / "deploy.exclude").read_text()
    assert "*.pub" not in excluded, "a board is given the key with the code"


def test_the_app_is_restarted_by_ending_it_which_needs_no_sudo(monkeypatch):
    """The first updater ran `sudo -n systemctl restart aura4.service`, which the app's account is not
    allowed: the pack would have been put in place and the old code gone on running. The unit starts the
    app again whenever it ends, so ending it is enough, and it ends as it does when systemd stops it."""
    import os
    import signal

    sent = []
    monkeypatch.setattr(update.os, "kill", lambda pid, sign: sent.append((pid, sign)))
    update._restart()
    assert sent == [(os.getpid(), signal.SIGTERM)]
    assert "sudo" not in (REPO / "aura" / "device" / "update.py").read_text().replace("no sudo rule", "")
    unit = (REPO / "setup" / "units" / "aura4.service.in").read_text()
    assert "\nRestart=always\n" in unit, "or an app that ended for an update stays ended"
    assert "signal.signal(signal.SIGTERM, _quit)" in (REPO / "aura" / "aura.py").read_text(), "and it ends in order"
