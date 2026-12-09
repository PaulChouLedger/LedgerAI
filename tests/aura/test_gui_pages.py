"""The pages of the round display refer to each other by name.

A page is a class with a `name`; the ring, the boot tour and the window look
pages up by that name, and a name that matches nothing is skipped without an
error. The GUI cannot be run on a development machine, so these tests read the
source: every page name the code uses must belong to a page that exists, and
the Settings menu must draw and open the same list of pages.
"""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AURA = REPO / "aura"
COMPLICATIONS = AURA / "gui" / "complications"
SETTINGS = COMPLICATIONS / "settings.py"
APP_FILES = sorted(p for p in AURA.rglob("*.py") if "__pycache__" not in p.parts)

# Functions whose first argument is a page name.
LOOKUPS = {"get": "registry", "hit_complication": None}


def tree_of(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def page_names() -> set[str]:
    """The `name` of every page class under gui/complications/."""
    names = set()
    for path in sorted(COMPLICATIONS.rglob("*.py")):
        for node in ast.walk(tree_of(path)):
            if not isinstance(node, ast.ClassDef):
                continue
            for item in node.body:
                if (isinstance(item, ast.Assign) and isinstance(item.value, ast.Constant)
                        and isinstance(item.value.value, str)
                        and any(isinstance(t, ast.Name) and t.id == "name" for t in item.targets)):
                    names.add(item.value.value)
    return names


def assigned(path: Path, name: str):
    """The value assigned to `name` anywhere in a file (module or class level)."""
    for node in ast.walk(tree_of(path)):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} is not assigned in {path}")


def names_looked_up(path: Path) -> set[str]:
    """Page names passed as text to registry.get(...) and hit_complication(...)."""
    found = set()
    for node in ast.walk(tree_of(path)):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            called, owner = func.attr, getattr(func.value, "id", "")
        elif isinstance(func, ast.Name):
            called, owner = func.id, None
        else:
            continue
        if called not in LOOKUPS or LOOKUPS[called] != owner:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            found.add(first.value)
    return found


def test_there_are_pages_to_check():
    assert {"Settings", "Mute", "Topics Center"} <= page_names()


def test_the_default_ring_holds_pages_that_exist():
    dock = assigned(AURA / "core" / "config.py", "DEFAULT_DOCK")
    assert dock and set(dock) <= page_names()


def test_every_page_the_code_looks_up_exists():
    missing = {}
    pages = page_names()
    for path in APP_FILES:
        unknown = names_looked_up(path) - pages
        if unknown:
            missing[str(path.relative_to(REPO))] = sorted(unknown)
    assert missing == {}
    assert "Settings" in names_looked_up(AURA / "gui" / "window.py")


def test_the_boot_tour_points_at_pages_that_exist():
    lines = assigned(AURA / "boot" / "orchestrator.py", "TOUR_LINES")
    highlighted = {line[2] for line in lines if line[2] is not None}
    assert highlighted and highlighted <= page_names()


# --- The Settings menu -------------------------------------------------------

def settings_menu() -> list[tuple[str, str, float]]:
    """What menu_angles() in settings.py returns, without importing PyQt5."""
    wanted = {"MENU", "MENU_START_DEG", "menu_angles"}
    nodes = [node for node in tree_of(SETTINGS).body
             if (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in wanted)
             or (isinstance(node, ast.FunctionDef) and node.name in wanted)]
    assert len(nodes) == len(wanted)
    scope: dict = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SETTINGS), "exec"), scope)
    return scope["menu_angles"]()


def settings_pages_in_the_code() -> set[str]:
    """Every page name the app compares the open Settings page with, or sets it to."""
    def is_page(node):
        return ((isinstance(node, ast.Name) and node.id == "page")
                or (isinstance(node, ast.Attribute) and node.attr == "settings_page"))

    def texts(node):
        nodes = node.elts if isinstance(node, (ast.Tuple, ast.List, ast.Set)) else [node]
        return {n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)}

    found = set()
    for path in APP_FILES:
        for node in ast.walk(tree_of(path)):
            if isinstance(node, ast.Compare) and is_page(node.left):
                for comparator in node.comparators:
                    found |= texts(comparator)
            elif isinstance(node, ast.Assign) and any(is_page(t) for t in node.targets):
                found |= texts(node.value)
    return found


def test_settings_menu_and_the_page_code_name_the_same_pages():
    pages = {page for _label, page, _angle in settings_menu()}
    assert len(pages) == len(settings_menu())
    assert settings_pages_in_the_code() == pages


def test_settings_menu_labels_do_not_overlap_and_a_tap_selects_one():
    menu = settings_menu()
    source = SETTINGS.read_text()
    # The two numbers the menu is drawn and tapped with.
    assert "letter_spacing_deg=7.0" in source and "if abs(diff) < 28:" in source
    step = 360.0 / len(menu)
    assert step > 2 * 28
    for i, (label, _page, angle) in enumerate(menu):
        next_label, _next_page, next_angle = menu[(i + 1) % len(menu)]
        half = (len(label) - 1) * 7.0 / 2
        next_half = (len(next_label) - 1) * 7.0 / 2
        gap = ((next_angle - next_half) - (angle + half)) % 360.0
        assert 5.0 < gap < step, (label, next_label, gap)
