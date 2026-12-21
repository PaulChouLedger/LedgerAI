"""ops/serve_update.sh puts a pack where a puck fetches it, with no moment in which a puck is offered a pack that is not there.

The script is run for real on packs made by ops/pack_update.sh in a small
repository. GitHub is stood in for: `gh` and `curl` are programs of this
file's making, first on PATH, that keep a release in a folder and note what
the release held after every change. The puck's own code
(aura/device/update.py) is then asked what it would have done at each of
those moments.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.bus import bus                                            # noqa: E402
from device.update import Updater                                   # noqa: E402
from test_pack_update import PUBLIC, git, pack_update, repo         # noqa: E402,F401  (repo is a fixture)

pytestmark = pytest.mark.skipif(
    not all(shutil.which(program) for program in ("git", "rsync", "openssl")),
    reason="the scripts need git, rsync and openssl")

WHERE = "Owner/Puck"
TAG = "puck-update"
ADDRESS = f"https://github.com/{WHERE}/releases/download/{TAG}"
PAIR = ("manifest.json.sig", "manifest.json")

# `gh`, as far as the script uses it. The release is a folder: state.json, and a file for each asset.
GH = r'''
import hashlib, json, os, shutil, sys
from pathlib import Path
home = Path(os.environ["STOOD_IN_RELEASE"])
state = json.loads((home / "state.json").read_text())
wrong = json.loads((home / "wrong.json").read_text()) if (home / "wrong.json").exists() else {}
words = sys.argv[1:]
with (home / "calls.log").open("a") as log:
    log.write(" ".join(words) + "\n")

def keep(did):
    (home / "state.json").write_text(json.dumps(state))
    held = {asset["name"]: hashlib.sha256((home / str(asset["id"])).read_bytes()).hexdigest() for asset in state["assets"]}
    with (home / "moments.jsonl").open("a") as moments:
        moments.write(json.dumps({"did": did, "held": held}) + "\n")

def no(why, code=1):
    sys.stderr.write(why + "\n")
    sys.exit(code)

def times(kind):
    """How many times this kind of call has been made, this one included."""
    made = state.setdefault("made", {})
    made[kind] = made.get(kind, 0) + 1
    (home / "state.json").write_text(json.dumps(state))
    return state["made"][kind]

def asset(number):
    for one in state["assets"]:
        if str(one["id"]) == number:
            return one
    no("gh: Not Found (HTTP 404)")

if words[:1] == ["api"] and "--jq" in words:
    if words[1] != f"repos/{state['where']}/releases/tags/{state['tag']}":
        no("gh: Not Found (HTTP 404)")
    for one in state["assets"]:
        digest = "-" if wrong.get("no_digest") else "sha256:" + hashlib.sha256((home / str(one["id"])).read_bytes()).hexdigest()
        print(f"{one['id']}\t{one['name']}\t{(home / str(one['id'])).stat().st_size}\t{digest}")
elif words[:3] == ["api", "-X", "PATCH"]:
    one = asset(words[3].rsplit("/", 1)[1])
    name = words[words.index("-f") + 1].split("=", 1)[1]
    if times("rename") in wrong.get("renames", []) or wrong.get("renames_from", 10 ** 9) <= state["made"]["rename"]:
        no("gh: Server Error (HTTP 502)")
    if any(other["name"] == name for other in state["assets"]):
        no("gh: Validation Failed (HTTP 422): already_exists")
    was, one["name"] = one["name"], name
    keep(f"{was} is named {name}")
elif words[:3] == ["api", "-X", "DELETE"]:
    one = asset(words[3].rsplit("/", 1)[1])
    state["assets"].remove(one)
    (home / str(one["id"])).unlink()
    keep(f"{one['name']} removed")
elif words[:2] == ["release", "upload"]:
    if words[2] != state["tag"] or words[words.index("-R") + 1] != state["where"]:
        no("release not found")
    file = Path(words[3])
    if any(other["name"] == file.name for other in state["assets"]):
        no(f"asset under the same name already exists: [{file.name}]")
    failing = times("send " + file.name) <= wrong.get("sends_fail", {}).get(file.name, 0)
    if failing and not wrong.get("a_piece_is_left"):
        no("Post \"https://uploads.github.com/...\": remote error: tls: bad record MAC")
    state["next"] += 1
    state["assets"].append({"id": state["next"], "name": file.name})
    whole = file.read_bytes()
    if failing:
        whole = whole[: len(whole) // 2]
    elif file.name in wrong.get("spoilt", []):
        whole = whole[:-1] + bytes([whole[-1] ^ 1])
    (home / str(state["next"])).write_bytes(whole)
    keep(f"{file.name} sent" + (", broken off" if failing else ""))
    if failing:
        no("Post \"https://uploads.github.com/...\": write: broken pipe")
else:
    no("this stand-in for gh does not know: " + " ".join(words), 64)
'''

# `curl -fsSL --retry N -o FILE ADDRESS`: what the release gives out under a name.
CURL = r'''
import json, os, shutil, sys
from pathlib import Path
home = Path(os.environ["STOOD_IN_RELEASE"])
state = json.loads((home / "state.json").read_text())
words = sys.argv[1:]
out, address = words[words.index("-o") + 1], words[-1]
start = f"https://github.com/{state['where']}/releases/download/{state['tag']}/"
for one in state["assets"]:
    if address == start + one["name"]:
        shutil.copy(home / str(one["id"]), out)
        sys.exit(0)
sys.exit(22)
'''


class Release:
    """The stand-in for the release, and the script run against it."""

    def __init__(self, folder: Path):
        self.home = folder / "release"
        self.home.mkdir()
        (self.home / "state.json").write_text(json.dumps({"where": WHERE, "tag": TAG, "next": 100, "assets": []}))
        self.bin = folder / "bin"
        self.bin.mkdir()
        for name, source in (("gh", GH), ("curl", CURL)):
            program = self.bin / name
            program.write_text(f"#!{sys.executable}\n" + textwrap.dedent(source))
            program.chmod(0o755)
        waits = self.bin / "sleep"              # the script's waits are not waited for here
        waits.write_text("#!/bin/sh\nexit 0\n")
        waits.chmod(0o755)

    def wrong(self, **what) -> None:
        (self.home / "wrong.json").write_text(json.dumps(what))
        state = json.loads((self.home / "state.json").read_text())
        state.pop("made", None)
        (self.home / "state.json").write_text(json.dumps(state))

    def right(self) -> None:
        self.wrong()

    def serve(self, folder: Path, *words: str, lead: bool = True):
        env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "STOOD_IN_RELEASE": str(self.home)}
        env.pop("AURA_LEAD", None)
        if lead:
            env["AURA_LEAD"] = "1"
        return subprocess.run(["bash", str(REPO / "ops" / "serve_update.sh"), *words, str(folder)],
                              capture_output=True, text=True, env=env)

    def served(self, folder: Path):
        done = self.serve(folder)
        assert done.returncode == 0, done.stdout + done.stderr
        return done

    def holds(self) -> dict:
        """What the release has: each name, and the bytes under it."""
        state = json.loads((self.home / "state.json").read_text())
        return {asset["name"]: (self.home / str(asset["id"])).read_bytes() for asset in state["assets"]}

    def calls(self) -> list[str]:
        log = self.home / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def changes(self) -> list[str]:
        return [call for call in self.calls() if "--jq" not in call]

    def moments(self) -> list[dict]:
        log = self.home / "moments.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def forget(self) -> None:
        for name in ("calls.log", "moments.jsonl"):
            (self.home / name).unlink(missing_ok=True)


@pytest.fixture
def release(tmp_path):
    return Release(tmp_path)


def a_pack(repo, name: str, commit: str = "HEAD") -> Path:  # noqa: F811
    """The pack of a commit, as the script makes it for the release's address, in a folder of its own."""
    out = repo.path.parent / name
    done = pack_update(repo.path, ADDRESS, commit, str(out), key=repo.key)
    assert done.returncode == 0, done.stderr
    return out


