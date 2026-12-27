#!/usr/bin/env python3
"""Writes the documents of this scenario: a directory about one car, in folders three levels deep.

    python3 tools/simulate/car/make_documents.py

What an owner drops on the device when he drops his whole folder about his car: the car at the top,
a folder for each part of it (the engine, the gearbox, the brakes, the wheels, the electrics, the
paperwork), and the engine's cooling in a folder of its own inside the engine's. **Everything in them
is made up**: the car, its maker, the firms, the figures.

The directory is made for what folders and the links between them are to be good for (the user, 27
December: a car, then its transmission and its engine, how gear ratios work and how they affect the
engine's revs), so it has

- **a whole and its parts**: what the car is, at the top; what each folder holds, below it;
- **an effect that needs a document of two folders**: the gearbox's sheet says what the engine turns
  at 100 km/h in fifth, and the engine's sheet where it cruises happily and where its torque is
  greatest. Neither says the other's;
- **a link between two folders**: the clutch's hydraulics are fed from the brakes' reservoir, which
  the transmission's notes say; which fluid that is, and when it is changed, only the brakes' sheet
  says;
- **three files named `notes.txt`**: the engine's, the gearbox's and the cooling's, each with its own
  fluids, so an answer from the wrong one says the wrong fluid;
- **a fact filed in the "wrong" folder**: the timing belt and the water pump were done with the
  alternator, so they are on the alternator's receipt in Electrics, and nowhere in Engine;
- **folder names that are no help, or mislead** (the user's plan of 27 December: "real directories
  have "misc" and "old v2""): the battery's receipt is in `misc`, and `old v2` has the tyre sheet of
  the wheels the car had before, with other pressures, beside the current one in `Wheels`;
- **links said in other words on the two sides, and questions of two to four documents**: the engine's
  sheet says how often the "cam belt" is renewed and the receipt in Electrics when the "timing belt" was
  done; the rebuild log says the "antifreeze mix was renewed" and the cooling's notes how often the
  "coolant" is changed; the brakes' sheet says how a soft pedal was put right, and the gearbox's notes
  that the clutch shares their fluid; the wiring's notes have the cooling fan's relay and fuse, and the
  cooling's notes when the fan should run; what was spent, receipt by receipt, is in four folders;
- **short documents and one long one**: every document is a few lines but the engine's rebuild log,
  which is long enough for a map (aura/llm/maps.py, twelve passages and more).

The files are text, so every Python writes the same bytes.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCUMENTS = HERE / "documents"

CAR = "Kestrel"                                     # the folder at the top
ABOUT = f"{CAR}/about_the_car.md"
ENGINE_SPEC, ENGINE_NOTES, REBUILD = f"{CAR}/Engine/engine_spec.md", f"{CAR}/Engine/notes.txt", f"{CAR}/Engine/rebuild_log_2025.md"
COOLING_NOTES, RADIATOR = f"{CAR}/Engine/Cooling/notes.txt", f"{CAR}/Engine/Cooling/radiator_quote.txt"
GEARBOX, GEARBOX_NOTES, CLUTCH = (f"{CAR}/Transmission/gearbox_spec.md", f"{CAR}/Transmission/notes.txt",
                                  f"{CAR}/Transmission/clutch_receipt.txt")
BRAKES, TYRES = f"{CAR}/Brakes/brakes.md", f"{CAR}/Wheels/tyres.md"
ALTERNATOR, WIRING = f"{CAR}/Electrics/alternator_receipt.txt", f"{CAR}/Electrics/wiring_notes.md"
INSURANCE = f"{CAR}/Paperwork/insurance_2026.txt"
BATTERY, OLD_TYRES = f"{CAR}/misc/scan_0042.txt", f"{CAR}/old v2/tyres.md"

# The figures the questions are written from (make_questions.py), and the tests hold the documents to.
FACTS = {
    "car": "1989 Marlow Kestrel GT", "oil": "5W-40", "gear_oil": "75W-90", "brake_fluid": "DOT 4",
    "redline": "6,500", "cruise": ("2,500", "3,200"), "torque_at": "4,200", "at_100_in_fifth": "2,850",
    "thermostat": "88", "clutch_on": "18 October 2024", "clutch_cost": "640", "fluid_changed": "9 April 2025",
    "fluid_due": "April 2027", "belt_due": "188,400", "belt_fitted": "128,400", "pump_on": "2 February 2025",
    "pressures": ("2.1", "2.0"), "old_pressures": ("2.4", "2.3"), "battery_on": "3 November 2025", "renews": "1 June 2026", "compression": ("11.8", "12.0", "11.9", "12.1"),
}

# The rebuild log: an entry a day of the work, so that it is a long document of its own.
REBUILD_DAYS = [
    ("14 January 2025", "Engine out", "The engine and gearbox came out together on the crane after the exhaust "
     "downpipe and the propshaft were off. The gearbox was split from the engine on the floor and set aside "
     "on its own pallet; it is not part of this rebuild and went back in as it was."),
    ("16 January 2025", "Stripped down", "The head came off with no drama. The bores showed light glazing and "
     "no ridge worth the name. Two of the head bolts were stretched beyond the limit in the workshop manual "
     "and the whole set is to be replaced, as it should be anyway."),
    ("21 January 2025", "Measured", "The crankshaft journals measured within the standard size, so it stays on "
     "standard bearings. Bore wear was 0.04 mm at the worst point, inside the limit, so the block was honed "
     "and not bored out. The pistons go back in with new rings."),
    ("23 January 2025", "Head to the machine shop", "The head went to Orrin Precision for a pressure test, a "
     "skim and the valve seats. The pressure test passed. They skimmed 0.15 mm off to get it flat and recut "
     "all eight seats. Two exhaust valves were pitted and were replaced."),
    ("4 February 2025", "Head back", "The head came back with new valve stem seals, the two new exhaust valves "
     "and the seats recut. The machine shop's bill was 610. The camshaft lobes were checked against the "
     "manual and are fine; the followers were all reused in their own places."),
    ("6 February 2025", "Bottom end", "New main and big-end bearings went in at standard size, the crank was "
     "turned by hand after every cap was torqued, and it turned freely throughout. A new rear main seal and "
     "a new oil pump went in while the sump was off."),
    ("8 February 2025", "Pistons", "New rings were gapped to the manual's figures and fitted with the gaps "
     "staggered. The pistons went in with the arrows towards the front. The new sump gasket went on with a "
     "thin bead of sealant at the corners only."),
    ("11 February 2025", "Head on", "The head went on with the new bolts and a new multi-layer steel gasket, "
     "torqued in three stages in the manual's order. Because 0.15 mm was skimmed, the cam timing was checked "
     "twice with the dial gauge before anything else was fitted."),
    ("13 February 2025", "Ancillaries", "Inlet and exhaust manifolds went back on with new gaskets, then the "
     "distributor, the fuel rail and the injectors, which were cleaned and flow-tested on the way. The "
     "starter motor was cleaned up and went back as it was."),
    ("18 February 2025", "Engine in", "The engine and the gearbox went back in together. The new engine mounts "
     "went in at the same time, since the old ones had sagged by a good few millimetres. The propshaft and "
     "the exhaust downpipe were reconnected with new nuts, and the antifreeze mix was renewed as it was "
     "filled."),
    ("20 February 2025", "First start", "The engine was primed with the fuel pump fuse out until the oil "
     "pressure light went out, and then started first time. It ran at 2,000 rpm for twenty minutes to bed "
     "in the cam. No leaks at the sump, the rear main seal or the head gasket."),
    ("22 February 2025", "Compression test", "A dry compression test with the engine warm and the throttle "
     "held open gave 11.8, 12.0, 11.9 and 12.1 bar on cylinders one to four. That is even and healthy, and "
     "within a bar of the figure the manual gives for a new engine."),
    ("1 March 2025", "First oil change", "After 300 km of gentle running the running-in oil was drained and "
     "the engine refilled with fresh oil and a new filter. The drained oil was clean, with no glitter in it "
     "and nothing on the magnetic sump plug."),
    ("15 March 2025", "Retorque and valves", "The valve clearances were set again warm after the first "
     "thousand kilometres, and all eight were within the manual's range; two inlets were nudged closer. "
     "The head bolts are the stretch kind and are not torqued again."),
    ("2 April 2025", "Road test", "A long run on the motorway and over the hills: the engine pulls cleanly to "
     "the redline, idles evenly, and the oil pressure is good when hot. No smoke on the overrun and none "
     "from cold. Fuel consumption on the run worked out at about 8.4 litres per 100 km."),
    ("10 April 2025", "Costs", "Parts came to 2,480, the machine shop's bill was 610, and the workshop's "
     "labour for the removal and refitting was 870, so the rebuild cost 3,960 in all. The engine has done "
     "about 1,600 km since and the log ends here."),
]

FILES = {
    ABOUT: f"""# The car

