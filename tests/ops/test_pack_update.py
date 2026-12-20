"""ops/pack_update.sh makes, from a commit, the pack a puck is offered, and signs for it.

The script is run for real, in a small repository made for the test, with a
key made for the test. What it writes is then given to the puck's own code
(aura/device/update.py): the signature is checked, the pack is unpacked.
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from core.bus import bus                                        # noqa: E402
from device.update import Updater, commit_of, install, signed   # noqa: E402

pytestmark = pytest.mark.skipif(
    not all(shutil.which(program) for program in ("git", "rsync", "openssl")),
    reason="the script needs git, rsync and openssl")

ADDRESS = "https://updates.example/aura"
PUBLIC = "aura/device/update_key.pub"


def git(repo: Path, *words: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           "-c", "commit.gpgsign=false", *words], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def pack_update(repo: Path, *words: str, key: Path | None = None):
    """Run the script of `repo`. Its HOME is an empty folder, so no key of the machine's is used."""
    env = {**os.environ, "HOME": str(repo.parent / "home")}
    env.pop("AURA_UPDATE_KEY", None)
    if key is not None:
        env["AURA_UPDATE_KEY"] = str(key)
    return subprocess.run(["bash", str(repo / "ops" / "pack_update.sh"), *words],
                          capture_output=True, text=True, env=env)


@pytest.fixture
def repo(tmp_path):
    """A repository with the script, a commit, a key that signs for it, and unfinished work in the folder."""
    repo = tmp_path / "LedgerAI"
    (repo / "ops").mkdir(parents=True)
    (repo / "aura" / "device").mkdir(parents=True)
    (repo / "boot").mkdir()
    (repo / "data").mkdir()
    (repo / "scratch").mkdir()
    for name in ("pack_update.sh", "deploy.exclude"):
        shutil.copy(REPO / "ops" / name, repo / "ops" / name)
    (repo / "aura" / "marker.txt").write_text("first")
    (repo / "boot" / "start_aura.sh").write_text("#!/bin/bash\n")
    (repo / "boot" / "start_aura.sh").chmod(0o755)
    (repo / "data" / "app_settings.json").write_text("{}")      # in git, and still not a puck's to be given
    (repo / "scratch" / "note.md").write_text("a report")
    (repo / "secret.env").write_text("TOKEN=1\n")
    key = tmp_path / "keys" / "update_key.pem"
    made = pack_update(repo, "--new-key", key=key)
    assert made.returncode == 0, made.stderr
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A", "-f")
    git(repo, "commit", "-q", "-m", "first")
    (repo / "aura" / "marker.txt").write_text("second")
    git(repo, "commit", "-q", "-am", "second")
    # What somebody is in the middle of, in the folder and not in any commit.
    (repo / "aura" / "marker.txt").write_text("unfinished")
    (repo / "aura" / "new_file.py").write_text("not written yet")
    (repo / "film.MOV").write_bytes(b"0" * 4096)
    return type("Repo", (), {"path": repo, "key": key, "out": tmp_path / "out", "head": git(repo, "rev-parse", "HEAD"),
                             "first": git(repo, "rev-parse", "HEAD~1")})()


def packed(repo, *more: str):
    done = pack_update(repo.path, ADDRESS, *more, key=repo.key)
    assert done.returncode == 0, done.stderr
    return done


def tar_in(out: Path) -> Path:
    """The pack's tar, which is named after its commit (pack-COMMIT.tar): the one tar of the folder."""
    tars = sorted(out.glob("pack*.tar"))
    assert len(tars) == 1, tars
    return tars[0]


def names_in(pack: Path) -> list[str]:
    with tarfile.open(pack) as archive:
        return archive.getnames()


def test_the_pack_is_the_commit_and_not_the_folder(repo):
    packed(repo, "HEAD", str(repo.out))
    names = names_in(tar_in(repo.out))
    assert "aura/marker.txt" in names and PUBLIC in names and "boot/start_aura.sh" in names
    with tarfile.open(tar_in(repo.out)) as archive:
        assert archive.extractfile("aura/marker.txt").read() == b"second", "the commit's, not what is in the folder"
    assert not [name for name in names if "new_file" in name or name.endswith(".MOV")], "nothing that is not committed"