def another_commit(repo, says: str) -> str:  # noqa: F811
    git(repo.path, "checkout", "-q", "--", "aura/marker.txt")
    (repo.path / "aura" / "marker.txt").write_text(says)
    git(repo.path, "commit", "-q", "-am", says)
    return git(repo.path, "rev-parse", "HEAD")


def tar_of(folder: Path) -> str:
    return json.loads((folder / "manifest.json").read_text())["url"].rsplit("/", 1)[1]


def is_served(release, folder: Path) -> bool:
    holds = release.holds()
    return (holds.get("manifest.json") == (folder / "manifest.json").read_bytes()
            and holds.get("manifest.json.sig") == (folder / "manifest.json.sig").read_bytes()
            and holds.get(tar_of(folder)) == (folder / tar_of(folder)).read_bytes())


def what_a_puck_does(repo, release, tmp_path, files: dict) -> list:  # noqa: F811
    """What the puck's own code makes of each moment of the release: for each, what it says
    ("ready", "unreachable", "refused"), the commit it is offered, and whether the tar it would
    fetch was there and was the one its manifest was signed for."""
    root = tmp_path / "puck" / "LedgerAI"
    (root / "aura").mkdir(parents=True)
    # It runs a commit older than either pack, so that whatever is served is newer to it.
    (root / ".deploy_stamp").write_text(f"commit: {'1' * 40}\ndeployed_at: 2026-12-13T20:34:41Z\n")
    (tmp_path / "url").write_text(ADDRESS + "/manifest.json\n")
    now = {}

    def fetch(url, limit):
        name = url.rsplit("/", 1)[1]
        if name not in now:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return files[now[name]]

    heard = []
    bus.clear()
    bus.on("update.status", lambda state="", **_kw: heard.append(state))
    bus.on("update.ready", lambda commit="", **_kw: heard.append(commit))
    updater = Updater(root=root, url_file=tmp_path / "url", key=repo.path / PUBLIC, fetch=fetch,
                      download=lambda *_: None, restart=lambda: None)
    told = []
    try:
        for moment in release.moments():
            now.clear()
            now.update(moment["held"])
            del heard[:]
            updater._look()
            state, commit = heard[1], heard[2] if len(heard) > 2 else ""
            there = None
            if state == "ready":
                manifest = json.loads(files[now["manifest.json"]])
                there = now.get(manifest["url"].rsplit("/", 1)[1]) == manifest["sha256"]
            told.append((moment["did"], state, commit, there))
    finally:
        updater.close()
        bus.clear()
    return told


