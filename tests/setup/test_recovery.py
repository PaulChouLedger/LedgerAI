"""setup/recovery.py: a puck restores itself from the latest signed pack, without the app.

The fetch is stood in for. The signature is checked with openssl, as on the board.
"""

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
RECOVERY = REPO / "setup" / "recovery.py"
START = REPO / "setup" / "recovery_start.sh"
WATCH = REPO / "setup" / "recovery_watch.sh"

spec = importlib.util.spec_from_file_location("recovery", RECOVERY)
recovery = importlib.util.module_from_spec(spec)
sys.modules["recovery"] = recovery
spec.loader.exec_module(recovery)

COMMIT = "a" * 40
ADDRESS = "https://updates.example/aura/manifest.json"
PACK_AT = "https://updates.example/aura/pack-aaaaaaaaaaaa.tar"


def keys(folder: Path) -> tuple[Path, Path]:
    private, public = folder / "key.pem", folder / "key.pub"
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(private)],
                   check=True, capture_output=True)
    subprocess.run(["openssl", "ec", "-in", str(private), "-pubout", "-out", str(public)],
                   check=True, capture_output=True)
    return private, public


def sign(private: Path, data: bytes, folder: Path) -> bytes:
    said, mark = folder / "manifest.json", folder / "manifest.json.sig"
    said.write_bytes(data)
    subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(private), "-out", str(mark), str(said)],
                   check=True, capture_output=True)
    return mark.read_bytes()


def pack_bytes(marker: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as archive:
        data = marker.encode()
        info = tarfile.TarInfo("boot/start_aura.sh")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
        script = b"#!/bin/bash\n"
        info = tarfile.TarInfo("setup/install_board.sh")
        info.size = len(script)
        archive.addfile(info, io.BytesIO(script))
    return buf.getvalue()


class Published:
    def __init__(self, private: Path, folder: Path, marker: str = "new"):
        self.pack = pack_bytes(marker)
        said = {"commit": COMMIT, "made": 2000, "sha256": hashlib.sha256(self.pack).hexdigest(),
                "size": len(self.pack), "url": PACK_AT}
        self.manifest = json.dumps(said).encode()
        self.signature = sign(private, self.manifest, folder)
        self.at = {ADDRESS: self.manifest, ADDRESS + ".sig": self.signature, PACK_AT: self.pack}

    def fetch(self, url: str, limit: int) -> bytes:
        if url not in self.at:
            raise recovery.Unreachable(url)
        body = self.at[url]
        if len(body) > limit:
            raise recovery.Refused("too large")
        return body

    def download(self, url: str, dest: Path, limit: int, told=None, checksum: str = "") -> None:
        dest.write_bytes(self.fetch(url, limit))
        if told:
            told(dest.stat().st_size)


@pytest.fixture
def puck(tmp_path, monkeypatch):
    root = tmp_path / "LedgerAI"
    (root / "data").mkdir(parents=True)
    (root / "boot").mkdir()
    (root / "boot" / "start_aura.sh").write_text("old\n")
    (root / "data" / "update_url").write_text(ADDRESS + "\n")
    (root / "data" / "kept.txt").write_text("the user's\n")
    private, public = keys(tmp_path)
    monkeypatch.setenv("AURA_RECOVERY_KEY", str(public))
    monkeypatch.setenv("AURA_RECOVERY_URL_FILE", str(tmp_path / "no-outside-url"))
    return root, private, public, tmp_path


def test_a_restore_installs_the_signed_pack_even_when_it_is_the_commit_already_named(puck):
    root, private, public, folder = puck
    (root / ".deploy_stamp").write_text(f"commit: {COMMIT}\nmade: 2000\nsha256: {'b' * 64}\n")
    published = Published(private, folder)
    offer = recovery.restore(root, fetch_bytes=published.fetch, download_pack=published.download,
                             prepare=lambda _tree: "")
    assert offer.commit == COMMIT
    assert (root / "boot" / "start_aura.sh").read_text() == "new"
    assert (root / "data" / "kept.txt").read_text() == "the user's\n"
    assert (root / ".update_pending").read_text().strip() == offer.sha256
    assert (root.parent / "LedgerAI.previous" / "boot" / "start_aura.sh").read_text() == "old\n"
    kept = root / "data" / "update"
    assert (kept / f"{offer.sha256}.tar").is_file()
    assert (kept / f"{offer.sha256}.json").is_file() and (kept / f"{offer.sha256}.json.sig").is_file()


def test_the_second_address_is_tried_when_the_first_cannot_be_fetched(puck):
    root, private, public, folder = puck
    (root / "data" / "update_url").write_text("https://down.example/manifest.json\n" + ADDRESS + "\n")
    published = Published(private, folder)
    offer = recovery.look(root, key=public, fetch_bytes=published.fetch)
    assert offer.commit == COMMIT


def test_the_address_outside_the_tree_is_tried_when_data_has_none(puck, tmp_path):
    root, private, public, folder = puck
    (root / "data" / "update_url").unlink()
    outside = tmp_path / "outside-url"
    outside.write_text(ADDRESS + "\n")
    os.environ["AURA_RECOVERY_URL_FILE"] = str(outside)
    published = Published(private, folder)
    offer = recovery.look(root, key=public, fetch_bytes=published.fetch)
    assert offer.commit == COMMIT


def test_an_unsigned_manifest_is_not_taken(puck):
    root, private, public, folder = puck
    published = Published(private, folder)
    published.at[ADDRESS + ".sig"] = b"not ours"
    with pytest.raises(recovery.Unreachable):
        recovery.look(root, key=public, fetch_bytes=published.fetch)
    assert (root / "boot" / "start_aura.sh").read_text() == "old\n"


def _start_lib(tmp_path: Path) -> Path:
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "start").write_bytes(START.read_bytes())
    (lib / "start").chmod(0o755)
    shown = lib / "recovery.sh"
    shown.write_text("#!/bin/bash\necho RESTORE \"$1\"\n")
    shown.chmod(0o755)
    return lib


