"""Tests for the ops/ scripts, run against a stand-in for the Jetson.

No board is needed. Each test builds a small throwaway repo containing a copy
of ops/, plus a fake home directory that plays the board. Fake `ssh`, `curl`,
`docker`, `sudo` and `systemctl` commands on PATH run everything locally and
record what the scripts asked the board to do.

Run:  .venv/bin/python -m pytest tests/ops -q

Limit: this proves the scripts' logic (what is copied, protected, restarted,
and which exit codes result). It does not prove behaviour on a real Jetson.
"""

import os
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

# A service is "up" when the file $FAKE_HOME/.up_<port> exists.
FAKE_CURL = """#!/bin/bash
for arg in "$@"; do url="$arg"; done
port="${url##*localhost:}"; port="${port%%/*}"
[ -e "$FAKE_HOME/.up_$port" ]
"""

FAKE_DOCKER = """#!/bin/bash
echo "docker $*" >> "$FAKE_HOME/calls.log"
if [ "$1 $2" = "compose build" ] && [ -e "$FAKE_HOME/.docker_build_fails" ]; then
  echo "build error" >&2
  exit 1
fi
exit 0
"""

FAKE_SUDO = """#!/bin/bash
if [ -e "$FAKE_HOME/.sudo_needs_password" ]; then
  echo "sudo: a password is required" >&2
  exit 1
fi
[ "$1" = "-n" ] && shift
exec "$@"
"""

FAKE_SYSTEMCTL = """#!/bin/bash
echo "systemctl $*" >> "$FAKE_HOME/calls.log"
"""

CONF = """JETSON_SSH_HOST={host}
JETSON_REMOTE_DIR=LedgerAI
JETSON_HEALTH_CHECKS="llm:1111 whisper:2222"
JETSON_SYSTEMD_UNIT=aura.service
JETSON_HEALTH_WAIT_SECONDS=0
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

        for name, body in [("ssh", FAKE_SSH), ("curl", FAKE_CURL), ("docker", FAKE_DOCKER),
                           ("sudo", FAKE_SUDO), ("systemctl", FAKE_SYSTEMCTL)]:
            write(self.bin / name, body, executable=True)
        self.set_host("fakejetson")

        # The repo under test: the real ops/ scripts plus a few representative files.
        shutil.copytree(REAL_OPS, self.repo / "ops")
        write(self.repo / "ops" / "check.known_failures", "")
        write(self.repo / "app" / "main.py", "print('hello')\n")
        write(self.repo / "setup" / "docker-compose.yml", "services: {}\n")
        write(self.repo / "data" / "settings.json", '{"from": "repo"}\n')
        write(self.repo / ".gitignore", ".env\n__pycache__/\nmodels/\n.cursor/\n")
        # Present in the working tree, but must never reach the board:
        write(self.repo / ".env", "API_KEY=secret\n")
        write(self.repo / "app" / "__pycache__" / "main.cpython-310.pyc", "bytecode")
        write(self.repo / "containers" / "llm" / "models" / "weights.gguf", "weights")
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

    def run(self, script: str, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.update({
            "PATH": f"{self.bin}{os.pathsep}{env['PATH']}",
            "FAKE_HOME": str(self.home),
            "OPS_CONF": str(self.conf),
        })
        return subprocess.run(
            [str(self.repo / "ops" / script), *args],
            env=env, capture_output=True, text=True, timeout=120,
        )

    def service_up(self, *ports: int) -> None:
        for port in ports:
            (self.home / f".up_{port}").touch()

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


def test_status_exits_1_and_names_the_service_that_is_down(board):
    board.service_up(1111)
    result = board.run("status.sh")
    assert result.returncode == 1
    assert "llm 1111 UP" in result.stdout
    assert "whisper 2222 DOWN" in result.stdout
    assert "no deploy stamp" in result.stdout


def test_status_exits_0_when_every_service_is_up(board):
    board.service_up(1111, 2222)
    result = board.run("status.sh")
    assert result.returncode == 0
    assert "DOWN" not in result.stdout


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
    assert (board.remote / "setup" / "docker-compose.yml").exists()
    assert (board.remote / "data" / "settings.json").exists()

    for never_copied in [".env", ".git", ".cursor", "app/__pycache__", "containers/llm/models"]:
        assert not (board.remote / never_copied).exists(), never_copied


def test_copy_only_deploy_restarts_nothing_and_says_so(board):
    result = board.run("deploy.sh")
    assert result.returncode == 0
    assert "running services still use the old code" in result.stdout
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


def test_without_delete_stale_files_stay_on_board(board):
    board.run("deploy.sh")
    write(board.remote / "app" / "stale.py", "old\n")
    board.run("deploy.sh")
    assert (board.remote / "app" / "stale.py").exists()


def test_delete_removes_stale_code_but_keeps_secrets_weights_data_and_stamp(board):
    board.run("deploy.sh")
    write(board.remote / "app" / "stale.py", "old\n")
    write(board.remote / ".env", "BOARD_KEY=1\n")
    write(board.remote / "containers" / "llm" / "models" / "board.gguf", "weights")
    write(board.remote / "data" / "runtime_only.json", "{}\n")

    preview = board.run("deploy.sh", "--delete", "--dry-run")
    deletions = [line for line in preview.stdout.splitlines() if "deleting" in line]
    assert len(deletions) == 1 and deletions[0].endswith("app/stale.py"), preview.stdout
    assert (board.remote / "app" / "stale.py").exists()

    result = board.run("deploy.sh", "--delete")
    assert result.returncode == 0
    assert not (board.remote / "app" / "stale.py").exists()
    for protected in [".env", "containers/llm/models/board.gguf",
                      "data/runtime_only.json", ".deploy_stamp"]:
        assert (board.remote / protected).exists(), protected


# --- deploy.sh: build, restart, health gate ---------------------------------------

def test_build_and_restart_run_on_board_and_pass_when_healthy(board):
    board.service_up(1111, 2222)
    result = board.run("deploy.sh", "--build", "whisper", "--build", "memory", "--restart")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all services healthy" in result.stdout
    calls = board.calls()
    assert "docker compose build whisper" in calls
    assert "docker compose up -d whisper" in calls
    assert "docker compose build memory" in calls
    assert "systemctl restart aura.service" in calls


def test_deploy_exits_1_when_a_service_stays_down_after_restart(board):
    board.service_up(1111)
    result = board.run("deploy.sh", "--restart")
    assert result.returncode == 1
    assert "whisper 2222 DOWN" in result.stdout
    assert "still DOWN" in result.stderr


def test_deploy_exits_1_when_sudo_needs_a_password(board):
    board.service_up(1111, 2222)
    (board.home / ".sudo_needs_password").touch()
    result = board.run("deploy.sh", "--restart")
    assert result.returncode == 1
    assert "Restart failed" in result.stderr
    assert "all services healthy" not in result.stdout


def test_deploy_exits_1_when_a_build_fails(board):
    board.service_up(1111, 2222)
    (board.home / ".docker_build_fails").touch()
    result = board.run("deploy.sh", "--build", "whisper")
    assert result.returncode == 1
    assert "Build or start of 'whisper' failed" in result.stderr
    assert "docker compose up -d whisper" not in board.calls()


def test_deploy_exits_2_when_board_unreachable(board):
    board.set_host("unreachable")
    assert board.run("deploy.sh").returncode == 2


@pytest.mark.parametrize("args", [
    ["--build", "whisper; rm -rf /"],
    ["--build"],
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


@pytest.mark.parametrize("args", [["nonsense", "x"], ["file", "app.log", "many"], ["file"]])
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