def every_file_of(*folders: Path) -> dict:
    """The bytes of every file of those folders, by their checksum."""
    files = {}
    for folder in folders:
        for path in folder.iterdir():
            files[hashlib.sha256(path.read_bytes()).hexdigest()] = path.read_bytes()
    return files


# --- The pack's name ---------------------------------------------------------

def test_the_tar_has_a_name_that_is_its_commits_and_the_manifest_names_it(repo):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    second = a_pack(repo, "second")
    assert tar_of(first) == f"pack-{repo.first[:12]}.tar" and tar_of(second) == f"pack-{repo.head[:12]}.tar"
    assert sorted(path.name for path in second.iterdir()) == ["manifest.json", "manifest.json.sig", tar_of(second)]


def test_a_folder_has_one_pack_and_not_the_tar_of_the_commit_packed_there_before(repo):  # noqa: F811
    out = a_pack(repo, "out", repo.first)
    (out / "pack.tar").write_bytes(b"of the time every pack had this name")
    assert a_pack(repo, "out") == out
    assert sorted(path.name for path in out.iterdir()) == ["manifest.json", "manifest.json.sig", f"pack-{repo.head[:12]}.tar"]


def test_the_same_commit_packed_twice_is_the_same_tar(repo):  # noqa: F811
    """So a pack that is made again can be served beside itself: the release has that name already, with those bytes."""
    one, two = a_pack(repo, "one"), a_pack(repo, "two")
    assert (one / tar_of(one)).read_bytes() == (two / tar_of(two)).read_bytes()


