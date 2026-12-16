#!/usr/bin/env python3
"""Writes the document of this scenario: documents/messages.html.

    .venv-sim/bin/python tools/simulate/chat/make_documents.py

A conversation of sixteen months as a messenger exports it, one web page: two people who bought an old
wooden boat together write to each other about it, a few lines a day, about 1,400 messages. It is built
as the export the Orin NX was sent on 15 December is built (the elements and their classes, read off
the board with every word struck), and **everything in it is made up**: the people, the boat, the
harbour, the sums.

What a question about the whole of it has to get right is counted here from what is written (COUNTED,
below the script), and what a question about one thing has to find is said once, in THREADS: what the
boat cost, what the berth costs, the day it was launched.

Nothing here is drawn by Python's `random`: the same file is written by every Python.
"""

import datetime
import html
from pathlib import Path

DOCUMENTS = Path(__file__).resolve().parent / "documents"
ME, FRIEND = "Mara Lind", "Tobias Renner"       # the user, whose export it is, and whom she writes with
FIRST, LAST = datetime.date(2025, 6, 14), datetime.date(2026, 9, 27)

# How many messages a month has, about: much while the boat is made ready and sailed, little in winter.
A_MONTH = {(2025, 6): 70, (2025, 7): 110, (2025, 8): 120, (2025, 9): 100, (2025, 10): 95, (2025, 11): 50,
           (2025, 12): 40, (2026, 1): 45, (2026, 2): 60, (2026, 3): 95, (2026, 4): 120, (2026, 5): 130,
           (2026, 6): 110, (2026, 7): 115, (2026, 8): 90, (2026, 9): 60}

# What is said once, on its day: (day, hour, minute, [(who, words), ...]). "M" is she, "T" is he.
# "@photo" and the like are a message with no words; "@forward Name|words" is one passed on.
THREADS = [
    ("2025-06-14", 18, 2, [
        ("T", "It's ours. Signed and paid: 6,400 for Petrel, trailer and all."),
        ("T", "3,200 each, as we said. I paid the whole of it today, send me your half when you can."),
        ("M", "I can't believe we own a boat."),
        ("M", "Transferring my 3,200 tonight."),
        ("T", "@photo"),
        ("T", "Built in 1968 in Marstal, the papers say. Larch on oak."),
        ("M", "She looks smaller in the picture than she felt this morning.")]),
    ("2025-07-03", 9, 40, [
        ("M", "I spoke to the harbour office in Kessel. We get berth C17, on the inner pier."),
        ("M", "The mooring fee is 310 a quarter, due on the first of January, April, July and October."),
        ("T", "That's less than I feared. Does that include water and power?"),
        ("M", "Water yes. Power is on a meter, about 12 a month they say.")]),
    ("2025-09-12", 16, 15, [
        ("T", "The surveyor was here, Ingrid Solvang. Two hours with a hammer and a spike."),
        ("T", "Bad news first: rot in the third plank from the keel on the port side, about a metre of it."),
        ("T", "Good news: the keel bolts are sound and the mast step is dry."),
        ("M", "What does the plank cost us?"),
        ("T", "She knows a boatbuilder who would scarf in a new piece for 780, wood included."),
        ("M", "Then we do that over the winter. Better than finding it in a blow.")]),
    ("2025-10-18", 8, 5, [
        ("M", "Crane is booked for ten. I'm bringing the slings and coffee."),
        ("T", "On my way. Mast is already down, I did it last night."),
        ("M", "@video"),
        ("M", "Out and on the trailer without a scratch."),
        ("T", "Winter storage at Brandt's yard is 95 a month, under a roof. I signed until the end of April.")]),
    ("2026-01-22", 20, 30, [
        ("M", "I ordered the new mainsail from Halvorsen Sails. It costs 1,240, cut for the old boom."),
        ("M", "Delivery in six weeks, so the first week of March."),
        ("T", "Cream or white?"),
        ("M", "Cream. White would look wrong on her."),
        ("T", "@forward Halvorsen Sails|Order 5518 confirmed: mainsail, 14.5 square metres, two reefs, cream.")]),
    ("2026-03-07", 11, 45, [
        ("T", "The outboard runs. I rebuilt the carburettor, new needle and new gaskets."),
        ("T", "It's the old six horsepower two stroke, it just needed to be clean."),
        ("M", "You are a wizard. I had already priced a new one at 1,900."),
        ("T", "Keep the 1,900. It started on the second pull.")]),
    ("2026-05-09", 7, 50, [
        ("M", "Launch day!"),
        ("T", "High water is at 11:20. Crane at half past ten."),
        ("M", "@photo"),
        ("M", "She floats. A cupful in the bilge after an hour, no more."),
        ("T", "The new plank is tight. Best 780 we ever spent."),
        ("M", "Mast goes up tomorrow at nine.")]),
    ("2026-07-11", 6, 30, [
        ("T", "Skarn Island, three days. Are you packed?"),
        ("M", "Since Thursday. Wind is westerly, four, easing tomorrow."),
        ("T", "Leaving the berth at eight then.")]),
    ("2026-07-13", 21, 10, [
        ("M", "Home. I still feel the boat moving."),
        ("T", "Twenty-six miles each way and one dragged anchor. I'd call that a success."),
        ("M", "The anchor dragged at two in the night because we had too little chain out, admit it."),
        ("T", "I admit it. Thirty metres next time, not fifteen."),
        ("M", "@photo")]),
    ("2026-08-19", 12, 20, [
        ("M", "The insurance is renewed with Nordkap Marine: 285 for the year, third party and hull."),
        ("T", "Same as last year?"),
        ("M", "Fifteen more. They wanted the surveyor's report again and I sent it.")]),
    ("2026-09-20", 19, 5, [
        ("T", "Lotte started school on Monday. She told the teacher she has a boat."),
        ("M", "She does have a boat. Half of one."),
        ("T", "Haul-out this year: I'd say Saturday the 17th of October."),
        ("M", "The 17th works. I'll book the crane.")]),
]

