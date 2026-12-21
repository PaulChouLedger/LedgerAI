"""setup/apply.sh: what is installed is brought in line with the tree in place, from the signed pack it came by.

Run here as the test's own account, with stand-ins for runuser (which notes for whom it runs) and getent, a key
made with openssl, and packs whose install script is a stand-in that notes how it was run. What the install
script itself does with --from-pack and --prepare is tests/setup/test_install_board.py's.
"""

import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
APPLY = REPO / "setup" / "apply.sh"
COMMIT = "c" * 40
OTHER = "d" * 40

# The pack's install script: notes each run, with who it was run as and what it was told, and does what the
# test asks of it (fail, or change the kernel's command line).
STAND_IN = """#!/bin/bash
{
  echo "run $* as=${RAN_AS:-root} from=$(cd "$(dirname "$0")/.." && pwd)"
  echo "  tree=${AURA_TREE:-} account=${AURA_ACCOUNT:-} home=$HOME models=${AURA_MODELS_DIR:-}"
} >> "$APPLY_TEST/runs.log"
if [ -e "$APPLY_TEST/fails_$1" ]; then exit 1; fi
if [ "$1" = --from-pack ] && [ -e "$APPLY_TEST/changes_the_line" ]; then echo "APPEND quiet" >> "$APPLY_TEST/extlinux.conf"; fi
if [ "$1" = --from-pack ] && [ -e "$APPLY_TEST/links_runuser" ]; then ln -s "$APPLY_TEST/sbin/runuser" "$APPLY_TEST/localbin/runuser"; fi
exit 0
"""

FAKES = {
    "runuser": '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\naccount="$2"; shift 3\nexport RAN_AS="$account"\nexec "$@"\n',
    "getent": '[ "$1" = passwd ] && [ "$2" = aura ] && echo "aura:x:1000:1000::$APPLY_TEST/home:/bin/bash"\n',
    "sha256sum": 'if command -v shasum >/dev/null 2>&1; then exec shasum -a 256 "$@"; fi\nexec /usr/bin/sha256sum "$@"\n',
}


@pytest.fixture
def puck(tmp_path):
    return Puck(tmp_path)


class Puck:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.root = tmp / "LedgerAI"
        self.state = tmp / "var-lib-aura-apply"
        self.note = tmp / "run-aura-apply"
        self.boot_config = tmp / "extlinux.conf"
        self.boot_config.write_text("APPEND root=/dev/nvme0n1p1\n")
        (tmp / "home").mkdir()
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, body in FAKES.items():
            (self.bin / name).write_text("#!/bin/bash\n" + body)
            (self.bin / name).chmod(0o755)
        self.lib = tmp / "usr-local-lib-aura"
        self.lib.mkdir()
        (self.lib / "apply").write_bytes(APPLY.read_bytes())
        (self.lib / "apply").chmod(0o755)
        self.private = tmp / "key.pem"
        subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(self.private)],
                       check=True, capture_output=True)
        subprocess.run(["openssl", "ec", "-in", str(self.private), "-pubout", "-out", str(self.lib / "update_key.pub")],
                       check=True, capture_output=True)
        (self.root / "setup").mkdir(parents=True)
        (self.root / "setup" / "install_board.sh").write_text(STAND_IN.replace("run $*", "TREE'S OWN run $*"))

    def pack(self, commit: str = COMMIT, needs_apply: int | None = 1, signed_by: Path | None = None) -> str:
        """A pack of `commit` kept as the updater keeps it, and the tree stamped as having come by it."""
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for name, text in (("setup/install_board.sh", STAND_IN), ("aura/marker.txt", "from the pack\n")):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(text), 0o755
                tar.addfile(info, io.BytesIO(text.encode()))
        pack = buffer.getvalue()
        checksum = hashlib.sha256(pack).hexdigest()
        said = {"commit": commit, "made": 2000, "sha256": checksum, "size": len(pack), "url": "https://example.org/p.tar"}
        if needs_apply is not None:
            said["needs_apply"] = needs_apply
        kept = self.root / "data" / "update"
        kept.mkdir(parents=True, exist_ok=True)
        (kept / f"{checksum}.tar").write_bytes(pack)
        (kept / f"{checksum}.json").write_text(json.dumps(said) + "\n")
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(signed_by or self.private), "-out",
                        str(kept / f"{checksum}.json.sig"), str(kept / f"{checksum}.json")], check=True, capture_output=True)
        (self.root / ".deploy_stamp").write_text(f"commit: {COMMIT}\nmade: 2000\nsha256: {checksum}\n")
        return checksum

    def pending(self) -> None:
        (self.root / ".update_pending").write_text("x\n")

    def flag(self, name: str) -> None:
        (self.tmp / name).write_text("")

    def run(self, *args: str, path: str = "") -> subprocess.CompletedProcess:
        env = {"PATH": path or f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin", "APPLY_TEST": str(self.tmp),
               "AURA_APPLY_STATE": str(self.state), "AURA_APPLY_NOTE": str(self.note),
               "AURA_APPLY_BOOT_CONFIG": str(self.boot_config)}
        return subprocess.run(["bash", str(self.lib / "apply"), *(args or (str(self.root), "aura"))],
                              env=env, capture_output=True, text=True, timeout=60)

    def runs(self) -> list[str]:
        log = self.tmp / "runs.log"
        return log.read_text().splitlines() if log.exists() else []