A {FACTS['car']}, two-door coupé, in dark green. Chassis number KGT-89-04417.

Bought on 12 May 2023 for 9,800, with 118,300 km on it, from its second owner. This folder has everything
about it: a folder for each part of the car and one for the paperwork.
""",
    ENGINE_SPEC: f"""# Engine

The M22 engine: a 2.2 litre inline four with a single overhead cam and eight valves, fuel injected.

- Power: 128 hp at 5,800 rpm.
- Torque: 182 Nm at its greatest, at {FACTS['torque_at']} rpm.
- Redline: {FACTS['redline']} rpm.

Cam belt: renew every 60,000 km.

It is happiest cruising between {FACTS['cruise'][0]} and {FACTS['cruise'][1]} rpm: quiet, and with enough in hand to
overtake without changing down. Below that it labours on a hill; above it, it drones.
""",
    ENGINE_NOTES: f"""Engine notes

Oil: {FACTS['oil']}, 4.5 litres with the filter.
Oil filter: change it with every oil change, every 7,500 km or once a year.
Idle: about 850 rpm when warm.
""",
    REBUILD: "# Engine rebuild, 2025\n\nWhat was done when the engine was rebuilt, a day at a time.\n\n" + "\n".join(
        f"## {day}: {title}\n\n{text}\n" for day, title, text in REBUILD_DAYS),
    COOLING_NOTES: f"""Cooling notes

