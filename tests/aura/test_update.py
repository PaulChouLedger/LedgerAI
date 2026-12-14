"""A pack is put in place only when its manifest is signed by us and the pack
matches it, and a start that does not finish puts the previous tree back.

The tests stand in for the network. The signatures are real: made and
checked by the openssl program, with a key made for the tests. The rollback
is the boot script.
"""

import hashlib
import http.server
import io
import json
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
                           install, is_newer, mark_booted, offer_in,
                           signed, since_of, url_in)

OLD, NEW = "a" * 40, "b" * 40
ADDRESS = "https://updates.example/aura/manifest.json"
PACK_AT = "https://updates.example/aura/pack.tar"
ROLLBACK = REPO / "boot" / "rollback_update.sh"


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

    def download(self, url: str, dest: Path, limit: int, told) -> None:
        body = self.fetch(url, limit)
        dest.write_bytes(body)
        told(len(body) // 2)
        told(len(body))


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
    updater = Updater(root=root, url_file=tmp_path / "url", fetch=published.fetch, download=published.download,
                      restart=lambda: heard.append(("restart", "")), key=ours[1])
    yield type("Puck", (), {"root": root, "published": published, "heard": heard, "updater": updater,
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
    assert (root / ".update_pending").is_file()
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


# --- a start that does not finish -----------------------------------------------

def a_new_tree_beside_the_previous(tmp_path: Path) -> Path:
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("new")
    (root / ".env").write_text("token\n")
    (root / ".update_pending").write_text("1\n")
    previous = tmp_path / "LedgerAI.previous"
    (previous / "aura").mkdir(parents=True)
    (previous / "aura" / "marker.txt").write_text("old")
    return root


def start(root: Path) -> str:
    """What the boot script does first, at every start."""
    done = subprocess.run(["bash", str(ROLLBACK), str(root)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def runs(root: Path) -> str:
    return (root / "aura" / "marker.txt").read_text()


def test_a_start_that_does_not_finish_puts_the_previous_tree_back(tmp_path):
    root = a_new_tree_beside_the_previous(tmp_path)
    assert start(root) == "" and runs(root) == "new", "the first start from the pack"
    assert "did not finish starting" in start(root)
    assert runs(root) == "old"
    assert (root / ".env").read_text() == "token\n"
    assert not (root / ".update_pending").exists()
    assert (tmp_path / "LedgerAI.failed" / "aura" / "marker.txt").read_text() == "new"


def test_the_first_boot_of_a_pack_is_marked_and_a_finished_start_clears_it(tmp_path):
    root = tmp_path / "LedgerAI"
    root.mkdir()
    (root / "aura").mkdir()
    (root / ".update_pending").write_text("1\n")
    start(root)
    assert (root / ".update_tried").is_file() and (root / ".update_pending").is_file()
    assert mark_booted(root) is True, "this was the first start from a new pack"
    assert not (root / ".update_pending").exists() and not (root / ".update_tried").exists()
    assert mark_booted(root) is False, "and the next start is a start like any other"


def test_a_start_is_finished_when_everything_is_loaded_and_before_anybody_is_waited_for():
    """The pack stays from boot.complete on. A start that then waits to be opened by its person
    (the lock) is a finished one: turned off and on while it waits, the puck is not put back.
    With the lock inside the boot, as it was on 14 December (`df30b639`), it was."""
    app = (REPO / "aura" / "aura.py").read_text()
    assert 'bus.once("boot.complete", _on_boot_complete)' in app
    finished = app[app.index("def _on_boot_complete"):]
    assert "mark_booted(config.WORKSPACE_ROOT)" in finished
    if "lock.start(" in finished:
        assert finished.index("mark_booted(") < finished.index("lock.start(")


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
                          ("downloading", {"done": size, "of": size}), ("installing", {}), ("restarting", {}),
                          ("restart", "")]
    assert runs(puck.root) == "new"
    stamp = (puck.root / ".deploy_stamp").read_text()
    assert (commit_of(stamp), since_of(stamp)) == (NEW, 2000)
    assert (puck.root / ".env").read_text().startswith("TELEGRAM_BOT_TOKEN="), "what the pack does not carry"
    assert (puck.root / ".update_pending").is_file()
    assert (puck.root.parent / "LedgerAI.previous" / "aura" / "marker.txt").read_text() == "old"
    assert not (puck.root.parent / "LedgerAI.pack").exists(), "what was downloaded is not left beside the tree"
    # Looked at again from the new tree, the same pack is what runs.
    puck.heard.clear()
    puck.updater._look()
    assert puck.states() == ["looking", "current", "update.ready"]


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


def test_a_pack_larger_than_its_signed_size_is_not_put_in_place(puck, trusted, tmp_path):
    """The real download, from a server that sends more than the manifest was signed for."""
    puck.published.says.update(url=trusted + "/large", size=4000)
    puck.published.sign()
    updater = Updater(root=puck.root, url_file=puck.url, fetch=puck.published.fetch,
                      restart=lambda: puck.heard.append(("restart", "")), key=puck.updater._key)
    try:
        updater._apply()
    finally:
        updater.close()
    assert puck.heard[-2:] == [("failed", {"why": "the pack is larger than the update file says"}),
                               ("update.failed", "")]
    assert runs(puck.root) == "old" and not (puck.root.parent / "LedgerAI.pack").exists()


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