# What they write on any day: a few lines back and forth, "A" who begins and "B" the other. The words
# in braces are filled from WORDS. `when`: "afloat" (May to October), "ashore" (November to April) or
# None for any month.
EXCHANGES = [
    ("afloat", [("A", "Are you at the boat {day}?"), ("B", "From {time} on. Bring the {tool} if you have it."), ("A", "Will do.")]),
    ("afloat", [("A", "Wind for {day}: {wind}."), ("B", "Then we reef before we leave the berth."), ("A", "Agreed."), ("A", "I'll be there at {time}.")]),
    ("afloat", [("A", "The {part} is leaking again."), ("B", "How much?"), ("A", "A few drops an hour. I put a cloth under it."), ("B", "I'll bring sealant {day}.")]),
    ("afloat", [("A", "@photo"), ("A", "Sunset from the berth tonight."), ("B", "And I'm stuck at work. Unfair.")]),
    ("afloat", [("A", "Who has the key to the hatch?"), ("B", "It's in the tin under the {part}, as always."), ("A", "Found it.")]),
    ("afloat", [("A", "We're low on fuel. I'll fill the can {day}."), ("B", "Two stroke mix, one to fifty."), ("A", "I know, I know.")]),
    ("afloat", [("A", "Did you close the seacock?"), ("B", "Yes."), ("B", "I think."), ("A", "I'll check on my way home."), ("A", "It was closed.")]),
    ("afloat", [("A", "The neighbour on the next berth says our fenders are too high."), ("B", "He says that every week."), ("A", "This week he is right. I lowered them.")]),
    ("afloat", [("A", "Out for two hours this evening, alone. {wind}."), ("B", "How did she go?"), ("A", "Like on rails. The new sail is a different boat."), ("B", "Jealous.")]),
    ("afloat", [("A", "There's weed on the hull already."), ("B", "We scrub it {day}, at low water."), ("A", "I'll bring the long brush.")]),
    ("afloat", [("A", "The {part} needs a new shackle. The old one is worn half through."), ("B", "{shop} has them. I'll go {day}."), ("A", "Get two.")]),
    ("afloat", [("A", "Can you look after the lines if it blows {day}? I'm away."), ("B", "Of course. I'll double the springs."), ("A", "Thank you.")]),
    ("afloat", [("A", "Bilge was dry today."), ("B", "Third week in a row. The plank holds."), ("A", "Touch wood.")]),
    ("afloat", [("A", "I left my jacket on board."), ("B", "The blue one? It's hanging in the forepeak."), ("A", "Leave it there, I'll need it {day}.")]),
    ("afloat", [("A", "@video"), ("B", "Is that us doing six knots?"), ("A", "Six and a half on the log."), ("B", "With that hull. Never.")]),
    ("afloat", [("A", "Harbour office says the crane is out of service. It should run again {day}."), ("B", "We don't need it before autumn."), ("A", "Just so you know.")]),
    ("afloat", [("A", "Shall we take your sister out {day}?"), ("B", "If the wind stays under four. She gets seasick."), ("A", "Then we stay inside the island.")]),
    ("afloat", [("A", "The {part} squeaks."), ("B", "Everything squeaks. She is fifty-eight years old."), ("A", "A drop of oil then.")]),
    ("ashore", [("A", "I'm at the yard {day} to sand. Coming?"), ("B", "After {time}. I'll bring the {tool}."), ("A", "And the dust masks, mine are finished.")]),
    ("ashore", [("A", "Two coats of varnish on the {part} now."), ("B", "How many does it want?"), ("A", "Six, the tin says. Eight, the old man at the yard says."), ("B", "Eight then.")]),
    ("ashore", [("A", "It's four degrees in the shed. The paint won't dry."), ("B", "Then we wait for a warmer week."), ("A", "I'll do the {part} at home meanwhile.")]),
    ("ashore", [("A", "{shop} has antifouling at a discount, but the offer ends {day}."), ("B", "How much do we need?"), ("A", "Two and a half litres for two coats."), ("B", "Buy three.")]),
    ("ashore", [("A", "I took the {part} home to work on it."), ("B", "Does it fit in your car?"), ("A", "Barely."), ("A", "@photo")]),
    ("ashore", [("A", "The tarpaulin came loose in the storm."), ("B", "Any water inside?"), ("A", "A puddle in the cockpit. I bailed it and tied it down again."), ("B", "Thanks for going out there.")]),
    ("ashore", [("A", "What do we do about the {part}? Repair or replace?"), ("B", "Repair. It's original."), ("A", "It's original and it's cracked."), ("B", "Repair, and keep the old one as a pattern if it fails.")]),
    ("ashore", [("A", "I miss the boat."), ("B", "It's {wind} out there. You don't."), ("A", "I do a little.")]),
    ("ashore", [("A", "The yard wants the trailer moved two metres {day}."), ("B", "I can be there at {time}."), ("A", "I'll help push.")]),
    ("ashore", [("A", "Sanded the whole port side today."), ("B", "My arms hurt just reading that."), ("A", "Starboard is yours.")]),
    ("ashore", [("A", "Found the old logbook under the bunk. Entries from 1974."), ("B", "Read me one."), ("A", "\"Wind NW 5, crew wet, cook mutinous.\""), ("B", "Nothing has changed.")]),
    ("ashore", [("A", "@photo"), ("A", "Primer is on."), ("B", "She looks like a different boat in grey.")]),
    (None, [("A", "I paid {shop}: {sum}. Your half is in the sheet."), ("B", "Sent."), ("A", "Got it, thanks.")]),
    (None, [("A", "Do we still have the {tool}?"), ("B", "In my garage, behind the bikes."), ("A", "Can you bring it {day}?"), ("B", "Yes.")]),
    (None, [("A", "I updated the list of jobs."), ("B", "How long is it?"), ("A", "Don't ask."), ("B", "That long.")]),
    (None, [("A", "{shop} can't get the {part}. They will ask again {day}."), ("B", "Then we order it somewhere else."), ("A", "Nobody else has it at all."), ("B", "Then we wait.")]),
    (None, [("A", "Coffee at the harbour {day}?"), ("B", "{time}?"), ("A", "Perfect.")]),
    (None, [("A", "I read that the {part} should be checked every two years."), ("B", "When was ours last checked?"), ("A", "1998, by the look of it."), ("B", "Put it on the list.")]),
    (None, [("A", "The bill from {shop} came: {sum}."), ("B", "For what?"), ("A", "The {part}, and the hour it took him."), ("B", "Fair enough.")]),
    (None, [("A", "Can I borrow the trailer {day}? My brother is moving."), ("B", "It's half yours. Check the tyres first."), ("A", "Will do.")]),
    (None, [("A", "@link How to bed deck fittings on a wooden boat|https://example.org/bedding-deck-fittings"), ("B", "Useful. That's exactly our {part}."), ("A", "Thought so.")]),
    (None, [("A", "Running late, there {time}."), ("B", "No hurry. I've started without you.")]),
    (None, [("A", "Did you see the forecast for {day}?"), ("B", "{wind}."), ("A", "So no."), ("B", "So no.")]),
    (None, [("A", "I dreamed the mast fell down."), ("B", "It's lying on trestles. It can't fall any further.")]),
    (None, [("A", "@voice"), ("B", "I can't listen now. What was it about?"), ("A", "Only that the {part} is done.")]),
    (None, [("A", "Thanks for today. Good day's work."), ("B", "It was. Same again next week?"), ("A", "Same again.")]),
    (None, [("A", "Where did you put the {tool}?"), ("B", "Port locker, under the lifejackets."), ("A", "Why there?"), ("B", "It was raining.")]),
    (None, [("A", "@sticker"), ("B", "That bad?"), ("A", "I dropped the {tool} in the water."), ("B", "Again.")]),
]