# --- Serving ------------------------------------------------------------------

def test_a_first_pack_is_served_to_a_release_that_has_none(repo, release):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    done = release.served(first)
    assert is_served(release, first) and sorted(release.holds()) == ["manifest.json", "manifest.json.sig", tar_of(first)]
    assert "is served" in done.stdout
    assert repo.key.read_text().strip() not in done.stdout + done.stderr


def test_the_next_pack_is_put_beside_the_one_that_is_served_and_no_puck_is_offered_a_pack_that_is_not_there(
        repo, release, tmp_path):  # noqa: F811
    """What the lead's serving of 14 December, 21:00, did not hold: the old tar was taken away before the new one
    was sent, and the user's two taps in those minutes found nothing."""
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    release.forget()
    release.served(second)
    assert is_served(release, second)
    told = what_a_puck_does(repo, release, tmp_path, every_file_of(first, second))
    assert told, "the release was changed"
    # Whenever a puck is offered a pack, that pack's tar is there, whole.
    assert [moment for moment in told if moment[1] == "ready" and not moment[3]] == []
    # It is offered nothing only while the two small files are given their names: four changes of a name.
    names = [index for index, moment in enumerate(told) if " is named " in moment[0]]
    assert len(names) == 4
    not_offered = [index for index, moment in enumerate(told) if moment[1] != "ready"]
    assert not_offered and set(not_offered) <= set(range(names[0], names[-1])), told
    assert {told[index][1] for index in not_offered} <= {"unreachable", "refused"}
    # Before them the pack of before, after them the new one: the tar was sent, and compared, before anything a puck reads.
    assert {moment[2] for moment in told[: names[0]]} == {repo.first}
    assert {moment[2] for moment in told[names[-1]:]} == {repo.head}
    assert told[0][0] == f"{tar_of(second)} sent"


def test_the_tar_that_was_served_until_now_is_kept_and_the_one_before_it_is_removed(repo, release):  # noqa: F811
    """A puck in the middle of fetching the pack of before gets it whole."""
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    done = release.served(second)
    assert sorted(release.holds()) == sorted(["manifest.json", "manifest.json.sig", tar_of(first), tar_of(second)])
    assert f"Kept {tar_of(first)}" in done.stdout
    another_commit(repo, "third")
    third = a_pack(repo, "third")
    done = release.served(third)
    assert sorted(release.holds()) == sorted(["manifest.json", "manifest.json.sig", tar_of(second), tar_of(third)])
    assert f"Removed {tar_of(first)}" in done.stdout and is_served(release, third)


def test_a_tar_under_the_name_every_pack_had_is_kept_while_it_is_served_and_removed_after(repo, release):  # noqa: F811
    """The release as it is on 14 December: pack.tar, and a manifest that names it."""
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    state = json.loads((release.home / "state.json").read_text())
    for asset in state["assets"]:
        if asset["name"] == tar_of(first):
            asset["name"] = "pack.tar"
        if asset["name"] == "manifest.json":
            path = release.home / str(asset["id"])
            path.write_text(path.read_text().replace(tar_of(first), "pack.tar"))    # not signed any more: nobody asks here
    (release.home / "state.json").write_text(json.dumps(state))
    release.served(second)
    assert "pack.tar" in release.holds() and is_served(release, second)
    another_commit(repo, "third")
    release.served(a_pack(repo, "third"))
    assert "pack.tar" not in release.holds()


