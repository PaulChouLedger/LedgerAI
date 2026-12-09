"""Names the app's modules take from each other must exist.

The app cannot be imported on a development machine (PyQt5, the Jetson audio
stack), so a name removed from one module while another still uses it would
only show up as a crash on the board. These tests read the source instead:

- every `from <app module> import name` finds `name` in that module;
- every `config.NAME` is assigned in core/config.py;
- every `state.name` is a setting, property or method of core/state.py.
"""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
AURA = REPO / "aura"
APP_FILES = sorted(p for p in AURA.rglob("*.py") if "__pycache__" not in p.parts)
APP_PACKAGES = {p.name for p in AURA.iterdir() if (p / "__init__.py").exists()}

# Imports that are already broken and not yet fixed. Each one is caught at run
# time by a try/except, so it fails quietly rather than crashing. An entry
# that stops being broken fails the test, so the list cannot go stale.
KNOWN_MISSING = {
    # The daily-brief page tries to stop narration through a module-level
    # speaker that does not exist, so leaving the page does not stop the audio.
    "aura/gui/complications/domains/financial.py": ["voice.speaker has no speaker"],
}


def tree_of(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def module_file(module: str) -> Path | None:
    """The file behind an app module name such as `voice.speaker`, or None."""
    base = AURA.joinpath(*module.split("."))
    if base.with_suffix(".py").exists():
        return base.with_suffix(".py")
    if (base / "__init__.py").exists():
        return base / "__init__.py"
    return None


def top_level_names(path: Path) -> set[str]:
    """Names a module defines at its top level, including under if/try."""
    names: set[str] = set()

    def add_target(target):
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                add_target(element)

    def visit(body):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    add_target(target)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                add_target(node.target)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    names.add((alias.asname or alias.name).split(".")[0])
            elif isinstance(node, ast.If):
                visit(node.body)
                visit(node.orelse)
            elif isinstance(node, ast.Try):
                visit(node.body)
                visit(node.orelse)
                visit(node.finalbody)
                for handler in node.handlers:
                    visit(handler.body)
            elif isinstance(node, (ast.With, ast.For, ast.While)):
                visit(node.body)

    visit(tree_of(path).body)
    return names


def missing_imports(path: Path) -> list[str]:
    """`from <app module> import name` statements whose name does not exist."""
    problems = []
    for node in ast.walk(tree_of(path)):
        if not isinstance(node, ast.ImportFrom) or node.level or not node.module:
            continue
        if node.module.split(".")[0] not in APP_PACKAGES:
            continue
        target = module_file(node.module)
        if target is None:
            problems.append(f"no module {node.module}")
            continue
        defined = top_level_names(target)
        for alias in node.names:
            if alias.name == "*" or alias.name in defined:
                continue
            if module_file(f"{node.module}.{alias.name}") is not None:
                continue  # a submodule, e.g. `from core import config`
            problems.append(f"{node.module} has no {alias.name}")
    return problems


def names_bound_to(tree: ast.Module, module: str, name: str) -> set[str]:
    """Local names under which a file imports `name` from `module`."""
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module and not node.level:
            for alias in node.names:
                if alias.name == name:
                    bound.add(alias.asname or alias.name)
    return bound


def attributes_read_from(tree: ast.Module, local_names: set[str]) -> list[tuple[int, str]]:
    return [
        (node.lineno, node.attr)
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in local_names
    ]


def state_members() -> set[str]:
    """Public members of the settings singleton, plus its persisted fields."""
    members: set[str] = set()
    for node in tree_of(AURA / "core" / "state.py").body:
        if isinstance(node, ast.ClassDef) and node.name == "_State":
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    members.add(item.name)
                elif isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name):
                            members.add(target.id)
    assert members, "core/state.py no longer defines _State; update this test"
    return members


def relative(path: Path) -> str:
    return str(path.relative_to(REPO))


@pytest.mark.parametrize("path", APP_FILES, ids=relative)
def test_imports_between_app_modules_exist(path):
    assert missing_imports(path) == KNOWN_MISSING.get(relative(path), [])


@pytest.mark.parametrize("path", APP_FILES, ids=relative)
def test_config_names_exist(path):
    tree = tree_of(path)
    local = names_bound_to(tree, "core", "config")
    defined = top_level_names(AURA / "core" / "config.py")
    unknown = [f"line {line}: config.{attr}" for line, attr in attributes_read_from(tree, local)
               if attr not in defined]
    assert unknown == []


@pytest.mark.parametrize("path", APP_FILES, ids=relative)
def test_state_members_exist(path):
    tree = tree_of(path)
    local = names_bound_to(tree, "core.state", "state")
    members = state_members()
    unknown = [f"line {line}: state.{attr}" for line, attr in attributes_read_from(tree, local)
               if not attr.startswith("_") and attr not in members]
    assert unknown == []


def test_a_missing_name_is_reported(tmp_path, monkeypatch):
    """The checks above see a removed name, a removed module and a removed setting."""
    source = (
        "from core.config import NO_SUCH_SETTING\n"
        "from services.no_such_module import start\n"
        "from core import config\n"
        "from core.state import state as _st\n"
        "print(config.NO_SUCH_SETTING, _st.no_such_member, _st.playing)\n"
    )
    path = tmp_path / "sample.py"
    path.write_text(source)
    assert missing_imports(path) == [
        "core.config has no NO_SUCH_SETTING",
        "no module services.no_such_module",
    ]
    tree = tree_of(path)
    config_reads = attributes_read_from(tree, names_bound_to(tree, "core", "config"))
    assert [attr for _, attr in config_reads] == ["NO_SUCH_SETTING"]
    state_reads = attributes_read_from(tree, names_bound_to(tree, "core.state", "state"))
    assert [attr for _, attr in state_reads if attr not in state_members()] == ["no_such_member"]
