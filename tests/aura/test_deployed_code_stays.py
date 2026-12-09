"""The board keeps the code that ops/deploy.sh copied to it.

Two things on the board used to replace that code with origin/puck-native: the
boot script, which reset to it on every boot, and an update button in Settings.
Both are gone. These tests fail if a merge from upstream brings either back.
"""

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BOOT_SCRIPT = REPO / "boot" / "start_aura.sh"


def test_boot_script_never_runs_git():
    commands = [line for line in BOOT_SCRIPT.read_text().splitlines()
                if re.match(r"\s*(sudo\s+)?git\s", line) or "BOOT_SYNC" in line]
    assert commands == []


def test_git_detection_sees_a_git_command():
    assert re.match(r"\s*(sudo\s+)?git\s", '    git reset --hard "origin/main"')
    assert re.match(r"\s*(sudo\s+)?git\s", "sudo git fetch origin")


def git_commands_in(source: str) -> list[str]:
    """Every command line in Python source that starts with git: `["git", ...]` or "git ..."."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            first = node.elts[0]
            if isinstance(first, ast.Constant) and first.value == "git":
                found.append(ast.unparse(node))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and re.match(r"\s*(sudo\s+)?git\s", node.value):
            found.append(node.value)
    return found


def test_device_code_never_runs_git():
    found = {}
    for folder in ("aura", "rag", "boot"):
        for path in sorted((REPO / folder).rglob("*.py")):
            commands = git_commands_in(path.read_text())
            if commands:
                found[str(path.relative_to(REPO))] = commands
    assert found == {}


def test_git_detection_sees_git_commands_in_python():
    assert git_commands_in('subprocess.run(["git", "fetch", "origin"])') == ["['git', 'fetch', 'origin']"]
    assert git_commands_in('os.system("git reset --hard origin/main")') == ["git reset --hard origin/main"]
    assert git_commands_in('print("the git history")') == []
