"""Tests of what the screen is drawn with (aura/screen/: the watch face, the kit, the glass) and of the
tool that draws a screen without the app (tools/ui/look.py).

Most read the files. Those marked `needs_the_environment` draw the face for real, with the GPU of the
machine the tests run on, and are skipped where tools/ui/setup.sh has not made .venv-ui.
tests/ui/test_screen.py runs the screen with the app's events.

Limit: nothing here shows what a screen looks like on the board or how fast it is drawn there.
`ops/run_remote.sh '.venv-ui/bin/python tools/ui/look.py aura/screen/Face.qml --run 20'` does.
"""
import ast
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
SCREEN = REPO / "aura" / "screen"
FACE = SCREEN / "Face.qml"
SHADERS = SCREEN / "LiquidGlass" / "shaders"
PYTHON = REPO / ".venv-ui" / "bin" / "python"

# What PySide6-Essentials has, which is all the board gets. A module from PySide6-Addons
# (Qt5Compat.GraphicalEffects, QtQuick3D, QtCharts) would draw on a Mac and fail on the board.
MAY_IMPORT = {"QtQuick", "QtQuick.Shapes", "QtQuick.Effects", "QtQuick.Layouts", "LiquidGlass", "AuraKit"}
# The browser of a network's sign-in page, and nothing else: the board gets PySide6-Addons for it alone
# (setup/requirements-board.txt), and the face is drawn where it is not there (PortalPage.qml loads it).
MAY_IMPORT_TOO = {"PortalView.qml": {"QtWebEngine"}}


def qml_files():
    return sorted(SCREEN.glob("*.qml")) + sorted((SCREEN / "AuraKit").glob("*.qml"))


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
    asked = re.findall(r'(?:vertex|fragment)Shader:\s*"([^"]+)"', (SCREEN / "LiquidGlass" / "GlassEffect.qml").read_text())
    assert len(asked) == 2
    for path in asked:
        assert (SCREEN / "LiquidGlass" / path).is_file()


@pytest.mark.parametrize("module", ["LiquidGlass", "AuraKit"])
def test_every_component_a_module_lists_has_its_file(module):
    lines = (SCREEN / module / "qmldir").read_text().splitlines()
    assert lines[0] == f"module {module}"
    files = [line.split()[-1] for line in lines[1:] if line.strip()]      # "Type 1.0 Type.qml", "singleton Look 1.0 Look.qml"
    assert files
    for name in files:
        assert (SCREEN / module / name).is_file()


def test_the_screens_import_only_what_the_board_gets():
    assert qml_files()
    for path in qml_files():
        imports = set(re.findall(r"^import\s+([A-Za-z0-9_.]+)", path.read_text(), re.M))
        may = MAY_IMPORT | MAY_IMPORT_TOO.get(path.name, set())
        assert imports <= may, f"{path.relative_to(REPO)} imports {sorted(imports - may)}"


def test_every_icon_a_screen_names_is_in_the_kit():
    """Those named outright. One that comes from a list is caught when the screen is drawn (below)."""
    icons = {p.stem for p in (SCREEN / "AuraKit" / "icons").glob("*.svg")}
    named = set()
    for path in qml_files():
        named |= set(re.findall(r'\b(?:name|icon):\s*"([a-z0-9-]+)"', path.read_text()))
    assert {"folder-open", "mic-off", "settings"} <= named
    assert named <= icons, f"not in AuraKit/icons: {sorted(named - icons)}"


def test_what_others_wrote_is_named_with_its_source_and_its_licence():
    listed = (SCREEN / "THIRD_PARTY.txt").read_text()
    for source in ("github.com/shayann07/liquidglass", "github.com/rsms/inter", "github.com/lucide-icons/lucide",
                   "github.com/google/fonts/tree/main/ofl/michroma", "github.com/google/fonts/tree/main/ofl/orbitron",
                   "auravision.co"):
        assert source in listed
    assert re.search(r"commit\s+[0-9a-f]{40}", listed)
    assert "Apache License" in (SCREEN / "LiquidGlass" / "LICENSE").read_text()
    assert (SCREEN / "LiquidGlass" / "NOTICE").is_file()
    for licence in ("LICENSE.txt", "Michroma-OFL.txt", "Orbitron-OFL.txt"):
        assert "SIL Open Font License" in (SCREEN / "AuraKit" / "fonts" / licence).read_text(), licence
    assert "ISC License" in (SCREEN / "AuraKit" / "icons" / "LICENSE").read_text()


def test_nothing_of_apples_is_in_the_kit():
    """The look may be like iOS; Apple's fonts and symbols are licensed for Apple's platforms only."""
    for path in qml_files():
        assert not re.search(r"SF Pro|SF Compact|San Francisco|SFSymbol|\.SF NS|Helvetica Neue", path.read_text()), path.name
    assert sorted(p.name for p in (SCREEN / "AuraKit" / "fonts").glob("*.ttf")) == [
        "InterVariable.ttf", "Michroma-Regular.ttf", "Orbitron.ttf"], "each under the SIL Open Font License"


def test_the_app_shows_this_screen_and_no_other():
    """aura.py shows it, and is the only code outside aura/screen that loads Qt. The screen before it was
    drawn with PyQt5, which cannot be loaded into a process beside PySide6."""
    for path in (REPO / "aura").rglob("*.py"):
        source = path.read_text(errors="replace")
        assert "PyQt5" not in source, path.relative_to(REPO)
        if SCREEN not in path.parents and path.name != "aura.py":
            assert "PySide6" not in source and not re.search(r"^\s*(from|import) screen\b", source, re.M), path.relative_to(REPO)
    app = (REPO / "aura" / "aura.py").read_text()
    assert "from screen.screen import Screen" in app and "screen = Screen(logs=True, " in app
    assert app.index("from screen.screen import Screen") < app.index("from PySide6"), "it sets what the driver needs before Qt is loaded"
    assert not (REPO / "aura" / "gui").exists()


def test_the_tool_and_the_board_get_one_version_of_qt():
    """A screen has to look on the board as it did on the Mac: tools/ui/setup.sh takes the version from the
    board's list, where it is fixed (the newest pip offers the board)."""
    assert re.search(r"^PySide6-Essentials==\d+(\.\d+)+$", (REPO / "setup" / "requirements-board.txt").read_text(), re.M)
    setup = (UI / "setup.sh").read_text()
    assert "setup/requirements-board.txt" in setup and not re.search(r'PYSIDE_VERSION="\d', setup)


# --- drawn for real -------------------------------------------------------------------

needs_the_environment = pytest.mark.skipif(
    not PYTHON.exists() or (sys.platform.startswith("linux") and "DISPLAY" not in os.environ),
    reason="tools/ui/setup.sh has not been run here, or there is no screen to draw on")


def look(*args, tool=UI / "look.py"):
    return subprocess.run([str(PYTHON), str(tool), *map(str, args)], capture_output=True, text=True, timeout=120,
                          env={**os.environ, "LOOK_SAYS_MORE": "1"})