def test_a_pack_that_is_served_already_is_not_sent_again(repo, release):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    release.served(first)
    release.forget()
    done = release.served(first)
    assert "served already" in done.stdout and release.changes() == [] and is_served(release, first)


def test_where_github_says_no_checksum_the_tar_is_compared_by_what_it_gives_back(repo, release):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    release.wrong(no_digest=True)
    release.served(first)
    release.forget()
    done = release.served(first)
    assert "served already" in done.stdout and release.changes() == []


# --- When it goes wrong -------------------------------------------------------

def test_a_tar_that_is_not_sent_at_the_first_try_is_sent_again_and_what_is_served_stays_meanwhile(
        repo, release, tmp_path):  # noqa: F811
    """The upload of 21:00 failed twelve times. A try that broke off leaves a piece under the name."""
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    release.forget()
    release.wrong(sends_fail={tar_of(second): 2}, a_piece_is_left=True)
    done = release.served(second)
    assert done.stdout.count("failed (try") == 2 and is_served(release, second)
    told = what_a_puck_does(repo, release, tmp_path, every_file_of(first, second))
    assert [moment for moment in told if moment[1] == "ready" and not moment[3]] == []
    assert sum("broken off" in moment[0] for moment in told) == 2


def test_a_tar_that_cannot_be_sent_leaves_what_was_served_as_it_was(repo, release):  # noqa: F811
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    before = release.holds()
    release.wrong(sends_fail={tar_of(second): 99})
    done = release.serve(second)
    assert done.returncode == 1 and "still served" in done.stderr
    assert release.holds() == before and is_served(release, first)


def test_a_tar_that_github_gives_back_changed_is_removed_and_not_named_by_any_manifest(repo, release):  # noqa: F811
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    before = release.holds()
    release.wrong(spoilt=[tar_of(second)])
    done = release.serve(second)
    assert done.returncode == 1 and "not what was sent" in done.stderr
    assert release.holds() == before and is_served(release, first)


@pytest.mark.parametrize("name", PAIR)
def test_a_manifest_or_signature_that_github_gives_back_changed_is_not_given_its_name(repo, release, name):  # noqa: F811
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    release.forget()
    release.wrong(spoilt=[name + ".next"])
    done = release.serve(second)
    assert done.returncode == 1 and "still served" in done.stderr and is_served(release, first)
    assert not [call for call in release.calls() if "PATCH" in call], "no name was changed"
    release.right()
    release.served(second)
    assert is_served(release, second) and not [name for name in release.holds() if name.endswith((".next", ".before"))]


@pytest.mark.parametrize("which", [1, 2, 3, 4])
def test_a_name_that_cannot_be_changed_puts_the_names_back_and_the_next_run_serves_the_pack(
        repo, release, tmp_path, which):  # noqa: F811
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    release.forget()
    release.wrong(renames=[which])
    done = release.serve(second)
    assert done.returncode == 1 and "is still served; run this again" in done.stderr, done.stdout + done.stderr
    assert is_served(release, first), "the pair of before, and its tar"
    told = what_a_puck_does(repo, release, tmp_path, every_file_of(first, second))
    assert [moment for moment in told if moment[1] == "ready" and not moment[3]] == []
    assert told[-1][1:3] == ("ready", repo.first), "the first is served again"
    release.right()
    done = release.served(second)
    # What the run that broke off sent under the names no puck reads is removed first, and said; no send trips over it.
    assert done.stdout.count("left by a run that broke off") == 2 and "failed (try" not in done.stdout
    assert is_served(release, second) and not [name for name in release.holds() if name.endswith((".next", ".before"))]