def _run_start(lib: Path, root: Path, cache: Path, home: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(lib / "start"), str(root)], capture_output=True, text=True, timeout=10,
                          env={**os.environ, "HOME": str(home), "AURA_RECOVERY_CACHE": str(cache)})


def test_the_start_outside_the_tree_shows_restore_when_the_boot_script_is_gone(tmp_path):
    root = tmp_path / "LedgerAI"
    root.mkdir()
    cache = tmp_path / "cache"
    result = _run_start(_start_lib(tmp_path), root, cache, tmp_path)
    assert result.returncode == 0, result.stderr
    assert f"RESTORE {root}" in result.stdout


def test_the_start_outside_the_tree_runs_the_boot_script_when_the_app_can_start(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "boot").mkdir(parents=True)
    boot = root / "boot" / "start_aura.sh"
    boot.write_text("#!/bin/bash\necho APP\n")
    cache = tmp_path / "cache"
    result = _run_start(_start_lib(tmp_path), root, cache, tmp_path)
    assert result.returncode == 0 and "APP" in result.stdout and "RESTORE" not in result.stdout
    assert (cache / "recovery_starts").read_text().strip() == "1"
    assert (cache / "started_outside").is_file()


def test_three_starts_without_a_screen_open_the_restore_page(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "boot").mkdir(parents=True)
    boot = root / "boot" / "start_aura.sh"
    boot.write_text("#!/bin/bash\necho APP\n")
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "recovery_starts").write_text("3\n")
    result = _run_start(_start_lib(tmp_path), root, cache, tmp_path)
    assert "RESTORE" in result.stdout and "APP" not in result.stdout


def test_the_restore_flag_opens_the_restore_page(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "boot").mkdir(parents=True)
    (root / "boot" / "start_aura.sh").write_text("#!/bin/bash\necho APP\n")
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "recovery").write_text("held\n")
    result = _run_start(_start_lib(tmp_path), root, cache, tmp_path)
    assert "RESTORE" in result.stdout and "APP" not in result.stdout


def test_the_watch_asks_for_restore_when_the_screen_has_not_come_up(tmp_path):
    cache = tmp_path / "cache"
    proc = tmp_path / "proc"
    held = subprocess.Popen(["sleep", "30"])
    try:
        pid = str(held.pid)
        (proc / pid).mkdir(parents=True)
        (proc / "uptime").write_text("400.0 0.0\n")
        # Field 22 of /proc/pid/stat is the start time in ticks; 100 ticks is 1 s.
        (proc / pid / "stat").write_text(f"{pid} (python3) S " + "0 " * 18 + "10000 " + "0 " * 10 + "\n")
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        systemctl = bin_dir / "systemctl"
        systemctl.write_text(f"#!/bin/bash\necho {pid}\n")
        systemctl.chmod(0o755)
        result = subprocess.run(["bash", str(WATCH), "aura4.service", "180"], capture_output=True, text=True, timeout=10,
                                env={**os.environ, "HOME": str(tmp_path), "PATH": f"{bin_dir}:/usr/bin:/bin",
                                     "AURA_RECOVERY_CACHE": str(cache), "AURA_RECOVERY_PROC": str(proc)})
        assert result.returncode == 0, result.stderr
        assert (cache / "recovery").is_file()
        assert "restore is asked for" in result.stdout
        held.wait(timeout=5)
        assert held.returncode is not None
    finally:
        if held.poll() is None:
            held.kill()
            held.wait(timeout=5)


