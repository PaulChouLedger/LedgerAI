"""The board keeps the code that ops/deploy.sh copied to it.

Two things on the board could replace that code with origin/puck-native: the
boot script, which used to reset to it on every boot, and the update button in
Settings. Both are behind a switch that is off. These tests fail if a merge
from upstream brings either back unconditionally.

The boot script cannot be run whole on a development machine (it kills audio
processes and starts the app), so the sync block is cut out of it and run on
its own against a throwaway git repo.
"""

import ast
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BOOT_SCRIPT = REPO / "boot" / "start_aura.sh"


def boot_script_lines() -> list[str]:
    return BOOT_SCRIPT.read_text().splitlines()


def sync_block() -> str:
    """The `if [ -n "$BOOT_SYNC_BRANCH" ] ... fi` block of the boot script."""
    lines = boot_script_lines()
    start = next(i for i, line in enumerate(lines) if line.startswith('if [ -n "$BOOT_SYNC_BRANCH" ]'))
    end = next(i for i in range(start, len(lines)) if lines[i] == "fi")
    return "\n".join(lines[start:end + 1])


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


def board_with_deployed_change(tmp_path: Path) -> Path:
    """A clone that tracks origin/main and holds one change not on origin."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "app.py").write_text("from origin\n")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "initial")
    board = tmp_path / "board"
    git(tmp_path, "clone", "-q", str(origin), str(board))
    (board / "app.py").write_text("deployed from the Mac\n")
    return board


def run_sync_block(board: Path, branch: str) -> str:
    script = f'BOOT_SYNC_BRANCH="{branch}"\n{sync_block()}\n'
    result = subprocess.run(["bash", "-c", script], cwd=board, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_boot_sync_is_off_in_the_boot_script():
    assignments = [line for line in boot_script_lines() if re.match(r"\s*BOOT_SYNC_BRANCH=", line)]
    assert assignments == ['BOOT_SYNC_BRANCH=""']


def test_boot_script_only_touches_git_inside_the_sync_block():
    outside = BOOT_SCRIPT.read_text().replace(sync_block(), "")
    commands = [line for line in outside.splitlines()
                if re.match(r"\s*(sudo\s+)?git\s", line)]
    assert commands == []


def test_with_sync_off_the_deployed_change_survives_a_boot(tmp_path):
    board = board_with_deployed_change(tmp_path)
    output = run_sync_block(board, "")
    assert "Boot sync is off" in output
    assert (board / "app.py").read_text() == "deployed from the Mac\n"
    assert git(board, "stash", "list") == ""


def test_with_a_branch_set_the_sync_block_does_reset_the_code(tmp_path):
    """Shows the test above passes because of the switch, not because the block is inert."""
    board = board_with_deployed_change(tmp_path)
    run_sync_block(board, "main")
    assert (board / "app.py").read_text() == "from origin\n"


def updater_start_guards() -> list[list[str]]:
    """For every `updater.start()` call in aura.py, the `config.X` if-tests around it."""
    found = []

    def visit(node, guards):
        if isinstance(node, ast.If):
            test = node.test
            own = guards
            if (isinstance(test, ast.Attribute) and isinstance(test.value, ast.Name)
                    and test.value.id == "config"):
                own = guards + [test.attr]
            for child in node.body:
                visit(child, own)
            for child in node.orelse:
                visit(child, guards)
            return
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "start" and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "updater"):
            found.append(guards)
        for child in ast.iter_child_nodes(node):
            visit(child, guards)

    visit(ast.parse((REPO / "aura" / "aura.py").read_text()), [])
    return found


def test_update_checker_is_started_only_under_its_switch_and_the_switch_is_off():
    calls = updater_start_guards()
    assert calls, "aura.py no longer calls updater.start(); update this test"
    for guards in calls:
        assert "OTA_UPDATER_ENABLED" in guards

    config = ast.parse((REPO / "aura" / "core" / "config.py").read_text())
    values = [ast.literal_eval(node.value) for node in config.body
              if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "OTA_UPDATER_ENABLED" for t in node.targets)]
    assert values == [False]
