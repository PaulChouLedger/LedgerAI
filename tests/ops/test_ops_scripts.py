"""Tests for the ops/ scripts, run against a stand-in for the Jetson.

No board is needed. Each test builds a small throwaway repo containing a copy
of ops/, plus a fake home directory that plays the board. Fake `ssh`, `sudo`,
`systemctl` and `journalctl` commands on PATH run everything locally and
record what the scripts asked the board to do.

Run:  .venv/bin/python -m pytest tests/ops -q

Limit: this proves the scripts' logic (what is copied, protected, restarted,
and which exit codes result). It does not prove behaviour on a real Jetson.
"""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REAL_OPS = Path(__file__).resolve().parents[2] / "ops"

FAKE_SSH = """#!/bin/bash
# Stand-in for ssh: drop the options and host, run the command locally in the fake home.
while [ $# -gt 0 ]; do
  case "$1" in
    -o|-l|-p|-i|-F) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
host="$1"; shift
if [ "$host" = unreachable ]; then
  echo "ssh: connect to host unreachable: Operation timed out" >&2
  exit 255
fi
cd "$FAKE_HOME" && HOME="$FAKE_HOME" exec bash -c "$*"
"""

FAKE_SUDO = """#!/bin/bash
if [ -e "$FAKE_HOME/.sudo_needs_password" ]; then
  echo "sudo: a password is required" >&2
  exit 1
fi
[ "$1" = "-n" ] && shift
exec "$@"
"""

# A unit is active when $FAKE_HOME/.active_<unit> exists. Its process id is
# the content of .pid_<unit>. A unit with a .crashing_<unit> file reports a new
# process id every time it is asked, the way a crash-looping unit does.
FAKE_SYSTEMCTL = """#!/bin/bash
for arg in "$@"; do unit="$arg"; done
case "$1" in
  is-active)
    if [ -e "$FAKE_HOME/.active_$unit" ]; then echo active; exit 0; fi
    echo inactive; exit 3
    ;;
  show)
    if [ -e "$FAKE_HOME/.crashing_$unit" ]; then
      pid=$(( $(cat "$FAKE_HOME/.crashing_$unit") + 1 ))
      echo "$pid" > "$FAKE_HOME/.crashing_$unit"
      echo "$pid"
    else
      cat "$FAKE_HOME/.pid_$unit" 2>/dev/null || echo 0
    fi
    ;;
  *)
    echo "systemctl $*" >> "$FAKE_HOME/calls.log"
    ;;
esac
"""

FAKE_JOURNALCTL = """#!/bin/bash
echo "journalctl $*"
"""

UNITS = ["aura4.service", "aura-ingest.service"]

CONF = """JETSON_SSH_HOST={host}
JETSON_REMOTE_DIR=LedgerAI
JETSON_UNITS="aura4.service aura-ingest.service"
JETSON_HEALTH_WAIT_SECONDS=0
JETSON_SETTLE_SECONDS=0
"""


