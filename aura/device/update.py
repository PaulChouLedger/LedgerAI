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
stay with whichever tree is running.

**A pack stays once it is proven: it finished a start, it can do what a
puck is for, and it fetched the update file and checked its signature
itself.** A pack whose updater no longer works would otherwise be the last
one the puck ever takes, and one that cannot hear, answer or speak would be
kept for being able to look (`lacks`: on 14 December a start whose models
were not loaded yet was counted as proven two seconds after it was said to
be complete). Until
then the tree before is put back by a script outside the tree
(setup/update_guard.sh, which the install copies to root's
/usr/local/lib/aura/ and the unit runs before every start, and a timer every
two minutes): when the start does not finish, when it stands still, and when
a quarter of an hour passes without the proof. The files the two speak
through are described there; **their names and what is in them are not to
change, because a puck that is out keeps the script it was installed with.**

**The ingest is started again too** (aura-ingest.service, which reads the
documents in a process of its own). A pack ends only the app, so the ingest
went on with the code it had loaded: on 15 December the pack that brought
the reading of web pages was in place, the upload page took one, and the
ingest, running since the morning, said it was no kind of file that is read.
At every start the app looks whether the ingest runs from the folder the
tree is in. A pack is put in place by renaming folders, so one that was
started before it has the tree before as its folder, or the one that was put
back; it is ended as systemd ends it, and its unit starts it again
(Restart=always) from the tree that is in place. It is the new tree's own
start that does this, so the pack that brings a change is the one it holds
for, and a tree that was put back has its ingest put back with it.

**A tap leaves the puck updated whole, not only its code** (20 December).
Before the swap the pack's own install script makes its Python environment
(named by its list, so the one that runs is not touched) and its models, as
this account, while the face says "preparing"; a making that fails fails the
tap and leaves the tree as it was. The pack and its signed manifest are kept
in data/update/, and at the next start setup/apply.sh, root's, checks them
with a key of its own and installs from them what is root's: units, rules,
packages, the kernel's command line ("restart" until the board is started
again). A pack does not change apply, the guard or their key while it is
not proven: its install leaves its own copies aside (/usr/local/lib/aura/
staged/), and setup/promote.sh puts them in place at the first start after
it was proven ("restart" until then). **A pack that needs a newer apply than
the puck has brings the pack that brings it** (its "bridge": that pack's own
signed manifest, inside the outer one, which ops/pack_update.sh --bridge
puts there). The puck takes the bridge first, and the pack itself after the
restart that puts the bridge's apply in place: two taps and a restart, and
nobody at the board. Only a puck that can take neither is told "service".

**The update file can move, and a puck follows it** (24 December, before
pucks leave with nobody able to type a line on them). A signed update file
may say where it is published from now on ("moved_to", which
ops/pack_update.sh --moved-to puts there). The puck looks there, and only
when it finds an update file signed by us there does it write the
new address to data/update_url, keeping the one before in
data/update_url.backup, which the restore page looks at too.