@pytest.mark.parametrize("which", [1, 2, 3, 4])
def test_names_that_cannot_be_put_back_are_said_loudly_and_put_right_by_the_next_run(repo, release, which):  # noqa: F811
    """GitHub answering nothing from one moment on, in the middle of the four changes."""
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    release.wrong(renames_from=which)
    done = release.serve(second)
    assert done.returncode == 1
    if which > 1:       # at the first change nothing is changed yet, and there is nothing to put back
        assert "COULD NOT BE PUT BACK" in done.stderr
    release.right()
    release.served(second)
    assert is_served(release, second) and not [name for name in release.holds() if name.endswith((".next", ".before"))]
    assert tar_of(first) in release.holds(), "the tar of what was served before is kept all the same"


def test_a_tar_of_that_name_that_is_a_piece_of_an_earlier_try_is_sent_anew(repo, release):  # noqa: F811
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    piece = second.parent / "piece" / tar_of(second)
    piece.parent.mkdir()
    piece.write_bytes((second / tar_of(second)).read_bytes()[:1000])
    env = {**os.environ, "PATH": f"{release.bin}{os.pathsep}{os.environ['PATH']}", "STOOD_IN_RELEASE": str(release.home)}
    subprocess.run(["gh", "release", "upload", TAG, str(piece), "-R", WHERE], env=env, check=True)
    done = release.served(second)
    assert "a piece of an earlier try" in done.stdout and is_served(release, second)


def test_a_tar_that_is_served_is_never_replaced_by_other_bytes_under_its_name(repo, release):  # noqa: F811
    """A puck may be fetching it, and would end with a tar that is half the one and half the other."""
    first = a_pack(repo, "first", repo.first)
    release.served(first)
    state = json.loads((release.home / "state.json").read_text())
    number = next(asset["id"] for asset in state["assets"] if asset["name"] == tar_of(first))
    (release.home / str(number)).write_bytes(b"not the tar the folder has")
    (first / "manifest.json").write_bytes((first / "manifest.json").read_bytes())
    before = release.holds()
    # The same commit packed anew is the same tar, so the folder's differs from the release's only by what was done to the release.
    again = a_pack(repo, "again", repo.first)
    done = release.serve(again)
    assert done.returncode == 1 and "A served tar is not replaced" in done.stderr
    assert release.holds() == before


# --- What is refused before anything is asked of GitHub ------------------------

def test_only_the_lead_serves_a_pack(repo, release):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    done = release.serve(first, lead=False)
    assert done.returncode == 77 and "only the lead" in done.stderr
    assert release.calls() == [] and release.holds() == {}


def test_a_dry_run_is_open_to_everyone_and_changes_nothing(repo, release):  # noqa: F811
    first, second = a_pack(repo, "first", repo.first), a_pack(repo, "second")
    release.served(first)
    before = release.holds()
    release.forget()
    done = release.serve(second, "--dry-run", lead=False)
    assert done.returncode == 0, done.stderr
    assert f"Would send {tar_of(second)}" in done.stdout and "Nothing was changed" in done.stdout
    assert release.changes() == [] and release.holds() == before


def test_a_tar_that_is_not_the_one_the_manifest_was_signed_for_is_not_served(repo, release):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    tar = first / tar_of(first)
    whole = tar.read_bytes()
    tar.write_bytes(whole[:-1] + bytes([whole[-1] ^ 1]))
    done = release.serve(first)
    assert done.returncode == 1 and "another checksum" in done.stderr and release.calls() == []
    tar.write_bytes(whole + b"\0")
    done = release.serve(first)
    assert done.returncode == 1 and "not the size" in done.stderr and release.calls() == []


def test_a_manifest_that_is_not_signed_with_the_packs_own_key_is_not_served(repo, release):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    signature = first / "manifest.json.sig"
    signature.write_bytes(signature.read_bytes()[::-1])
    done = release.serve(first)
    assert done.returncode == 1 and "not signed with the key that is in the pack" in done.stderr and release.calls() == []