def test_a_pack_has_what_is_roots_installed_from_its_own_copy_and_then_what_is_the_accounts(puck):
    checksum = puck.pack()
    result = puck.run()
    assert result.returncode == 0, result.stdout + result.stderr
    work = puck.state / "work" / "tree"
    assert puck.runs() == [
        f"run --from-pack as=root from={work}",
        f"  tree={puck.root} account=aura home={puck.tmp}/home models=",
        f"run --prepare as=aura from={work}",
        f"  tree= account= home={puck.tmp}/home models={puck.root}/models",
    ]
    assert "TREE'S OWN" not in "\n".join(puck.runs()), "nothing of the tree is run as root"
    assert (puck.state / "applied").read_text() == checksum + "\n"
    assert not (puck.state / "work").exists() and not puck.note.exists()
    # Once for each pack: the next start does nothing.
    (puck.tmp / "runs.log").unlink()
    result = puck.run()
    assert result.returncode == 0 and puck.runs() == []
    assert "in line with the pack cccccccc already" in result.stdout


@pytest.mark.parametrize("spoil, why", [
    ("signature", "is not signed with the key apply has"),
    ("pack", "is not the one the signed manifest names"),
    ("commit", "is not this tree's"),
    ("needs", "needs apply version 2"),
    ("gone", "is not kept in"),
], ids=["another key", "the pack changed", "another commit", "a newer apply", "no pack kept"])
def test_a_pack_that_is_not_what_was_signed_for_this_tree_has_nothing_of_it_run(puck, spoil, why):
    other = puck.tmp / "other.pem"
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(other)], check=True, capture_output=True)
    checksum = puck.pack(commit=OTHER if spoil == "commit" else COMMIT, needs_apply=2 if spoil == "needs" else 1,
                         signed_by=other if spoil == "signature" else None)
    kept = puck.root / "data" / "update"
    if spoil == "pack":
        with (kept / f"{checksum}.tar").open("ab") as tar:
            tar.write(b"\0" * 512)
    if spoil == "gone":
        (kept / f"{checksum}.tar").unlink()
    result = puck.run()
    assert result.returncode == 0, "a tree that is proven is started whatever happens here"
    assert why in result.stdout and puck.runs() == [] and not (puck.state / "applied").exists()
    puck.pending()
    result = puck.run()
    assert result.returncode == 1 and "the guard puts the tree before back" in result.stdout
    assert puck.runs() == []


def test_a_pack_whose_install_fails_stops_an_unproven_start_and_is_tried_again(puck):
    puck.pack()
    puck.pending()
    puck.flag("fails_--from-pack")
    result = puck.run()
    assert result.returncode == 1 and "could not be brought in line" in result.stdout
    assert [line for line in puck.runs() if line.startswith("run")] == [f"run --from-pack as=root from={puck.state}/work/tree"]
    assert not (puck.state / "applied").exists()
    (puck.tmp / "fails_--from-pack").unlink()
    (puck.root / ".update_pending").unlink()
    puck.flag("fails_--prepare")
    result = puck.run()
    assert result.returncode == 0 and "could not be made" in result.stdout, "proven: started all the same"
    assert not (puck.state / "applied").exists(), "and tried again at the next start"