def test_the_pack_leaves_out_what_a_deploy_leaves_out(repo):
    packed(repo, "HEAD", str(repo.out))
    names = names_in(tar_in(repo.out))
    left_out = [name for name in names if name.split("/")[0] in ("data", "scratch", ".git") or name.endswith(".env")]
    assert left_out == [], "ops/deploy.exclude of the commit"


def test_the_pack_has_only_names_a_puck_unpacks(repo):
    packed(repo, "HEAD", str(repo.out))
    names = names_in(tar_in(repo.out))
    assert not [name for name in names if name in (".", "./") or name.startswith(("./", "/", "._")) or "/._" in name]


def test_the_manifest_says_what_the_pack_is_and_is_signed_with_the_key(repo):
    before = int(time.time())
    said = packed(repo, "HEAD", str(repo.out))
    manifest = (repo.out / "manifest.json").read_bytes()
    pack = tar_in(repo.out).read_bytes()
    told = json.loads(manifest)
    assert sorted(told) == ["commit", "made", "needs_apply", "sha256", "size", "url"]
    assert told["needs_apply"] == 0, "a commit with no setup/apply.sh asks for none"
    assert told["commit"] == repo.head and told["url"] == f"{ADDRESS}/pack-{repo.head[:12]}.tar"
    assert tar_in(repo.out).name == f"pack-{repo.head[:12]}.tar"
    assert told["size"] == len(pack) and told["sha256"] == hashlib.sha256(pack).hexdigest()
    assert before <= told["made"] <= int(time.time())
    assert signed(manifest, (repo.out / "manifest.json.sig").read_bytes(), repo.path / PUBLIC)
    assert not signed(manifest + b" ", (repo.out / "manifest.json.sig").read_bytes(), repo.path / PUBLIC)
    assert repo.key.read_text().strip() not in said.stdout + said.stderr, "the key is never printed"


def test_an_address_that_ends_with_a_slash_is_the_same_address(repo):
    done = pack_update(repo.path, ADDRESS + "/", "HEAD", str(repo.out), key=repo.key)
    assert done.returncode == 0, done.stderr
    assert json.loads((repo.out / "manifest.json").read_text())["url"] == f"{ADDRESS}/pack-{repo.head[:12]}.tar"


def test_another_commit_than_the_last_can_be_packed(repo):
    packed(repo, repo.first, str(repo.out))
    assert json.loads((repo.out / "manifest.json").read_text())["commit"] == repo.first
    with tarfile.open(tar_in(repo.out)) as archive:
        assert archive.extractfile("aura/marker.txt").read() == b"first"


def test_with_no_folder_named_the_pack_goes_to_scratch(repo):
    packed(repo)
    assert (repo.path / "scratch" / "update" / "manifest.json.sig").is_file()


def test_a_puck_unpacks_the_pack_and_a_script_in_it_can_still_be_run(repo, tmp_path):
    packed(repo, "HEAD", str(repo.out))
    told = json.loads((repo.out / "manifest.json").read_text())
    root = tmp_path / "puck" / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("what ran before")
    install(tar_in(repo.out), root, told["sha256"], commit=told["commit"], made=told["made"])
    assert (root / "aura" / "marker.txt").read_text() == "second"
    assert (root / "boot" / "start_aura.sh").stat().st_mode & stat.S_IXUSR, "the boot script is run, not read"
    assert (root / PUBLIC).read_text() == (repo.path / PUBLIC).read_text(), "it can check the next pack"


def test_a_puck_that_looks_at_the_folder_takes_the_pack(repo, tmp_path):
    """The whole way: what the script wrote, served, looked at and put in place by the puck's code."""
    packed(repo, "HEAD", str(repo.out))
    served = {ADDRESS + "/" + name: repo.out / name for name in ("manifest.json", "manifest.json.sig", tar_in(repo.out).name)}
    root = tmp_path / "puck" / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    (root / "aura" / "marker.txt").write_text("what ran before")
    (root / ".deploy_stamp").write_text(f"commit: {repo.first}\ndeployed_at: 2026-12-13T20:34:41Z\n")
    (tmp_path / "url").write_text(ADDRESS + "/manifest.json\n")
    heard = []
    bus.clear()
    bus.on("update.status", lambda state="", **_kw: heard.append(state))
    updater = Updater(root=root, url_file=tmp_path / "url", key=repo.path / PUBLIC,
                      fetch=lambda url, limit: served[url].read_bytes(),
                      download=lambda url, dest, limit, told: shutil.copy(served[url], dest),
                      restart=lambda: heard.append("the app is started again"),
                      prepare=lambda tree, models: "", apply_file=tmp_path / "apply",
                      restart_note=tmp_path / "restart")
    try:
        updater._look()
        updater._apply()
    finally:
        updater.close()
        bus.clear()
    assert heard == ["looking", "ready", "downloading", "installing", "preparing", "restarting",
                     "the app is started again"]
    assert (root / "aura" / "marker.txt").read_text() == "second"
    assert commit_of((root / ".deploy_stamp").read_text()) == repo.head


