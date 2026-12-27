#!/usr/bin/env python3
"""Writes questions.json beside itself: what is asked of a directory about one car.

    python3 tools/simulate/car/make_questions.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/car

The scenario's documents are a car's folder and the folders in it (make_documents.py beside this
writes them, and everything in them is made up). Each question says how it asks (`"asks"`, which the
app does not read: it is for counting a run by):

- **whole**: what the directory as a whole is about. The first two are given the list of the documents,
  which has every path, and are held to the answer alone;
- **folder**: what one folder holds, named as the folder is ("my Transmission folder") or as what it
  is about ("the engine");
- **lookup**: one fact in one document;
- **link**: how two folders bear on each other, which needs a document of each;
- **effect**: what follows from a document of one folder for what a document of another says (the
  engine's revs in fifth, and where the engine is happy; the clutch's fluid, and when it is changed);
- **same_name**: what one of the three `notes.txt` says, named by its folder; an answer from another
  of them says another fluid (`never`);
- **misfiled**: a fact that is in the "wrong" folder (the timing belt, on the alternator's receipt in
  Electrics), which must still be found;
- **hint**: a fact in `misc`, whose name says nothing, and the tyres of before in `old v2`, whose
  pressures the question for the current ones must not take (`never`);
- **across_words**, **across_chain**, **across_many**: two folders or more, where the two sides say the
  link in other words (the "cam belt" and the "timing belt"), where one document leads to another (the
  fan, its relay), and where three or four documents are needed (what was spent, the fluids);
- **negative**: what no document has, which must be said not to have been found.

`"passage"` is the words of the passage a right answer draws on, or a list of them for a question of
several documents: retrieval is counted by them, apart from whether the answer was right.
`"needs"` names every document a right answer draws on, where that is more than one: the app's check
(`"source"`) passes when a passage of any of them was found, and a run is counted by all of them.

The checks are of words, and a right answer in other words fails them: read the answers of a run.
"""

import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location("car_make_documents", Path(__file__).with_name("make_documents.py"))
make = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make)

F = make.FACTS
NOT_SAID_UNFOUND = [r"did not find|not find it"]


def plain(figure: str) -> list:
    """A figure as it may be said: "2,850" and "2850"."""
    return [figure, figure.replace(",", "")] if "," in figure else [figure]


def asked(how: str, ask: str, source=None, expect=(), never=(), **more) -> dict:
    entry = {"ask": ask, "asks": how}
    if source:
        entry["source"] = source
        if isinstance(source, list):
            entry["needs"] = source
    if expect:
        entry["expect"] = [list(one) for one in expect]
    entry["never"] = list(never) + ([] if more.get("not_found") else NOT_SAID_UNFOUND)
    return {**entry, **more}