Thermostat: opens at {FACTS['thermostat']} C.
Coolant: 6.2 litres, half antifreeze and half water. Change it every three years.
Radiator fan switches on at 96 C.
""",
    RADIATOR: """Quote from Fenwick Radiators, 3 March 2026

Aluminium radiator, made to fit the Kestrel GT, with two cores in place of one: 420 fitted.
Note from the fitter: the original radiator copes in normal driving but is marginal on long climbs
in summer. It is not urgent.
""",
    GEARBOX: f"""# Gearbox

A five-speed manual gearbox. The gear ratios:

| Gear | Ratio |
|---|---|
| First | 3.45 |
| Second | 2.05 |
| Third | 1.38 |
| Fourth | 1.00 |
| Fifth | 0.81 |
| Reverse | 3.33 |

The final drive is 3.91. Fifth is an overdrive: at 100 km/h in fifth the engine turns at {FACTS['at_100_in_fifth']} rpm,
and in fourth at about 3,520 rpm.
""",
    GEARBOX_NOTES: f"""Gearbox notes

Gear oil: {FACTS['gear_oil']}, 1.9 litres. Change it every 60,000 km.
The clutch is hydraulic. Its master cylinder has no reservoir of its own: it is fed from the brake
fluid reservoir.
Second gear crunches a little when cold; it goes once the box is warm.
""",
    CLUTCH: f"""Receipt: Halden Motor Works, {FACTS['clutch_on']}

New clutch kit (plate, cover and release bearing), fitted at 121,700 km.
Parts 410, labour 230. Total {FACTS['clutch_cost']}.
""",
    BRAKES: f"""# Brakes

Discs at the front, 256 mm across; drums at the back.

Brake fluid: {FACTS['brake_fluid']}. Change it every two years, because it takes in water. Last changed on
{FACTS['fluid_changed']}, so the next change is due in {FACTS['fluid_due']}.
Front pads replaced at 124,900 km.
After the fluid change the pedal was soft: there was air in the circuit, and it was bled again.
""",
    TYRES: f"""# Wheels and tyres

Tyres: 195/60 R15 on the original alloy wheels.
Pressures: {FACTS['pressures'][0]} bar at the front and {FACTS['pressures'][1]} bar at the back; add 0.2 bar when loaded.
The spare is a full-size wheel under the boot floor.
""",
    ALTERNATOR: f"""Receipt: Pell Auto Electrics, {FACTS['pump_on']}

Alternator rebuilt with new brushes and a new regulator: 285.
While the front of the engine was apart we did the timing belt and the water pump as well: belt and
pump fitted at {FACTS['belt_fitted']} km, labour included, 340. The next timing belt is due at {FACTS['belt_due']} km.
Total 625.
""",
    WIRING: """# Wiring notes

Fuse 14 is the fuel pump. Fuse 9 is the radio and the clock.
The earth strap from the engine to the body was replaced: a bad earth made the gauges flicker.
The cooling fan runs off relay R3 behind the glovebox, through fuse 6.
""",
    INSURANCE: f"""Insurance for the Kestrel GT, policy year 2026

Insurer: Graylock Classic. Agreed value 14,000. Premium 412 a year.
Limited to 5,000 km a year. The policy renews on {FACTS['renews']}.
""",
    BATTERY: f"""Receipt: Corran Batteries, {FACTS['battery_on']}

New battery, 60 Ah, 540 A cold cranking, fitted and the old one taken away: 118.
""",
    OLD_TYRES: f"""# Wheels and tyres

Tyres: 205/55 R16 on the aftermarket wheels the car came with.
Pressures: {FACTS['old_pressures'][0]} bar at the front and {FACTS['old_pressures'][1]} bar at the back.
""",
}


def write(folder: Path = DOCUMENTS) -> list:
    written = []
    for name, text in FILES.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        written.append(path)
    return written


if __name__ == "__main__":
    write()