def write(path: Path, text: str, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Board:
    """A throwaway repo, a fake board home, and a way to run ops scripts against it."""

    def __init__(self, tmp: Path):
        self.repo = tmp / "repo"
        self.home = tmp / "home"
        self.bin = tmp / "bin"
        self.conf = tmp / "test.conf"
        self.remote = self.home / "LedgerAI"
        self.home.mkdir()

        for name, body in [("ssh", FAKE_SSH), ("sudo", FAKE_SUDO),
                           ("systemctl", FAKE_SYSTEMCTL), ("journalctl", FAKE_JOURNALCTL)]:
            write(self.bin / name, body, executable=True)
        self.set_host("fakejetson")

        # The repo under test: the real ops/ scripts plus a few representative files.
        shutil.copytree(REAL_OPS, self.repo / "ops")
        write(self.repo / "ops" / "check.known_failures", "")
        write(self.repo / "app" / "main.py", "print('hello')\n")
        write(self.repo / "boot" / "start_aura.sh", "#!/bin/bash\nexec python3 aura.py\n")
        write(self.repo / "data" / "settings.json", '{"from": "repo"}\n')
        write(self.repo / ".gitignore", ".env\n__pycache__/\nmodels/\n.cursor/\n")
        # Present in the working tree, but must never reach the board:
        write(self.repo / ".env", "API_KEY=secret\n")
        write(self.repo / "app" / "__pycache__" / "main.cpython-310.pyc", "bytecode")
        write(self.repo / "models" / "weights.gguf", "weights")
        write(self.repo / ".cursor" / "skills" / "x" / "SKILL.md", "skill")
        self.git("init", "-q", "-b", "main")
        self.commit("initial")

    def set_host(self, host: str) -> None:
        write(self.conf, CONF.format(host=host))

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
             "-c", "commit.gpgsign=false", *args],
            cwd=self.repo, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def run(self, script: str, *args: str, lead: bool = True, factory: bool = False) -> subprocess.CompletedProcess:
        env = {name: value for name, value in os.environ.items() if name not in ("AURA_LEAD", "AURA_FACTORY")}
        if lead:
            env["AURA_LEAD"] = "1"      # only the lead agent changes a board
        if factory:
            env["AURA_FACTORY"] = "1"   # a step done by hand at the bench
        env.update({
            "PATH": f"{self.bin}{os.pathsep}{env['PATH']}",
            "FAKE_HOME": str(self.home),
            "OPS_CONF": str(self.conf),
        })
        return subprocess.run(
            [str(self.repo / "ops" / script), *args],
            env=env, capture_output=True, text=True, timeout=120,
        )

    def units_up(self, *units: str) -> None:
        for number, unit in enumerate(units, start=100):
            (self.home / f".active_{unit}").touch()
            (self.home / f".pid_{unit}").write_text(f"{number}\n")

    def unit_crash_loops(self, unit: str) -> None:
        (self.home / f".crashing_{unit}").write_text("500\n")

    def calls(self) -> list:
        log = self.home / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def stamp(self) -> str:
        return (self.remote / ".deploy_stamp").read_text()


@pytest.fixture
def board(tmp_path):
    return Board(tmp_path)


# --- status.sh ---------------------------------------------------------------

def test_status_exits_2_with_guidance_when_board_unreachable(board):
    board.set_host("unreachable")
    result = board.run("status.sh")
    assert result.returncode == 2
    assert "Cannot reach 'unreachable' over SSH" in result.stderr
    assert "jetson-setup" in result.stderr


def test_status_exits_1_and_names_the_unit_that_is_not_active(board):
    board.units_up("aura4.service")
    result = board.run("status.sh")
    assert result.returncode == 1
    assert "aura4.service active pid 100" in result.stdout
    assert "aura-ingest.service inactive pid 0" in result.stdout
    assert "no deploy stamp" in result.stdout


def test_status_exits_0_when_every_unit_is_active(board):
    board.units_up(*UNITS)
    result = board.run("status.sh")
    assert result.returncode == 0
    assert "inactive" not in result.stdout


# --- deploy.sh: what gets copied ------------------------------------------------

def test_dry_run_on_fresh_board_copies_nothing(board):
    result = board.run("deploy.sh", "--dry-run")
    assert result.returncode == 0
    assert "DRY RUN" in result.stdout
    assert not board.remote.exists()


def test_deploy_copies_code_but_not_secrets_weights_or_tooling(board):
    result = board.run("deploy.sh")
    assert result.returncode == 0, result.stderr

    assert (board.remote / "app" / "main.py").read_text() == "print('hello')\n"
    assert (board.remote / "boot" / "start_aura.sh").exists()
    assert (board.remote / "data" / "settings.json").exists()

    for never_copied in [".env", ".git", ".cursor", "app/__pycache__", "models"]:
        assert not (board.remote / never_copied).exists(), never_copied


