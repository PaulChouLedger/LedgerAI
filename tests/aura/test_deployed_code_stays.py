"""The board keeps the code that ops/deploy.sh copied to it.

Two things on the board could replace that code with origin/puck-native: the
boot script, which used to reset to it on every boot, and the update button in
Settings. The boot script no longer touches git at all, and the update checker
is behind a switch that is off. These tests fail if a merge from upstream
brings either back.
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