WORDS = {
    "day": ["on Saturday", "on Sunday", "tomorrow", "on Wednesday evening", "on Friday", "at the weekend", "on Monday",
            "on Thursday", "next week", "on Tuesday"],
    "time": ["nine", "half past ten", "noon", "two", "four", "five thirty", "six", "seven in the evening"],
    "tool": ["cordless drill", "heat gun", "orbital sander", "caulking iron", "big clamp", "torque wrench", "multimeter",
             "bosun's chair", "rivet gun", "block plane"],
    "part": ["forehatch", "tiller", "bilge pump", "mainsheet block", "stern gland", "cockpit locker", "bow roller",
             "rudder", "gooseneck", "port window", "anchor winch", "cabin table", "toe rail", "spreader", "compass light"],
    "shop": ["the chandlery", "Brandt's yard", "the sailmaker", "the hardware store in Kessel", "the rigger",
             "the timber merchant", "the engine man"],
    "wind": ["southwest five, gusting seven", "northerly three", "easterly four and rain", "flat calm",
             "west six and a short sea", "southerly two, sunny", "northwest five, cold"],
    "sum": ["18.50", "42", "67.80", "112", "9.90", "236", "54.20", "31", "88.40", "149"],
}


class _Drawn:
    """Numbers in an order that is the same on every Python and looks like none."""

    def __init__(self, seed: int):
        self._state = seed

    def below(self, limit: int) -> int:
        self._state = (self._state * 6364136223846793005 + 1442695040888963407) % 2 ** 64
        return (self._state >> 33) % limit

    def of(self, several):
        return several[self.below(len(several))]