**A pack that was put back is not taken again**, by a look or a tap: the
script writes its checksum to data/update_put_back, and the group is told
(device/report.py). One reason is forgiven three times: that it could not
look for an update, which a Wi-Fi that was down does to a good pack too.

    listens: "update.look"             settings opened: is there a newer pack
             "sleep.wake"              she woke: the same look, so the home screen's badge is right
             what is use (USE_EVENTS)  a ready pack starts by itself after UNUSED_S of none
             "update.apply"            the user tapped Update
    emits:   "update.status"  state    where the update stands, for the screen:
                 "off"           this puck has no address to look at
                 "looking"
                 "current"       it looked, and nothing newer is published
                 "ready"         commit, size: a newer pack is there
                 "unreachable"   the manifest could not be fetched
                 "refused"       why: what is there is not taken (not signed by us, say).
                                 With put_back (True), commit and when: it is a pack
                                 that was put back here, and when that was
                 "service"       why, commit: a newer pack is there, and it needs a part of
                                 the puck (setup/apply.sh) that only a service visit installs
                 "restart"       what the last pack installed holds from the board's next start
                                 (the kernel's command line), or its apply, guard or key waits to
                                 be put in place at the next start; a pack that needs that apply
                                 is offered after it
                 "downloading"   done, of: bytes of the pack so far
                 "installing"
                 "preparing"     the pack's Python environment and models are being made, beside
                                 what runs: minutes, when its list of packages changed
                 "restarting"
                 "failed"        why: a tap did not end with the pack in place
             "update.ready"  commit    the commit of a pack that is ready, or "" (as before)
             "update.failed"           a tap did not end with the pack in place (as before)
             "update.installed" commit a pack is proven, and stays (the group is told)
             "update.starting" commit, by   a pack is being put in place; by "itself", after an
                                 hour unused (said aloud too, STARTING_SAYS). For the screen,
                                 which opens General, where the Update row shows how far it is

The puck does not run git, and the token is not in the pack.
"""

from __future__ import annotations

import base64
import binascii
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
import time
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
# What the app and setup/update_guard.sh say to each other (described there; not to be renamed).
PENDING = ".update_pending"     # this tree came by a pack that is not proven yet: the pack's checksum
TRIED = ".update_tried"         # the guard: it was started, and when
STARTED = ".update_started"     # everything loaded in this start
GIVE_UP = ".update_give_up"     # the guard: the time is up, and why
PUT_BACK = DATA_DIR / "update_put_back"     # the guard: a line for each pack it put back
# The guard's words for a pack that started and was not proven in time. The only reason that is forgiven.
COULD_NOT_LOOK = "it could not look for an update"
FORGIVEN_TIMES = 3
# What the screen and the log are told of a pack that is not taken again.
PUT_BACK_WHY = "it did not start here and was put back"
# After a start from a pack, when the update file is asked for again until it has been read: seconds after the start.
PROVE_AT_S = (60, 120, 240, 480, 780)
# While the app runs, the update file is asked for again this often, so the home screen's badge shows a pack
# published since the start without Settings being opened (the user, 29 December: it did not, after a wake).
LOOK_EVERY_S = 3600
# A pack that is ready is put in place by itself once the puck has not been used for this long (the user,
# 31 December: "automatically triggers after 1 hour of not being used"). Asleep is not use; waking her is.
UNUSED_S = 3600
# How often it is asked whether that hour is over.
UNUSED_LOOKED_AT_S = 60
# What is use: a finger on the glass, the wake phrase, her waking, a recording, a question and its answer.
# What she says by herself (that the documents are read, her going to sleep) is not.
USE_EVENTS = ("screen.touched", "listener.wake", "listener.follow_up", "sleep.wake", "listener.state",
              "llm.started", "llm.finished")
# She is listening, working out an answer or speaking from the first of each pair until the second: a pack
# does not start by itself then, as a tap waits. One that has said nothing for this long is not believed: an
# end that was not heard must not keep a puck from its update for ever.
TALKING = {"listener.state": "listening", "llm.started": "llm.finished", "tts.started": "tts.finished"}
TALKING_AT_MOST_S = 600
# What she says when a pack starts by itself, and how long the app waits for her to have said it before it ends.
STARTING_SAYS = "An update is starting. I'll be back in a few minutes."
SAID_WITHIN_S = 20
# What a pack does not carry, and what has to move with the tree that runs.
KEPT = (".env", "data", "models")
# What runs from the tree beside the app, in a unit of its own that a pack does not end.
RUN_BESIDE = ("aura-ingest.service",)
SYSTEMD_ANSWERS_S = 10
# What brings what is installed in line with a pack, root's, outside the tree (setup/apply.sh). It reads the
# pack a tree came by, and its signed manifest, from data/update/, named by the pack's checksum.
APPLY_FILE = Path("/usr/local/lib/aura/apply")
KEPT_PACKS = "update"           # in the tree's data/
# A proven pack's own apply, guard and key, which setup/promote.sh puts in place at the next start, with the
# pack's checksum beside them (pack). Root's, and readable by all.
STAGED = Path("/usr/local/lib/aura/staged")
# On a puck that has it, promote also runs every minute while the app runs, so nothing staged waits for a restart.
PROMOTE_TIMER = Path("/etc/systemd/system/aura-promote.timer")
# apply's note that the kernel's command line changed, which holds from the board's next start; /run is new at each.
RESTART_NOTE = Path("/run/aura-apply/restart")
# What the screen and the log are told of a pack that needs a newer apply than this puck has.
SERVICE_WHY = "it needs a part that only a service visit installs"
# The install script's own making of a tree's Python environment and models, as this account.
PREPARE = ("setup", "install_board.sh")

MANIFEST_MAX_BYTES = 64 * 1024
URL_BACKUPS_KEPT = 3            # the addresses before, newest first, in data/update_url.backup
SIGNATURE_MAX_BYTES = 1024
PACK_MAX_BYTES = 1024 ** 3
FETCH_TIMEOUT_S = 60
# A tap that is cut off tries again in the same tap, from the bytes already written.
# The install's own downloads use curl --retry 3, which is the same number of goes.
FETCH_TRIES = 4
FETCH_PAUSE_S = 2


def lacks() -> str:
    """What this start cannot do that a puck is for, in words for the log,
    or "" when it can hear, answer and speak: Whisper and the LLM are loaded
    and the voice's program runs. A pack is not proven while it lacks one.

    Not asked: the microphone and the loudspeaker, which are the room's and
    not the pack's (a microphone that is unplugged would put a good pack
    back), and the screen, without which the app does not start at all."""
    from device.health import check_service
    missing = [said for name, said in (("whisper", "Whisper is not loaded"), ("llm", "the LLM is not loaded"))
               if not check_service(name)]
    try:
        from speech.voice import voice
        if not voice.is_running():
            missing.append("the voice's program does not run")
    except Exception as error:
        missing.append(f"the voice cannot be asked ({type(error).__name__})")
    return ", ".join(missing)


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
    needs_apply: int = 0    # the version of setup/apply.sh the pack needs on the puck; 0 for a pack of before
    # The pack that brings that apply, for a puck that has an older one: its own signed manifest and signature,
    # which are what apply checks the pack it installs from with. None when the pack names none.
    bridge: tuple[bytes, bytes] | None = None
    # Where the update file is published from now on, for a puck that looks here: "" when it has not moved.
    moved_to: str = ""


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
        bridge = None
        if said.get("bridge") is not None:
            bridge = (base64.b64decode(said["bridge"]["manifest"], validate=True),
                      base64.b64decode(said["bridge"]["signature"], validate=True))
            if len(bridge[0]) > MANIFEST_MAX_BYTES or len(bridge[1]) > SIGNATURE_MAX_BYTES:
                raise ValueError("the bridge is larger than a manifest can be")
        offer = Offer(commit=str(said["commit"]), made=int(said["made"]), sha256=str(said["sha256"]),
                      size=int(said["size"]), url=str(said["url"]), needs_apply=int(said.get("needs_apply", 0)),
                      bridge=bridge, moved_to=str(said.get("moved_to") or ""))
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error):
        raise Refused("the update file cannot be read") from None
    if not re.fullmatch(r"[0-9a-f]{40}", offer.commit) or not re.fullmatch(r"[0-9a-f]{64}", offer.sha256):
        raise Refused("the update file names no commit or no checksum")
    if offer.made <= 0 or not 0 < offer.size <= PACK_MAX_BYTES:
        raise Refused("the update file gives no time or no size a pack can have")
    if not offer.url.startswith("https://"):
        raise Refused("the pack's address is not https")
    if offer.moved_to and not re.fullmatch(r"https://\S+", offer.moved_to):
        raise Refused("the address the update file moved to is not https")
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


def apply_version(path: Path = APPLY_FILE) -> int:
    """The version of the apply installed on this puck (APPLY_VERSION=N in it), or 0 when there is none."""
    try:
        found = re.search(r"^APPLY_VERSION=(\d+)$", path.read_text(errors="replace"), re.M)
    except OSError:
        return 0
    return int(found.group(1)) if found else 0


def keep_pack(pack: Path, manifest: bytes, signature: bytes, checksum: str, kept: Path, also: str = "") -> None:
    """Keep a pack and its signed manifest in `kept`, by its checksum, for apply. The pack of the tree
    that runs (`also`) stays beside it, for when this one is put back; any other is let go."""
    kept.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pack, kept / f"{checksum}.tar.part")
    (kept / f"{checksum}.tar.part").rename(kept / f"{checksum}.tar")
    (kept / f"{checksum}.json").write_bytes(manifest)
    (kept / f"{checksum}.json{SIGNATURE_SUFFIX}").write_bytes(signature)
    for path in kept.iterdir():
        if path.name.split(".", 1)[0] not in (checksum, also):
            try:
                path.unlink()
            except OSError:
                pass


def _install_script(tree: Path, models: Path, mode: str) -> bool:
    """Run `tree`'s own install script in `mode`, as this account, with its lines in the log. True when it
    ended well."""
    env = {"HOME": str(Path.home()), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
           "AURA_MODELS_DIR": str(models)}
    try:
        making = subprocess.Popen(["bash", str(tree.joinpath(*PREPARE)), mode], env=env, cwd=tree,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace")
    except OSError as error:
        print(f"[update] The install script could not be run ({type(error).__name__})")
        return False
    for line in making.stdout:
        if line.strip():
            print(f"[update] {line.rstrip()}")
    return making.wait() == 0


def _prepare(tree: Path, models: Path) -> str:
    """Make the Python environment and the models of `tree` (a pack not in place yet) with its own install
    script, as this account, beside what runs. "" when they are whole, or why not."""
    if _install_script(tree, models, "--prepare"):
        return ""
    return "its environment or its models could not be made"


def _tidy(tree: Path) -> None:
    """Once the pack `tree` came by is proven: the Python environments and models no tree here runs with any
    more go, so one environment is left."""
    if not _install_script(tree, tree / "models", "--tidy"):
        print("[update] What the pack before used could not all be removed; it is tried again at the next pack")


def take_kept(leaving: Path, staying: Path) -> None:
    """Move .env, data and models from `leaving` onto `staying` when staying has none."""
    for name in KEPT:
        source, dest = leaving / name, staying / name
        if source.exists() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(dest))


def install(pack: Path, root: Path, checksum: str, commit: str = "", made: int = 0,
            prepare: Callable[[Path], str] | None = None) -> None:
    """Put the pack in `root`'s place. `root` is renamed beside it, so it can be put back.
    Raises when the checksum does not match, or when `prepare` says what the unpacked tree
    lacks could not be made: `root` is left as it was."""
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
    why = prepare(nxt) if prepare else ""
    if why:
        shutil.rmtree(nxt, ignore_errors=True)
        raise ValueError(why)
    (nxt / PENDING).write_text(checksum + "\n")
    if commit:
        (nxt / ".deploy_stamp").write_text(f"commit: {commit}\nmade: {made}\nsha256: {checksum}\n"
                                           "put_here_by: a pack the device fetched\n")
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
    """The tree finished starting: everything is loaded. True when it came by
    a pack that is not proven yet; the guard then waits for the proof
    (`Updater`), and no longer takes this start for one that failed."""
    if (root / PENDING).exists():
        (root / STARTED).write_text("")
        return True
    _unmark(root, TRIED, STARTED, GIVE_UP)
    return False


def _unmark(root: Path, *names: str) -> None:
    for name in names:
        try:
            (root / name).unlink()
        except OSError:
            pass


@dataclass(frozen=True)
class PutBack:
    """A line of the guard's: a pack that was put back here."""
    sha256: str
    commit: str     # the pack's
    runs: str       # the commit that runs again
    when: str       # by the board's clock, as 2026-12-14T21:03:00Z
    why: str