def test_a_pack_made_for_another_address_than_a_github_release_is_not_served(repo, release):  # noqa: F811
    out = repo.path.parent / "elsewhere"
    assert pack_update(repo.path, "https://updates.example/aura", "HEAD", str(out), key=repo.key).returncode == 0
    done = release.serve(out)
    assert done.returncode == 1 and "not a GitHub release's" in done.stderr and release.calls() == []


def test_a_folder_with_no_pack_in_it_is_said(repo, release, tmp_path):  # noqa: F811
    (tmp_path / "empty").mkdir()
    done = release.serve(tmp_path / "empty")
    assert done.returncode == 1 and "ops/pack_update.sh" in done.stderr and release.calls() == []


def test_a_release_that_is_not_there_is_said_and_none_is_made(repo, release):  # noqa: F811
    first = a_pack(repo, "first", repo.first)
    state = json.loads((release.home / "state.json").read_text())
    state["tag"] = "another"
    (release.home / "state.json").write_text(json.dumps(state))
    done = release.serve(first)
    assert done.returncode == 1 and "could not be read" in done.stderr and release.changes() == []


def test_the_script_never_reads_or_names_the_key_that_signs():
    script = (REPO / "ops" / "serve_update.sh").read_text()
    assert "update_key.pem" not in script and "AURA_UPDATE_KEY" not in script, "it serves what was signed; it signs nothing"


# --- A bridge -------------------------------------------------------------------

def a_pack_with_a_bridge(repo, release) -> tuple[Path, Path]:  # noqa: F811
    """The bridge (a commit that brings apply 2 and needs 1) served first, then a pack that needs 2 made with it."""
    (repo.path / "setup").mkdir(exist_ok=True)
    commits = []
    for brings, needs in ((2, 1), (2, 2)):
        (repo.path / "setup" / "apply.sh").write_text(f"#!/bin/bash\nAPPLY_VERSION={brings}\n")
        (repo.path / "setup" / "install_board.sh").write_text(f"#!/bin/bash\nAPPLY_NEEDED={needs}\n")
        git(repo.path, "add", "setup")
        git(repo.path, "commit", "-q", "-m", f"needs {needs}")
        commits.append(git(repo.path, "rev-parse", "HEAD"))
    bridge = a_pack(repo, "bridge", commits[0])
    release.served(bridge)
    out = repo.path.parent / "needs_two"
    done = pack_update(repo.path, "--bridge", str(bridge), ADDRESS, commits[1], str(out), key=repo.key)
    assert done.returncode == 0, done.stderr
    return bridge, out


def test_a_pack_with_a_bridge_keeps_the_bridges_tar_served(repo, release):  # noqa: F811
    bridge, out = a_pack_with_a_bridge(repo, release)
    done = release.served(out)
    assert is_served(release, out) and release.holds()[tar_of(bridge)] == (bridge / tar_of(bridge)).read_bytes()
    assert "With its bridge" in done.stdout and f"{tar_of(bridge)} is in the release already" in done.stdout
    # The next run, and the one after a pack that is not a bridge's, still keep it while it is named.
    assert "served already" in release.served(out).stdout and tar_of(bridge) in release.holds()


def test_a_bridges_tar_that_is_not_in_the_release_is_sent_with_the_pack(repo, release):  # noqa: F811
    bridge, out = a_pack_with_a_bridge(repo, release)
    state = json.loads((release.home / "state.json").read_text())
    state["assets"] = [asset for asset in state["assets"] if asset["name"] != tar_of(bridge)]
    (release.home / "state.json").write_text(json.dumps(state))
    done = release.served(out)
    assert f"Sending {tar_of(bridge)}" in done.stdout and release.holds()[tar_of(bridge)] == (bridge / tar_of(bridge)).read_bytes()


def test_a_folder_without_the_bridges_tar_is_not_served(repo, release):  # noqa: F811
    bridge, out = a_pack_with_a_bridge(repo, release)
    (out / tar_of(bridge)).unlink()
    done = release.serve(out)
    assert done.returncode == 1 and "which the bridge names" in done.stderr