def messages() -> list:
    """Every message, in order: (when, who, words). `words` begins with "@" for one that has none."""
    drawn, written = _Drawn(1968), []
    for day, hour, minute, lines in THREADS:
        at = datetime.datetime.combine(datetime.date.fromisoformat(day), datetime.time(hour, minute, drawn.below(60)))
        for who, words in lines:
            written.append((at, ME if who == "M" else FRIEND, words))
            at += datetime.timedelta(seconds=40 + drawn.below(200))
    taken = {day for day, *_rest in THREADS}
    for (year, month), about in A_MONTH.items():
        days = [datetime.date(year, month, day) for day in range(1, 32)
                if _is_a_day(year, month, day) and FIRST < datetime.date(year, month, day) <= LAST]
        afloat = 5 <= month <= 10
        of_month = sum(1 for at, _who, _words in written if (at.year, at.month) == (year, month))
        while of_month < about:
            day = drawn.of(days)
            when, lines = drawn.of(EXCHANGES)
            if when not in (None, "afloat" if afloat else "ashore") or day.isoformat() in taken:
                continue
            first = drawn.of((ME, FRIEND))
            fill = {name: drawn.of(several) for name, several in WORDS.items()}
            at = datetime.datetime.combine(day, datetime.time(7 + drawn.below(15), drawn.below(60), drawn.below(60)))
            for who, words in lines:
                speaker = first if who == "A" else (FRIEND if first == ME else ME)
                words = words.format(**fill)
                written.append((at, speaker, words[:1].upper() + words[1:]))
                at += datetime.timedelta(seconds=25 + drawn.below(400))
            of_month += len(lines)
    return sorted(written, key=lambda message: message[0])      # (sorted() keeps what was written at one moment in its order)


def _is_a_day(year: int, month: int, day: int) -> bool:
    try:
        datetime.date(year, month, day)
    except ValueError:
        return False
    return True


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_NO_WORDS = {
    "@photo": '<div class="media_wrap clearfix">\n<a class="photo_wrap clearfix pull_left" href="photos/photo_{n}.jpg">\n'
              '<img class="photo" src="photos/photo_{n}_thumb.jpg" style="width: 260px; height: 195px"/>\n</a>\n</div>',
    "@video": '<div class="media_wrap clearfix">\n<a class="video_file_wrap clearfix pull_left" href="video_files/video_{n}.mp4">\n'
              '<div class="video_play_bg">\n<div class="video_play">\n</div>\n</div>\n<div class="video_duration details">\n00:{n:02d}\n'
              '</div>\n<img class="video_file" src="video_files/video_{n}_thumb.jpg" style="width: 260px; height: 146px"/>\n</a>\n</div>',
    "@sticker": '<div class="media_wrap clearfix">\n<a class="sticker_wrap clearfix pull_left" href="stickers/sticker_{n}.webp">\n'
                '<img class="sticker" src="stickers/sticker_{n}_thumb.webp" style="width: 128px; height: 128px"/>\n</a>\n</div>',
    "@voice": '<div class="media_wrap clearfix">\n<a class="media clearfix pull_left block_link media_voice_message" '
              'href="voice_messages/audio_{n}.ogg">\n<div class="fill pull_left">\n</div>\n<div class="body">\n'
              '<div class="title bold">\nVoice message\n</div>\n<div class="status details">\n00:{n:02d}\n</div>\n</div>\n</a>\n</div>',
}