def put_back_in(path: Path) -> list[PutBack]:
    """The packs that were put back, oldest first. A line that cannot be read is left out."""
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        parts = line.split("\t")
        if len(parts) == 5 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            found.append(PutBack(*(part.strip() for part in parts)))
    return found


def not_again(sha256: str, put_back: list[PutBack]) -> PutBack | None:
    """The line for which a pack with this checksum is not taken again, or
    None when it may be: it was never put back, or only because it could not
    look, fewer than three times."""
    lines = [line for line in put_back if line.sha256 == sha256]
    if not lines:
        return None
    if all(line.why == COULD_NOT_LOOK for line in lines) and len(lines) < FORGIVEN_TIMES:
        return None
    return lines[-1]


def _asked_of_systemd(unit: str) -> tuple[int, str]:
    """The process `unit` runs as and whether systemd starts it again when
    it ends ("always"), as systemd says; (0, "") when it is not running or
    systemd cannot be asked."""
    try:
        said = subprocess.run(["systemctl", "show", "-p", "MainPID", "-p", "Restart", unit],
                              capture_output=True, text=True, timeout=SYSTEMD_ANSWERS_S).stdout
    except (OSError, subprocess.SubprocessError):
        return 0, ""
    says = dict(line.split("=", 1) for line in said.splitlines() if "=" in line)
    pid = says.get("MainPID", "")
    return (int(pid) if pid.isdigit() else 0), says.get("Restart", "")


