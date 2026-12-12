"""A pack is put in place only when its checksum matches, and a start that
does not finish puts the previous tree back.

The tests stand in for the network. The rollback is the boot script.
"""

import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from core.bus import bus                          # noqa: E402
from device.update import (Updater, commit_of,    # noqa: E402
                           install, is_newer, mark_booted, url_in)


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


def test_a_url_and_a_commit_are_read_as_they_are_written(tmp_path):
    assert url_in(tmp_path / "missing") == ""
    (tmp_path / "url").write_text("not a url\n")
    assert url_in(tmp_path / "url") == ""
    (tmp_path / "url").write_text("https://updates.example/manifest.json\n")
    assert url_in(tmp_path / "url") == "https://updates.example/manifest.json"
    assert commit_of("branch: puck-MVP\ncommit: abcdef\ndeployed_at: yesterday\n") == "abcdef"
    assert is_newer("old", "new") and not is_newer("same", "same") and not is_newer("", "")


def test_a_pack_that_matches_takes_the_trees_place_and_keeps_what_the_pack_does_not_carry(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("old")
    (root / ".env").write_text("TELEGRAM_BOT_TOKEN=123:abc\n")
    (root / "data").mkdir()
    (root / "data" / "note").write_text("kept")
    pack, checksum = _pack(tmp_path, "pack.tar", "new")
    install(pack, root, checksum, commit="newcommit")
    assert (root / "aura" / "marker.txt").read_text() == "new"
    assert (root / ".deploy_stamp").read_text() == "commit: newcommit\n"
    assert (root / ".env").read_text().startswith("TELEGRAM_BOT_TOKEN=")
    assert (root / "data" / "note").read_text() == "kept"
    assert (root / ".update_pending").is_file()
    assert (tmp_path / "LedgerAI.previous" / "aura" / "marker.txt").read_text() == "old"
    with pytest.raises(ValueError):
        install(pack, root, "0" * 64)
    assert (root / "aura" / "marker.txt").read_text() == "new", "a pack that does not match is not put in place"


def test_a_pack_with_a_path_outside_the_tree_is_refused(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("old")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        info = tarfile.TarInfo("../outside.txt")
        info.size = 1
        archive.addfile(info, io.BytesIO(b"x"))
    pack = tmp_path / "bad.tar"
    pack.write_bytes(buffer.getvalue())
    with pytest.raises(ValueError):
        install(pack, root, hashlib.sha256(buffer.getvalue()).hexdigest())
    assert (root / "aura" / "marker.txt").read_text() == "old"


def test_a_start_that_does_not_finish_puts_the_previous_tree_back(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("new")
    (root / ".env").write_text("token\n")
    (root / ".update_pending").write_text("1\n")
    (root / ".update_tried").write_text("")
    previous = tmp_path / "LedgerAI.previous"
    (previous / "aura").mkdir(parents=True)
    (previous / "aura" / "marker.txt").write_text("old")
    script = REPO / "boot" / "rollback_update.sh"
    first = subprocess.run(["bash", str(script), str(root)], capture_output=True, text=True)
    assert first.returncode == 0
    assert (root / "aura" / "marker.txt").read_text() == "old"
    assert (root / ".env").read_text() == "token\n"
    assert not (root / ".update_pending").exists()


def test_the_first_boot_of_a_pack_is_marked_and_a_finished_start_clears_it(tmp_path):
    root = tmp_path / "LedgerAI"
    root.mkdir()
    (root / "aura").mkdir()
    (root / ".update_pending").write_text("1\n")
    script = REPO / "boot" / "rollback_update.sh"
    subprocess.run(["bash", str(script), str(root)], check=True)
    assert (root / ".update_tried").is_file() and (root / ".update_pending").is_file()
    assert mark_booted(root) is True, "this was the first start from a new pack"
    assert not (root / ".update_pending").exists() and not (root / ".update_tried").exists()
    assert mark_booted(root) is False, "and the next start is a start like any other"


def test_a_newer_pack_is_offered_and_one_that_does_not_match_is_not_put_in_place(tmp_path):
    root = tmp_path / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / ".deploy_stamp").write_text("commit: old\n")
    pack, checksum = _pack(tmp_path, "pack.tar", "new")
    manifest = {"commit": "newcommit", "sha256": checksum, "url": "http://pack"}
    bad = dict(manifest, sha256="0" * 64)

    def fetch(url, raw=False):
        if url == "http://manifest":
            return json.dumps(manifest).encode() if raw else json.dumps(manifest)
        if url == "http://bad":
            return json.dumps(bad).encode() if raw else json.dumps(bad)
        return pack.read_bytes() if raw else pack.read_bytes().decode("latin1")

    (tmp_path / "url").write_text("http://manifest\n")
    heard = []
    bus.on("update.ready", lambda commit="", **_kw: heard.append(commit))
    made = Updater(root=root, url_file=tmp_path / "url", fetch=fetch, restart=lambda: heard.append("restart"))
    try:
        made._look()
        assert heard == ["newcommit"]
        (tmp_path / "url").write_text("http://bad\n")
        bus.on("update.failed", lambda **_kw: heard.append("failed"))
        made._apply()
        assert "failed" in heard and (root / "aura").is_dir()
        assert not (root / "aura" / "marker.txt").exists()
    finally:
        made.close()


def test_the_app_is_restarted_by_ending_it_which_needs_no_sudo(monkeypatch):
    """The first updater ran `sudo -n systemctl restart aura4.service`, which the app's account is not
    allowed: the pack would have been put in place and the old code gone on running. The unit starts the
    app again whenever it ends, so ending it is enough, and it ends as it does when systemd stops it."""
    import os
    import signal

    from device import update
    sent = []
    monkeypatch.setattr(update.os, "kill", lambda pid, sign: sent.append((pid, sign)))
    update._restart()
    assert sent == [(os.getpid(), signal.SIGTERM)]
    assert "sudo" not in (REPO / "aura" / "device" / "update.py").read_text().replace("no sudo rule", "")
    unit = (REPO / "setup" / "units" / "aura4.service.in").read_text()
    assert "\nRestart=always\n" in unit, "or an app that ended for an update stays ended"
    assert "signal.signal(signal.SIGTERM, _quit)" in (REPO / "aura" / "aura.py").read_text(), "and it ends in order"