def test_a_change_to_the_kernels_line_is_noted_until_the_board_starts_again(puck):
    puck.pack()
    puck.flag("changes_the_line")
    result = puck.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "holds from the board's next start" in (puck.note / "restart").read_text()
    assert "Restart to finish" in result.stdout


def test_a_tree_that_came_by_no_pack_gets_its_environment_and_models_as_the_account_and_nothing_as_root(puck):
    (puck.root / ".deploy_stamp").write_text(f"commit: {COMMIT}\ndeployed_at: 2026-12-20T08:00:00Z\n")
    result = puck.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert puck.runs() == [f"TREE'S OWN run --prepare as=aura from={puck.root}",
                           f"  tree= account= home={puck.tmp}/home models="]
    assert not puck.state.exists()


def test_it_never_writes_itself_its_key_or_the_guard(puck):
    """The way back: a pack's install script is told to leave it, and apply itself writes nothing outside
    its own state, the note and the tree's install."""
    before = {path.name: path.read_bytes() for path in puck.lib.iterdir()}
    puck.pack()
    puck.flag("changes_the_line")
    assert puck.run().returncode == 0
    assert {path.name: path.read_bytes() for path in puck.lib.iterdir()} == before
    text = APPLY.read_text()
    assert "update_guard" not in text.replace("# ", "").split("set -u", 1)[1]


def test_its_version_is_what_a_pack_is_held_to(puck):
    result = puck.run("--version")
    assert result.returncode == 0 and result.stdout == "1\n"
    assert os.access(APPLY, os.X_OK)


def test_the_apps_unit_runs_it_as_root_after_the_guard_and_with_time_to_make_an_environment():
    unit = (REPO / "setup" / "units" / "aura4.service.in").read_text()
    lines = [line for line in unit.splitlines() if line.startswith("ExecStartPre")]
    assert lines[:3] == ["ExecStartPre=-@AURA_GUARD@ start @AURA_REPO_DIR@",
                         "ExecStartPre=-+@AURA_PROMOTE@ @AURA_REPO_DIR@",
                         "ExecStartPre=+@AURA_APPLY@ @AURA_REPO_DIR@ @AURA_USER@"]
    assert "TimeoutStartSec=75min" in unit


def test_a_pack_says_which_apply_it_needs():
    """ops/pack_update.sh writes the commit's APPLY_NEEDED into the manifest it signs, which is never more
    than the apply the same commit brings: a pack whose own apply could not run it could bridge to nothing."""
    text = (REPO / "ops" / "pack_update.sh").read_text()
    assert 'APPLY_NEEDED=' in text and '"needs_apply": %s' in text
    install = (REPO / "setup" / "install_board.sh").read_text()
    needed = int(re.search(r"^APPLY_NEEDED=(\d+)$", install, re.M).group(1))
    brings = int(re.search(r"^APPLY_VERSION=(\d+)$", APPLY.read_text(), re.M).group(1))
    assert 1 <= needed <= brings


def test_runuser_linked_by_the_packs_install_is_found_by_the_prepare_of_the_same_start(puck):
    """The Orin NX, 21 December, 07:04: the unit's PATH had no /usr/sbin, so `runuser` was not found for the
    prepare and the pack was put back. The pack's --from-pack, which runs first, links it into a folder that
    PATH has, and the same run of apply finds it."""
    puck.pack()
    puck.pending()
    (puck.tmp / "sbin").mkdir()
    (puck.bin / "runuser").rename(puck.tmp / "sbin" / "runuser")
    (puck.tmp / "localbin").mkdir()
    path = f"{puck.tmp / 'localbin'}:{puck.bin}:/usr/bin:/bin"
    assert puck.run(path=path).returncode == 1, "without the link: not found, and the start stops"
    puck.flag("links_runuser")
    (puck.tmp / "runs.log").unlink()
    result = puck.run(path=path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert [line.split(" from=")[0] for line in puck.runs() if line.startswith("run")] == [
        "run --from-pack as=root", "run --prepare as=aura"]
