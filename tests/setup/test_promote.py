"""setup/promote.sh: a pack's own apply, guard and key are put in place once that pack is proven.

Run here as the test's own account, which stands for root (AURA_PROMOTE_OWNER), on a folder that stands for
/usr/local/lib/aura, with keys made with openssl.
"""

import getpass
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PROMOTE = REPO / "setup" / "promote.sh"
PACK = "ab" * 32


def public_key(path: Path) -> None:
    private = path.with_suffix(".pem")
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(private)],
                   check=True, capture_output=True)
    subprocess.run(["openssl", "ec", "-in", str(private), "-pubout", "-out", str(path)], check=True, capture_output=True)


class Puck:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.root = tmp / "LedgerAI"
        self.root.mkdir()
        self.lib = tmp / "usr-local-lib-aura"
        self.lib.mkdir()
        (self.lib / "apply").write_text("#!/bin/bash\nAPPLY_VERSION=1\n")
        (self.lib / "update_guard").write_text("#!/bin/bash\necho the guard before\n")
        public_key(self.lib / "update_key.pub")
        self.staged = self.lib / "staged"
        self.staged.mkdir()
        (self.staged / "apply").write_text('#!/bin/bash\nAPPLY_VERSION=2\n[ "$1" = --version ] && echo "$APPLY_VERSION"\n')
        (self.staged / "update_guard").write_text("#!/bin/bash\necho the guard of the pack\n")
        public_key(self.staged / "update_key.pub")
        (self.lib / "start").write_text("#!/bin/bash\necho the start before\n")
        (self.staged / "start").write_text("#!/bin/bash\necho the start of the pack\n")
        (self.staged / "recovery.sh").write_text("#!/bin/bash\necho restore\n")
        (self.staged / "recovery.py").write_text("offer = 1\n")
        (self.staged / "recovery_page.py").write_text("page = 1\n")
        (self.staged / "recovery_watch").write_text("#!/bin/bash\necho watch\n")
        (self.lib / "screen").mkdir()
        (self.lib / "screen" / "RestorePage.qml").write_text("the look before\n")
        (self.staged / "screen").mkdir()
        (self.staged / "screen" / "RestorePage.qml").write_text("the look of the pack\n")
        (self.staged / "pack").write_text(PACK + "\n")
        self.stamp(PACK)

    def stamp(self, checksum: str) -> None:
        (self.root / ".deploy_stamp").write_text(f"commit: {'c' * 40}\nmade: 2000\nsha256: {checksum}\n")

    def run(self, *watch: str, app: str = "active") -> subprocess.CompletedProcess:
        """`watch` given: run as aura-promote.timer runs it, with the app's unit in the state `app`."""
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        systemctl = bin_dir / "systemctl"
        systemctl.write_text(f'#!/bin/sh\n[ "$1" = is-active ] && echo {app}\n[ "{app}" = active ]\n')
        systemctl.chmod(0o755)
        env = {"PATH": f"{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin", "AURA_PROMOTE_LIB": str(self.lib),
               "AURA_PROMOTE_OWNER": getpass.getuser()}
        command = ["bash", str(PROMOTE), *(["watch", str(self.root), *watch] if watch else [str(self.root)])]
        return subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)

    def in_place(self) -> dict[str, bytes]:
        return {name: (self.lib / name).read_bytes() for name in ("apply", "update_guard", "update_key.pub")}


@pytest.fixture
def puck(tmp_path):
    return Puck(tmp_path)


def test_a_proven_packs_way_back_is_put_in_place_and_the_one_before_kept(puck):
    staged = {name: (puck.staged / name).read_bytes() for name in ("apply", "update_guard", "update_key.pub")}
    before = puck.in_place()
    result = puck.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert puck.in_place() == staged
    assert {name: (puck.lib / f"{name}.previous").read_bytes() for name in before} == before
    assert not puck.staged.exists()
    assert "apply, version 2, from the pack abababab" in result.stdout
    assert os.access(puck.lib / "apply", os.X_OK) and os.access(puck.lib / "update_guard", os.X_OK)
    assert (puck.lib / "start").read_text() == "#!/bin/bash\necho the start of the pack\n"
    assert (puck.lib / "recovery.py").read_text() == "offer = 1\n"
    assert (puck.lib / "screen" / "RestorePage.qml").read_text() == "the look of the pack\n"