def a_copy(tmp_path):
    """The tool and the screens in a folder of their own, to be damaged: (look.py, the folder of the screens)."""
    shutil.copytree(UI, tmp_path / "tools" / "ui")
    shutil.copytree(SCREEN, tmp_path / "aura" / "screen", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path / "tools" / "ui" / "look.py", tmp_path / "aura" / "screen"


INSIDE_THE_RING = 448       # the ring of light at its thickest: its inner edge, from the middle of the face


def conversed(shows):
    """`heard` and `answer` given as the face's were, made into the list of turns the face draws (face.py's
    `turns`), after the turns given `before`: his bubble while he is heard or once his words are written, hers
    while she works on the answer or once she has words."""
    shows = dict(shows)
    before = shows.pop("before", [])
    mode, heard, answer = shows.get("mode", "rest"), shows.get("heard", ""), shows.get("answer", "")
    if before or heard or answer or mode in ("listening", "thinking"):
        now = ([{"who": "user", "says": heard}] if mode == "listening" or heard else []) + \
              ([{"who": "aura", "says": answer}] if mode == "thinking" or answer else [])
        shows["turns"] = json.dumps(list(before) + now)
    return shows


def drawn(tmp_path, **shows):
    """Draw the face showing `shows` (with its conversation as `conversed` makes it). Returns where look.py
    found each piece of glass, name -> (x, y, width, height), and the words each bubble shows (of the volume,
    the level it shows). Whatever it shows, nothing written and no glass may reach the ring: look.py fails it
    otherwise."""
    shows = conversed(shows)
    result = look(FACE, "--picture", tmp_path / "face.png", "--within", INSIDE_THE_RING,
                  *(arg for name, value in shows.items() for arg in ("--set", f"{name}={value}")))
    assert result.returncode == 0, result.stdout + result.stderr
    found = {name: tuple(map(int, numbers.split(","))) for name, numbers in re.findall(r"(\w+): at \[([\d, -]+)\]", result.stdout)}
    words = {name: ast.literal_eval(text) for name, text in re.findall(r"(\w+): .* shows ('.*'|\".*\"|\d+)$", result.stdout, re.M)}
    return found, words


QUESTION, ANSWER = "Who is the plumber?", "The plumber is Dev Okafor, and you can reach him at 555 0177."
HEARD = "She stopped halfway through the answer."      # what was said on the report page
CONTROLS = {"files", "sound", "mute", "settings"}
SETTINGS = {"general", "wifi", "security", "power", "back"}     # the glass of the settings: a row for each page they open
GENERAL = {"name", "user", "update", "report", "back"}
SECURITY = {"lock", "unlocks", "timeout", "passcode", "voice", "back"}
POWER = {"sleep", "restart", "shutdown", "reset", "back"}
RESET = {"hold", "back"}                                # the page that erases everything: one control, which is held
SOUND = {"volume", "back"}
WIFI = {"networks", "back"}                             # and of the Wi-Fi page; the keyboard has none
# A list is given to look.py as JSON.
NETWORKS = json.dumps([{"name": "Alder Home", "bars": 3, "locked": True, "joined": True},
                       {"name": "AlderGuest", "bars": 3, "locked": False, "joined": False},
                       {"name": "Number 9", "bars": 2, "locked": True, "joined": False},
                       {"name": "The Old Bakery Upstairs Flat Wireless Network", "bars": 1, "locked": True, "joined": False},
                       {"name": "Printer-5F", "bars": 1, "locked": False, "joined": False}])
DOCUMENTS = json.dumps([{"name": "car_insurance.pdf", "state": "ready", "says": "Ready to be asked about"},
                        {"name": "jury_summons.pdf", "state": "reading", "says": "Being read"},
                        {"name": "holiday_photos.pdf", "state": "refused", "says": "Cannot be used: there is no text in it"}])
GOING = json.dumps([{"name": "car_insurance.pdf", "state": "going", "says": "Being removed"},
                    {"name": "jury_summons.pdf", "state": "reading", "says": "Being read"},
                    {"name": "holiday_photos.pdf", "state": "going", "says": "Being removed"}])
KEPT = json.dumps([{"name": "jury_summons.pdf", "state": "reading", "says": "Being read"},
                   {"name": "holiday_photos.pdf", "state": "kept", "says": "Could not be removed"}])
IN_A_FOLDER = json.dumps([{"name": "Home/Bills", "label": "Bills", "state": "folder", "says": "2 documents"},
                          {"name": "Home/Old", "label": "Old", "state": "folder", "says": "Empty"},
                          {"name": "Home/lease.pdf", "label": "lease.pdf", "state": "ready", "says": "Ready to be asked about"}])
MANY_DOCUMENTS = json.dumps([{"name": f"receipt_{n:04}.pdf", "state": "ready", "says": "Ready to be asked about"} for n in range(888)])
# She reads a document through and answers nothing meanwhile (aura/llm/reads.py): what the face is told then.
READS = {"reading": "true", "readSays": "Reading your document", "readyIn": "Ready in about 4 minutes",
         "readLater": "Read it later", "readFar": 0.39}
READ_THROUGH = json.dumps([{"name": "boat_messages.html", "state": "through", "says": "Being read through, 39%"},
                           {"name": "lease_2026.pdf", "state": "through", "says": "Waiting to be read through"},
                           {"name": "car_insurance.pdf", "state": "ready", "says": "Ready to be asked about"}])
ON_A_NETWORK = {"page": "wifi", "networks": NETWORKS, "network": "Alder Home", "address": "192.168.1.20"}
# The time zone, as face.py says it once the app has said which there are: the zone the board is in, the
# regions, and a region's places. The page is a list and the control that goes back.
ZONE = {"zone": "America/Chicago", "zoneIs": "Chicago", "zoneOffset": "UTC−6"}
ZONE_PAGE = {"places", "back", "seek"}        # the list, the way back, and the control that looks for a place by name
REGIONS = json.dumps([{"name": name, "says": says, "detail": "", "opens": name != "UTC", "chosen": name == "America"}
                      for name, says in (("Africa", "Africa"), ("America", "Americas"), ("Antarctica", "Antarctica"),
                                         ("Arctic", "Arctic"), ("Asia", "Asia"), ("Atlantic", "Atlantic Ocean"),
                                         ("Australia", "Australia"), ("Europe", "Europe"), ("Indian", "Indian Ocean"),
                                         ("Pacific", "Pacific Ocean"), ("UTC", "UTC"))])
PLACES = json.dumps([{"name": name, "says": says, "detail": detail, "opens": False, "chosen": says == "Chicago"}
                     for name, says, detail in (("America/Argentina/Buenos_Aires", "Buenos Aires, Argentina", "UTC−3"),
                                                ("America/Chicago", "Chicago", "UTC−6"),
                                                ("America/North_Dakota/New_Salem", "New Salem, North Dakota", "UTC−6"),
                                                ("America/St_Johns", "St Johns", "UTC−3:30"),
                                                ("America/Port_of_Spain", "Port of Spain", "UTC−4"),
                                                ("America/Toronto", "Toronto", "UTC−5"))])
IN_THE_AMERICAS = {"page": "zone", **ZONE, "region": "America", "regionIs": "Americas", "places": PLACES}
# Stands for a QR code: nine modules a side, with a mark in each corner but one.
QR = json.dumps(["111000111", "101000101", "111000111", "000010000", "000111000", "000010000", "111000000", "101000100", "111000000"])
# What she keeps of what the user told her of himself, as face.py says it once the app has said what there
# is: the sections that have something, and one section's things. Made up.
MEMORY = {"remembers": "true", "told": 12}
SECTIONS = json.dumps([{"name": key, "says": says, "detail": detail, "opens": True, "limit": False, "going": False}
                       for key, says, detail in (("me", "About me", "3 things"), ("people", "People and animals", "4 things"),
                                                 ("home", "Home and things", "1 thing"), ("health", "Health and food", "3 things"),
                                                 ("wishes", "What I asked of you", "1 thing"))])
TOLD = "I am allergic to hazelnuts, and to anything that was made in a place where they are."
THINGS = [{"name": "11", "says": "I take my tablets at eight in the morning.", "detail": "15 December 2026", "opens": False,
           "limit": False, "going": False},
          {"name": "10", "says": "I do not eat pork.", "detail": "15 December 2026", "opens": False, "limit": True, "going": False},
          {"name": "9", "says": TOLD, "detail": "14 December 2026", "opens": False, "limit": True, "going": False}]
IN_HEALTH = {"page": "memory", **MEMORY, "folder": "health", "folderIs": "Health and food", "things": json.dumps(THINGS),
             "toldSays": "3 things"}
MEMORY_PAGE = {"keep", "kept", "all", "back"}       # the switch, the list, the way to forget everything, and the way back
# Locked, with the lock's page up.
LOCKED = {"mode": "locked", "asked": "true", "proof": "voice"}
# Every state of the face, and the glass that is on it then.
STATES = {
    "at rest": ({}, CONTROLS),
    "listening, before any words": ({"mode": "listening"}, CONTROLS | {"heard"}),
    # (The face says the words once they are given to her to answer, when she is thinking; Face.qml draws them here too.)
    "listening, told the words": ({"mode": "listening", "heard": QUESTION}, CONTROLS | {"heard"}),
    "thinking": ({"mode": "thinking", "heard": QUESTION}, CONTROLS | {"heard", "answer"}),
    "speaking": ({"mode": "speaking", "heard": QUESTION, "answer": ANSWER, "level": 0.7}, CONTROLS | {"heard", "answer"}),
    "after": ({"mode": "after", "heard": QUESTION, "answer": ANSWER}, CONTROLS | {"heard", "answer"}),
    # What she says that is not an answer is said and not shown (the user, 14 December): the face of her speaking.
    "speaking what is not an answer": ({"mode": "speaking", "level": 0.8}, CONTROLS),
    # Neither of these is said by the face since: a command is not shown, and nor is what she says unasked.
    "after, told words with no answer": ({"mode": "after", "heard": "Stop."}, CONTROLS | {"heard"}),
    "speaking, told words with no question": ({"mode": "speaking", "answer": "Shutdown cancelled."}, CONTROLS | {"answer"}),
    "muted": ({"muted": "true"}, CONTROLS),
    "starting": ({"mode": "boot", "progress": 0.3, "status": "Getting ready to listen"}, set()),
    # While she starts nothing is heard: no conversation and no controls, whatever else the face is told.
    "starting, told more than the app would tell it": ({"mode": "boot", "progress": 0.6, "heard": QUESTION, "answer": ANSWER, "muted": "true"}, set()),
    "shutting down": ({"mode": "shutdown", "seconds": 7, "progress": 0.6}, set()),
    "shutting down, told more than the app would tell it": ({"mode": "shutdown", "seconds": 3, "progress": 0.2, "heard": QUESTION, "answer": ANSWER, "muted": "true"}, set()),
    # A page takes the place of the clock, the controls and the conversation, whatever she is doing under it.
    "the settings": ({"page": "settings"}, SETTINGS),
    "the settings while she speaks": ({"page": "settings", "mode": "speaking", "heard": QUESTION, "answer": ANSWER, "level": 0.7}, SETTINGS),
    "the settings with the microphone muted": ({"page": "settings", "muted": "true"}, SETTINGS),
    "the settings of a device that is locked, on a network, with an update ready": (
        {"page": "settings", "lock": "true", "network": "Alder Home", "update": "c9ac689e", "updateSays": "Ready to install"}, SETTINGS),
    "the settings while a pack is put in place": (
        {"page": "settings", "network": "Alder Home", "update": "c9ac689e", "updateSays": "Installing", "fetching": "true"}, SETTINGS),
    "General": ({"page": "general", "puck": "kitchen"}, GENERAL),
    "General, an update is ready": ({"page": "general", "update": "c9ac689e", "updateSays": "Ready to install"}, GENERAL),
    "General, with the user's name and the update looked for": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Up to date"}, GENERAL),
    "General, a pack being fetched": ({"page": "general", "update": "c9ac689e", "updateSays": "Downloading 42%", "fetching": "true"}, GENERAL),
    # Since 20 December: the new pack's environment being made, what holds from the next start, and a pack
    # that needs a service visit.
    "General, a pack being made ready": ({"page": "general", "updateSays": "Getting ready", "fetching": "true"}, GENERAL),
    "General, restart to finish": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Restart to finish", "finish": "true"}, GENERAL),
    "the settings, restart to finish": (
        {"page": "settings", "lock": "true", "network": "Alder Home", "updateSays": "Restart to finish", "finish": "true"}, SETTINGS),
    "General, a pack that needs a service visit": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Needs a service visit"}, GENERAL),
    "General, a pack that was put back": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Did not start, put back"}, GENERAL),
    "General, naming the puck": ({"page": "general", "naming": "true", "puck": "kitchen"}, {"back"}),
    "General, naming the user": ({"user": "Elena Marsh", "page": "general", "naming": "true", "whose": "user"}, {"back"}),
    # The row that holds her to her owner's voice is there once the lock has said how that stands: six rows with the zone's.
    "General, with the row for her owner's voice": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Up to date", **ZONE, "gated": "true",
         "voiced": "true"}, GENERAL | {"zone", "owner"}),
    "General, she answers her owner's voice only": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Up to date", **ZONE, "gated": "true",
         "voiced": "true", "ownerOnly": "true"}, GENERAL | {"zone", "owner"}),
    "General, the switch for her owner's voice went back": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Up to date", **ZONE, "gated": "true",
         "voiced": "true", "ownerWhy": "Not changed"}, GENERAL | {"zone", "owner"}),
    "General, no voice learned to hold her to": (
        {"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Up to date", **ZONE, "gated": "true"},
        GENERAL | {"zone", "owner"}),
    "General, the row for her owner's voice and no time zone": (
        {"page": "general", "puck": "kitchen", "updateSays": "Up to date", "gated": "true", "voiced": "true"}, GENERAL | {"owner"}),
    # Once the app has said which time zone the board is in, General has a row for it, and the page it opens.
    "General, with the time zone": ({"page": "general", "puck": "kitchen", "user": "Elena Marsh", "updateSays": "Up to date", **ZONE},
                                    GENERAL | {"zone"}),
    "the time zone's page": ({"page": "zone", **ZONE, "places": REGIONS}, ZONE_PAGE),
    "the time zone's page, a region's places": (IN_THE_AMERICAS, ZONE_PAGE),
    "the time zone's page, a zone being set": ({**IN_THE_AMERICAS, "zoning": "Toronto"}, ZONE_PAGE),
    "the time zone's page, a zone that was not set": ({**IN_THE_AMERICAS, "zoneWhy": "That time zone could not be set"}, ZONE_PAGE),
    "the time zone's page, told nothing of the zone": ({"page": "zone"}, ZONE_PAGE),
    # A place looked for by its name: the keys, and then the places that have what was typed.
    "the time zone's page, the keys for a place's name": (
        {"page": "zone", **ZONE, "seek": "typing", "foundSays": "Type a place's name"}, {"back"}),
    "the time zone's page, a place's name being typed": (
        {"page": "zone", **ZONE, "sought": "new", "found": "2", "foundSays": "2 places", "seek": "typing"}, {"back"}),
    "the time zone's page, a name no place has": (
        {"page": "zone", **ZONE, "sought": "newx", "foundSays": "No place of that name", "seek": "typing"}, {"back"}),
    "the time zone's page, the places that were found": (
        {"page": "zone", **ZONE, "sought": "to", "found": "3", "foundSays": '3 places with "to"', "seek": "found", "places": PLACES},
        {"places", "back"}),
    # Once the app has said what she keeps of what he told her, the settings have a row for it, and the page it opens.
    "the settings, with the memory": ({"page": "settings", "network": "Alder Home", **MEMORY}, SETTINGS | {"memory"}),
    "the settings, with the memory switched off": ({"page": "settings", **MEMORY, "keeping": "false"}, SETTINGS | {"memory"}),
    "the memory's page": ({"page": "memory", **MEMORY, "things": SECTIONS, "toldSays": "What you have told Aura about yourself"},
                          MEMORY_PAGE),
    "the memory's page, switched off": ({"page": "memory", **MEMORY, "keeping": "false", "things": SECTIONS,
                                         "toldSays": "Nothing new is kept, and this is still used"}, MEMORY_PAGE),
    "the memory's page, a switch the app said nothing of": ({"page": "memory", **MEMORY, "things": SECTIONS,
                                                             "toldSays": "What you have told Aura about yourself",
                                                             "toldWhy": "Not changed"}, MEMORY_PAGE),
    "the memory's page, nothing kept": ({"page": "memory", "remembers": "true",
                                         "toldSays": "What you tell Aura about yourself is kept here"}, {"keep", "back"}),
    "the memory's page, a section's things": (IN_HEALTH, {"kept", "back"}),
    "the memory's page, a thing being forgotten": (
        {**IN_HEALTH, "things": json.dumps([{**thing, "going": thing["name"] == "10"} for thing in THINGS]),
         "toldSays": "Forgetting 1 thing"}, {"kept", "back"}),
    "the memory's page, a thing that was not forgotten": ({**IN_HEALTH, "toldWhy": "Not forgotten"}, {"kept", "back"}),
    "the memory's page, a thing alone": ({**IN_HEALTH, "thing": "9", "thingSays": TOLD, "thingTold": "Told on 14 December 2026",
                                          "thingLimit": "true"}, {"whole", "forget", "back"}),
    "the memory's page, asking whether everything is to be forgotten": ({"page": "memory", **MEMORY, "things": SECTIONS,
                                                                         "everything": "true"}, {"hold", "back"}),
    "the Security page": ({"page": "security", "lock": "true", "voiced": "true"}, SECURITY),
    "the Security page, not locked, with a passcode to open her": ({"page": "security", "unlocks": "passcode", "coded": "true"}, SECURITY),
    # What the app asks for before it changes anything there, and for a new passcode or voice, takes the rows' place.
    "the passcode asked for": ({"page": "security", "securing": "prove", "proves": "passcode"}, {"back"}),
    "a passcode that was refused": ({"page": "security", "securing": "prove", "proves": "passcode",
                                     "prompt": "That is not the passcode", "denied": "true"}, {"back"}),
    "a sentence in her owner's voice asked for": ({"page": "security", "securing": "prove", "proves": "voice"}, {"back"}),
    "a new passcode": ({"page": "security", "securing": "new"}, {"back"}),
    "a new passcode, once more": ({"page": "security", "securing": "again"}, {"back"}),
    "her voice being learned": ({"page": "security", "securing": "voice", "prompt": "Learning your voice, 2 of 3"}, {"back"}),
    "the Power page": ({"page": "power"}, POWER),
    # A start that is late has the one control that starts the board again; tapped once, it asks.
    "starting, late": ({"mode": "boot", "progress": 0.48, "status": "Taking longer than usual", "late": "true"}, {"startover"}),
    "starting, late, the restart tapped once": ({"mode": "boot", "progress": 0.48, "status": "Taking longer than usual",
                                                 "late": "true", "sure": "true"}, {"startover"}),
    "starting in time, told that a restart was tapped": ({"mode": "boot", "progress": 0.3, "sure": "true"}, set()),
    # Started without a model: a line where the day stands (no glass), and the page it opens.
    "at rest, started without Whisper": ({"trouble": "Cannot hear you"}, CONTROLS),
    "a conversation after a start without the LLM": ({"mode": "speaking", "heard": QUESTION, "answer": ANSWER, "level": 0.7,
                                                      "trouble": "Cannot answer"}, CONTROLS | {"heard", "answer"}),
    "the page of a start without Whisper": ({"page": "trouble", "trouble": "Cannot hear you",
                                             "troubleSays": "Something went wrong while I started, and I cannot hear what you say."},
                                            {"restart", "back"}),
    "the page of a start without the LLM": ({"page": "trouble", "trouble": "Cannot answer",
                                             "troubleSays": "Something went wrong while I started. I can hear you, but I cannot answer."},
                                            {"restart", "back"}),
    "the sound page": ({"page": "sound", "volume": 75}, SOUND),
    "the sound page while she speaks": ({"page": "sound", "volume": 40, "mode": "speaking", "heard": QUESTION, "answer": ANSWER, "level": 0.7}, SOUND),
    "the sound page, as loud as she goes, with the microphone muted": ({"page": "sound", "volume": 100, "muted": "true"}, SOUND),
    "the sound page, silent": ({"page": "sound", "volume": 0}, SOUND),
    # The first setup: the name's keys and then the Security page, each with a control that goes on.
    "the first setup, Wi-Fi": ({"page": "wifi", "setup": "true", "networks": NETWORKS}, {"networks", "next"}),
    "the first setup, Wi-Fi, a network being joined": ({"page": "wifi", "setup": "true", "networks": NETWORKS, "joining": "AlderGuest"},
                                                       {"networks"}),       # its control that goes on is dimmed meanwhile
    "the first setup, Wi-Fi, a password": ({"page": "wifi", "setup": "true", "networks": NETWORKS, "choosing": "Number 9",
                                            "step": "password", "typed": "plum-tree"}, {"back"}),
    "the first setup, Wi-Fi, before a network is known": ({"page": "wifi", "setup": "true", "looking": "true"}, {"networks", "next"}),
    "the first setup, the name": ({"page": "general", "naming": "true", "setup": "true"}, {"next"}),
    "the first setup, the user's name": ({"page": "general", "naming": "true", "whose": "user", "setup": "true"}, {"next"}),
    # Then the time zone: the one the board has, to be kept or changed; the list has a way back to it. With
    # zones to choose from and none in force there is the list, and a control that goes on without one.
    "the first setup, the board's time zone": ({"page": "zone", "setup": "true", "offered": "true", **ZONE}, {"keep", "other"}),
    "the first setup, the time zones": ({"page": "zone", "setup": "true", **ZONE, "places": REGIONS}, ZONE_PAGE),
    "the first setup, the time zones and none to go back to": (
        {"page": "zone", "setup": "true", "places": REGIONS}, {"places", "next", "seek"}),
    # In it a passcode comes first, with no control that goes on or back; then the rows.
    "the first setup, a passcode to choose": ({"page": "security", "setup": "true", "securing": "new"}, set()),
    "the first setup, the passcode once more": ({"page": "security", "setup": "true", "securing": "again"}, set()),
    "the first setup, a passcode that came to nothing": ({"page": "security", "setup": "true"}, {"first"}),
    "the first setup, Security": ({"page": "security", "setup": "true", "lock": "true", "coded": "true", "voiced": "true"}, SECURITY - {"back", "timeout"} | {"next"}),       # how long she stays open: the settings'
    "the first setup, something asked for on its rows": ({"page": "security", "setup": "true", "coded": "true", "securing": "prove", "proves": "passcode"}, {"back"}),
    "the Security page of a device with no passcode": ({"page": "security"}, SECURITY),
    "the Security page, a first passcode": ({"page": "security", "securing": "new"}, {"back"}),
    "the Security page, a passcode before the voice": (
        {"page": "security", "securing": "new", "prompt": "First a passcode, then your voice"}, {"back"}),
    # Locked: the lock's page, and neither the clock nor a control of the face, whatever else it is told.
    # Its one control but what opens her is the way to erasing everything, for whoever cannot open her.
    "locked, her voice opens her": ({**LOCKED, "hears": "true"}, {"to_the_reset"}),
    "locked, told more than the app would tell it": (
        {**LOCKED, "hears": "true", "heard": QUESTION, "answer": ANSWER, "level": 0.7, "page": "settings", "seconds": 4},
        {"to_the_reset"}),
    "locked, her voice or the passcode opens her": (
        {**LOCKED, "hears": "true", "keys": "true"}, {"unlock_by_passcode", "to_the_reset"}),
    "locked, a voice that was not recognized": (
        {**LOCKED, "hears": "true", "keys": "true", "prompt": "Voice not recognized", "denied": "true"},
        {"unlock_by_passcode", "to_the_reset"}),
    "locked, the keypad in the voice's place": (
        {**LOCKED, "hears": "true", "keys": "true", "keying": "true"}, {"unlock_by_voice", "to_the_reset_from_the_keys"}),
    "locked, the passcode opens her": (
        {**LOCKED, "proof": "passcode", "keys": "true", "keying": "true"}, {"to_the_reset_from_the_keys"}),
    "locked, a passcode that was wrong": (
        {**LOCKED, "proof": "passcode", "keys": "true", "keying": "true",
         "prompt": "Wrong passcode. Try again in 30 seconds", "denied": "true"}, {"to_the_reset_from_the_keys"}),
    "opened, the lock open": ({"mode": "unlocking"}, set()),
    # Erasing everything: the page that says what is lost, from the Power page and from the lock's; then the
    # seconds, as a shutdown's are shown; then that it is done.
    "the page that erases everything": ({"page": "reset"}, RESET),
    "locked, the page that erases everything": ({**LOCKED, "hears": "true", "keys": "true", "page": "reset"}, RESET),
    "the seconds before everything is erased": ({"mode": "erasing", "seconds": 7, "progress": 0.6}, set()),
    "the seconds before everything is erased, told to show a page": (
        {"mode": "erasing", "seconds": 7, "progress": 0.6, "page": "reset"}, set()),
    "erased": ({"mode": "erased", "progress": 0}, set()),
    "restarting": ({"mode": "shutdown", "seconds": 7, "progress": 0.6, "restarting": "true"}, set()),
    # A report: the keys for the handle, then the words said or typed, then sent. (The words are given before
    # the state: the keys go on from the words there are when they come up.)
    "a report, the handle asked for": ({"page": "report", "report": "handle"}, {"back"}),
    "a report, the handle being typed": ({"page": "report", "report": "handle", "written": "Elena_Marsh"}, {"back"}),
    "a report, a handle that was not taken": ({"page": "report", "report": "handle", "written": "1elena-m", "words": "That is not a Telegram handle"}, {"back"}),
    "a report, listening": ({"page": "report", "report": "listening", "handle": "Elena_Marsh"}, {"done", "type", "back"}),
    "a report, listening on after something was said": ({"page": "report", "report": "listening", "begun": "true", "handle": "Elena_Marsh"}, {"done", "type", "back"}),
    "a report being written down": ({"page": "report", "report": "noting", "handle": "Elena_Marsh"}, {"back"}),
    "a report, listening with the microphone muted": ({"page": "report", "report": "listening", "muted": "true"}, {"type", "back"}),
    "a report, the words read back": ({"page": "report", "handle": "Elena_Marsh", "words": HEARD, "report": "ready"}, {"send", "again", "type", "back"}),
    "a report with his own switched on to go with it": (
        {"page": "report", "handle": "Elena_Marsh", "words": HEARD, "report": "ready", "own": "true"}, {"send", "again", "type", "back"}),
    "a report being typed": ({"page": "report", "handle": "Elena_Marsh", "words": HEARD, "report": "typing"}, {"back"}),
    "a report being typed from nothing": ({"page": "report", "handle": "Elena_Marsh", "report": "typing"}, {"back"}),
    "a report nothing was heard for": ({"page": "report", "report": "missed"}, {"again", "type", "back"}),
    "a report being sent": ({"page": "report", "words": HEARD, "report": "sending"}, {"back"}),
    "a report that was sent": ({"page": "report", "report": "sent"}, {"again", "back"}),
    "a report kept until the network is back": ({"page": "report", "report": "saved"}, {"again", "back"}),
    "the Wi-Fi page": (ON_A_NETWORK, WIFI),
    "the Wi-Fi page before a network is known": ({"page": "wifi", "looking": "true"}, WIFI),
    "the Wi-Fi page while she speaks": ({**ON_A_NETWORK, "joining": "AlderGuest", "mode": "speaking", "heard": QUESTION, "answer": ANSWER, "level": 0.7}, WIFI),
    "the Wi-Fi page with the Wi-Fi switched off": ({"page": "wifi", "radio": "false"}, {"back"}),
    "the network the device is on, alone": ({**ON_A_NETWORK, "about": "Alder Home"}, {"forget", "back"}),
    "a password being typed": ({**ON_A_NETWORK, "choosing": "Number 9", "step": "password", "typed": "plum-tree"}, {"back"}),
    "the name of a network that is not listed being typed": ({**ON_A_NETWORK, "step": "name", "hidden": "true", "typed": "Attic"}, {"back"}),
    "an office network's user name being typed": ({**ON_A_NETWORK, "choosing": "Number 9", "step": "user", "typed": "guest.42"}, {"back"}),
    "the Wi-Fi page on a network that wants its page confirmed": (
        {**ON_A_NETWORK, "online": "portal", "signIn": "true", "portal": "http://192.168.1.1/"}, WIFI | {"signin"}),
    "the files page, with what a phone or a computer is let in with": (
        {"page": "files", "files": "connect", "where": "192.168.1.20", "qr": QR, "code": "418 205", "network": "Alder Home"},
        {"phone", "computer", "list", "back"}),
    "the files page, from a phone": (
        {"page": "files", "files": "connect", "way": "phone", "where": "kitchen.local", "qr": QR, "code": "418 205", "network": "Alder Home", "room": "true"},
        {"back"}),
    "the files page, from a computer": (
        {"page": "files", "files": "connect", "way": "computer", "where": "kitchen.local", "code": "418 205", "network": "Alder Home", "room": "true"},
        {"back"}),
    # The longest name a puck may have: whole, smaller, and inside the ring (drawn() says).
    "the files page, from a computer, the longest address": (
        {"page": "files", "files": "connect", "way": "computer", "where": "a-name-as-long-as-may-be.local", "code": "418 205",
         "network": "Alder Home"}, {"back"}),
    "the files page when the QR code has been used": (
        {"page": "files", "files": "connect", "way": "phone", "where": "kitchen.local", "code": "418 205"}, {"back"}),
    "the files page on no network": ({"page": "files", "files": "connect", "code": "418 205"}, {"list", "back"}),
    # A summary report of the documents is ready: a light on the files control, and the page says what for.
    "at rest, with a summary report ready": ({"summary": "true"}, CONTROLS),
    "the files page, with a summary report ready": (
        {"page": "files", "files": "connect", "where": "192.168.1.20", "qr": QR, "code": "418 205", "network": "Alder Home",
         "summary": "true"}, {"phone", "computer", "list", "back"}),
    "the documents, with a summary report ready": (
        {"page": "files", "files": "documents", "where": "192.168.1.20", "paired": 2, "documents": DOCUMENTS, "summary": "true"},
        {"documents", "select", "forget", "connect", "back"}),
    "the files page with a phone let in": (
        {"page": "files", "files": "documents", "where": "192.168.1.20", "connected": "phone", "paired": 2, "documents": DOCUMENTS},
        {"documents", "select", "forget", "connect", "back"}),
    # A folder open: its folders first, then its documents; the line over the list names it.
    "the documents of a folder": (
        {"page": "files", "files": "documents", "where": "192.168.1.20", "paired": 2, "within": "Home", "documents": IN_A_FOLDER},
        {"documents", "select", "forget", "connect", "back"}),
    # Documents left until she is asleep: the list begins with a row that has her read them now.
    "the documents, some left for later": (
        {"page": "files", "files": "documents", "where": "192.168.1.20", "paired": 2, "putOff": 12, "documents": DOCUMENTS},
        {"documents", "select", "forget", "connect", "back"}),
    "an empty folder": (
        {"page": "files", "files": "documents", "where": "192.168.1.20", "within": "Home/Old", "documents": "[]"},
        {"documents", "connect", "back"}),
    # "Select" alone under the list: nothing is let in, so there is nothing to forget beside it.
    "the documents with nothing let in": (
        {"page": "files", "files": "documents", "documents": DOCUMENTS}, {"documents", "select", "connect", "back"}),
    "the files page with nothing let in and no documents": ({"page": "files", "files": "documents"}, {"documents", "connect", "back"}),
    "a document, alone": (
        {"page": "files", "files": "documents", "where": "192.168.1.20", "paired": 2, "documents": DOCUMENTS,
         "removing": "car_insurance.pdf"}, {"remove", "back"}),
    "a document nothing could be made of, alone": (
        {"page": "files", "files": "documents", "documents": DOCUMENTS, "removing": "holiday_photos.pdf"}, {"remove", "back"}),
    # Several documents chosen and removed together: the list with a circle on each row, the question, and
    # the list while they go and after one of them stayed.
    "the documents to choose from, none chosen yet": (
        {"page": "files", "files": "documents", "paired": 2, "documents": DOCUMENTS, "picking": "true",
         "filesSay": "Tap the ones to remove"}, {"documents", "all", "discard", "back"}),
    "the documents with two of three chosen": (
        {"page": "files", "files": "documents", "paired": 2, "documents": DOCUMENTS, "picking": "true",
         "picked": json.dumps(["car_insurance.pdf", "holiday_photos.pdf"]), "filesSay": "2 of 3 selected"},
        {"documents", "all", "discard", "back"}),
    "asked whether to remove several documents": (
        {"page": "files", "files": "documents", "paired": 2, "documents": DOCUMENTS, "picking": "true", "many": "true",
         "picked": json.dumps(["car_insurance.pdf", "holiday_photos.pdf"])}, {"confirm", "back"}),
    "asked whether to remove as many documents as a device may have": (
        {"page": "files", "files": "documents", "documents": MANY_DOCUMENTS, "picking": "true", "many": "true",
         "picked": json.dumps([f"receipt_{n:04}.pdf" for n in range(888)])}, {"confirm", "back"}),
    "the documents while two of them are removed": (
        {"page": "files", "files": "documents", "paired": 2, "documents": GOING, "filesSay": "Removing 2 documents"},
        {"documents", "select", "forget", "connect", "back"}),
    "the documents after one could not be removed": (
        {"page": "files", "files": "documents", "documents": KEPT, "filesSay": "1 removed, 1 could not be"},
        {"documents", "select", "connect", "back"}),
    # The page is told a document to show alone only while it lists them: otherwise it shows what it showed.
    "the files page told of a document while it lets a phone in": (
        {"page": "files", "files": "connect", "way": "phone", "where": "192.168.1.20", "qr": QR, "code": "418 205",
         "documents": DOCUMENTS, "removing": "car_insurance.pdf", "room": "true"}, {"back"}),
    "a password that was refused": ({**ON_A_NETWORK, "choosing": "Number 9", "step": "password", "typed": "plum-tree-24", "refused": "The password was not accepted."}, {"back"}),
    # There is no page while she starts or shuts down, whatever the face is told (asleep it is dark: below).
    "starting, told to show a page": ({"mode": "boot", "progress": 0.3, "page": "settings"}, set()),
    "shutting down, told to show a page": ({"mode": "shutdown", "seconds": 7, "progress": 0.6, "page": "settings"}, set()),
    "a page the face does not have": ({"page": "weather"}, set()),
    # What the app would not ask for is drawn as rest all the same: no bubble without a conversation.
    "at rest with words left over": ({"mode": "rest", "heard": QUESTION, "answer": ANSWER}, CONTROLS),
    # She reads documents through: at rest the face says so, with a control of its own that has her read
    # them later; spoken to, muted's own look, and a page over it are as ever, with the ring part round.
    "at rest, reading a document through": (READS, CONTROLS | {"later"}),
    "at rest, as she begins to read several documents through": (
        {**READS, "readSays": "Reading your documents", "readyIn": "Ready in about 12 minutes", "readLater": "Read them later",
         "readFar": 0}, CONTROLS | {"later"}),
    "at rest, nearly read through": ({**READS, "readyIn": "Ready in under a minute", "readFar": 0.96}, CONTROLS | {"later"}),
    "at rest, told to read it later": ({**READS, "readEnding": "true"}, CONTROLS | {"later"}),
    "muted while she reads a document through": ({**READS, "muted": "true"}, CONTROLS | {"later"}),
    "spoken to while she reads a document through": ({**READS, "mode": "listening"}, CONTROLS | {"heard"}),
    "the settings while she reads a document through": ({**READS, "page": "settings"}, SETTINGS),
    "the documents while one is read through and one waits": (
        {**READS, "page": "files", "files": "documents", "documents": READ_THROUGH, "filesSay": "Aura is ready in about 4 minutes"},
        {"documents", "select", "connect", "back"}),
    "starting, told that she reads through": ({**READS, "mode": "boot", "progress": 0.3}, set()),
}


