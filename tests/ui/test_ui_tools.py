"""Tests of tools/ui/: the trial screens drawn with Qt Quick, and what they are drawn with.

Most read the files. The last three draw the trial face for real, with the GPU of the machine
the tests run on, and are skipped where tools/ui/setup.sh has not made .venv-ui.

Limit: nothing here shows what a screen looks like on the board or how fast it is drawn there.
`ops/run_remote.sh '.venv-ui/bin/python tools/ui/look.py tools/ui/scenes/Face.qml --run 20'` does.
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
UI = REPO / "tools" / "ui"
SHADERS = UI / "LiquidGlass" / "shaders"
PYTHON = REPO / ".venv-ui" / "bin" / "python"

# What PySide6-Essentials has, which is all the board gets. A module from PySide6-Addons
# (Qt5Compat.GraphicalEffects, QtQuick3D, QtCharts) would draw on a Mac and fail on the board.
MAY_IMPORT = {"QtQuick", "QtQuick.Shapes", "QtQuick.Effects", "QtQuick.Layouts", "LiquidGlass", "AuraKit"}


def qml_files():
    return sorted(p for folder in ("scenes", "AuraKit") for p in (UI / folder).rglob("*.qml"))


def test_the_compiled_shaders_were_made_from_the_shaders_beside_them():
    """Qt loads the .qsb files; a change to a .frag or .vert shows only after `setup.sh --shaders`."""
    compiled_from = dict(reversed(line.split()) for line in (SHADERS / "compiled_from.sha256").read_text().splitlines())
    sources = sorted(p.name for p in SHADERS.iterdir() if p.suffix in (".frag", ".vert"))
    assert sorted(compiled_from) == sources
    for name in sources:
        assert hashlib.sha256((SHADERS / name).read_bytes()).hexdigest() == compiled_from[name], \
            f"{name} was changed and not compiled again: tools/ui/setup.sh --shaders"
        assert (SHADERS / f"{name}.qsb").stat().st_size > 1000


def test_the_glass_asks_for_the_compiled_shaders_that_are_there():
    asked = re.findall(r'(?:vertex|fragment)Shader:\s*"([^"]+)"', (UI / "LiquidGlass" / "GlassEffect.qml").read_text())
    assert len(asked) == 2
    for path in asked:
        assert (UI / "LiquidGlass" / path).is_file()


@pytest.mark.parametrize("module", ["LiquidGlass", "AuraKit"])
def test_every_component_a_module_lists_has_its_file(module):
    lines = (UI / module / "qmldir").read_text().splitlines()
    assert lines[0] == f"module {module}"
    files = [line.split()[2] for line in lines[1:] if line.strip()]
    assert files
    for name in files:
        assert (UI / module / name).is_file()


def test_the_screens_import_only_what_the_board_gets():
    assert qml_files()
    for path in qml_files():
        imports = set(re.findall(r"^import\s+([A-Za-z0-9_.]+)", path.read_text(), re.M))
        assert imports <= MAY_IMPORT, f"{path.relative_to(REPO)} imports {sorted(imports - MAY_IMPORT)}"


def test_every_icon_a_screen_names_is_in_the_kit():
    """Those named outright. One that comes from a list is caught when the screen is drawn (below)."""
    icons = {p.stem for p in (UI / "AuraKit" / "icons").glob("*.svg")}
    named = set()
    for path in qml_files():
        named |= set(re.findall(r'\b(?:name|icon):\s*"([a-z0-9-]+)"', path.read_text()))
    assert {"calendar", "mic", "mic-off", "settings"} <= named
    assert named <= icons, f"not in AuraKit/icons: {sorted(named - icons)}"


def test_what_others_wrote_is_named_with_its_source_and_its_licence():
    listed = (UI / "THIRD_PARTY.txt").read_text()
    for source in ("github.com/shayann07/liquidglass", "github.com/rsms/inter", "github.com/lucide-icons/lucide"):
        assert source in listed
    assert re.search(r"commit\s+[0-9a-f]{40}", listed)
    assert "Apache License" in (UI / "LiquidGlass" / "LICENSE").read_text()
    assert (UI / "LiquidGlass" / "NOTICE").is_file()
    assert "SIL Open Font License" in (UI / "AuraKit" / "fonts" / "LICENSE.txt").read_text()
    assert "ISC License" in (UI / "AuraKit" / "icons" / "LICENSE").read_text()


def test_nothing_of_apples_is_in_the_kit():
    """The look may be like iOS; Apple's fonts and symbols are licensed for Apple's platforms only."""
    for path in qml_files():
        assert not re.search(r"SF Pro|SF Compact|San Francisco|SFSymbol|\.SF NS|Helvetica Neue", path.read_text()), path.name
    assert [p.name for p in (UI / "AuraKit" / "fonts").glob("*.ttf")] == ["InterVariable.ttf"]


def test_the_app_does_not_use_any_of_this_yet():
    """PySide6 is not on the board's install lists; the app's screen is still PyQt5 (aura/gui)."""
    for path in (REPO / "aura").rglob("*.py"):
        assert "PySide6" not in path.read_text(errors="replace"), path.relative_to(REPO)
    assert "PySide6" not in (REPO / "setup" / "requirements-board.txt").read_text()


# --- drawn for real -------------------------------------------------------------------

def look(*args, ui=UI):
    return subprocess.run([str(PYTHON), str(ui / "look.py"), *map(str, args)], capture_output=True, text=True, timeout=120)


needs_the_environment = pytest.mark.skipif(
    not PYTHON.exists() or (sys.platform.startswith("linux") and "DISPLAY" not in os.environ),
    reason="tools/ui/setup.sh has not been run here, or there is no screen to draw on")


SCENES = sorted((UI / "scenes").glob("*.qml"))
# Each look for the watch face is drawn at rest and while Aura listens.
DRAWN = [(scene, mode) for scene in SCENES for mode in (("idle", "listening") if scene.name.startswith("Look") else ("",))]


def test_the_looks_to_choose_from_are_among_the_scenes():
    looks = ["Orb", "Clock", "Dials", "Halo", "Band", "Sheet", "Thread", "Lens", "Ring", "HaloThread"]
    assert {"Face.qml"} | {f"Look{name}.qml" for name in looks} <= {p.name for p in SCENES}
    # The show goes through every one of them, in this order (their numbers).
    assert json.dumps(looks) in (UI / "scenes" / "Looks.qml").read_text()


@needs_the_environment
@pytest.mark.parametrize("scene,mode", DRAWN, ids=[f"{s.stem}{'-' + m if m else ''}" for s, m in DRAWN])
def test_every_scene_is_drawn_whole(tmp_path, scene, mode):
    result = look(scene, "--picture", tmp_path / "scene.png", *(["--set", f"mode={mode}"] if mode else []))
    assert result.returncode == 0, result.stdout + result.stderr
    # At rest the Halo look shows no glass; every look shows some while Aura listens.
    assert re.search(r"\d piece\(s\) of glass drawn" if mode == "idle" else r"[1-9] piece\(s\) of glass drawn", result.stdout), result.stdout
    assert (tmp_path / "scene.png").stat().st_size > 100_000


@needs_the_environment
def test_the_trial_face_has_its_three_pieces_of_glass(tmp_path):
    result = look(UI / "scenes" / "Face.qml", "--picture", tmp_path / "face.png")
    assert "3 piece(s) of glass drawn" in result.stdout


@needs_the_environment
def test_the_show_of_the_looks_draws_the_look_it_has_come_to(tmp_path):
    # Looks.qml puts another look in place of the first; the glass that is checked is the new look's.
    shown = {}
    for number, name in enumerate(["Orb", "Clock", "Dials", "Halo"]):
        show = look(UI / "scenes" / "Looks.qml", "--picture", tmp_path / "show.png", "--set", f"shown={number}", "--set", "mode=listening")
        alone = look(UI / "scenes" / f"Look{name}.qml", "--picture", tmp_path / "alone.png", "--set", "mode=listening")
        assert show.returncode == 0, show.stdout + show.stderr
        shown[name] = (show.stdout.splitlines()[0], alone.stdout.splitlines()[0])
    assert all(a == b for a, b in shown.values()), shown
    assert len({a for a, _ in shown.values()}) > 1, shown


SAID = {
    "a word": "Yes.",
    "a question": "Who is the plumber?",
    "a long question": "When does the home insurance renew, and what is the deductible for storm damage?",
    "far too much": ("Someone has driven into the car outside the house this morning and I need to know who to ring "
                     "first, the insurer or the breakdown service, and whether the policy covers a hire car while "
                     "ours is being repaired, and for how long, and what it costs."),
    "one word with no end": "Supercalifragilisticexpialidocious" * 6,
}


def boxes(said, tmp_path):
    """Where look.py found each piece of glass of the chosen look while Aura listens: name -> (x, y, width, height)."""
    result = subprocess.run(
        [str(PYTHON), str(UI / "look.py"), str(UI / "scenes" / "LookHaloThread.qml"), "--picture", str(tmp_path / "said.png"),
         "--set", "mode=listening", "--set", f"heard={said}"],
        capture_output=True, text=True, timeout=120, env={**os.environ, "LOOK_SAYS_MORE": "1"})
    assert result.returncode == 0, result.stdout + result.stderr
    found = {name: tuple(map(int, numbers.split(","))) for name, numbers in re.findall(r"(\w+): at \[([\d, -]+)\]", result.stdout)}
    assert {"heard", "answer", "mute"} <= set(found), result.stdout
    return found


@needs_the_environment
@pytest.mark.parametrize("said", SAID.values(), ids=SAID.keys())
def test_the_bubble_for_what_was_said_stays_on_the_face_whatever_was_said(tmp_path, said):
    found = boxes(said, tmp_path)
    x, y, width, height = found["heard"]
    assert width <= 716 and height <= 250, "the bubble's own limits"
    # Inside the ring of light at its thickest: its inner edge is 499 from the middle of the screen.
    for name in ("heard", "answer"):
        left, top, w, h = found[name]
        for corner in ((left, top), (left + w, top), (left, top + h), (left + w, top + h)):
            assert math.dist(corner, (540, 540)) < 480, (name, corner)
    # Aura's bubble is under it, and the controls under that.
    assert y + height < found["answer"][1]
    assert found["answer"][1] + found["answer"][3] < found["mute"][1]


@needs_the_environment
def test_the_bubble_is_as_large_as_what_was_said_needs(tmp_path):
    word, question, long_question = (boxes(SAID[name], tmp_path)["heard"] for name in ("a word", "a question", "a long question"))
    assert word[2] < question[2] < long_question[2], "wider for more words"
    assert word[3] == question[3] < long_question[3], "one line, one line, more lines"
    assert word[0] + word[2] == question[0] + question[2] == long_question[0] + long_question[2], "its right edge stays where it is"


@needs_the_environment
def test_a_property_the_scene_does_not_have_is_refused(tmp_path):
    result = look(UI / "scenes" / "LookOrb.qml", "--picture", tmp_path / "x.png", "--set", "mood=listening")
    assert result.returncode == 1 and "no property 'mood'" in result.stderr


@needs_the_environment
def test_glass_that_is_not_drawn_is_reported(tmp_path):
    ui = tmp_path / "ui"
    shutil.copytree(UI, ui)
    for compiled in (ui / "LiquidGlass" / "shaders").glob("*.qsb"):
        compiled.unlink()
    result = look(ui / "scenes" / "Face.qml", "--picture", tmp_path / "face.png", ui=ui)
    assert result.returncode == 1
    assert "NOT DRAWN: dock" in result.stdout


@needs_the_environment
def test_an_icon_that_is_not_there_is_reported(tmp_path):
    ui = tmp_path / "ui"
    shutil.copytree(UI, ui)
    (ui / "AuraKit" / "icons" / "calendar.svg").unlink()
    result = look(ui / "scenes" / "Face.qml", "--picture", tmp_path / "face.png", ui=ui)
    assert result.returncode == 1
    assert "NOT RIGHT" in result.stdout and "calendar.svg" in result.stdout