def test_a_commit_is_deployed_from_a_worktree_of_it_and_not_from_a_checkout_with_unfinished_work(board, tmp_path):
    """The checkout is shared, and a deploy copies whatever is in it: on 11 December that put a boot script on a
    board that ran a script somebody had not written yet. In a worktree .git is a file, not a folder."""
    commit = board.git("rev-parse", "HEAD")
    write(board.repo / "boot" / "start_aura.sh", "#!/bin/bash\nexec ./not_written_yet.sh\n")
    write(board.remote / ".git" / "config", "the board's own, from a clone made long ago\n")
    tree = tmp_path / "tree"
    board.git("worktree", "add", "-q", "--detach", str(tree), commit)
    assert (tree / ".git").is_file()

    result = subprocess.run([str(tree / "ops" / "deploy.sh")], capture_output=True, text=True, timeout=120,
                            env={**os.environ, "PATH": f"{board.bin}{os.pathsep}{os.environ['PATH']}",
                                 "FAKE_HOME": str(board.home), "OPS_CONF": str(board.conf), "AURA_LEAD": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert (board.remote / "boot" / "start_aura.sh").read_text() == "#!/bin/bash\nexec python3 aura.py\n"
    assert (board.remote / ".git" / "config").read_text() == "the board's own, from a clone made long ago\n"
    assert f"commit: {commit}" in board.stamp() and "uncommitted_changes: no" in board.stamp()


# --- Only the lead agent pushes and changes a board ----------------------------------

def test_an_agent_that_is_not_the_lead_cannot_deploy_and_can_still_look(board):
    """Several agents work in the checkout. Each deployed when its own task was done, and the board ran
    whatever was there at that moment."""
    for arguments in ([], ["--restart"], ["--delete"]):
        result = board.run("deploy.sh", *arguments, lead=False)
        assert result.returncode == 77 and "only the lead agent" in result.stderr, arguments
        assert "scratch/reports/" in result.stderr, "it is told what to do instead"
    assert not board.remote.exists() and board.calls() == [], "nothing was copied and nothing restarted"

    looked = board.run("deploy.sh", "--dry-run", lead=False)
    assert looked.returncode == 0 and "DRY RUN" in looked.stdout
    assert board.run("status.sh", lead=False).returncode in (0, 1), "reading a board is open to everyone"


def test_a_push_is_refused_to_all_but_the_lead(board, tmp_path):
    """The hook is ops/hooks/pre-push, copied into .git/hooks of the clone the agents work in."""
    hook = REAL_OPS / "hooks" / "pre-push"
    assert os.access(hook, os.X_OK)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    board.git("remote", "add", "origin", str(origin))
    shutil.copy(hook, board.repo / ".git" / "hooks" / "pre-push")

    def push(**more):
        env = {name: value for name, value in os.environ.items() if name != "AURA_LEAD"}
        return subprocess.run(["git", "push", "-q", "origin", "main"], cwd=board.repo, env={**env, **more},
                              capture_output=True, text=True)

    def pushed():
        return subprocess.run(["git", "--git-dir", str(origin), "rev-parse", "-q", "--verify", "main"],
                              capture_output=True, text=True).stdout.strip()

    refused = push()
    assert refused.returncode != 0 and "only the lead agent pushes" in refused.stderr and pushed() == ""
    assert "scratch/reports/" in refused.stderr
    assert push(AURA_LEAD="1").returncode == 0 and pushed() == board.git("rev-parse", "HEAD")


def test_copy_only_deploy_restarts_nothing_and_says_so(board):
    result = board.run("deploy.sh")
    assert result.returncode == 0
    assert "the running app still uses the old code" in result.stdout
    assert board.calls() == []


def test_dry_run_lists_changes_without_applying_them(board):
    board.run("deploy.sh")
    write(board.repo / "app" / "main.py", "print('changed')\n")
    result = board.run("deploy.sh", "--dry-run")
    assert result.returncode == 0
    assert "app/main.py" in result.stdout
    assert "Nothing was copied" in result.stdout
    assert (board.remote / "app" / "main.py").read_text() == "print('hello')\n"


# --- deploy.sh: the stamp -------------------------------------------------------

def test_stamp_records_clean_commit(board):
    commit = board.git("rev-parse", "HEAD")
    board.run("deploy.sh")
    stamp = board.stamp()
    assert f"commit: {commit}" in stamp
    assert "branch: main" in stamp
    assert "uncommitted_changes: no" in stamp
    assert "changed_files" not in stamp


def test_stamp_names_uncommitted_files(board):
    write(board.repo / "app" / "main.py", "print('work in progress')\n")
    board.run("deploy.sh")
    stamp = board.stamp()
    assert "uncommitted_changes: yes" in stamp
    assert "app/main.py" in stamp


# --- deploy.sh: protecting the board's state -------------------------------------

def test_board_data_is_never_overwritten_but_missing_files_are_added(board):
    board.run("deploy.sh")
    write(board.remote / "data" / "settings.json", '{"from": "board"}\n')
    write(board.repo / "data" / "settings.json", '{"from": "repo, edited"}\n')
    write(board.repo / "data" / "new_file.txt", "new\n")

    result = board.run("deploy.sh")
    assert result.returncode == 0
    assert (board.remote / "data" / "settings.json").read_text() == '{"from": "board"}\n'
    assert (board.remote / "data" / "new_file.txt").read_text() == "new\n"


def test_deploy_works_from_a_clone_that_has_no_data_folder(board):
    """git tracks nothing under data/, so a fresh clone has no such folder."""
    shutil.rmtree(board.repo / "data")
    result = board.run("deploy.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (board.remote / "app" / "main.py").exists()
    # The board still gets the folder the app writes its state into.
    assert (board.remote / "data").is_dir()


def test_without_delete_stale_files_stay_on_board(board):
    board.run("deploy.sh")
    write(board.remote / "app" / "stale.py", "old\n")
    board.run("deploy.sh")
    assert (board.remote / "app" / "stale.py").exists()


def test_delete_removes_stale_code_but_keeps_secrets_weights_data_and_stamp(board):
    board.run("deploy.sh")
    write(board.remote / "app" / "stale.py", "old\n")
    write(board.remote / ".env", "BOARD_KEY=1\n")
    write(board.remote / "models" / "board.gguf", "weights")
    write(board.remote / "data" / "runtime_only.json", "{}\n")

    preview = board.run("deploy.sh", "--delete", "--dry-run")
    deletions = [line for line in preview.stdout.splitlines() if "deleting" in line]
    assert len(deletions) == 1 and deletions[0].endswith("app/stale.py"), preview.stdout
    assert (board.remote / "app" / "stale.py").exists()

    result = board.run("deploy.sh", "--delete")
    assert result.returncode == 0
    assert not (board.remote / "app" / "stale.py").exists()
    for protected in [".env", "models/board.gguf",
                      "data/runtime_only.json", ".deploy_stamp"]:
        assert (board.remote / protected).exists(), protected


# --- deploy.sh: restart and the check that follows ---------------------------------

def test_restart_restarts_every_unit_and_passes_when_they_stay_up(board):
    board.units_up(*UNITS)
    result = board.run("deploy.sh", "--restart")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "every unit is active and stayed up" in result.stdout
    assert board.calls() == ["systemctl restart aura4.service",
                             "systemctl restart aura-ingest.service"]


def test_deploy_exits_1_when_a_unit_is_not_active_after_restart(board):
    board.units_up("aura4.service")
    result = board.run("deploy.sh", "--restart")
    assert result.returncode == 1
    assert "aura-ingest.service inactive" in result.stdout
    assert "not active" in result.stderr
    assert "Deploy complete" not in result.stdout


def test_deploy_exits_1_when_a_unit_is_active_but_keeps_restarting(board):
    board.units_up(*UNITS)
    board.unit_crash_loops("aura4.service")
    result = board.run("deploy.sh", "--restart")
    assert result.returncode == 1
    assert "stopped or was restarted by systemd" in result.stderr
    assert "Deploy complete" not in result.stdout


def test_deploy_exits_1_when_sudo_needs_a_password(board):
    board.units_up(*UNITS)
    (board.home / ".sudo_needs_password").touch()
    result = board.run("deploy.sh", "--restart")
    assert result.returncode == 1
    assert "Restart of aura4.service failed" in result.stderr
    assert "Deploy complete" not in result.stdout


def test_deploy_exits_2_when_board_unreachable(board):
    board.set_host("unreachable")
    assert board.run("deploy.sh").returncode == 2


@pytest.mark.parametrize("args", [
    ["--build", "whisper"],   # Docker builds are gone; the old option must not be silently accepted
    ["--no-such-option"],
])
def test_deploy_rejects_bad_arguments_before_touching_the_board(board, args):
    result = board.run("deploy.sh", *args)
    assert result.returncode == 64
    assert not board.remote.exists()


# --- run_remote.sh and logs.sh ----------------------------------------------------

def test_run_remote_runs_in_repo_dir_and_returns_the_command_exit_code(board):
    board.run("deploy.sh")
    result = board.run("run_remote.sh", "pwd")
    assert result.returncode == 0
    assert result.stdout.strip().endswith("/LedgerAI")
    assert board.run("run_remote.sh", "exit 7").returncode == 7


def test_logs_file_returns_last_lines(board):
    write(board.home / "app.log", "one\ntwo\nthree\n")
    result = board.run("logs.sh", "file", "app.log", "2")
    assert result.returncode == 0
    assert result.stdout == "two\nthree\n"


def test_logs_unit_asks_the_journal_for_that_unit(board):
    result = board.run("logs.sh", "unit", "aura4.service", "50")
    assert result.returncode == 0
    assert result.stdout.strip() == "journalctl -u aura4.service -n 50 --no-pager"


@pytest.mark.parametrize("args", [["nonsense", "x"], ["docker", "whisper"],
                                  ["file", "app.log", "many"], ["file"]])
def test_logs_rejects_bad_arguments(board, args):
    assert board.run("logs.sh", *args).returncode == 64


# --- check.sh ---------------------------------------------------------------------

def test_check_passes_on_a_clean_tree(board):
    result = board.run("check.sh")
    assert result.returncode == 0, result.stdout
    assert "0 new failure(s)" in result.stdout


def test_check_fails_on_new_broken_python_and_shell_even_if_untracked(board):
    write(board.repo / "app" / "broken.py", "def f(:\n")
    write(board.repo / "app" / "broken.sh", "#!/bin/bash\nif true; then\n")
    result = board.run("check.sh")
    assert result.returncode == 1
    assert "FAIL    app/broken.py" in result.stdout
    assert "FAIL    app/broken.sh" in result.stdout


def test_check_tolerates_listed_failures_and_rejects_stale_entries(board):
    write(board.repo / "app" / "broken.py", "def f(:\n")
    write(board.repo / "ops" / "check.known_failures", "# listed on purpose\napp/broken.py\n")
    listed = board.run("check.sh")
    assert listed.returncode == 0
    assert "known   app/broken.py" in listed.stdout

    write(board.repo / "app" / "broken.py", "def f():\n    pass\n")
    fixed_but_still_listed = board.run("check.sh")
    assert fixed_but_still_listed.returncode == 1
    assert "STALE   app/broken.py" in fixed_but_still_listed.stdout


# --- ops/jetson.conf ---------------------------------------------------------------

def settings_used_by_the_scripts() -> set:
    used = set()
    for script in REAL_OPS.glob("*.sh"):
        used |= set(re.findall(r"JETSON_[A-Z_]+", script.read_text()))
    return used


@pytest.mark.parametrize("conf_text", [(REAL_OPS / "jetson.conf").read_text(), CONF],
                         ids=["ops/jetson.conf", "the config these tests use"])
def test_config_defines_every_setting_the_scripts_read(conf_text):
    """The scripts run with `set -u`, so a setting missing from the config stops them."""
    defined = set(re.findall(r"^(JETSON_[A-Z_]+)=", conf_text, flags=re.MULTILINE))
    assert defined == settings_used_by_the_scripts()


def settings_of(conf: Path) -> dict:
    """What a script has once it has read this config, as lib.sh reads it."""
    listed = subprocess.run(["bash", "-c", 'source "$1" && for name in ${!JETSON_@}; do echo "$name=${!name}"; done',
                             "bash", str(conf)], capture_output=True, text=True, check=True).stdout
    return dict(line.split("=", 1) for line in listed.splitlines())


def test_a_script_goes_to_the_orin_nx_when_no_board_is_named():
    """There is one board. lib.sh reads ops/jetson.conf unless OPS_CONF names another file."""
    assert 'source "${OPS_CONF:-$OPS_DIR/jetson.conf}"' in (REAL_OPS / "lib.sh").read_text()
    assert settings_of(REAL_OPS / "jetson.conf")["JETSON_SSH_HOST"] == "jetson-nx"


def test_the_config_under_the_boards_old_name_says_what_the_config_says():
    """`OPS_CONF=ops/jetson-nx.conf` is in notes and habits from when ops/jetson.conf named another board.
    It goes to the same board, with the same settings, for as long as the file is kept."""
    assert settings_of(REAL_OPS / "jetson-nx.conf") == settings_of(REAL_OPS / "jetson.conf")


# --- put_env.sh: the Telegram tokens, put on a puck at the factory ------------------------------
# The user, 24 December, 06:47: "add the copying of env with token after install is done so theres is no
# need for nano". And a second bot, in case one is lost or down.

MADE_UP = "TELEGRAM_BOT_TOKEN=111111:made-up-main\nTELEGRAM_BACKUP_BOT_TOKEN='222222:made-up-backup'\n"


def installed(board):
    (board.remote / "setup").mkdir(parents=True)
    return board


def test_put_env_puts_both_tokens_on_the_board_mode_600_and_keeps_its_other_lines(board):
    installed(board)
    write(board.repo / ".env", "MAC_ONLY=not-for-the-board\n" + MADE_UP)
    write(board.remote / ".env", "AURA_SETTING=kept\nTELEGRAM_BOT_TOKEN=000:old\n")
    (board.remote / ".env").chmod(0o644)
    result = board.run("put_env.sh", factory=True)
    assert result.returncode == 0, result.stderr
    on_board = (board.remote / ".env").read_text()
    assert on_board == ("AURA_SETTING=kept\nTELEGRAM_BOT_TOKEN=111111:made-up-main\n"
                        "TELEGRAM_BACKUP_BOT_TOKEN=222222:made-up-backup\n")
    assert stat.S_IMODE((board.remote / ".env").stat().st_mode) == 0o600
    said = result.stdout + result.stderr
    assert "made-up" not in said and "Put TELEGRAM_BOT_TOKEN and TELEGRAM_BACKUP_BOT_TOKEN" in said
    assert [path.name for path in board.remote.iterdir() if path.name.startswith(".env")] == [".env"]


def test_put_env_makes_the_file_on_a_board_that_has_none(board):
    installed(board)
    write(board.repo / ".env", MADE_UP)
    assert board.run("put_env.sh", factory=True).returncode == 0
    assert stat.S_IMODE((board.remote / ".env").stat().st_mode) == 0o600
    assert "111111:made-up-main" in (board.remote / ".env").read_text()


@pytest.mark.parametrize("mac_env", ["", "TELEGRAM_BOT_TOKEN=your_telegram_bot_token\n", "TELEGRAM_BOT_TOKEN=\n",
                                     "TELEGRAM_BACKUP_BOT_TOKEN=2:only-the-second\n"],
                         ids=["none", "the placeholder", "no value", "only the second"])
def test_put_env_refuses_without_a_real_first_token_and_touches_nothing(board, mac_env):
    installed(board)
    write(board.repo / ".env", mac_env)
    result = board.run("put_env.sh", factory=True)
    assert result.returncode == 1 and "has no TELEGRAM_BOT_TOKEN" in result.stderr
    assert not (board.remote / ".env").exists()
    assert "only-the-second" not in result.stdout + result.stderr


def test_put_env_refuses_one_token_given_twice(board):
    installed(board)
    write(board.repo / ".env", "TELEGRAM_BOT_TOKEN=1:same\nTELEGRAM_BACKUP_BOT_TOKEN=1:same\n")
    result = board.run("put_env.sh", factory=True)
    assert result.returncode == 1 and "is the same token" in result.stderr and "1:same" not in result.stderr
    assert not (board.remote / ".env").exists()


def test_put_env_with_one_token_puts_it_and_warns_of_the_second(board):
    installed(board)
    write(board.repo / ".env", "TELEGRAM_BOT_TOKEN=111111:made-up-main\n")
    result = board.run("put_env.sh", factory=True)
    assert result.returncode == 0
    assert (board.remote / ".env").read_text() == "TELEGRAM_BOT_TOKEN=111111:made-up-main\n"
    assert "has no TELEGRAM_BACKUP_BOT_TOKEN" in result.stderr


def test_put_env_is_a_factory_step_and_its_dry_run_is_open(board):
    installed(board)
    write(board.repo / ".env", MADE_UP)
    refused = board.run("put_env.sh")          # the lead's word is not the factory's
    assert refused.returncode == 77 and not (board.remote / ".env").exists()
    looked = board.run("put_env.sh", "--dry-run", "--host", "aura@10.0.0.99", lead=False)
    assert looked.returncode == 0 and "Would put" in looked.stdout and "aura@10.0.0.99" in looked.stdout
    assert "made-up" not in looked.stdout + looked.stderr and not (board.remote / ".env").exists()


def test_put_env_wants_the_install_first(board):
    write(board.repo / ".env", MADE_UP)
    board.remote.mkdir()
    result = board.run("put_env.sh", factory=True)
    assert result.returncode == 3 and "Run the install there first" in result.stderr
    assert not (board.remote / ".env").exists()


def test_put_env_exits_2_when_the_board_is_unreachable(board):
    write(board.repo / ".env", MADE_UP)
    board.set_host("unreachable")
    assert board.run("put_env.sh", factory=True).returncode == 2


def test_put_env_never_has_a_token_on_a_command_line():
    """What is on a command line can be read by anybody on either machine while it runs (ps)."""
    script = (REAL_OPS / "put_env.sh").read_text()
    remote_call = script[script.index("} | remote "):]
    assert "$main" not in remote_call and "$backup" not in remote_call


def test_put_env_reads_a_last_line_with_no_newline_after_it(board):
    """The lead, 24 December, 07:36: the Mac's .env, written by hand, ended without a newline, and the
    backup token on its last line was not found: only the first would have gone to the board."""
    installed(board)
    write(board.repo / ".env", "TELEGRAM_BOT_TOKEN=111111:made-up-main\nTELEGRAM_BACKUP_BOT_TOKEN=222222:made-up-backup")
    looked = board.run("put_env.sh", "--dry-run", lead=False)
    assert looked.returncode == 0 and "Would put TELEGRAM_BOT_TOKEN and TELEGRAM_BACKUP_BOT_TOKEN" in looked.stdout
    assert "warning" not in looked.stderr and "made-up" not in looked.stdout + looked.stderr
    assert board.run("put_env.sh", factory=True).returncode == 0
    assert (board.remote / ".env").read_text().endswith("TELEGRAM_BACKUP_BOT_TOKEN=222222:made-up-backup\n")