def test_it_waits_while_the_pack_is_not_proven(puck):
    (puck.root / ".update_pending").write_text("x\n")
    before = puck.in_place()
    result = puck.run()
    assert result.returncode == 0 and "waits until the pack is proven" in result.stdout
    assert puck.in_place() == before and puck.staged.exists()


def test_a_staged_set_of_a_pack_that_was_put_back_is_let_go(puck):
    puck.stamp("cd" * 32)
    before = puck.in_place()
    result = puck.run()
    assert result.returncode == 0 and "let go" in result.stdout
    assert puck.in_place() == before and not puck.staged.exists()


@pytest.mark.parametrize("spoil, why", [
    ("older", "older than the 3 in place"),
    ("unread", "apply cannot be read"),
    ("no version", "does not say its version"),
    ("guard", "the guard cannot be read"),
    ("key", "the key is not a public key"),
])
def test_what_does_not_check_stays_staged_and_nothing_in_place_changes(puck, spoil, why):
    if spoil == "older":
        (puck.lib / "apply").write_text("#!/bin/bash\nAPPLY_VERSION=3\n")
    if spoil == "unread":
        (puck.staged / "apply").write_text("#!/bin/bash\nAPPLY_VERSION=2\nif then\n")
    if spoil == "no version":
        (puck.staged / "apply").write_text("#!/bin/bash\necho nothing\n")
    if spoil == "guard":
        (puck.staged / "update_guard").write_text("#!/bin/bash\ncase in\n")
    if spoil == "key":
        (puck.staged / "update_key.pub").write_text("not a key\n")
    before = puck.in_place()
    result = puck.run()
    assert result.returncode == 0 and why in result.stdout, result.stdout
    assert puck.in_place() == before and puck.staged.exists()


def test_a_staged_file_that_is_not_roots_is_not_taken(puck):
    result = subprocess.run(["bash", str(PROMOTE), str(puck.root)], capture_output=True, text=True, timeout=30,
                            env={"PATH": "/usr/bin:/bin", "AURA_PROMOTE_LIB": str(puck.lib), "AURA_PROMOTE_OWNER": "root"})
    assert result.returncode == 0 and "is not root's" in result.stdout
    assert puck.staged.exists() and (puck.lib / "update_guard").read_text() == "#!/bin/bash\necho the guard before\n"


def test_nothing_staged_is_nothing_done(puck):
    shutil.rmtree(puck.staged)
    result = puck.run()
    assert result.returncode == 0 and result.stdout == ""


def test_the_timer_puts_a_proven_packs_set_in_place_while_the_app_runs(puck):
    staged = {name: (puck.staged / name).read_bytes() for name in ("apply", "update_guard", "update_key.pub")}
    result = puck.run("aura4.service")
    assert result.returncode == 0, result.stdout + result.stderr
    assert puck.in_place() == staged and not puck.staged.exists()
    assert "apply, version 2, from the pack abababab" in result.stdout


@pytest.mark.parametrize("app", ["activating", "inactive", "failed"])
def test_the_timer_leaves_it_while_the_app_is_not_running(puck, app):
    """While the app starts, apply may be staging a pack's set; its own start runs promote anyway."""
    before = puck.in_place()
    result = puck.run("aura4.service", app=app)
    assert result.returncode == 0 and result.stdout == ""
    assert puck.in_place() == before and puck.staged.exists()


def test_the_timer_says_nothing_while_the_pack_is_not_proven(puck):
    (puck.root / ".update_pending").write_text(PACK + "\n")
    before = puck.in_place()
    result = puck.run("aura4.service")
    assert result.returncode == 0 and result.stdout == ""
    assert puck.in_place() == before and puck.staged.exists()


def test_the_timer_says_once_a_pack_what_does_not_check(puck):
    (puck.staged / "update_key.pub").write_text("not a key\n")
    first, second = puck.run("aura4.service"), puck.run("aura4.service")
    assert "the key is not a public key" in first.stdout and second.stdout == ""
    assert "the key is not a public key" in puck.run().stdout   # before a start it is said every time
    assert puck.staged.exists()


def test_watch_without_the_apps_unit_does_nothing(puck):
    result = subprocess.run(["bash", str(PROMOTE), "watch", str(puck.root)], capture_output=True, text=True,
                            timeout=30, env={"PATH": "/usr/bin:/bin", "AURA_PROMOTE_LIB": str(puck.lib)})
    assert result.returncode == 0 and "usage" in result.stderr and puck.staged.exists()
