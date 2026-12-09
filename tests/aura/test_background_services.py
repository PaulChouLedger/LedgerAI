"""The MVP keeps perpetual, household and presence switched off.

aura.py needs PyQt5 and the Jetson audio stack, so it cannot be imported on a
development machine. These tests read the source instead: each service must be
constructed only under its switch in core/config.py, and each switch must be
False. They fail if a merge from upstream starts a service unconditionally
again or flips a switch back on.
"""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

SERVICES = {
    "Perpetual": "PERPETUAL_SERVICE_ENABLED",
    "HouseholdEngagement": "HOUSEHOLD_SERVICE_ENABLED",
    "Presence": "PRESENCE_SERVICE_ENABLED",
}


def guards_for(source: str, class_name: str) -> list[list[str]]:
    """For every `class_name(...)` call, the `config.X` names of the if-tests around it."""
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
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == class_name):
            found.append(guards)
        for child in ast.iter_child_nodes(node):
            visit(child, guards)

    visit(ast.parse(source), [])
    return found


def config_value(name: str):
    tree = ast.parse((REPO / "aura" / "core" / "config.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} is not assigned in aura/core/config.py")


@pytest.mark.parametrize("class_name,flag", sorted(SERVICES.items()))
def test_service_is_started_only_under_its_switch(class_name, flag):
    calls = guards_for((REPO / "aura" / "aura.py").read_text(), class_name)
    assert calls, f"aura.py no longer constructs {class_name}; update this test"
    for guards in calls:
        assert flag in guards, f"{class_name}() is not inside `if config.{flag}:`"


@pytest.mark.parametrize("flag", sorted(SERVICES.values()))
def test_switch_is_off_for_the_mvp(flag):
    assert config_value(flag) is False


def test_guard_detection_sees_an_unguarded_call():
    unguarded = "def boot():\n    perpetual = Perpetual()\n    perpetual.start()\n"
    assert guards_for(unguarded, "Perpetual") == [[]]