def start_again_what_runs_another_tree(root: Path, units: tuple[str, ...] = RUN_BESIDE,
                                       asked: Callable[[str], tuple[int, str]] | None = None,
                                       proc: Path = Path("/proc"),
                                       end: Callable[[int, int], None] | None = None) -> list[str]:
    """End each of `units` that was started from another folder than `root`
    is now: the tree before a pack, or a pack that was put back. Its unit
    starts it again from the tree in place. Returns the units that were
    ended. One that runs from `root`, or is not running, is left; so is one
    systemd would not start again, and one whose folder cannot be told."""
    ended = []
    for unit in units:
        pid, again = (asked or _asked_of_systemd)(unit)
        if pid <= 1:
            continue
        try:
            its, ours = os.stat(proc / str(pid) / "cwd"), os.stat(root)
        except OSError as error:
            print(f"[update] Which tree {unit} runs from could not be told ({type(error).__name__}): it is left as it is")
            continue
        if (its.st_dev, its.st_ino) == (ours.st_dev, ours.st_ino):
            continue
        if again != "always":
            print(f"[update] {unit} runs from another tree than the one in place, and is left: "
                  f"its unit would not start it again (Restart={again or 'unknown'})")
            continue
        try:
            (end or os.kill)(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue        # it ended by itself meanwhile, and its unit starts it from this tree
        except OSError as error:
            print(f"[update] {unit} runs from another tree than the one in place, and could not be ended ({type(error).__name__})")
            continue
        print(f"[update] {unit} ran from another tree than the one in place, and was ended: its unit starts it again from this one")
        ended.append(unit)
    return ended


class Updater:
    """Looks for a pack at its start, every hour, when she wakes and when
    Settings opens, puts it in place when the user taps, and after a start
    from a pack proves that it can still look. At its start it also has
    what runs beside the app run from this tree."""

    def __init__(self, root: Path = WORKSPACE_ROOT, url_file: Path = URL_FILE,
                 fetch: Callable[[str, int], bytes] | None = None,
                 download: Callable[..., None] | None = None,
                 restart: Callable[[], None] | None = None, key: Path = PUBLIC_KEY,
                 put_back: Path | None = None, wait: Callable[[float], object] | None = None,
                 lacks: Callable[[], str] | None = None,
                 beside: Callable[[Path], object] | None = None,
                 prepare: Callable[[Path, Path], str] | None = None,
                 tidy: Callable[[Path], object] | None = None,
                 apply_file: Path = APPLY_FILE, restart_note: Path = RESTART_NOTE, staged: Path = STAGED,
                 promote_timer: Path = PROMOTE_TIMER, every: float = LOOK_EVERY_S,
                 speaker=None, unused_s: float = UNUSED_S, unused_looked_at_s: float = UNUSED_LOOKED_AT_S,
                 now: Callable[[], float] = time.monotonic) -> None:
        self._root = root
        self._every = every
        self._speaker = speaker             # her voice, for STARTING_SAYS; none in a test that does not ask for it
        self._unused_s = unused_s
        self._unused_looked_at_s = unused_looked_at_s
        self._now = now
        self._used_at = now()
        self._talking: dict[str, float] = {}    # what she is in the middle of, and since when
        self._ready = ""                    # the pack that may start by itself: ready, and not a bridge
        self._said_waits = ""
        self._closed = threading.Event()
        self._looking = threading.Lock()
        self._staged = staged
        self._promote_timer = promote_timer
        self._prepare = prepare or _prepare
        self._tidy = tidy or _tidy
        self._apply_file = apply_file
        self._restart_note = restart_note
        self._url_file = url_file
        self._fetch = fetch or _fetch
        self._download = download or _download
        self._restart = restart or _restart
        self._key = key
        self._put_back = put_back or root / "data" / PUT_BACK.name      # where the guard writes: in the tree's data/
        self._wait = wait or threading.Event().wait
        self._lacks = lacks                 # what this start cannot do; the module's `lacks` when none is given
        self._beside = beside or start_again_what_runs_another_tree
        self._said_lacks = ""
        self._busy = threading.Lock()       # held while a pack is put in place
        self._proving = threading.Lock()
        bus.on("update.look", self._on_look)
        bus.on("sleep.wake", self._on_look)
        bus.on("update.apply", self._on_apply)
        self._on_use = {event: (lambda event=event, **said: self._used(event, said))
                        for event in (*USE_EVENTS, "tts.started", "tts.finished")}
        for event, heard in self._on_use.items():
            bus.on(event, heard)

    def close(self) -> None:
        self._closed.set()
        for event, heard in self._on_use.items():
            bus.off(event, heard)
        bus.off("update.look", self._on_look)
        bus.off("sleep.wake", self._on_look)
        bus.off("update.apply", self._on_apply)

    def start(self) -> None:
        """Look once, and then every LOOK_EVERY_S. After a start from a pack
        that is not proven yet, look again until the update file has been
        read: the guard gives it a quarter of an hour. And what runs beside
        the app from another tree is started again; on a thread, since
        systemd is asked."""
        threading.Thread(target=self._beside, args=(self._root,), daemon=True, name="update-beside").start()
        self._on_look()
        threading.Thread(target=self._look_every, daemon=True, name="update-every").start()
        threading.Thread(target=self._start_when_unused, daemon=True, name="update-unused").start()
        if (self._root / PENDING).exists():
            threading.Thread(target=self._look_until_proven, daemon=True, name="update-prove").start()

    def _look_until_proven(self) -> None:
        waited = 0
        for at in PROVE_AT_S:
            if not (self._root / PENDING).exists():
                return
            self._wait(at - waited)
            waited = at
            if not (self._root / PENDING).exists():
                return
            self._look()

    def _proven(self, how: str) -> None:
        """This tree came by a pack, finished its start, can hear, answer and
        speak, and can look for the next one: it stays. Said once.

        While it lacks one of those it is not proven, and is asked again at
        the next look (PROVE_AT_S, and whenever Settings opens); the guard
        puts back a pack that is still not proven a quarter of an hour after
        its start."""
        with self._proving:
            if not ((self._root / PENDING).exists() and (self._root / STARTED).exists()):
                return
            cannot = (self._lacks or lacks)()
            if cannot:
                if cannot != self._said_lacks:
                    self._said_lacks = cannot
                    print(f"[update] The pack is not proven: {how}, but {cannot}")
                return
            _unmark(self._root, PENDING, TRIED, STARTED, GIVE_UP)
        commit = self._running()[0]
        print(f"[update] The pack {commit[:8]} stays: it started, and {how}")
        bus.emit("update.installed", commit=commit)
        threading.Thread(target=self._tidy, args=(self._root,), daemon=True, name="update-tidy").start()

    def _look_every(self) -> None:
        while not self._closed.wait(self._every):
            self._look()

    def _used(self, event: str, said: dict) -> None:
        """What she is in the middle of, from its beginning to its end (TALKING); and, when it is use
        (USE_EVENTS), the hour begins again."""
        now = self._now()
        if event == "listener.state":
            state = said.get("state")
            if state == "waiting":
                self._talking.pop(event, None)
                return              # the listener is at rest again, which is not use
            if state == "listening":
                self._talking[event] = now
        elif event in TALKING:
            self._talking[event] = now
        else:
            for begins, ends in TALKING.items():
                if ends == event:
                    self._talking.pop(begins, None)
        if event in USE_EVENTS:
            self._used_at = now

    def _is_talking(self) -> bool:
        now = self._now()
        return any(now - since < TALKING_AT_MOST_S for since in list(self._talking.values()))

    def _start_when_unused(self) -> None:
        while not self._closed.wait(self._unused_looked_at_s):
            self._start_if_unused()

    def _start_if_unused(self) -> bool:
        """A ready pack is put in place once the puck has not been used for UNUSED_S, and not while she is
        listening, working out an answer or speaking. Said aloud and on the bus first."""
        commit = self._ready
        if not commit or self._busy.locked():
            return False
        unused = self._now() - self._used_at
        if unused < self._unused_s:
            return False
        if self._is_talking():
            if self._said_waits != commit:
                self._said_waits = commit
                print(f"[update] The pack {commit[:8]} waits until she is done to start by itself")
            return False
        print(f"[update] Not used for {unused / 60:.0f} min: the pack {commit[:8]} is put in place by itself")
        bus.emit("update.starting", commit=commit, by="itself")
        if self._speaker is not None:
            try:
                self._speaker.enqueue(STARTING_SAYS)
            except Exception as error:      # her voice is not the update's: it goes on without the words
                print(f"[update] That the update is starting could not be said ({type(error).__name__}: {error})")
        self._apply()
        return True

    def _said(self) -> None:
        """What she was saying is said before the app ends for the restart, for SAID_WITHIN_S at the most."""
        if self._speaker is None:
            return
        until = time.monotonic() + SAID_WITHIN_S
        try:
            while self._speaker.is_playing() and time.monotonic() < until:
                time.sleep(0.1)
        except Exception:
            return

    def _on_look(self, **_kw) -> None:
        threading.Thread(target=self._look, daemon=True, name="update").start()

    def _published(self) -> tuple[Offer, bytes, bytes]:
        """The pack that is published, and the manifest and signature it was read from."""
        url = url_in(self._url_file)
        if not url:
            # Nothing to look at, so nothing to be proven by: the address was there when the pack was fetched.
            self._proven("there is no address to look at any more")
            raise Off()
        try:
            manifest = self._fetch(url, MANIFEST_MAX_BYTES)
            signature = self._fetch(url + SIGNATURE_SUFFIX, SIGNATURE_MAX_BYTES)
        except (OSError, http.client.HTTPException) as error:
            raise Unreachable(str(error)) from None
        # The bytes that were checked are the bytes that are read.
        if not signed(manifest, signature, self._key):
            raise Refused("the update file is not signed by us")
        self._proven("it fetched the update file and checked its signature")
        offer = offer_in(manifest)
        if offer.moved_to and offer.moved_to != url:
            moved = self._move(url, offer)
            if moved is not None:
                return moved
        return offer, manifest, signature

    def _move(self, url: str, here: Offer) -> tuple[Offer, bytes, bytes] | None:
        """The update file says it is published elsewhere from now on. This puck looks there from now on only
        when a signed update file is found there; the address before is kept in data/update_url.backup, which
        the restore page also looks at. One step a look: where it moved to may say it moved on, next time."""
        moved_to = here.moved_to
        try:
            manifest = self._fetch(moved_to, MANIFEST_MAX_BYTES)
            signature = self._fetch(moved_to + SIGNATURE_SUFFIX, SIGNATURE_MAX_BYTES)
        except (OSError, http.client.HTTPException) as error:
            print(f"[update] The update file says it moved to {moved_to}, which could not be read ({error}): "
                  f"this puck looks at {url} still")
            return None
        if not signed(manifest, signature, self._key):
            print(f"[update] The update file says it moved to {moved_to}, where it is not signed by us: "
                  f"this puck looks at {url} still")
            return None
        try:
            offer = offer_in(manifest)
        except Refused as why:
            print(f"[update] The update file says it moved to {moved_to}, where {why}: this puck looks at {url} still")
            return None
        backup = self._url_file.with_name(self._url_file.name + ".backup")
        try:
            kept = backup.read_text().split() if backup.exists() else []
            if url not in kept:
                backup.write_text("".join(f"{line}\n" for line in [url, *kept][:URL_BACKUPS_KEPT]))
            moving = self._url_file.with_name(self._url_file.name + ".new")
            moving.write_text(moved_to + "\n")
            os.replace(moving, self._url_file)
        except OSError as error:
            print(f"[update] The update file moved to {moved_to}, and the address could not be written ({error})")
            return None
        print(f"[update] The update file moved to {moved_to}: this puck looks there from now on ({url} is kept as a backup)")
        return offer, manifest, signature

    def _staged_waits(self) -> bool:
        """A proven pack's own apply, guard or key waits for setup/promote.sh, which puts them in place at the
        next start. Not while the pack is not proven: promote lets go of what a pack that was put back staged."""
        if (self._root / PENDING).exists():
            return False
        try:
            pack = (self._staged / "pack").read_text().strip()
        except OSError:
            return False
        return bool(pack) and pack == self._running_pack()

    def _restart_waits(self) -> bool:
        """What the last pack installed holds only from the next start."""
        return self._restart_note.exists() or (self._staged_waits() and not self._promote_timer.exists())

    def _choose(self, offer: Offer, manifest: bytes, signature: bytes) -> tuple[Offer, bytes, bytes] | str:
        """What is to be taken of what is published: the pack itself, or, when this puck's apply is older than
        the pack needs, the pack that brings it (its bridge). When neither can be: "restart" when the apply it
        needs waits to be put in place at the next start, and otherwise SERVICE_WHY."""
        have = apply_version(self._apply_file)
        if offer.needs_apply <= have:
            return offer, manifest, signature
        if self._staged_waits() and apply_version(self._staged / "apply") >= offer.needs_apply:
            return "restart"
        if offer.bridge is not None and signed(*offer.bridge, self._key):
            try:
                bridge = offer_in(offer.bridge[0])
            except Refused:
                return SERVICE_WHY
            if bridge.bridge is None and bridge.needs_apply <= have and is_newer(*self._running(), bridge.commit, bridge.made):
                print(f"[update] The pack that is published ({offer.commit[:8]}) needs apply version {offer.needs_apply}, "
                      f"and this puck has {have}: the pack that brings it ({bridge.commit[:8]}) is taken first")
                return bridge, offer.bridge[0], offer.bridge[1]
        print(f"[update] The pack that is published ({offer.commit[:8]}) needs apply version {offer.needs_apply}, "
              f"and this puck has {have}: it is not taken")
        return SERVICE_WHY

    def _not_again(self, offer: Offer) -> PutBack | None:
        return not_again(offer.sha256, put_back_in(self._put_back))

    def _running(self) -> tuple[str, int]:
        """The commit that runs, and when it was put here."""
        try:
            stamp = (self._root / ".deploy_stamp").read_text()
        except OSError:
            return "", 0
        return commit_of(stamp), since_of(stamp)

    def _running_pack(self) -> str:
        """The checksum of the pack the tree that runs came by, or "" when it came by none."""
        try:
            return _line_of((self._root / ".deploy_stamp").read_text(), "sha256")
        except OSError:
            return ""

    def _look(self) -> None:
        with self._looking:                 # one after the other: the screen is told the last one's answer last
            self._look_once()

    def _look_once(self) -> None:
        if self._busy.locked():
            return                          # a pack is being put in place: the screen is told of that
        try:
            if url_in(self._url_file):
                _say("looking")
            offer, manifest, signature = self._published()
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
        if not is_newer(*self._running(), offer.commit, offer.made):
            if self._restart_waits():
                self._nothing("restart")        # what the last pack installed holds from the board's next start
            else:
                self._nothing("current")
            return
        chosen = self._choose(offer, manifest, signature)
        if chosen == "restart":
            self._nothing("restart")
            return
        if isinstance(chosen, str):
            self._nothing("service", why=SERVICE_WHY, commit=offer.commit)
            return
        bridged, offer = chosen[0] is not offer, chosen[0]
        back = self._not_again(offer)
        if back is not None:
            print(f"[update] The pack that is published ({offer.commit[:8]}) was put back here ({back.why}); it is not taken again")
            self._nothing("refused", why=PUT_BACK_WHY, put_back=True, commit=offer.commit, when=back.when)
            return
        print(f"[update] A pack is ready ({offer.commit[:8]})")
        if not bridged and offer.commit != self._ready:
            print(f"[update] It is put in place by itself once she has not been used for {self._unused_s / 60:.0f} min")
        self._ready = "" if bridged else offer.commit      # a bridge's apply is put in place at the next start
        _say("ready", commit=offer.commit, size=offer.size)
        bus.emit("update.ready", commit=offer.commit)

    def _nothing(self, state: str, **more) -> None:
        """Nothing is offered, and why."""
        self._ready = ""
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
        self._said()
        self._restart()

    def _put_in_place(self) -> str:
        """Fetch the pack that is published and swap it in. "" when it is in
        place; otherwise why it is not, and the tree is as it was."""
        dest = self._root.parent / f"{self._root.name}.pack"
        offer = None
        whole = False
        try:
            # Read anew, and checked anew: what was looked at when Settings opened may be gone.
            offer, manifest, signature = self._published()
            if not is_newer(*self._running(), offer.commit, offer.made):
                return "what is published is not newer than what runs"
            chosen = self._choose(offer, manifest, signature)
            if chosen == "restart":
                return "the device has to be started again first, to finish the update before"
            if isinstance(chosen, str):
                return chosen
            offer, manifest, signature = chosen
            if self._not_again(offer) is not None:
                return PUT_BACK_WHY
            shown = -1

            def told(done: int) -> None:
                nonlocal shown
                if done * 100 // offer.size != shown:
                    shown = done * 100 // offer.size
                    _say("downloading", done=done, of=offer.size)

            told(0)
            # A half kept from a tap before is this pack's only when the note beside it names this pack's checksum.
            self._download(offer.url, dest, offer.size, told, offer.sha256)
            whole = True
            if dest.stat().st_size != offer.size:
                return "the pack is not the size the update file says"
            _say("installing")
            running = self._running_pack()

            def prepared(tree: Path) -> str:
                _say("preparing")
                return self._prepare(tree, self._root / "models")

            install(dest, self._root, offer.sha256, commit=offer.commit, made=offer.made, prepare=prepared)
            # Kept for apply, which brings what is installed in line with it at the next start. The pack is in
            # place by now: one that could not be kept is started all the same, and apply, finding none, leaves
            # it unproven for the guard to put back.
            try:
                keep_pack(dest, manifest, signature, offer.sha256, self._root / "data" / KEPT_PACKS, also=running)
            except OSError as error:
                print(f"[update] The pack could not be kept for apply ({type(error).__name__}): what is installed stays as it is")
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
            # A fetch that stopped keeps what arrived, when the note says it is this pack's,
            # so the next tap continues it. A pack that was whole is thrown away: apply keeps
            # its own copy, and a pack that failed its check is not one to resume. A tap that
            # never reached the download leaves a half of an earlier tap where it is.
            if whole:
                _drop_download(dest)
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


def _open(url: str, start: int = 0):
    if not url.startswith("https://"):
        raise Refused("the address is not https")
    if start:
        asked = urllib.request.Request(url, headers={"Range": f"bytes={start}-"})
        return _OPENER.open(asked, timeout=FETCH_TIMEOUT_S)
    return _OPENER.open(url, timeout=FETCH_TIMEOUT_S)


def _fetch(url: str, limit: int) -> bytes:
    """What is at an https address, `limit` bytes of it at the most."""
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
    """A half on disk is this pack's when the note names this checksum and size, and the half is short of that size."""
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
    """A timeout or a cut connection. A refusal of the address (4xx) is not tried again."""
    if isinstance(why, Refused):
        return False
    if isinstance(why, urllib.error.HTTPError) and why.code < 500:
        return False
    return isinstance(why, (TimeoutError, urllib.error.URLError, OSError, http.client.HTTPException))


def _one_go(url: str, dest: Path, limit: int, told: Callable[[int], None], have: int) -> int:
    """One request. Returns how many bytes `dest` holds after it."""
    with _open(url, have) as response:
        status = getattr(response, "status", None) or response.getcode()
        if have and status == 416 and dest.is_file() and dest.stat().st_size == limit:
            return limit
        if have and (status == 200 or (status == 206 and not _range_starts_at(response, have))):
            # The server sent the whole pack, or a range that does not continue what we have.
            have = 0
        if have and status not in (200, 206) and status != 416:
            raise urllib.error.HTTPError(url, status, "the pack could not be fetched", response.headers, None)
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
                told(done)
            out.flush()
        if expected is not None and got < int(expected):
            raise OSError("the connection closed before the pack was whole")
        return done


def _download(url: str, dest: Path, limit: int, told: Callable[[int], None], checksum: str = "") -> None:
    """Write what is at an https address to `dest`, `limit` bytes at the most, and say how many
    are there after each piece. A timeout or a cut connection is tried again in the same call,
    from the bytes already written. A half that belongs to `checksum` is kept when every try fails,
    so the next call continues it. The log says how many bytes arrived and how long it took."""
    began = time.monotonic()
    have = dest.stat().st_size if _half_is_this_pack(dest, limit, checksum) else 0
    if not have:
        _drop_download(dest)
    _write_note(dest, limit, checksum)
    if have:
        told(have)
        print(f"[update] The pack continues from {have} of {limit} bytes")
    last: BaseException | None = None
    for attempt in range(1, FETCH_TRIES + 1):
        try:
            have = _one_go(url, dest, limit, told, have)
            took = time.monotonic() - began
            print(f"[update] The pack was fetched: {have} bytes in {took:.1f} s")
            try:
                _note_of(dest).unlink()
            except OSError:
                pass
            return
        except Refused:
            _drop_download(dest)
            raise
        except (TimeoutError, urllib.error.URLError, OSError, http.client.HTTPException) as why:
            last = why
            have = dest.stat().st_size if dest.is_file() else 0
            if have > limit:
                _drop_download(dest)
                raise Refused("the pack is larger than the update file says") from None
            if attempt < FETCH_TRIES and _worth_another_try(why):
                print(f"[update] The fetch stopped after {have} of {limit} bytes ({why}); trying again from there")
                time.sleep(FETCH_PAUSE_S)
                continue
            break
    took = time.monotonic() - began
    if checksum and 0 < have < limit:
        print(f"[update] The pack stopped at {have} of {limit} bytes after {took:.1f} s ({last}); kept for the next tap")
    else:
        _drop_download(dest)
        print(f"[update] The pack was not fetched: {have} of {limit} bytes in {took:.1f} s ({last})")
    assert last is not None
    raise last


def _restart() -> None:
    """End the app, as systemd does when it stops the unit. The unit starts
    it again ten seconds later (Restart=always in aura4.service), from the
    tree that is in place by then. The app's account has no sudo rule for
    `systemctl restart`, and needs none for this."""
    os.kill(os.getpid(), signal.SIGTERM)