@pytest.mark.parametrize("address", [
    "http://updates.example/aura", "updates.example/aura", "", 'https://updates.example/a"b',
    "https://updates.example/a b", "https://updates.example/a\\b",
], ids=["http", "no scheme", "nothing", "a quote", "a space", "a backslash"])
def test_an_address_a_puck_would_not_take_is_refused_and_nothing_is_written(repo, address):
    done = pack_update(repo.path, address, "HEAD", str(repo.out), key=repo.key)
    assert done.returncode == 2
    assert not repo.out.exists()


def test_with_no_key_nothing_is_packed_and_the_script_says_how_one_is_made(repo):
    done = pack_update(repo.path, ADDRESS, "HEAD", str(repo.out))
    assert done.returncode == 1 and "--new-key" in done.stderr
    assert not repo.out.exists()


def test_a_key_that_is_not_the_commits_signs_nothing(repo, tmp_path):
    """Signed with another key, the pack would be refused by every puck, and found out only there."""
    other = tmp_path / "other" / "update_key.pem"
    other.parent.mkdir()
    subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-out", str(other)], check=True, capture_output=True)
    done = pack_update(repo.path, ADDRESS, "HEAD", str(repo.out), key=other)
    assert done.returncode == 1 and "not the one" in done.stderr
    assert sorted(path.name for path in repo.out.iterdir()) == []


def test_a_commit_without_the_public_key_is_not_packed(repo):
    """A puck that ran it could check no later pack: it would be the last update it ever took."""
    git(repo.path, "checkout", "-q", "--", "aura/marker.txt")
    git(repo.path, "rm", "-q", PUBLIC)
    git(repo.path, "commit", "-q", "-m", "the key taken out")
    done = pack_update(repo.path, ADDRESS, "HEAD", str(repo.out), key=repo.key)
    assert done.returncode == 1 and PUBLIC in done.stderr
    assert not list(repo.out.glob("pack*.tar"))


def test_a_commit_with_a_link_in_it_is_not_packed(repo):
    """The puck refuses a pack with a link (it could point out of the tree), so it is said here."""
    git(repo.path, "checkout", "-q", "--", "aura/marker.txt")
    (repo.path / "aura" / "link").symlink_to("marker.txt")
    git(repo.path, "add", "aura/link")
    git(repo.path, "commit", "-q", "-m", "a link")
    done = pack_update(repo.path, ADDRESS, "HEAD", str(repo.out), key=repo.key)
    assert done.returncode == 1 and "aura/link" in done.stderr
    assert not list(repo.out.glob("pack*.tar"))


def test_a_name_that_is_no_commit_is_refused(repo):
    done = pack_update(repo.path, ADDRESS, "no-such-commit", str(repo.out), key=repo.key)
    assert done.returncode == 2 and "not a commit" in done.stderr


def test_the_key_is_made_once_for_its_owner_alone_and_never_replaced(repo):
    assert stat.S_IMODE(repo.key.stat().st_mode) == 0o600
    assert stat.S_IMODE(repo.key.parent.stat().st_mode) == 0o700
    assert (repo.path / PUBLIC).read_text().startswith("-----BEGIN PUBLIC KEY-----")
    was = repo.key.read_bytes()
    again = pack_update(repo.path, "--new-key", key=repo.key)
    assert again.returncode == 1 and "not replaced" in again.stderr
    assert repo.key.read_bytes() == was


def test_the_key_that_signs_is_kept_outside_the_repository():
    script = (REPO / "ops" / "pack_update.sh").read_text()
    assert 'key="${AURA_UPDATE_KEY:-$HOME/.aura/update_key.pem}"' in script
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True).stdout.split("\n")
    assert not [name for name in tracked if name.endswith(".pem")]
