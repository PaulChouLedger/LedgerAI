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
CONCIERGE = COMPLICATIONS / "concierge.py"
DOMAINS = COMPLICATIONS / "domains"
TOUR_RECORDINGS = REPO / "assets" / "boot_prompts" / "tour"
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


def tour_lines() -> list[tuple]:
    return assigned(AURA / "boot" / "orchestrator.py", "TOUR_LINES")


def test_the_boot_tour_points_at_pages_that_exist():
    highlighted = {line[2] for line in tour_lines() if line[2] is not None}
    assert highlighted and highlighted <= page_names()


def test_there_is_one_recording_for_each_tour_line():
    # The app plays tour_<i>.wav for line i, and skips making recordings when
    # tour_0 .. tour_<n-1> all exist; a line added or removed without its
    # recording leaves the voice describing a different page from the one lit.
    recordings = sorted(path.name for path in TOUR_RECORDINGS.iterdir())
    assert recordings == [f"tour_{i}.wav" for i in range(len(tour_lines()))]


def test_the_recording_tool_reads_the_tour_from_the_app():
    tool = REPO / "tools" / "regenerate_all_wavs.py"
    function = [node for node in tree_of(tool).body
                if isinstance(node, ast.FunctionDef) and node.name == "tour_lines"]
    scope = {"ROOT": REPO, "ast": ast}
    exec(compile(ast.Module(body=function, type_ignores=[]), str(tool), "exec"), scope)
    assert scope["tour_lines"]() == [line[0] for line in tour_lines()]


# --- Tables keyed by page or dial name ------------------------------------------

def table_keys(path: Path, name: str) -> set[str]:
    """The keys of a dictionary, or the first items of a list of tuples, assigned to `name`."""
    for node in ast.walk(tree_of(path)):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            if isinstance(node.value, ast.Dict):
                return {key.value for key in node.value.keys}
            return {item.elts[0].value for item in node.value.elts}
    raise AssertionError(f"{name} is not assigned in {path}")


def names_compared_in(path: Path, function: str, variable: str) -> set[str]:
    """Every text that `variable` is compared with inside one function."""
    found = set()
    for node in ast.walk(tree_of(path)):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            for inner in ast.walk(node):
                if (isinstance(inner, ast.Compare) and isinstance(inner.left, ast.Name)
                        and inner.left.id == variable):
                    found |= {c.value for c in inner.comparators if isinstance(c, ast.Constant)}
    return found


def domain_pages() -> set[str]:
    """Names of the pages drawn as small glyphs between the ring's pages."""
    names = set()
    for path in sorted(DOMAINS.glob("*.py")):
        for node in ast.walk(tree_of(path)):
            if isinstance(node, ast.ClassDef) and any(
                    isinstance(base, ast.Name) and base.id == "BaseDomainComplication" for base in node.bases):
                names |= {item.value.value for item in node.body
                          if isinstance(item, ast.Assign) and getattr(item.targets[0], "id", "") == "name"}
    return names


def test_every_domain_page_has_its_colours_texture_and_icon_and_nothing_else_does():
    base = DOMAINS / "base_domain.py"
    pages = domain_pages()
    assert pages
    for table in ("DOMAIN_COLOR", "DOMAIN_TEXTURE", "_ICON_COLORS"):
        assert table_keys(base, table) == pages, table
    assert names_compared_in(base, "_draw_domain_icon", "name") == pages


def test_every_concierge_dial_has_its_accent_and_icon_and_nothing_else_does():
    dials = table_keys(CONCIERGE, "_SERVICES")
    assert len(dials) >= 3
    assert table_keys(CONCIERGE, "_SVC_ACCENT") == dials
    assert names_compared_in(CONCIERGE, "_draw_service_icon", "label") == dials
    # The dials whose state the health monitor updates are dials that exist.
    updated = {node.slice.value for node in ast.walk(tree_of(CONCIERGE))
               if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
               and isinstance(node.value, ast.Attribute) and node.value.attr == "_svc_active"}
    assert updated and updated <= dials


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


# --- Removed pages -----------------------------------------------------------------

def test_nothing_medical_is_left_in_the_app_or_its_documents():
    import re
    assert "Medical" not in page_names()
    files = [REPO / "CLAUDE.md"]
    for folder in ("aura", "rag", "boot", "setup", "ops", "tools", ".cursor", "assets", "data"):
        files += [path for path in (REPO / folder).rglob("*") if path.is_file()]
    for path in files:
        assert not re.search(r"medic|cardiac", path.name, re.I), path.relative_to(REPO)
        if path.suffix in (".py", ".sh", ".md", ".txt", ".json", ".in", ".conf"):
            assert not re.search(r"medic|cardiac|\bekg\b", path.read_text(errors="replace"), re.I), path.relative_to(REPO)


def test_the_app_has_no_llm_mode_setting():
    # The setting chose between "medical" and "generic" and nothing read it.
    import re
    for path in APP_FILES:
        assert not re.search(r"\bllm_mode\b", path.read_text()), path.relative_to(REPO)