@needs_the_environment
@pytest.mark.parametrize("shows,glass", STATES.values(), ids=STATES.keys())
def test_every_state_of_the_face_is_drawn_whole_with_the_glass_that_belongs_to_it(tmp_path, shows, glass):
    found, words = drawn(tmp_path, **shows)
    assert set(found) == glass
    # A flat black ground compresses: the flattest state is under 100_000 bytes, and a picture that was not
    # drawn is a few thousand.
    assert (tmp_path / "face.png").stat().st_size > 40_000
    assert words.get("heard", "") == (shows.get("heard", "") if "heard" in glass else "")
    assert words.get("answer", "") == (shows.get("answer", "") if "answer" in glass else "")
    assert words.get("volume") == (shows["volume"] if "volume" in glass else None)


DIFFER = r'''
import sys
from PySide6.QtGui import QImage
one, other = QImage(sys.argv[1]), QImage(sys.argv[2])
def apart(x, y):
    a, b = one.pixelColor(x, y), other.pixelColor(x, y)
    return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
print(sum(apart(x, y) > 40 for x in range(0, 1080, 3) for y in range(0, 1080, 3)))
'''


def differ(one: Path, other: Path) -> int:
    """At how many of the 130,000 points looked at two pictures of the face are plainly not the same colour.
    The same state drawn twice differs at a few points of its small type, so the files cannot be compared."""
    result = subprocess.run([str(PYTHON), "-c", DIFFER, str(one), str(other)], capture_output=True, text=True,
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    return int(result.stdout)


def kept(tmp_path, name: str) -> Path:
    """The picture just drawn, under another name."""
    return (tmp_path / "face.png").rename(tmp_path / f"{name}.png")


TURNED = r'''
import sys
from PySide6.QtGui import QImage, QTransform
upright, turned = QImage(sys.argv[1]).transformed(QTransform().rotate(float(sys.argv[3]))), QImage(sys.argv[2])
def light(image, x, y):
    colour = image.pixelColor(x, y)
    return colour.red() + colour.green() + colour.blue()
def elsewhere(x, y):
    """This place of the turned face is not as light as it is on the face, there or a hair's breadth beside
    it. Type is drawn anew when it is turned: the edges of its letters fall a little differently, and are
    coloured on their other sides (each letter is drawn to the screen's red, green and blue apart)."""
    here = light(turned, x, y)
    beside = [(x + right, y + down) for right in (0, -1, 1, -2, 2) for down in (0, -1, 1, -2, 2)]
    return all(abs(here - light(upright, *place)) > 60 for place in beside if 0 <= place[0] < 1080 and 0 <= place[1] < 1080)
print(sum(elsewhere(x, y) for x in range(0, 1080, 3) for y in range(0, 1080, 3)))
'''
TURNS_WITH_THE_FACE = {name: STATES[name] for name in (
    "at rest", "speaking", "muted", "starting", "shutting down", "the settings", "a password that was refused",
    "the files page told of a document while it lets a phone in", "at rest, reading a document through")}


@needs_the_environment
@pytest.mark.parametrize("shows,glass", TURNS_WITH_THE_FACE.values(), ids=TURNS_WITH_THE_FACE.keys())
def test_the_face_turned_a_quarter_is_the_same_face_seen_from_the_side(tmp_path, shows, glass):
    """Everything on it goes round with it, the glass with what it bends: the picture of the face turned a
    quarter is the picture of the face, turned a quarter."""
    drawn(tmp_path, **shows)
    upright = kept(tmp_path, "upright")
    found, _ = drawn(tmp_path, turned=90, **shows)
    assert set(found) == glass
    result = subprocess.run([str(PYTHON), "-c", TURNED, str(upright), str(tmp_path / "face.png"), "90"],
                            capture_output=True, text=True, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    assert int(result.stdout) < 100, "of 130,000 points; up to 44 are, all at the edges of letters"
    assert differ(upright, tmp_path / "face.png") > 400, "and it is not the picture of the face as it was"


@needs_the_environment
@pytest.mark.parametrize("degrees", [37, 215.5])
@pytest.mark.parametrize("shows,glass", TURNS_WITH_THE_FACE.values(), ids=TURNS_WITH_THE_FACE.keys())
def test_turned_any_way_the_face_is_whole_and_nothing_on_it_reaches_the_ring(tmp_path, shows, glass, degrees):
    """drawn() has look.py fail glass that is not drawn, glass that bends another part of the backdrop than
    the one under it, and anything further from the middle than the ring's inner edge."""
    found, words = drawn(tmp_path, turned=degrees, **shows)
    assert set(found) == glass
    assert words.get("heard", "") == (shows.get("heard", "") if "heard" in glass else "")


@needs_the_environment
@pytest.mark.parametrize("mode", ["asleep", "off"])
def test_dark_the_face_is_dark_whichever_way_it_is_turned(tmp_path, mode):
    assert measured(tmp_path, mode=mode, turned=120, heard=QUESTION, page="settings")["anywhere"] == 0


def test_everything_the_face_shows_is_on_the_dial_that_turns():
    """Under the root there is the black, the dial, the dark of her sleep, the tap that wakes her, the ring's
    grip and the round edge, which are the same whichever way the face is turned; nothing that is drawn for
    somebody to read may be put beside the dial, where it would stay as it was while the rest went round.
    What only moves the face's time on (the animations, and the timer that steps it at rest) draws nothing."""
    face = FACE.read_text()
    under_the_root = [kind for kind in re.findall(r"^    (\w+) \{", face, re.M)
                      if kind not in ("Behavior", "NumberAnimation", "FrameAnimation", "Timer")]
    assert under_the_root == ["Rectangle", "Item", "Rectangle", "TapHandler", "Item", "RoundScreen"]
    dial = face[face.index("        id: dial\n"):face.index("    // Asleep, and when she has shut down: dark.")]
    assert "rotation: face.turned" in dial
    for part in ("id: backdrop", 'color: "black"', 'objectName: "ring"', "Mark {", "id: conversation", "SettingsPage {",
                 "ReportPage {", "WifiPage {", "FilesPage {"):
        assert part in dial, part
    assert not re.search(r"^        (Rectangle|RoundScreen|TapHandler) ", dial, re.M)


@needs_the_environment
def test_the_states_of_the_face_look_different(tmp_path):
    """The ring is what tells listening from thinking from speaking when the words are the same."""
    names = ("listening, told the words", "thinking", "speaking", "after", "at rest", "muted", "starting", "shutting down",
             "the settings", "the settings while she speaks", "the Wi-Fi page", "the Wi-Fi page before a network is known",
             "a password being typed")
    pictures = []
    for name in names:
        drawn(tmp_path, **STATES[name][0])
        pictures.append(kept(tmp_path, name))
    drawn(tmp_path, **STATES["at rest"][0])
    assert differ(kept(tmp_path, "at rest again"), tmp_path / "at rest.png") < 40, "one state drawn twice"
    for first, one in enumerate(pictures):
        for other in pictures[first + 1:]:
            assert differ(one, other) > 400, (one.name, other.name)


RING = r'''
import math, sys
from PySide6.QtGui import QImage
image = QImage(sys.argv[1])
def light(degrees):
    """The lightest of the ring so far round from the top, clockwise."""
    def at(radius):
        colour = image.pixelColor(int(540 + radius * math.sin(math.radians(degrees))), int(540 - radius * math.cos(math.radians(degrees))))
        return colour.red() + colour.green() + colour.blue()
    return max(at(radius) for radius in range(440, 500))
print(" ".join(str(light(float(degrees))) for degrees in sys.argv[2:]))
'''


@needs_the_environment
def test_while_she_reads_through_the_ring_is_lit_as_far_round_as_she_has_read(tmp_path):
    """The user, 17 December: he is to be told that she cannot be used and about how long. How far she is, the
    ring says: lit from the top as far round as she has read, over a faint track of the whole."""
    def ring(name, **more):
        drawn(tmp_path, **{**STATES[name][0], **more})
        result = subprocess.run([str(PYTHON), "-c", RING, str(tmp_path / "face.png"), "45", "90", "180", "270", "330"],
                                capture_output=True, text=True, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        assert result.returncode == 0, result.stderr
        return [int(light) for light in result.stdout.split()]

    lit, faint = 250, 120
    assert all(light < faint for light in ring("at rest, as she begins to read several documents through"))
    part_way = ring("at rest, reading a document through")              # 39 % of the way: 140 degrees
    assert min(part_way[:2]) > lit and max(part_way[2:]) < faint
    assert min(ring("at rest, nearly read through")) > lit              # 96 %: 346 degrees
    # Spoken to and with a page open the ring is still so far round, and no further.
    for name in ("spoken to while she reads a document through", "the settings while she reads a document through"):
        there = ring(name)
        assert min(there[:2]) > lit and max(there[2:]) < faint, name
    drawn(tmp_path, **STATES["at rest"][0])
    at_rest = kept(tmp_path, "at rest")
    for name in ("at rest, reading a document through", "at rest, told to read it later"):
        drawn(tmp_path, **STATES[name][0])
        assert differ(kept(tmp_path, name), at_rest) > 400, name
    assert differ(tmp_path / "at rest, told to read it later.png", tmp_path / "at rest, reading a document through.png") > 150, \
        "the control says that she stops, and is dim"


MEASURE = r'''
import json, math, sys
from PySide6.QtGui import QImage
image = QImage(sys.argv[1])
def light(x, y):
    colour = image.pixelColor(int(x), int(y))
    return colour.red() + colour.green() + colour.blue()
def count(x0, y0, x1, y1, over):
    return sum(light(x, y) > over for x in range(x0, x1, 4) for y in range(y0, y1, 4))
def gold(x0, y0, x1, y1):
    found = 0
    for x in range(x0, x1, 4):
        for y in range(y0, y1, 4):
            colour = image.pixelColor(x, y)
            found += colour.red() - colour.blue() > 60 and light(x, y) > 250
    return found
def lit():
    """Everything that is not black: [the leftmost, the topmost, the rightmost, the lowest], or nothing."""
    points = [(x, y) for x in range(0, 1080, 4) for y in range(0, 1080, 4) if light(x, y) > 0]
    return [min(x for x, y in points), min(y for x, y in points), max(x for x, y in points), max(y for x, y in points)] if points else []
# The ring every ten degrees from the top, clockwise: the most light across where it is drawn.
def across(a, radii):
    return max(light(540 + r * math.sin(math.radians(a)), 540 - r * math.cos(math.radians(a))) for r in radii)
ring = [across(a, range(456, 478)) for a in range(0, 360, 10)]
# And the most light just inside where its inner edge is at its thickest, where the bubbles may come.
# What is written is the ink (688 of 765); the ember, what is lit and the ring, is 496, and its lightest 573.
print(json.dumps({"ring": ring, "inside_the_ring": max(across(a, range(436, 446)) for a in range(0, 360, 10)),
                  "the_mark": gold(436, 296, 644, 504), "beside_the_mark": count(280, 300, 424, 460, 600),
                  "where_the_mark_is": count(428, 288, 652, 512, 0),
                  "the_mark_alone": gold(284, 284, 796, 796), "lit": lit(),
                  "name": count(240, 556, 840, 620, 600), "what_she_is_doing": count(300, 656, 780, 704, 300),
                  "above_the_name": count(280, 270, 800, 460, 600),
                  "under_the_name": count(300, 590, 780, 640, 300), "over_the_controls": count(300, 790, 780, 850, 300),
                  "left_of_a_number": count(290, 390, 350, 490, 600), "over_a_word": count(440, 262, 640, 352, 600),
                  "under_the_title": count(300, 262, 780, 322, 600),
                  "up_the_volume": [light(490, y) for y in range(250, 750, 10)],
                  "the_locks_short_leg": count(580, 314, 600, 334, 300), "over_the_lock": count(480, 206, 600, 246, 300),
                  "anywhere": count(0, 0, 1080, 1080, 0)}))
'''


def measured(tmp_path, **shows):
    """Draw the face showing `shows` and measure the picture: how much light the ring has every ten degrees
    (0 to 765), how many points of the ink there are where the name, the clock, the words under the name
    and the controls are, how many of gold where the mark is, and how many points anywhere are not black."""
    found, _ = drawn(tmp_path, **shows)
    result = subprocess.run([str(PYTHON), "-c", MEASURE, str(tmp_path / "face.png")], capture_output=True, text=True,
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    return {**json.loads(result.stdout), "glass": set(found)}


# The ring is the ember, and where it is deepest (#c97e3d) its light is 388 of 765; where it is not drawn there is under 150.
THE_RING_IS_DRAWN = 330


@needs_the_environment
@pytest.mark.parametrize("mode, progress, more", [
    ("boot", 0.0, {}), ("boot", 0.25, {}), ("boot", 0.6, {}), ("boot", 0.97, {}), ("boot", 0.4, {"muted": "true"}),
    ("shutdown", 0.9, {"seconds": 10}), ("shutdown", 0.3, {"seconds": 4, "muted": "true"}), ("shutdown", 0.0, {"seconds": 1}),
])
def test_while_she_starts_or_shuts_down_the_ring_is_as_far_round_as_it_is_told(tmp_path, mode, progress, more):
    ring = measured(tmp_path, mode=mode, progress=progress, **more)["ring"]
    for degrees, light in zip(range(0, 360, 10), ring):
        if degrees <= 360 * progress:
            assert light > THE_RING_IS_DRAWN, f"{degrees} degrees round, the ring is not drawn ({light})"
        elif degrees >= 360 * progress + 10:
            assert light < 150, f"{degrees} degrees round, there is more than where the ring will be ({light})"


@needs_the_environment
def test_once_she_has_started_the_ring_is_whole_whatever_it_was_told_of_how_far_she_is(tmp_path):
    at_rest = measured(tmp_path, progress=0.2)["ring"]
    assert min(at_rest) > 200, at_rest
    listening = measured(tmp_path, mode="listening", progress=0.2)["ring"]
    assert min(listening) > THE_RING_IS_DRAWN, listening


ACROSS_THE_RING = r'''
import json, math, sys
from PySide6.QtGui import QImage
image = QImage(sys.argv[1])
def light(degrees, out):                        # clockwise from the top, and so far from the middle
    colour = image.pixelColor(int(540 + out * math.sin(math.radians(degrees))), int(540 - out * math.cos(math.radians(degrees))))
    return colour.red() + colour.green() + colour.blue()
places = [float(degrees) for degrees in sys.argv[2:]]
print(json.dumps({"thick": [sum(light(degrees, out) > 330 for out in range(430, 500)) for degrees in places],
                  "light": [sum(light(degrees, out) for out in range(430, 540)) for degrees in places]}))
'''
A_THIRD_OF_HER_START = (30, 90, 150)            # degrees round, where the ring is drawn when she is half way


def across_the_ring(tmp_path, at, **shows):
    """Draw the face showing `shows` at that second of its time, and measure across the ring at three places
    of it: how many points of the ring itself there are from its inner edge to its outer one ("thick"), and
    all the light there, its glow with it ("light")."""
    result = look(FACE, "--picture", tmp_path / "face.png", "--at", at, "--within", INSIDE_THE_RING,
                  *(arg for name, value in shows.items() for arg in ("--set", f"{name}={value}")))
    assert result.returncode == 0, result.stdout + result.stderr
    result = subprocess.run([str(PYTHON), "-c", ACROSS_THE_RING, str(tmp_path / "face.png"), *map(str, A_THIRD_OF_HER_START)],
                            capture_output=True, text=True, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@needs_the_environment
def test_while_she_starts_the_ring_breathes_so_that_a_model_that_is_long_in_loading_is_not_a_page_that_stopped(tmp_path):
    """The ring goes round only as each model is loaded, so between two of them nothing on the page moved
    (the user, 16 December). Its pulse is once in two seconds: least a second and a half into the face's
    time, most at half a second. While she shuts down the ring goes with the seconds and does not breathe."""
    starting = {"mode": "boot", "progress": 0.48, "status": "Getting ready to listen"}
    least, most = across_the_ring(tmp_path, 1.5, **starting), across_the_ring(tmp_path, 0.5, **starting)
    for place, degrees in enumerate(A_THIRD_OF_HER_START):
        assert most["thick"][place] >= least["thick"][place] + 3, f"{degrees} degrees round, it is no thicker ({least}, {most})"
        assert most["light"][place] > 1.4 * least["light"][place], f"{degrees} degrees round, it is no brighter ({least}, {most})"
    leaving = {"mode": "shutdown", "progress": 0.9, "seconds": 10}
    least, most = across_the_ring(tmp_path, 1.5, **leaving), across_the_ring(tmp_path, 0.5, **leaving)
    for place, degrees in enumerate(A_THIRD_OF_HER_START):
        assert abs(most["thick"][place] - least["thick"][place]) <= 1, f"{degrees} degrees round ({least}, {most})"
        assert most["light"][place] < 1.2 * least["light"][place], f"{degrees} degrees round ({least}, {most})"


@needs_the_environment
def test_the_ring_at_its_thickest_leaves_the_room_the_bubbles_are_held_to(tmp_path):
    """The ring is drawn smaller than its size says (Halo.qml says why), so where it is is measured here:
    at her loudest its light is where the bubbles' limit takes it to be, and not inside that."""
    loudest = measured(tmp_path, mode="speaking", level=1, answer="Yes.")
    assert min(loudest["ring"]) > THE_RING_IS_DRAWN, loudest["ring"]
    assert loudest["inside_the_ring"] < 330, "the ring reaches further in than 448 from the middle"


@needs_the_environment
def test_the_first_frame_of_her_start_is_her_mark_alone_and_the_rest_comes_in_round_it(tmp_path):
    """It is the picture the panel has while the app is not there (screen.py keeps it, the session paints
    it), so nothing is in it that moves on the page: no name, no words, no ring (the user, 14 December).

    And there the mark is large and in the middle of the face (the user at the panel, 15 December: "still
    image boot needs larger logo in the middle of the screen"): the picture at its own size, 512 of the
    face's 1080, of which the mark's disc is 480. On the page it is over her name, 208 across."""
    first = measured(tmp_path, mode="boot", progress=0.3, status="Getting ready to listen", markAlone="true")
    assert first["glass"] == set() and max(first["ring"]) == 0
    left, top, right, bottom = first["lit"]
    assert 284 <= left and right <= 796 and 284 <= top and bottom <= 796, "nothing is lit but her mark: her name is wider than that"
    assert 470 <= right - left <= 512 and 470 <= bottom - top <= 512, "nearly half the face across"
    assert abs((left + right) / 2 - 540) <= 4 and abs((top + bottom) / 2 - 540) <= 4, "in the middle of the face"
    # Whatever she is doing and however far she is, it is the same picture: no words are over the mark.
    assert first == measured(tmp_path, mode="boot", progress=0.9, status="", markAlone="true")
    page = measured(tmp_path, mode="boot", progress=0.3, status="Getting ready to listen")
    assert page["the_mark"] > 300 and first["the_mark_alone"] > 4 * page["the_mark"], "on the page it is at the size it has there"
    assert page["lit"][1] < 100 and page["where_the_mark_is"] > 1500, "over her name, with the ring round the face"
    assert page["name"] > 80 and page["what_she_is_doing"] > 60 and page["ring"][0] > THE_RING_IS_DRAWN
    face = FACE.read_text()
    assert "property bool markAlone: false" in face, "a face that nobody tells otherwise is whole (the tools draw it so)"
    assert "property real come: markAlone ? 0 : 1" in face
    assert "size: 512 - 304 * face.come" in face and "middle: 540 - 140 * face.come" in face, \
        "from the picture's own size in the middle to 208 across, 400 down"


@needs_the_environment
def test_while_she_starts_the_face_shows_auravisions_mark_and_name_and_what_she_is_doing_and_no_clock(tmp_path):
    """The product is AuraVision: until 12 December the face said AURA while she started."""
    result = look(FACE, "--picture", tmp_path / "words.png", "--within", INSIDE_THE_RING, "--set", "mode=boot", "--set", "progress=0.3")
    assert result.returncode == 0 and "'AURAVISION'" in result.stdout, result.stdout + result.stderr
    face = FACE.read_text()
    assert 'text: "AURAVISION"; display: true' in face and "Mark {" in face and "AuraLogo" not in face
    assert 'source: Qt.resolvedUrl("AuraVisionMark.png")' in (SCREEN / "AuraKit" / "Mark.qml").read_text()
    assert not (SCREEN / "AuraKit" / "AuraLogo.png").exists(), "the name as it was drawn before"
    starting = measured(tmp_path, mode="boot", progress=0.3, status="Getting ready to listen")
    assert starting["the_mark"] > 300 and starting["name"] > 80 and starting["what_she_is_doing"] > 60
    assert starting["beside_the_mark"] == 0 and starting["glass"] == set()
    assert measured(tmp_path, mode="boot", progress=0.3)["what_she_is_doing"] == 0, "the words are the ones it is told"
    at_rest = measured(tmp_path)
    assert at_rest["above_the_name"] > 500 and at_rest["beside_the_mark"] > 60 and at_rest["glass"] == CONTROLS, "the clock and the controls"
    assert at_rest["the_mark"] == 0, "the mark is there while she starts only"
    # In a conversation the clock is small at the top, and the middle is empty until something is said.
    listening = measured(tmp_path, mode="listening", status="Getting ready to listen")
    assert listening["name"] == 0 and listening["what_she_is_doing"] == 0, "and so is the name"
    assert listening["the_mark"] == 0


@needs_the_environment
def test_while_she_shuts_down_the_face_shows_the_seconds_and_how_to_call_it_off_and_no_clock_or_controls(tmp_path):
    seven = measured(tmp_path, mode="shutdown", seconds=7, progress=0.6)
    picture_of_seven = kept(tmp_path, "seven")
    assert seven["above_the_name"] > 100, "the seconds, where the time was"
    assert seven["under_the_name"] > 60 and seven["over_the_controls"] > 60 and seven["glass"] == set()
    measured(tmp_path, mode="shutdown", seconds=6, progress=0.6)
    assert 100 < differ(kept(tmp_path, "six"), picture_of_seven) < 3000, "the seconds are the ones it is told, and nothing else is"
    assert measured(tmp_path, seconds=7)["glass"] == CONTROLS
    with_seconds_left_over = kept(tmp_path, "left over")
    measured(tmp_path)
    assert differ(tmp_path / "face.png", with_seconds_left_over) < 40, "at rest it is the time, whatever the seconds"


@needs_the_environment
def test_when_no_second_is_left_the_face_says_goodbye_in_place_of_a_number(tmp_path):
    one = measured(tmp_path, mode="shutdown", seconds=1, progress=0)
    none = measured(tmp_path, mode="shutdown", seconds=0, progress=0)
    assert one["left_of_a_number"] == 0 and none["left_of_a_number"] > 10, "the word is wider than a number"
    assert one["over_a_word"] > 10 and none["over_a_word"] == 0, "and the number is taller, and gone"
    assert none["under_the_name"] > 60 and none["over_the_controls"] > 60, "a tap still calls it off"


@needs_the_environment
@pytest.mark.parametrize("level", [0, 5, 35, 75, 100])
def test_the_volume_is_light_from_its_foot_as_far_up_as_the_level(tmp_path, level):
    """Looked at along a line near its left edge, clear of the figures and the icon, every ten pixels. It is
    520 high, with its foot at 752."""
    up = measured(tmp_path, page="sound", volume=level)["up_the_volume"]
    reaches = 752 - 5.2 * level
    for y, light in zip(range(250, 750, 10), up):
        if abs(y - reaches) > 6:
            assert (light > 400) == (y > reaches), (y, light)        # the ember is 496, the glass over it under 200


@needs_the_environment
def test_the_settings_take_the_place_of_the_clock_and_the_ring_stays(tmp_path):
    at_rest, settings = measured(tmp_path), measured(tmp_path, page="settings")
    assert at_rest["under_the_title"] > 60 and settings["under_the_title"] == 0, "the clock's figures are gone"
    assert min(settings["ring"]) > 60, "she is still there, all the way round"
    listening = measured(tmp_path, page="settings", mode="listening")
    assert min(listening["ring"]) > min(settings["ring"]), "and the ring still says what she is doing"


@needs_the_environment
def test_on_the_security_page_the_ring_says_that_she_listens_for_a_voice_as_it_does_on_the_face(tmp_path):
    """Drawn: thick and as bright as while she listens on the face, where the page waits for the owner's voice
    (a sentence in it, and what she asks while she learns it); as at rest where it asks for digits and where
    it shows its rows. (While she speaks there the ring is her voice's, as anywhere: tests/ui/test_screen.py
    has that she does not listen then.)"""
    on_the_face = min(measured(tmp_path, mode="listening")["ring"])
    rows = min(measured(tmp_path, page="security")["ring"])
    assert on_the_face > THE_RING_IS_DRAWN > rows
    for shows in ({"securing": "prove", "proves": "voice"}, {"securing": "voice", "prompt": "Learning your voice"}):
        assert min(measured(tmp_path, page="security", **shows)["ring"]) >= on_the_face - 10, shows
    for shows in ({"securing": "prove", "proves": "passcode"}, {"securing": "new"}, {"securing": "again"}):
        assert min(measured(tmp_path, page="security", **shows)["ring"]) <= rows + 10, shows


@needs_the_environment
def test_the_update_rows_ring_turns_while_a_pack_is_fetched_or_made_ready(tmp_path):
    """Getting ready took eight and a half minutes on a new board (24 December), and the row said nothing more:
    a ring turns at its right end while a pack is on its way, and only then."""
    def picture(name, at, **shows):
        result = look(FACE, "--picture", tmp_path / "face.png", "--within", INSIDE_THE_RING, "--at", at,
                      *(arg for key, value in {"page": "general", "updateSays": "Getting ready", **shows}.items()
                        for arg in ("--set", f"{key}={value}")))
        assert result.returncode == 0, result.stdout + result.stderr
        return kept(tmp_path, name)
    still = picture("still", 7)
    turning = picture("turning", 7, fetching="true")
    later = picture("later", 7.3, fetching="true")
    assert 20 < differ(still, turning) < 400, "the ring, and nothing else"
    assert 20 < differ(turning, later) < 400, "it has turned"
    assert differ(still, picture("still, later", 7.3)) < 20, "without a pack on its way nothing turns"


def test_the_wifi_page_shows_what_it_is_told(tmp_path):
    """The networks, the words over them, and what has been typed: each changes the picture where it is."""
    def picture(name, **shows):
        drawn(tmp_path, **{**ON_A_NETWORK, **shows})
        return kept(tmp_path, name)
    listed = picture("listed")
    assert differ(listed, picture("fewer", networks=json.dumps(json.loads(NETWORKS)[:2]))) > 300, "two rows of the list are gone"
    assert differ(listed, picture("another joined", network="AlderGuest", networks=NETWORKS.replace("true}", "false}", 1))) > 20
    assert 20 < differ(listed, picture("joining", joining="Number 9")) < 4000, "the words over the list, and the other rows dimmed"
    typing = picture("typing", choosing="Number 9", step="password")
    assert differ(typing, listed) > 3000, "the keyboard is in the list's place"
    begun = picture("begun", choosing="Number 9", step="password", typed="plum")
    assert 20 < differ(typing, begun) < 600, "the field alone"
    assert differ(begun, picture("typed", choosing="Number 9", step="password", typed="plum-tree")) > 1200, "long enough for a password: the key that joins is lit"
    assert 20 < differ(typing, picture("refused", choosing="Number 9", step="password", refused="The password was not accepted.")) < 1500
    off = picture("off", radio="false", networks="[]", network="")
    assert differ(off, listed) > 3000, "switched off there is no list"
    assert differ(off, picture("off, whatever else", radio="false")) == 0, "whatever the face still has of the networks"
    alone = picture("alone", about="Alder Home")
    assert differ(alone, listed) > 3000, "the network the device is on, in the list's place"
    assert 20 < differ(alone, picture("alone, another address", about="Alder Home", address="10.0.0.7")) < 600


@needs_the_environment
@pytest.mark.parametrize("where", ["a network's name in the list", "the name over the password", "what was typed",
                                   "the network shown alone", "a document's name", "what is said of a document",
                                   "the document shown alone", "what is said of the document shown alone",
                                   "the address that is typed", "the network a phone must be on", "the settings' row",
                                   "the puck's name on General", "the user's name on General",
                                   "what the app says on the Security page",
                                   "what the lock says at the keypad", "what the lock says under the lock",
                                   "a place in the time zone's list", "the zone on General's row", "the zone the setup shows",
                                   "why a zone was not set", "a section of what she keeps", "what he told her, in the list",
                                   "what he told her, shown alone"])
def test_names_and_passwords_are_shown_as_they_are_written_not_as_markup(tmp_path, where):
    """A network's name is what its owner made it, and a password may have any sign in it. Read as markup,
    "<span>plum-tree</span>" would be drawn as "plum-tree"."""
    def picture(name, word):
        networks = json.dumps([{"name": word, "bars": 3, "locked": True, "joined": False}])
        drawn(tmp_path, **{"a network's name in the list": {"page": "wifi", "networks": networks},
                           "the name over the password": {"page": "wifi", "networks": networks, "choosing": word, "step": "password"},
                           "what was typed": {"page": "wifi", "networks": networks, "choosing": "x", "step": "password", "typed": word},
                           "the network shown alone": {"page": "wifi", "networks": networks, "about": word},
                           "a document's name": {"page": "files", "files": "documents",
                                                 "documents": json.dumps([{"name": word, "state": "ready", "says": "Ready"}])},
                           "what is said of a document": {"page": "files", "files": "documents",
                                                          "documents": json.dumps([{"name": "x", "state": "refused", "says": word}])},
                           "the document shown alone": {"page": "files", "files": "documents", "removing": word,
                                                        "documents": json.dumps([{"name": word, "state": "ready", "says": "Ready"}])},
                           "what is said of the document shown alone": {
                               "page": "files", "files": "documents", "removing": "x",
                               "documents": json.dumps([{"name": "x", "state": "refused", "says": word}])},
                           "the address that is typed": {"page": "files", "files": "connect", "way": "computer", "where": word, "code": "418 205"},
                           "the network a phone must be on": {"page": "files", "files": "connect", "way": "computer",
                                                              "where": "192.168.1.20", "network": word},
                           "the settings' row": {"page": "settings", "network": word},
                           "the puck's name on General": {"page": "general", "puck": word},
                           "the user's name on General": {"page": "general", "user": word},
                           "what the app says on the Security page": {"page": "security", "securing": "voice", "prompt": word},
                           "what the lock says at the keypad": {**LOCKED, "keys": "true", "keying": "true", "prompt": word},
                           "what the lock says under the lock": {**LOCKED, "hears": "true", "prompt": word},
                           "a place in the time zone's list": {"page": "zone", "places": json.dumps(
                               [{"name": "x", "says": word, "detail": "UTC", "opens": False, "chosen": False}])},
                           "the zone on General's row": {"page": "general", "zoneIs": word},
                           "the zone the setup shows": {"page": "zone", "setup": "true", "offered": "true", "zoneIs": word},
                           "why a zone was not set": {"page": "zone", "zoneWhy": word},
                           "a section of what she keeps": {"page": "memory", **MEMORY, "things": json.dumps(
                               [{"name": "x", "says": word, "detail": "1 thing", "opens": True, "limit": False, "going": False}])},
                           "what he told her, in the list": {**IN_HEALTH, "things": json.dumps([{**THINGS[0], "says": word}])},
                           "what he told her, shown alone": {**IN_HEALTH, "thing": "9", "thingSays": word}}[where])
        return kept(tmp_path, name)
    assert differ(picture("plain", "plum-tree"), picture("marked", "<span>plum-tree</span>")) > 60


@needs_the_environment
def test_locked_with_nobody_there_the_face_is_dark_as_when_she_sleeps(tmp_path):
    """The lock's page is up for a minute from the last sign of somebody (`asked`, which the app's lock says)."""
    dark = measured(tmp_path, mode="locked", proof="voice", hears="true", keys="true", prompt="Voice not recognized",
                    heard=QUESTION, answer=ANSWER, level=0.9, page="settings")
    assert dark["anywhere"] == 0 and dark["glass"] == set()


@needs_the_environment
def test_the_lock_is_shut_while_she_is_locked_and_stands_open_when_she_is_opened(tmp_path):
    """The shackle comes up out of the body. Looked at where its short leg goes into the body when it is
    shut, and over where its arch is then, which is where the arch is when it is open."""
    shut, opened = measured(tmp_path, **LOCKED, hears="true"), measured(tmp_path, mode="unlocking")
    assert shut["the_locks_short_leg"] > 8 and shut["over_the_lock"] == 0
    assert opened["the_locks_short_leg"] == 0 and opened["over_the_lock"] > 20


@needs_the_environment
@pytest.mark.parametrize("mode", ["asleep", "off"])
def test_asleep_and_when_she_has_shut_down_the_face_is_dark_whatever_else_it_is_told(tmp_path, mode):
    dark = measured(tmp_path, mode=mode, heard=QUESTION, answer=ANSWER, level=0.9, muted="true", seconds=5, progress=0.5,
                    page="settings", volume=80)
    assert dark["anywhere"] == 0 and dark["glass"] == set()
    assert measured(tmp_path, mode=mode, **ON_A_NETWORK, choosing="Number 9", step="password", typed="plum-tree")["anywhere"] == 0


@needs_the_environment
def test_a_scene_that_puts_another_in_its_place_is_checked_as_it_is_then(tmp_path):
    """A screen with pages swaps what it shows. The glass that is checked is what is there when the picture
    is taken, not what was there when the scene was loaded (which Qt has deleted by then)."""
    tool, screens = a_copy(tmp_path)
    shutil.copy(screens / "Face.qml", screens / "Other.qml")
    (screens / "Pages.qml").write_text("""
import QtQuick
Item {
    id: pages
    width: 1080; height: 1080
    property real t: 0
    property bool moving: true
    property int page: 0
    Loader {
        anchors.fill: parent
        source: pages.page ? "Other.qml" : "Face.qml"
        onLoaded: { item.moving = Qt.binding(() => pages.moving); if (pages.page) { item.turns = [{who: "user", says: ""}]; item.mode = "listening" } }
    }
}
""")
    first = look(screens / "Pages.qml", "--picture", tmp_path / "first.png", tool=tool)
    second = look(screens / "Pages.qml", "--picture", tmp_path / "second.png", "--set", "page=1", tool=tool)
    assert first.returncode == 0 and "4 piece(s) of glass drawn" in first.stdout, first.stdout + first.stderr
    assert second.returncode == 0 and "5 piece(s) of glass drawn" in second.stdout, second.stdout + second.stderr


SAID = {
    "a word": "Yes.",
    "a question": "Who is the plumber?",
    "a long question": "When does the home insurance renew, and what is the deductible for storm damage?",
    "far too much": ("Someone has driven into the car outside the house this morning and I need to know who to ring "
                     "first, the insurer or the breakdown service, and whether the policy covers a hire car while "
                     "ours is being repaired, and for how long, and what it costs."),
    "one word with no end": "Supercalifragilisticexpialidocious" * 12,
}
ANSWERED = {
    "a word": "Yes.",
    "a sentence": ANSWER,
    "a long sentence": ("Your annual energy statement is from Brightgrid Energy, account number 7714 2096, for Jonah and "
                        "Elena Marsh at 18 Alder Lane, Fairhaven, covering the year from 1 January 2025 to 31 December 2025."),
    "far too much": ("The home insurance policy with Northgate Mutual renews on 14 September 2026, and the deductible for "
                     "storm damage is 500 dollars for the building and 250 dollars for its contents, unless the damage is "
                     "to the roof, the fence or the garden shed, for which the policy asks for a surveyor's report first, "
                     "and the claims line is open from eight in the morning until six in the evening on weekdays, and "
                     "until noon on Saturdays, on 0800 555 0142, where they will ask for the policy number."),
    "one word with no end": "Supercalifragilisticexpialidocious" * 12,
}
ROOM = (318, 724)       # the conversation's room on the face, from under the date to above the controls
LIST = (160, 920)       # and across: a bubble cut at the list's edge stays inside the ring there


def stays_on_the_face(found):
    """Each bubble of the turn now as wide as a bubble may be, inside the conversation's room across and with
    its newest words in it, and his above hers. (Of a bubble that reaches out of the room the list shows what
    is inside it; look.py holds what is seen of it inside the ring.)"""
    for name in {"heard", "answer"} & set(found):
        left, top, w, h = found[name]
        assert w <= 716 and h >= 112, name
        assert LIST[0] <= left and left + w <= LIST[1], (name, found[name])
        assert top < ROOM[1] and top + h > ROOM[0], ("it is in the room", name, found[name])
    if "answer" in found:
        assert found["answer"][1] + found["answer"][3] <= ROOM[1] < found["mute"][1], "her newest words are in view"
    if {"heard", "answer"} <= set(found):
        assert found["heard"][1] + found["heard"][3] < found["answer"][1]


@needs_the_environment
@pytest.mark.parametrize("said", SAID.values(), ids=SAID.keys())
def test_the_bubble_for_what_was_said_stays_on_the_face_whatever_was_said(tmp_path, said):
    found, _ = drawn(tmp_path, mode="thinking", heard=said)         # Aura's bubble under it, with its dots
    assert "answer" in found
    stays_on_the_face(found)


@needs_the_environment
@pytest.mark.parametrize("said", ["a word", "a long question", "far too much"])
@pytest.mark.parametrize("answer", ANSWERED.values(), ids=ANSWERED.keys())
def test_both_bubbles_stay_on_the_face_whatever_is_said_and_answered(tmp_path, said, answer):
    found, _ = drawn(tmp_path, mode="speaking", heard=SAID[said], answer=answer)
    assert "answer" in found
    stays_on_the_face(found)


@needs_the_environment
def test_auras_bubble_alone_begins_at_the_top_of_the_room_and_stays_on_the_face(tmp_path):
    for answer in ANSWERED.values():
        found, _ = drawn(tmp_path, mode="speaking", answer=answer)
        assert "heard" not in found and found["answer"][1] <= ROOM[0] + 1
        stays_on_the_face(found)


@needs_the_environment
def test_the_bubble_is_as_large_as_what_was_said_needs(tmp_path):
    word, question, long_question = (drawn(tmp_path, mode="listening", heard=SAID[name])[0]["heard"]
                                     for name in ("a word", "a question", "a long question"))
    assert word[2] < question[2] < long_question[2], "wider for more words"
    assert word[3] == question[3] < long_question[3], "one line, one line, more lines"
    assert word[0] == question[0] == long_question[0] == LIST[0], "it begins at the left and grows to the right"
    # Aura's is on the right: its right edge stays where it is, as far from the middle as the other's left edge.
    short, sentence = (drawn(tmp_path, mode="speaking", answer=ANSWERED[name])[0]["answer"] for name in ("a word", "a sentence"))
    assert short[0] + short[2] == sentence[0] + sentence[2] == LIST[1] and short[2] < sentence[2] and short[3] < sentence[3]


@needs_the_environment
def test_before_the_words_come_a_bubble_shows_its_dots_and_is_small(tmp_path):
    found, words = drawn(tmp_path, mode="listening")
    assert found["heard"][2:] == (220, 112) and words["heard"] == ""
    found, words = drawn(tmp_path, mode="thinking", heard=QUESTION)
    assert found["answer"][2:] == (220, 112) and words == {"heard": QUESTION, "answer": ""}


@needs_the_environment
@pytest.mark.parametrize("said", SAID.keys())
def test_a_bubble_shows_its_beginning_and_what_does_not_fit_ends_in_an_ellipsis(tmp_path, said):
    """It grows with its words until it is as tall as the list, and then shows its beginning and an ellipsis; a
    finger reads it on (the user, 31 December; tests/ui/test_screen_conversation.py moves it)."""
    for shows, name, words in (({"mode": "listening", "heard": SAID[said]}, "heard", SAID[said]),
                               ({"mode": "speaking", "heard": QUESTION, "answer": ANSWERED.get(said, SAID[said])}, "answer",
                                ANSWERED.get(said, SAID[said]))):
        found, shown = drawn(tmp_path, **shows)
        if said in ("a word", "a question", "a long question", "a sentence"):
            assert shown[name] == words, "what fits is shown whole"
        else:
            assert shown[name] == words or (shown[name].endswith("\u2026") and words.startswith(shown[name][:-1])
                                            and len(shown[name]) > 100), shown[name]
        assert found[name][3] <= ROOM[1] - ROOM[0] and found[name][1] >= ROOM[0], "the whole bubble in the room, its beginning in view"


@needs_the_environment
def test_the_turns_before_stay_above_and_the_newest_is_in_view(tmp_path):
    before = [{"who": "user", "says": QUESTION}, {"who": "aura", "says": ANSWERED["far too much"]},
              {"who": "user", "says": SAID["a long question"]}, {"who": "aura", "says": ANSWERED["a long sentence"]}]
    found, words = drawn(tmp_path, mode="listening", before=before)
    assert words["heard"] == "" and found["heard"][1] + found["heard"][3] <= ROOM[1], "his dots, at the bottom, in view"
    assert found["answer"][1] < found["heard"][1], "her answer before is seen above it, the last she said"
    assert ANSWERED["a long sentence"].startswith(words["answer"].rstrip("\u2026")), "from its beginning"
    found, words = drawn(tmp_path, mode="speaking", heard="And on Saturdays?", answer=ANSWER, before=before)
    assert (words["heard"], words["answer"]) == ("And on Saturdays?", ANSWER)
    stays_on_the_face(found)


@needs_the_environment
def test_a_property_the_scene_does_not_have_is_refused(tmp_path):
    result = look(FACE, "--picture", tmp_path / "x.png", "--set", "mood=listening")
    assert result.returncode == 1 and "no property 'mood'" in result.stderr


@needs_the_environment
@pytest.mark.parametrize("setting", ["volume=loud", "networks=Alder Home", "networks=[{'name': 'Alder Home'}]"])
def test_a_property_given_what_it_cannot_be_is_refused(tmp_path, setting):
    result = look(FACE, "--picture", tmp_path / "x.png", "--set", setting)
    assert result.returncode == 1 and f"look: {setting.partition('=')[0]} cannot be" in result.stderr
    assert "Traceback" not in result.stderr and not (tmp_path / "x.png").exists()


@needs_the_environment
def test_glass_that_is_not_drawn_is_reported(tmp_path):
    tool, screens = a_copy(tmp_path)
    for compiled in (screens / "LiquidGlass" / "shaders").glob("*.qsb"):
        compiled.unlink()
    result = look(screens / "Face.qml", "--picture", tmp_path / "face.png", tool=tool)
    assert result.returncode == 1
    assert "NOT DRAWN: mute" in result.stdout


MOVED_WITH_ITS_COLUMN = """
import QtQuick
import LiquidGlass
Item {
    id: scene
    width: 1080; height: 1080
    property real t: 0
    property bool moving: true
    property bool there: false
    Rectangle {
        id: field
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "#102060" }
            GradientStop { position: 1; color: "#c04020" }
        }
    }
    %s
}
"""


OVER_THE_RING = """
import QtQuick
import LiquidGlass
import AuraKit
Item {
    id: scene
    width: 1080; height: 1080
    property real t: 0
    property bool moving: true
    property real from: 84
    property bool hidden: false
    ColourField { id: field; anchors.fill: parent; t: scene.t }
    Type { visible: !scene.hidden; anchors.horizontalCenter: parent.horizontalCenter; y: scene.from; text: "Send documents"; size: 48; weight: 600 }
    Item { opacity: 0; Type { y: 4; text: "Faded out with what it stands in" } }
    Item {
        x: 340; y: 400; width: 400; height: 100; clip: true
        Type { y: 300; x: -900; text: "Scrolled out of sight" }
    }
    GlassSurface { objectName: "row"; x: 180; y: 480; width: 720; height: 120; radius: 60; backdrop: field; dark: true }
}
"""


@needs_the_environment
def test_what_is_written_over_the_ring_is_reported_when_the_tool_is_told_where_the_ring_is(tmp_path):
    """The files page's title stood 84 from the top, where the circle inside the ring is 260 wide, and was
    360 wide: on the panel its ends lay across the ring. Every state was drawn whole, so nothing said so."""
    tool, screens = a_copy(tmp_path)
    (screens / "OverTheRing.qml").write_text(OVER_THE_RING)
    def looked(*more):
        return look(screens / "OverTheRing.qml", "--picture", tmp_path / "over.png", *more, tool=tool)
    over = looked("--within", INSIDE_THE_RING)
    assert over.returncode == 1, over.stdout + over.stderr
    reported = re.findall(r"NOT RIGHT: (.+) reaches (\d+) from the middle, and 448 is the most", over.stdout)
    assert [what for what, _far in reported] == ["'Send documents'"], "not what is faded out, scrolled away, or the glass in its place"
    assert 470 < int(reported[0][1]) < 495, "from the top of its letters, not of its line"
    lower = looked("--within", INSIDE_THE_RING, "--set", "from=132")
    assert lower.returncode == 0 and "furthest from the middle: 'Send documents'" in lower.stdout, lower.stdout + lower.stderr
    assert looked("--within", INSIDE_THE_RING, "--set", "hidden=true").returncode == 0, "what is not shown is not in the way"
    assert looked().returncode == 0, "and a scene that is not round is not asked"
    narrow = looked("--within", 300, "--set", "hidden=true")
    assert narrow.returncode == 1 and "NOT RIGHT: the glass row reaches 360 from the middle, and 300 is the most" in narrow.stdout


@needs_the_environment
def test_select_is_under_the_documents_in_a_word_while_there_is_one_to_choose(tmp_path):
    """The user at a puck, 15 December: "I still cant delete multiple files at once on puck. no select feature
    yet". Several could be chosen by then, from the bin at a row's end, which he did not take for the way in."""
    found, _ = drawn(tmp_path, page="files", files="documents", paired=2, documents=DOCUMENTS)
    (x, y, wide, high), forget, documents = found["select"], found["forget"], found["documents"]
    assert y == forget[1] >= documents[1] + documents[3] and high == forget[3] >= 64, "one line under the list, for a finger"
    assert wide >= 180 and documents[0] <= x and x + wide + 16 <= forget[0], "beside what forgets, and clear of it"
    assert forget[0] + forget[2] <= documents[0] + documents[2], "the line is no wider than the list"
    assert abs((x + forget[0] + forget[2]) / 2 - 540) <= 1, "and in the middle"
    assert 'objectName: "select"' in (SCREEN / "FilesPage.qml").read_text().split('label: "Select"')[0][-420:], "it says so"

    alone, _ = drawn(tmp_path, page="files", files="documents", documents=DOCUMENTS)
    assert "forget" not in alone and abs(alone["select"][0] + alone["select"][2] / 2 - 540) <= 1, "alone, in the middle"
    nothing, _ = drawn(tmp_path, page="files", files="documents", paired=2)
    assert "select" not in nothing and nothing["forget"] == (270, 716, 540, 64), "with no document, what forgets as it was"
    every_one_going = json.dumps([{**document, "state": "going"} for document in json.loads(DOCUMENTS)])
    assert "select" not in drawn(tmp_path, page="files", files="documents", documents=every_one_going)[0]
    choosing, _ = drawn(tmp_path, page="files", files="documents", paired=2, documents=DOCUMENTS, picking="true")
    assert "select" not in choosing and "forget" not in choosing and choosing["all"] == (270, 716, 540, 64)


def test_sending_files_asks_which_and_then_shows_that_one(tmp_path):
    """The question, then a phone (the QR code once the room is confirmed, and no digits) or a computer
    (the address, and the digits once the room is confirmed)."""
    def picture(name, glass, **shows):
        found, _words = drawn(tmp_path, page="files", files="connect", **shows)
        assert set(found) == glass, found
        return kept(tmp_path, name)
    choice = picture("choice", {"phone", "computer", "list", "back"},
                     where="kitchen.local", qr=QR, code="418 205", network="Alder Home")
    phone = picture("phone", {"back"}, way="phone", where="kitchen.local", qr=QR, code="418 205", network="Alder Home")
    assert differ(choice, phone) > 3000, "the question gives way to the code"
    assert differ(phone, picture("another code", {"back"}, way="phone", where="kitchen.local", qr=QR,
                                 code="418 206", network="Alder Home")) == 0, "neither the QR code nor the digits, until the slide is at the right"
    shown = picture("the code", {"back"}, way="phone", where="kitchen.local", qr=QR, code="418 205",
                    network="Alder Home", room="true")
    assert differ(phone, shown) > 3000, "the QR code, once the room is confirmed"
    assert differ(shown, picture("no digits", {"back"}, way="phone", where="kitchen.local", qr=QR,
                                 code="418 206", network="Alder Home", room="true")) == 0, "a phone page has no digits"
    computer = picture("computer", {"back"}, way="computer", where="kitchen.local", code="418 205", network="Alder Home")
    assert differ(phone, computer) > 3000, "the address, in the code's place"
    typed = picture("the digits", {"back"}, way="computer", where="kitchen.local", code="418 205", network="Alder Home", room="true")
    assert 20 < differ(typed, picture("one digit", {"back"}, way="computer", where="kitchen.local", code="418 206",
                                      network="Alder Home", room="true")) < 800, "one digit, once the room is confirmed"
    assert differ(computer, picture("another address", {"back"}, way="computer", where="hall.local",
                                    code="418 205", network="Alder Home")) > 60
    assert differ(computer, picture("another port", {"back"}, way="computer", where="kitchen.local:8443",
                                    code="418 205", network="Alder Home")) > 20, "the port is part of what is typed, and is shown"
    long_name = picture("a long name", {"back"}, way="computer", where="kitchen.local", code="418 205",
                        network="The Old Bakery Upstairs Flat Wireless Network Of Number Nine")
    assert differ(computer, long_name) > 60, "cut short, and still inside the ring (drawn() says)"


@needs_the_environment
def test_glass_that_bends_another_part_of_the_backdrop_than_the_one_under_it_is_reported(tmp_path):
    """The report page's rows stood in a Column in the middle of the face and were shown when there were
    words to send. A Column with nothing shown in it is nothing wide: it was moved 360 to the left when a row
    appeared, the row with it, and the row went on bending what had been under it. It was drawn, so nothing
    said so; on the panel its right end was a smear of the ring."""
    tool, screens = a_copy(tmp_path)
    row = 'GlassSurface { objectName: "row"; visible: scene.there; width: 720; height: 120; radius: 60; backdrop: field; dark: true }'
    (screens / "InAColumn.qml").write_text(MOVED_WITH_ITS_COLUMN % ("Column { anchors.horizontalCenter: parent.horizontalCenter; y: 480; %s }" % row))
    (screens / "InItsPlace.qml").write_text(MOVED_WITH_ITS_COLUMN % row.replace("visible:", "x: 180; y: 480; visible:"))
    moved = look(screens / "InAColumn.qml", "--picture", tmp_path / "moved.png", "--set", "there=true", tool=tool)
    assert moved.returncode == 1, moved.stdout + moved.stderr
    assert "NOT RIGHT: row: it bends the backdrop 360 to the right and 0 down of where it is" in moved.stdout
    in_place = look(screens / "InItsPlace.qml", "--picture", tmp_path / "in_place.png", "--set", "there=true", tool=tool)
    assert in_place.returncode == 0 and "1 piece(s) of glass drawn" in in_place.stdout, in_place.stdout + in_place.stderr


@needs_the_environment
def test_the_report_page_asks_for_the_handle_and_shows_the_words_in_a_field_of_their_own(tmp_path):
    """Each changes the picture where it is: the line that asks for the handle, the handle as it is typed,
    the words that were heard, and the keys when the words are typed."""
    def picture(name, **shows):
        drawn(tmp_path, page="report", **shows)
        return kept(tmp_path, name)
    asked = picture("asked", report="handle")
    assert 60 < differ(asked, picture("too short", report="handle", written="Elen")) < 600, "the field alone"
    assert 1200 < differ(asked, picture("typed", report="handle", written="Elena_Marsh")) < 4000, "the field, and the key that goes on is lit"
    assert 300 < differ(asked, picture("refused", report="handle", words="That is not a Telegram handle")) < 1500, "the line over the field"
    read_back = picture("read back", handle="Elena_Marsh", words=HEARD, report="ready")
    assert differ(read_back, asked) > 10000, "the keys are gone"
    assert 300 < differ(read_back, picture("other words", handle="Elena_Marsh", words="The screen went dark.", report="ready")) < 3000, "the field alone"
    assert differ(read_back, picture("listening", handle="Elena_Marsh", report="listening")) > 5000, "no words yet, and nothing to send"
    typing = picture("typing", handle="Elena_Marsh", words=HEARD, report="typing")
    assert differ(typing, read_back) > 10000, "the keys in the place of Send"
    # (the words in the field, the key that enters, and the capitals' key, which is lit for a first letter)
    assert 1200 < differ(typing, picture("typing from nothing", handle="Elena_Marsh", report="typing")) < 8000, "what was heard is typed on from"


@needs_the_environment
def test_an_icon_that_is_not_there_is_reported(tmp_path):
    tool, screens = a_copy(tmp_path)
    (screens / "AuraKit" / "icons" / "settings.svg").unlink()
    result = look(screens / "Face.qml", "--picture", tmp_path / "face.png", tool=tool)
    assert result.returncode == 1
    assert "NOT RIGHT" in result.stdout and "settings.svg" in result.stdout


# --- the look: AuraVision's. A dark dial, the ember its one light, and the pages of a piece -------

PAGES = [SCREEN / name for name in ("SettingsPage.qml", "WifiPage.qml", "FilesPage.qml", "ReportPage.qml", "ZonePage.qml",
                                    "MemoryPage.qml", "RestorePage.qml")]
# What the memory's page says before everything is forgotten are whole sentences, as the reset's page's are.
SENTENCES = ("The one thing you have told Aura about yourself.",
             "It cannot be undone. Your documents, your name and the settings stay as they are.")
PIECES = [SCREEN / "AuraKit" / name for name in ("GlassButton.qml", "GlassRow.qml", "GlassSlider.qml", "Toggle.qml",
                                                 "Keyboard.qml", "SpeechBubble.qml")]


def the_looks(name: str) -> str:
    """What AuraKit's Look gives a property."""
    found = re.search(rf"readonly property \w+ {name}: (.+?)(?:\s+//.*)?$", (SCREEN / "AuraKit" / "Look.qml").read_text(), re.M)
    assert found, f"Look.qml has no {name}"
    return found.group(1)


def test_what_is_written_is_of_three_sizes_and_two_weights():
    """Said once, in AuraKit's Look: a page that set its own would part from the others, as they had (twelve
    sizes, and titles at 600). What a page is, is in the name's typeface, at the one size Look has for it."""
    assert [the_looks(name) for name in ("title", "body", "note", "head", "plain", "strong")] == ["44", "34", "28", "30", "400", "500"]
    for path in PAGES + PIECES:
        source = path.read_text()
        assert not re.search(r"\bweight: \d", source), f"{path.name} has a weight of its own"
        assert "letterSpacing" not in source and "font.capitalization" not in source, path.name
        for line in source.splitlines():
            if re.search(r"\btext: ", line) and re.search(r"\bsize: ", line):
                size = re.search(r"\bsize: ([^;]+)", line).group(1).strip()
                assert ("Look." in size or size == "bubble.size") and not re.search(r"\d\d", size), f"{path.name}: {line.strip()}"
            if "display: true" in line:
                assert "Look.head" in source[source.index(line):][:400] and "weight:" not in line, f"{path.name}: {line.strip()}"
            # No tone of its own either. (But a key's: there are forty, plain, and one that is held is lighter.)
            assert "Qt.rgba(1, 1, 1, 0." not in line or path.name == "Keyboard.qml", f"{path.name}: {line.strip()}"
            assert '"white"' not in line or "QR" in line or path.name == "FilesPage.qml" and "color: \"white\"" in line, f"{path.name}: {line.strip()}"
    for path, titles in ((SCREEN / "SettingsPage.qml", ['"Settings"']), (SCREEN / "WifiPage.qml", ['"Wi-Fi"']),
                         (SCREEN / "ReportPage.qml", ['"Report a problem" : "What went wrong?"', 'text: "Report a problem"']),
                         (SCREEN / "FilesPage.qml", ['objectName: "title"'])):
        source = path.read_text()
        for title in titles:
            assert "display: true" in source[source.index(title):][:700].split("}")[0], f"{path.name}: {title}"
    kit = (SCREEN / "AuraKit" / "Type.qml").read_text()
    assert 'Qt.resolvedUrl("fonts/Michroma-Regular.ttf")' in kit and "font.family: display ? michroma.name : inter.name" in kit
    face = (SCREEN / "Face.qml").read_text()
    # The dial's numerals are its own: the clock, the seconds and "Goodbye", large and thin.
    assert sorted(set(re.findall(r"\bweight: (\d+)", face))) == ["200"]
    assert '"MUTE' not in face and '"Mute"' in face and '"Muted"' in face, "a word, not capitals"


def test_the_colours_are_auravisions():
    """As its website has them (auravision.co): the room at night, warm off-white ink, and one warm light,
    the ember. The ring is of the ember, and so is what is lit; what went wrong is a red that is not it."""
    assert [the_looks(name) for name in ("ink", "dim", "faint", "light", "dark", "groundTop", "groundBottom")] == [
        '"#ece6de"', '"#a79f93"', '"#6e675d"', '"#f2a25c"', '"#171007"', '"#0d0c10"', '"#08070a"']
    assert the_looks("lit") == "[0.949, 0.635, 0.361, 0.94]", "the ember, as glass takes a tint"
    assert [round(part * 255) for part in (0.949, 0.635, 0.361)] == [0xf2, 0xa2, 0x5c]
    assert the_looks("warm") == '"#ff8a70"'
    halo = (SCREEN / "AuraKit" / "Halo.qml").read_text()
    assert 'property var colours: ["#f2a25c", "#ffce70", "#f2a25c", "#c97e3d"]' in halo
    clouds = (SCREEN / "AuraKit" / "ColourField.qml").read_text()
    assert "groundTop: Look.groundTop" in clouds and "groundBottom: Look.groundBottom" in clouds
    # The colours the face had until 12 December: a ring in blue, violet, pink and green, on black, with white type.
    for path in qml_files():
        if path.parent.name == "LiquidGlass":
            continue
        source = path.read_text()
        for gone in ("#3d7bff", "#b04bff", "#ff4f8b", "#22d3c5", "#f0f1f4", "#101326", "#ffb4a8"):
            assert gone not in source, f"{path.name}: {gone}"


def test_no_short_line_of_a_page_ends_with_a_full_stop():
    for path in PAGES + [SCREEN / "Face.qml"]:
        for words in re.findall(r'"([A-Z][^"\n]*)"', path.read_text()):
            assert not words.endswith((".", "!")) or path.name == "MemoryPage.qml" and words in SENTENCES, f"{path.name}: {words!r}"
    assert '"That is not a Telegram handle"' in (SCREEN / "face.py").read_text()
    # Why a network was not joined is the device's sentence (device/wifi.py); the page takes its full stop off.
    assert 'refused.replace(/\\.$/, "")' in (SCREEN / "WifiPage.qml").read_text()


def test_how_round_a_thing_is_goes_by_its_size():
    """A key or a digit, a field, a row or a list: three, and what is round altogether. A list was 60 and a
    row round at its ends, so everything on a page was a pill."""
    assert [the_looks(name) for name in ("small", "medium", "large")] == ["16", "24", "40"]
    for path in PAGES + PIECES:
        for rounding in re.findall(r"\bradius: ([^;\n]+)", path.read_text()):
            rounding = rounding.split("//")[0].strip()
            assert rounding.startswith(("Look.", "Math.min(Look.large,")) or rounding in (
                "1.5",                                  # the mark where the next letter goes
                "11", "22", "height / 2", "size / 2",   # round altogether: a dot, the knob, the switch, a control
                "width / 2",                            # and the bar at a list's edge, which stands upright
                "slider.radius", "least / 2"), f"{path.name}: radius: {rounding}"


COLOURED = r'''
import sys
from PySide6.QtGui import QImage
image = QImage(sys.argv[1])
points = coloured = 0
for x in range(100, 980, 4):
    for y in range(100, 980, 4):
        if (x - 540) ** 2 + (y - 540) ** 2 > 440 ** 2:          # inside the ring
            continue
        colour = image.pixelColor(x, y)
        points += 1
        coloured += max(colour.red(), colour.green(), colour.blue()) - min(colour.red(), colour.green(), colour.blue()) > 16
print(coloured / points)
'''


def coloured(picture: Path) -> float:
    """How much of the dial inside the ring is lit by the warm light: the part of the points looked at that
    are not the ground, the ink or the grey of dark glass (the ink's three parts are 14 apart, the ember's 150,
    and the warm light of a conversation's 17 to 40)."""
    result = subprocess.run([str(PYTHON), "-c", COLOURED, str(picture)], capture_output=True, text=True,
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    return float(result.stdout)


@needs_the_environment
@pytest.mark.parametrize("name", ["the settings", "General", "the Security page", "the passcode asked for", "the Power page",
                                  "the sound page, as loud as she goes, with the microphone muted",
                                  "the Wi-Fi page", "the files page with a phone let in", "a report, the words read back",
                                  "the files page, with what a phone or a computer is let in with", "a password being typed",
                                  "a document, alone", "General, with the time zone", "the time zone's page, a region's places",
                                  "the first setup, the board's time zone", "the settings, with the memory", "the memory's page",
                                  "the memory's page, a thing alone", "the memory's page, asking whether everything is to be forgotten"])
def test_a_page_is_read_on_the_dark_ground(tmp_path, name):
    """While a page is open the warm light is in the ring and in what is lit on the page (the volume as far as
    its level, the thing to do next: a sixth of the dial at the most, measured), and not behind it. The ground
    is flat black, so nothing of the ground itself is colour."""
    drawn(tmp_path, **STATES[name][0])
    assert coloured(tmp_path / "face.png") < 0.2, name


@needs_the_environment
def test_the_dial_stays_dark_in_a_conversation(tmp_path):
    """The ground is flat black in every state. Until 13 December a conversation brought warm light into
    the dial (70 % of it had colour); that was taken off to see what the drawing costs."""
    for name in ("at rest", "muted", "listening, before any words", "thinking", "speaking",
                 "the settings while she speaks"):
        drawn(tmp_path, **STATES[name][0])
        part = coloured(tmp_path / "face.png")
        assert part < 0.2, (name, part)


@needs_the_environment
def test_what_is_lit_is_the_ember_whatever_is_under_it(tmp_path):
    """Send, and the mute control when the microphone is off: of the ember, with dark ink, and the same
    with a conversation's light under it (Look.lit). Looked at left of the icon, where nothing is written.
    The mute control is 148 wide from 556."""
    look_at = r'''
import sys
from PySide6.QtGui import QImage
colour = QImage(sys.argv[1]).pixelColor(int(sys.argv[2]), int(sys.argv[3]))
print(colour.red(), colour.green(), colour.blue())
'''
    ember = (0xf2, 0xa2, 0x5c)
    assert the_looks("light") == '"#f2a25c"'
    for shows, x, y in (({"muted": "true"}, 572, 830), ({"page": "report", "handle": "Elena_Marsh", "words": HEARD, "report": "ready"}, 760, 530),
                        ({"muted": "true", "mode": "speaking", "heard": QUESTION, "answer": ANSWER, "level": 0.7}, 572, 830)):
        found, _words = drawn(tmp_path, **shows)
        result = subprocess.run([str(PYTHON), "-c", look_at, str(tmp_path / "face.png"), str(x), str(y)], capture_output=True, text=True,
                                env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        assert result.returncode == 0, result.stderr
        seen = tuple(map(int, result.stdout.split()))
        assert all(abs(part - of_the_ember) < 24 for part, of_the_ember in zip(seen, ember)), (shows, seen)


@needs_the_environment
def test_the_restore_page_is_drawn_with_the_face_s_kit(tmp_path):
    result = look(SCREEN / "RestorePage.qml", "--picture", tmp_path / "restore.png", "--within", INSIDE_THE_RING)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "restore.png").stat().st_size > 20_000
