"""Settings are constants in the code, not environment variables.

A setting read from the environment has two homes: the default in the code
and whatever the systemd unit, the boot script or a shell happens to export.
The board then runs with values that are not in the repo. Environment
variables are for API keys only, and the app reads none at present.

The app may still set variables that a library reads (the display for Qt, a
switch for torch). Those are listed below with the reason.
"""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEVICE_CODE = sorted(p for folder in ("aura", "boot") for p in (REPO / folder).rglob("*.py")
                     if "__pycache__" not in p.parts)

# Variables the device code may read: API keys only.
MAY_READ: dict[str, str] = {}

# Variables the device code sets for a library to read, by file.
MAY_SET = {
    # Qt needs a display when aura.py is started by hand over SSH.
    ("aura/aura.py", "DISPLAY"),
    # The Jetson's OpenGL driver waits for the display in a busy loop, a whole core, unless told to sleep.
    ("aura/screen/screen.py", "__GL_YIELD"),
    # The browser of a network's sign-in page draws without the GPU unless the environment says otherwise.
    ("aura/screen/screen.py", "QTWEBENGINE_CHROMIUM_FLAGS"),
}


def environment_uses(source: str) -> tuple[list[str], list[str]]:
    """(variables read, variables set) through os.environ and os.getenv in Python source.

    A use whose variable name is not a plain text counts as a read of "?".
    """
    tree = ast.parse(source)
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child.parent = node

    def is_environ(node) -> bool:
        return ((isinstance(node, ast.Attribute) and node.attr == "environ")
                or (isinstance(node, ast.Name) and node.id == "environ"))

    def text(node) -> str:
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else "?"

    reads, sets = [], []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr == "getenv") or (isinstance(node, ast.Name) and node.id == "getenv"):
            call = node.parent
            reads.append(text(call.args[0]) if isinstance(call, ast.Call) and call.args else "?")
        if not is_environ(node):
            continue
        parent = node.parent
        if isinstance(parent, ast.Subscript):
            (sets if isinstance(parent.ctx, ast.Store) else reads).append(text(parent.slice))
        elif isinstance(parent, ast.Attribute) and isinstance(parent.parent, ast.Call) and parent.parent.args:
            name = text(parent.parent.args[0])
            (sets if parent.attr == "setdefault" else reads).append(name)
        else:
            reads.append("?")       # passed around, iterated, copied, tested with `in`
    return reads, sets


def test_device_code_reads_no_settings_from_the_environment():
    reads = {}
    for path in DEVICE_CODE:
        found = [name for name in environment_uses(path.read_text())[0] if name not in MAY_READ]
        if found:
            reads[str(path.relative_to(REPO))] = found
    assert reads == {}


def test_device_code_sets_only_the_listed_variables():
    sets = {(str(path.relative_to(REPO)), name)
            for path in DEVICE_CODE for name in environment_uses(path.read_text())[1]}
    assert sets == MAY_SET


def test_the_units_and_the_boot_script_export_nothing_the_app_would_read():
    exported = set()
    for path in sorted((REPO / "setup" / "units").glob("*.service.in")) + \
            [REPO / "boot" / "start_aura.sh", REPO / "boot" / "start_ingest.sh"]:
        for line in path.read_text().splitlines():
            line = line.strip()
            if line.startswith('Environment="'):
                exported.add(line.split('"')[1].split("=")[0])
            elif line.startswith("export "):
                exported.add(line.split()[1].split("=")[0])
    assert "DISPLAY" in exported
    assert [name for name in sorted(exported) if name.startswith("AURA_") or name in MAY_READ] == []


def test_the_check_sees_each_way_of_using_the_environment():
    assert environment_uses('x = os.environ.get("A", "1")') == (["A"], [])
    assert environment_uses('x = os.environ["A"]') == (["A"], [])
    assert environment_uses('x = os.getenv("A")') == (["A"], [])
    assert environment_uses('from os import environ\nx = environ.get("A")') == (["A"], [])
    assert environment_uses('from os import getenv\nx = getenv("A")') == (["A"], [])
    assert environment_uses('if "A" in os.environ: pass') == (["?"], [])
    assert environment_uses('env = dict(os.environ)') == (["?"], [])
    assert environment_uses('x = os.environ.get(name)') == (["?"], [])
    assert environment_uses('os.environ["A"] = "1"') == ([], ["A"])
    assert environment_uses('os.environ.setdefault("A", "1")') == ([], ["A"])
    assert environment_uses('FieldStorage(environ={"REQUEST_METHOD": "POST"})') == ([], [])