def page() -> str:
    """The conversation as the messenger's export writes it."""
    drawn = _Drawn(17)
    lines = ['<!DOCTYPE html>', '<html>', '<head>', '<meta charset="utf-8">', '<title>Exported Data</title>',
             '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
             '<link href="css/style.css" rel="stylesheet">', '<script src="js/script.js" type="text/javascript"></script>',
             '</head>', '<body onload="CheckLocation();">', '<div class="page_wrap">', '<div class="page_header chat_header">',
             '<div class="content bubble">', '<img class="userpic" style="width: 25px; height: 25px" src="photos/avatar.jpg"/>',
             '<div class="body">', f'<div class="name bold">{html.escape(FRIEND)}</div>', '</div>', '</div>', '</div>',
             '<div class="page_body chat_page">', '<div class="history">']
    before = None           # (who, when) of the message before
    for number, (at, who, words) in enumerate(messages(), 1):
        if before is None or before[1].date() != at.date():
            lines += ['<div class="message service">', f'<div class="body details">{at.day} {_MONTHS[at.month - 1]} {at.year}</div>',
                      '</div>']
            before = None
        joined = before is not None and before[0] == who and (at - before[1]).total_seconds() < 600
        lines.append(f'<div class="message default clearfix{" joined" if joined else ""}" id="message{4000 + number}">')
        if not joined:
            lines += ['<div class="pull_left userpic_wrap">',
                      f'<img class="userpic" style="width: 42px; height: 42px" src="photos/author_{1 if who == ME else 2}.jpg"/>',
                      '</div>']
        lines += ['<div class="body">',
                  f'<div class="pull_right date details" title="{at.day} {_MONTHS[at.month - 1]} {at.year}, {at:%H:%M:%S}">{at:%H:%M}</div>']
        if not joined:
            lines.append(f'<div class="from_name">{html.escape(who)}</div>')
        if before is not None and before[0] != who and drawn.below(6) == 0 and not words.startswith("@forward"):
            lines.append(f'<div class="reply_to details">In reply to <a href="#go_to_message{4000 + number - 1}" '
                         f'onclick="return GoToMessage({4000 + number - 1})">this message</a></div>')
        if words.startswith("@forward "):
            of_whom, _bar, passed_on = words[len("@forward "):].partition("|")
            lines += [f'<div class="forwarded_from details">Forwarded from {html.escape(of_whom)}</div>',
                      f'<div class="text">{html.escape(passed_on)}</div>']
        elif words.startswith("@link "):
            title, _bar, address = words[len("@link "):].partition("|")
            lines += [f'<div class="text"><a href="{html.escape(address)}">{html.escape(address)}</a></div>',
                      '<div class="media_wrap clearfix">', '<div class="webpage_site">example.org</div>',
                      f'<div class="webpage_title bold">{html.escape(title)}</div>',
                      '<div class="webpage_description">Step by step, with pictures.</div>', '</div>']
        elif words in _NO_WORDS:
            lines.append(_NO_WORDS[words].format(n=number % 60))
        else:
            lines.append(f'<div class="text">{html.escape(words)}</div>')
        lines += ['</div>', '</div>']
        before = (who, at)
    lines += ['</div>', '</div>', '</div>', '</body>', '</html>']
    return "\n".join(lines) + "\n"


def counted() -> dict:
    """What a question about the whole has to get right, counted from what is written above."""
    written = messages()
    months: dict = {}
    for at, _who, _words in written:
        months[f"{at.year}-{at.month:02d}"] = months.get(f"{at.year}-{at.month:02d}", 0) + 1
    return {"messages": len(written),
            "by": {who: sum(1 for _at, writer, _words in written if writer == who) for who in (ME, FRIEND)},
            "first": written[0][0].date().isoformat(), "last": written[-1][0].date().isoformat(), "months": months}


def write(path: Path = DOCUMENTS / "messages.html") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page(), encoding="utf-8")
    return path


if __name__ == "__main__":
    print(f"{write()}: {counted()}")