def test_the_restore_page_is_drawn_with_the_face_s_kit():
    page = (REPO / "aura" / "screen" / "RestorePage.qml").read_text()
    drawn = (REPO / "setup" / "recovery_page.py").read_text()
    assert "import AuraKit" in page and "GlassRow" in page and "RoundScreen" in page and "Halo" in page
    assert "Look.head" in page and "display: true" in page
    assert "QQuickView" in drawn and "RestorePage.qml" in drawn
    assert "QPushButton" not in drawn and "Sans Serif" not in drawn
    assert 'import PySide6.QtWidgets' not in drawn
    assert "__GL_YIELD" in drawn


def test_the_watch_leaves_a_start_whose_screen_is_up(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "app_up").write_text("")
    result = subprocess.run(["bash", str(WATCH), "aura4.service", "180"], capture_output=True, text=True, timeout=10,
                            env={**os.environ, "HOME": str(tmp_path), "AURA_RECOVERY_CACHE": str(cache)})
    assert result.returncode == 0 and not (cache / "recovery").exists()


def test_a_restore_download_retries_resumes_and_keeps_the_half(tmp_path, monkeypatch, capsys):
    """The same treatment a tap's download has: a cut is tried again, a half of this pack is continued,
    and a half that is still short after every try is kept."""
    body = b"0123456789" * 50
    checksum = hashlib.sha256(body).hexdigest()
    dest = tmp_path / "LedgerAI.pack"
    goes = {"n": 0}

    class Answer:
        def __init__(self, data, status=200, headers=None):
            self._data = data
            self.status = status
            self.headers = headers or {"Content-Length": str(len(data))}
        def read(self, n):
            piece, self._data = self._data[:n], self._data[n:]
            return piece
        def getcode(self):
            return self.status
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    def opened(url, start=0):
        goes["n"] += 1
        if goes["n"] == 1:
            return Answer(body[:20], headers={"Content-Length": str(len(body))})
        rest = body[start:]
        return Answer(rest, 206, {"Content-Length": str(len(rest)),
                                  "Content-Range": f"bytes {start}-{len(body) - 1}/{len(body)}"})

    monkeypatch.setattr(recovery, "_open", opened)
    monkeypatch.setattr(recovery, "FETCH_PAUSE_S", 0)
    recovery.download("https://updates.example/pack.tar", dest, len(body), None, checksum)
    assert dest.read_bytes() == body
    assert "trying again from there" in capsys.readouterr().out

    dest.write_bytes(body[:20])
    (tmp_path / "LedgerAI.pack.of").write_text(f"sha256: {checksum}\nsize: {len(body)}\n")
    goes["n"] = 1
    recovery.download("https://updates.example/pack.tar", dest, len(body), None, checksum)
    assert dest.read_bytes() == body

    def always_cut(url, start=0):
        return Answer(body[:20], headers={"Content-Length": str(len(body))})
    monkeypatch.setattr(recovery, "_open", always_cut)
    monkeypatch.setattr(recovery, "FETCH_TRIES", 1)
    dest.unlink()
    with pytest.raises(OSError):
        recovery.download("https://updates.example/pack.tar", dest, len(body), None, checksum)
    assert dest.read_bytes() == body[:20]
    assert "kept for the next restore" in capsys.readouterr().out


def test_after_the_update_file_moved_the_address_before_is_looked_at_too(tmp_path, monkeypatch):
    """The app writes where the update file moved to in data/update_url, and the address before in
    data/update_url.backup (aura/device/update.py): a restore tries the new first, then the one before."""
    moved, before = "https://elsewhere.example/aura/manifest.json", "https://updates.example/aura/manifest.json"
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "update_url").write_text(moved + "\n")
    (tmp_path / "data" / "update_url.backup").write_text(before + "\n")
    monkeypatch.setenv("AURA_RECOVERY_URL_FILE", str(tmp_path / "none"))
    monkeypatch.delenv("AURA_RECOVERY_URLS", raising=False)
    assert recovery.urls_in(tmp_path)[:2] == [moved, before]