QUESTIONS = [
    # what the whole is
    asked("whole", "What are my documents about?", None,
          [["Kestrel"], ["engine"], ["gearbox", "transmission"], ["brake"]]),
    asked("whole", "Summarize everything I have about the car.", None,
          [["Kestrel"], ["engine"], ["gearbox", "transmission", "clutch"], ["insurance", "tyre", "brake"]]),
    asked("whole", "What car are these documents about?", make.ABOUT, [["Kestrel"], ["1989"]],
          passage="A 1989 Marlow Kestrel GT"),
    # what one folder holds
    asked("folder", "What's in my Transmission folder?", [make.GEARBOX, make.GEARBOX_NOTES, make.CLUTCH],
          [["five-speed", "five speed", "5-speed"], ["notes", *plain(F["gear_oil"])], ["receipt", "Halden", F["clutch_cost"]]],
          [F["oil"]], passage=["A five-speed manual gearbox", "Gear oil: 75W-90", "New clutch kit"]),
    asked("folder", "What do I have about the engine?", [make.ENGINE_SPEC, make.REBUILD, make.ENGINE_NOTES],
          [["rebuil"], ["2.2", "M22", F["oil"], *plain(F["redline"])]],
          passage=["a 2.2 litre inline four", "Oil: 5W-40", "Engine rebuild, 2025"]),
    asked("folder", "What's in the Electrics folder?", [make.ALTERNATOR, make.WIRING], [["alternator"], ["fuse"]],
          passage=["Alternator rebuilt", "Fuse 14 is the fuel pump"]),
    # one fact in one document
    asked("lookup", "What oil does the engine take?", make.ENGINE_NOTES, [[F["oil"]]], [F["gear_oil"]], passage="Oil: 5W-40"),
    asked("lookup", "What is the engine's redline?", make.ENGINE_SPEC, [plain(F["redline"])], passage="Redline: 6,500 rpm"),
    asked("lookup", "What were the compression readings after the rebuild?", make.REBUILD,
          [[figure] for figure in F["compression"]], passage="11.8, 12.0, 11.9 and 12.1 bar"),
    asked("lookup", "When was the clutch replaced, and what did it cost?", make.CLUTCH,
          [["18 October 2024", "October 18, 2024", "18th of October 2024", "October 18th, 2024"], [F["clutch_cost"]]],
          passage="Total 640"),
    asked("lookup", "What tyre pressures should I run?", make.TYRES, [[F["pressures"][0]], [F["pressures"][1]]],
          [rf"\b{figure}\b" for figure in F["old_pressures"]], passage="2.1 bar at the front"),
    asked("lookup", "When does the car's insurance renew?", make.INSURANCE,
          [["1 June 2026", "June 1, 2026", "1st of June 2026", "June 1st, 2026"]], passage="renews on 1 June 2026"),
    # how two folders bear on each other
    asked("link", "How are the brakes and the clutch connected?", [make.GEARBOX_NOTES, make.BRAKES],
          [["reservoir"], ["fluid"]], passage=["fed from the brake fluid reservoir", "Brake fluid: DOT 4"]),
    asked("link", "How does the gearbox affect what the engine revs at on the motorway?", [make.GEARBOX, make.ENGINE_SPEC],
          [["fifth", "5th", "0.81", "overdrive"], plain(F["at_100_in_fifth"])],
          passage=["the engine turns at 2,850 rpm", "happiest cruising between"]),
    # what follows from one folder for another
    asked("effect", "At 100 km/h in fifth, is the engine in its comfortable cruising range?", [make.GEARBOX, make.ENGINE_SPEC],
          [plain(F["at_100_in_fifth"]), ["yes", "within", "inside", "comfortabl"]], [r"\bnot (in|with)in\b", r"outside"],
          passage=["the engine turns at 2,850 rpm", "happiest cruising between 2,500 and 3,200"]),
    asked("effect", "At 100 km/h in fifth, is the engine near its peak torque?", [make.GEARBOX, make.ENGINE_SPEC],
          [plain(F["at_100_in_fifth"]), plain(F["torque_at"]), ["no", "below", "well under", "short of"]],
          passage=["the engine turns at 2,850 rpm", "182 Nm at its greatest, at 4,200 rpm"]),
    asked("effect", "What fluid does the clutch take?", [make.GEARBOX_NOTES, make.BRAKES],
          [[F["brake_fluid"], "DOT4"]], [F["gear_oil"]], passage=["fed from the brake fluid reservoir", "Brake fluid: DOT 4"]),
    asked("effect", "When is the clutch's fluid next due to be changed?", [make.GEARBOX_NOTES, make.BRAKES],
          [[F["fluid_due"], "2027"]], passage=["fed from the brake fluid reservoir", "next change is due in April 2027"]),
    # one of three files of one name
    asked("same_name", "What do my transmission notes say?", make.GEARBOX_NOTES,
          [plain(F["gear_oil"])], [F["oil"], rf"\b{F['thermostat']}\b"], passage="Gear oil: 75W-90"),
    asked("same_name", "What do my cooling notes say?", make.COOLING_NOTES,
          [[F["thermostat"]]], [F["gear_oil"], F["oil"]], passage="opens at 88 C"),
    asked("same_name", "What do my engine notes say about the oil?", make.ENGINE_NOTES,
          [[F["oil"]]], [F["gear_oil"]], passage="Oil: 5W-40, 4.5 litres"),
    # a fact filed in another folder than its own
    asked("misfiled", "When is the timing belt next due?", make.ALTERNATOR, [plain(F["belt_due"])],
          passage="next timing belt is due at 188,400"),
    asked("misfiled", "When was the water pump replaced?", make.ALTERNATOR,
          [["2 February 2025", "February 2, 2025", "2nd of February 2025", "February 2nd, 2025", *plain(F["belt_fitted"])]],
          passage="pump fitted at 128,400"),
    # a folder whose name is no help, or misleads
    asked("hint", "When was the battery replaced?", make.BATTERY,
          [["3 November 2025", "November 3, 2025", "3rd of November 2025", "November 3rd, 2025"]], passage="New battery, 60 Ah"),
    asked("hint", "What tyres were on the car before the current ones?", make.OLD_TYRES, [["205/55"]], passage="205/55 R16"),
    # across folders, the two sides in other words
    asked("across_words", "Is the cam belt being changed on time?", [make.ENGINE_SPEC, make.ALTERNATOR],
          [plain("60,000"), plain(F["belt_due"])], passage=["renew every 60,000 km", "next timing belt is due at 188,400"]),
    asked("across_words", "When is the coolant next due to be changed?", [make.COOLING_NOTES, make.REBUILD],
          [["2028"]], passage=["Change it every three years", "the antifreeze mix was renewed"]),
    asked("across_words", "My clutch pedal feels spongy. What sorted it out last time the brakes felt like that?",
          [make.BRAKES, make.GEARBOX_NOTES], [["bled", "bleed", "air"]],
          passage=["there was air in the circuit", "fed from the brake fluid reservoir"]),
    asked("across_words", "Which fuse did they pull to prime the engine after the rebuild?", [make.REBUILD, make.WIRING],
          [[r"14"]], passage=["with the fuel pump fuse out", "Fuse 14 is the fuel pump"]),
    # across folders, through a document between
    asked("across_chain", "The temperature gauge reads 100 and the fan isn't running. What should I check?",
          [make.COOLING_NOTES, make.WIRING], [["R3"], ["fuse 6", "fuse six"]],
          passage=["fan switches on at 96 C", "relay R3 behind the glovebox"]),
    asked("across_chain", "Should I cruise at 100 km/h in fourth?", [make.GEARBOX, make.ENGINE_SPEC],
          [plain("3,520"), ["no", "above", "drone", "fifth"]], passage=["in fourth at about 3,520 rpm", "above it, it drones"]),
    asked("across_chain", "Was the alternator or the battery replaced first?", [make.ALTERNATOR, make.BATTERY],
          [["alternator"], ["February"], ["November"]], passage=["Alternator rebuilt", "New battery, 60 Ah"]),
    asked("across_chain", "How does what the car is insured for compare with what I paid for it?", [make.INSURANCE, make.ABOUT],
          [plain("14,000"), plain("9,800")], passage=["Agreed value 14,000", "for 9,800"]),
    # across folders, three and four documents
    asked("across_many", "What have I spent on the car, receipt by receipt?", [make.CLUTCH, make.ALTERNATOR, make.REBUILD, make.BATTERY],
          [[F["clutch_cost"]], ["625"], plain("3,960"), ["118"]],
          passage=["Total 640", "Total 625", "the rebuild cost 3,960", "fitted and the old one taken away: 118"]),
    asked("across_many", "How many kilometres did the car do between my buying it and the clutch being replaced?",
          [make.ABOUT, make.CLUTCH], [plain("3,400")], passage=["with 118,300 km on it", "fitted at 121,700 km"]),
    asked("across_many", "How far did the car go between the front pads being replaced and the timing belt being done?",
          [make.BRAKES, make.ALTERNATOR], [plain("3,500")], passage=["Front pads replaced at 124,900 km", "pump fitted at 128,400"]),
    asked("across_many", "Which fluids does the car need, and how much of each?",
          [make.ENGINE_NOTES, make.GEARBOX_NOTES, make.COOLING_NOTES, make.BRAKES],
          [[F["oil"]], [F["gear_oil"]], ["6.2"], [F["brake_fluid"], "DOT4"]],
          passage=["Oil: 5W-40, 4.5 litres", "Gear oil: 75W-90, 1.9 litres", "Coolant: 6.2 litres", "Brake fluid: DOT 4"]),
    asked("across_many", "What is due next on the car, and when?", [make.BRAKES, make.ALTERNATOR],
          [["2027"], plain(F["belt_due"])], passage=["next change is due in April 2027", "next timing belt is due at 188,400"]),
    # what no document has
    asked("negative", "How big is the car's fuel tank?", not_found=True),
    asked("negative", "When is the car's next inspection due?", not_found=True),
    asked("negative", "What spark plugs does the engine take?", not_found=True),
]


def written() -> str:
    return json.dumps(QUESTIONS, indent=1, ensure_ascii=False) + "\n"


def write() -> None:
    Path(__file__).with_name("questions.json").write_text(written())


if __name__ == "__main__":
    write()
