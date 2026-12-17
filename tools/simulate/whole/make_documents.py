#!/usr/bin/env python3
"""Writes the documents of this scenario: documents/messages.html, minutes_2025.md and Order_Summary_Updated.xlsx.

    .venv-sim/bin/python tools/simulate/whole/make_documents.py

Three documents that are each about several things, for questions that ask what a document is as a
whole. **Everything in them is made up**: the people, the places, the sums.

- `messages.html`: fourteen months of a sister and a brother writing to each other, as a messenger
  exports them (the page is written by the `chat` scenario's script, whose build it has). **Every two
  or three months they write about something else** (MATTERS): his new job and his move, the dog she
  takes from a shelter, his knee operation, her evening course and its exam, their father's retirement
  party, the van she sells. The `chat` scenario's conversation is about one boat from its first day to
  its last, and a handful of its pieces say what it is about; a handful of this one's say what one of
  its six matters is about.
- `minutes_2025.md`: the minutes of an allotment society's committee, twelve meetings, each with a
  matter of its own (MEETINGS) between what comes round every month.
- `Order_Summary_Updated.xlsx`: the workbook of the `expenses` scenario, three sheets (March, April,
  May-June), a copy of that scenario's file.

Nothing here is drawn by Python's `random`: the same files are written by every Python.
"""

import datetime
import importlib.util
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCUMENTS = HERE / "documents"


def _script(scenario: str):
    """The make_documents.py of another scenario, as a module of its own."""
    spec = importlib.util.spec_from_file_location(f"{scenario}_make_documents", HERE.parent / scenario / "make_documents.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


chat, expenses = _script("chat"), _script("expenses")
WORKBOOK = "Order_Summary_Updated.xlsx"

ME, FRIEND = "Elin Varga", "Jonas Pike"         # the user, whose export it is, and her brother
# How many messages a month has, about.
A_MONTH = 62

# What they write about, one matter after another: its months; what is said once, on its day
# ((day, hour, minute, [(who, words), ...]), "E" is she and "J" is he); and what they write on other
# days of those months, a few lines back and forth, each from one day to another (None: from the
# first of those months, to the last), with who begins ("A"; None: either) and the other ("B").
MATTERS = [
    {"matter": "his new job in another town, and his move there",
     "months": [(2025, 8), (2025, 9), (2025, 10)],
     "threads": [
         ("2025-08-11", 12, 40, [
             ("J", "I got it. Harlow and Finch offered me the job this morning."),
             ("J", "Senior surveyor, starting on 6 October."),
             ("E", "That's wonderful! Where is it again?"),
             ("J", "Aldermoor. Two hundred kilometres north, so I have to move."),
             ("E", "Mum will cry. I'm happy for you.")]),
         ("2025-09-03", 18, 5, [
             ("J", "Signed the lease for a flat in Aldermoor: 14 Tanner Row, second floor."),
             ("J", "The rent is 870 a month, and the deposit is two months of it."),
             ("E", "Is there room for a guest?"),
             ("J", "A sofa bed with your name on it.")]),
         ("2025-09-20", 9, 15, [
             ("E", "I booked the hire van for your move: Saturday 27 September, 95 for the day."),
             ("J", "You are a saint. I'll pay for the fuel.")]),
         ("2025-09-27", 21, 30, [
             ("J", "Everything is in. Four hours of driving and one broken lamp."),
             ("E", "Only one lamp. I call that a success."),
             ("J", "@photo")]),
         ("2025-10-06", 17, 50, [
             ("J", "First day done. They gave me a desk by the window and a site visit on Thursday."),
             ("E", "Proud of you.")])],
     "exchanges": [
         (None, "2025-08-10", "E", [("A", "Any news from the interview?"), ("B", "They said by the end of next week."), ("A", "Fingers crossed.")]),
         (None, "2025-08-10", "J", [("A", "I keep rewriting my notice in my head."), ("B", "Wait until you have the offer."), ("A", "I know. I know.")]),
         ("2025-08-12", "2025-09-26", "E", [("A", "How is the packing going?"), ("B", "{count} boxes so far. Mostly books."), ("A", "You own too many books.")]),
         ("2025-08-12", "2025-09-26", "J", [("A", "Do you want my old {thing}? It won't fit in the new flat."), ("B", "Yes please. I'll collect it {day}."), ("A", "It's yours.")]),
         ("2025-08-12", "2025-09-02", "J", [("A", "Saw two flats in Aldermoor today. One was above a chip shop."), ("B", "And the other?"), ("A", "Had no windows to speak of."), ("B", "Keep looking.")]),
         ("2025-09-28", None, "J", [("A", "The landlord in Aldermoor wants the meter readings."), ("B", "Did you take a photo when you got the keys?"), ("A", "I did. Sending them now.")]),
         ("2025-10-07", None, "E", [("A", "What is the new team like?"), ("B", "Quiet. Friendly. They bring cake on Fridays."), ("A", "Then you'll fit in.")]),
         ("2025-09-28", None, "J", [("A", "The internet gets connected {day}."), ("B", "Until then you're living in the dark ages."), ("A", "I have a radio.")]),
         ("2025-09-28", None, "E", [("A", "I miss having you ten minutes away."), ("B", "It's two hours by train. Come {day}."), ("A", "I might.")]),
         ("2025-10-07", None, "J", [("A", "Site visit {day}. I need new boots."), ("B", "Steel toecaps?"), ("A", "Steel toecaps and a hard hat with my name on it.")])]},
    {"matter": "the dog she takes from a shelter",
     "months": [(2025, 11), (2025, 12)],
     "threads": [
         ("2025-11-08", 15, 20, [
             ("E", "I went to the Brackenfield shelter today. There's a three-year-old lurcher called Biscuit."),
             ("E", "@photo"),
             ("J", "Those ears!"),
             ("E", "The home check is on 15 November. If that goes well she's mine.")]),
         ("2025-11-22", 19, 10, [
             ("E", "Biscuit came home today. The adoption fee was 180, vaccinations included."),
             ("J", "How is she?"),
             ("E", "Hiding under the table. The shelter says to give her two weeks.")]),
         ("2025-12-13", 11, 35, [
             ("E", "First visit to the vet, Dr. Halloran. Biscuit weighs 23 kilos and needs a dental clean in the new year: 240."),
             ("J", "Dog ownership: the first invoice.")])],
     "exchanges": [
         (None, "2025-11-07", "E", [("A", "The flat is too quiet since you moved."), ("B", "Get a dog."), ("A", "Don't tempt me.")]),
         (None, "2025-11-21", "E", [("A", "I keep looking at the shelter's page."), ("B", "And?"), ("A", "And I've bought a lead. Just in case.")]),
         ("2025-11-23", None, "E", [("A", "Biscuit ate {eaten} today."), ("B", "All of it?"), ("A", "All of it."), ("B", "Call the vet if she looks off.")]),
         ("2025-11-23", None, "E", [("A", "We walked {km} kilometres this morning."), ("B", "Who is more tired?"), ("A", "Me. Always me.")]),
         ("2025-11-23", None, "E", [("A", "@photo"), ("A", "She found the sofa."), ("B", "That's her sofa now.")]),
         ("2025-11-23", None, "E", [("A", "Dog class starts {day}."), ("B", "She's three. What is there left to learn?"), ("A", "Manners, the leaflet says.")]),
         ("2025-11-23", None, "E", [("A", "She barked at the postman again."), ("B", "She's defending the house."), ("A", "From parcels.")]),
         ("2025-11-23", None, "E", [("A", "Can somebody take Biscuit {day}? I have a late shift."), ("B", "From Aldermoor? Ask Mum."), ("A", "Mum says yes.")])]},
    {"matter": "his knee operation",
     "months": [(2026, 1), (2026, 2)],
     "threads": [
         ("2026-01-09", 16, 45, [
             ("J", "The consultant confirmed it: a torn meniscus in the left knee. The operation is on 4 February at St. Aldhelm's."),
             ("E", "Do you need me there?"),
             ("J", "For the first two days, if you can."),
             ("E", "I'll take the Wednesday and the Thursday off.")]),
         ("2026-02-04", 14, 25, [
             ("J", "Awake. Dr. Osei says it went cleanly: forty minutes, keyhole."),
             ("J", "Crutches for two weeks and physiotherapy for six."),
             ("E", "I'm in the waiting room with your bag.")]),
         ("2026-02-25", 10, 10, [
             ("J", "The physiotherapist says I can drive again from next week."),
             ("J", "Twelve sessions in all, 45 each. The insurance pays for ten."),
             ("E", "And the other two?"),
             ("J", "My wallet.")])],
     "exchanges": [
         (None, "2026-02-03", "J", [("A", "The knee gave way on the stairs again."), ("B", "That's the third time this month."), ("A", "I know. I'm counting too.")]),
         (None, "2026-01-08", "E", [("A", "Did the hospital send the date?"), ("B", "Not yet. The scan results first, they say."), ("A", "Chase them {day}.")]),
         ("2026-01-10", "2026-02-03", "E", [("A", "Have you told work about the operation?"), ("B", "They're fine with it. Desk work for a month after."), ("A", "Good.")]),
         ("2026-02-05", None, "E", [("A", "How is the knee today?"), ("B", "Stiff in the morning, better by noon."), ("A", "Did you do the exercises?"), ("B", "Twice.")]),
         ("2026-02-05", "2026-02-20", "E", [("A", "Do you need anything from the shops?"), ("B", "{food}. And something to read."), ("A", "On my way {day}.")]),
         ("2026-02-10", None, "J", [("A", "I walked to the corner without the crutches."), ("B", "And back?"), ("A", "And back, slowly.")]),
         ("2026-02-19", None, "J", [("A", "The stairs at work are the enemy."), ("B", "Can't you use the lift?"), ("A", "It has been broken since last month.")]),
         ("2026-02-05", None, "J", [("A", "Ice or heat?"), ("B", "Ice, the leaflet says. Twenty minutes."), ("A", "I've been doing heat."), ("B", "Jonas.")]),
         ("2026-02-05", None, "J", [("A", "The swelling is down."), ("B", "Good. Keep it up on a cushion all the same."), ("A", "Yes, nurse.")])]},
    {"matter": "her evening course in bookkeeping, and its exam",
     "months": [(2026, 3), (2026, 4)],
     "threads": [
         ("2026-03-02", 20, 15, [
             ("E", "I enrolled in the bookkeeping course at Northgate College. Tuesday and Thursday evenings, ten weeks, 420."),
             ("J", "So that you can leave the warehouse?"),
             ("E", "That's the plan. The exam is on 28 April.")]),
         ("2026-04-28", 16, 30, [
             ("E", "The exam is done. Three hours, and the last question was on depreciation, which I revised last night."),
             ("J", "When do you hear?"),
             ("E", "Within three weeks.")]),
         ("2026-05-15", 8, 55, [
             ("E", "I passed! 84 percent."),
             ("J", "Never doubted it.")])],
     "exchanges": [
         ("2026-03-03", "2026-04-27", "E", [("A", "Double entry is going to finish me."), ("B", "Debit on the left?"), ("A", "Debit on the left. That much I know.")]),
         ("2026-03-03", "2026-04-27", "E", [("A", "Can you test me on {topic} {day}?"), ("B", "I know nothing about {topic}."), ("A", "You only have to read out the questions.")]),
         ("2026-03-20", "2026-04-27", "E", [("A", "I got {score} out of 50 on the practice paper."), ("B", "Is that a pass?"), ("A", "A pass is 35."), ("B", "Then stop worrying.")]),
         ("2026-03-03", "2026-04-27", "E", [("A", "Class was cancelled, the tutor is ill."), ("B", "A free evening!"), ("A", "I spent it on {topic}.")]),
         ("2026-03-03", "2026-04-27", "E", [("A", "The homework is due {day} and I haven't started."), ("B", "What is it on?"), ("A", "{topic}."), ("B", "Good luck.")]),
         ("2026-04-29", None, "E", [("A", "No letter from the college yet."), ("B", "It has been two days."), ("A", "It feels like two months.")])]},
    {"matter": "the party for their father's retirement",
     "months": [(2026, 5), (2026, 6), (2026, 7)],
     "threads": [
         ("2026-05-10", 13, 5, [
             ("J", "Dad retires on 26 June, after thirty-one years at the depot. We should do something."),
             ("E", "A party. Saturday 4 July?"),
             ("J", "The Three Elms has a function room for sixty: 350 with the buffet."),
             ("E", "Book it.")]),
         ("2026-06-14", 19, 40, [
             ("E", "The guest list is at fifty-two."),
             ("E", "For the present, everyone I asked wants to chip in: a new fly rod and a week's permit on the River Tarn, 480 together."),
             ("J", "I'll put in 150.")]),
         ("2026-07-04", 23, 50, [
             ("J", "@photo"),
             ("J", "He cried at the speech."),
             ("E", "He cried at the cake too. It had a bus on it."),
             ("J", "Fifty-two guests and not one left before midnight.")])],
     "exchanges": [
         ("2026-05-11", "2026-07-03", None, [("A", "Has {guest} replied?"), ("B", "Yes, coming."), ("A", "Plus one?"), ("B", "Plus two.")]),
         ("2026-05-11", "2026-07-03", None, [("A", "Who is giving the speech?"), ("B", "You."), ("A", "We agreed you."), ("B", "We agreed nothing.")]),
         ("2026-05-11", "2026-07-03", None, [("A", "I found photos of Dad from 1995 for the slideshow."), ("B", "The moustache years?"), ("A", "The moustache years."), ("A", "@photo")]),
         ("2026-06-01", "2026-07-03", None, [("A", "The caterer wants the numbers {day}."), ("B", "Say fifty-five to be safe."), ("A", "Done.")]),
         ("2026-05-11", "2026-07-03", None, [("A", "Mum wants to know if it's still a surprise."), ("B", "Dad knows. He pretends he doesn't."), ("A", "Then we all pretend.")]),
         ("2026-07-05", None, None, [("A", "Dad is still talking about the party."), ("B", "So is Mum."), ("A", "So am I, to be fair.")]),
         ("2026-07-05", None, None, [("A", "He took the new rod to the river yesterday."), ("B", "Did he catch anything?"), ("A", "A cold."), ("B", "Typical.")])]},
    {"matter": "the van she sells, and the cargo bike she buys",
     "months": [(2026, 8), (2026, 9)],
     "threads": [
         ("2026-08-08", 10, 20, [
             ("E", "I'm selling the van. The garage wants 1,300 for a new clutch and it isn't worth it."),
             ("J", "What will you ask?"),
             ("E", "3,800. It has 190,000 kilometres on it.")]),
         ("2026-08-22", 17, 15, [
             ("E", "Sold! A carpenter from Wexcombe took it for 3,500, in cash."),
             ("J", "And now?"),
             ("E", "Now I cycle. I ordered an electric cargo bike: 2,750, delivery on 12 September.")]),
         ("2026-09-12", 12, 0, [
             ("E", "@photo"),
             ("E", "The bike is here. Biscuit fits in the front box."),
             ("J", "Of course she does.")])],
     "exchanges": [
         (None, "2026-08-07", "E", [("A", "The van is making that noise again."), ("B", "The clutch?"), ("A", "The clutch. It goes to the garage {day}.")]),
         ("2026-08-09", "2026-08-21", "E", [("A", "Another time-waster about the van."), ("B", "What did he offer?"), ("A", "{offer}. And he wanted the roof rack thrown in."), ("B", "Hold your price.")]),
         ("2026-08-09", "2026-08-21", "E", [("A", "Someone is coming to see the van {day}."), ("B", "Wash it first."), ("A", "It's a van."), ("B", "Wash it.")]),
         ("2026-08-09", "2026-08-21", "E", [("A", "Where is the service book?"), ("B", "In the glovebox, under the maps."), ("A", "Found it.")]),
         ("2026-08-09", "2026-08-21", "E", [("A", "The advert has {views} views and two messages."), ("B", "Lower the price?"), ("A", "Not yet.")]),
         ("2026-08-23", "2026-09-11", "J", [("A", "How is life without the van?"), ("B", "I took the bus with a bag of compost yesterday."), ("A", "The twelfth of September can't come soon enough for you.")]),
         ("2026-09-13", None, "E", [("A", "Cycled to work. {km} kilometres, {wind}."), ("B", "And?"), ("A", "I arrived awake for once.")]),
         ("2026-09-13", None, "E", [("A", "The bike did the weekly shop and the dog in one go."), ("B", "Do you miss the van at all?"), ("A", "Only when it rains.")])]},
]

# What they write in any month.
ANY_TIME = [
    [("A", "Call Mum {day}, she's asking."), ("B", "I called on Sunday."), ("A", "She says that was two weeks ago."), ("B", "Fine.")],
    [("A", "Are you coming home for the weekend?"), ("B", "If the trains run."), ("A", "I'll make {food}.")],
    [("A", "@photo"), ("B", "Where is that?"), ("A", "The view from my window this morning.")],
    [("A", "Did you watch the match?"), ("B", "Don't."), ("A", "Three nil."), ("B", "I said don't.")],
    [("A", "What are you cooking?"), ("B", "{food}."), ("A", "Again?"), ("B", "It's good.")],
    [("A", "It's {wind} here."), ("B", "Same here. I'm staying in."), ("A", "Wise.")],
    [("A", "I can't sleep."), ("B", "It's two in the morning."), ("A", "I know what time it is."), ("B", "Go to bed.")],
    [("A", "@voice"), ("B", "I'm on the train. What did you say?"), ("A", "Only that I'll ring {day}.")],
    [("A", "Thanks for listening earlier."), ("B", "Any time."), ("A", "I mean it.")],
    [("A", "@sticker"), ("B", "Long day?"), ("A", "The longest.")],
    [("A", "Do you still have Dad's {thing}?"), ("B", "In the hall cupboard."), ("A", "Can I borrow it {day}?"), ("B", "Of course.")],
]

WORDS = {
    "day": ["on Saturday", "on Sunday", "tomorrow", "on Wednesday evening", "on Friday", "at the weekend", "on Monday",
            "on Thursday", "next week", "on Tuesday"],
    "food": ["lentil soup", "the lemon chicken", "pancakes", "a fish pie", "dumplings", "that pasta with the anchovies",
             "baked potatoes"],
    "thing": ["bookcase", "stepladder", "toolbox", "armchair", "lamp", "folding table", "drill"],
    "count": ["Eleven", "Seventeen", "Twenty-two", "Thirty", "Thirty-four"],
    "km": ["four", "six", "seven", "nine", "eleven"],
    "eaten": ["half a loaf of bread", "a sock", "the corner of a cushion", "my sandwich", "a wooden spoon"],
    "topic": ["the trial balance", "accruals", "the sales ledger", "bank reconciliation", "petty cash"],
    "score": ["36", "38", "41", "43", "44"],
    "guest": ["Aunt Gerda", "Uncle Matthias", "the Brennans", "Dad's old foreman", "cousin Ilse", "Mrs. Otterburn"],
    "offer": ["2,900", "3,000", "3,100", "3,200"],
    "views": ["140", "210", "265", "320"],
    "wind": ["raining sideways", "freezing", "blowing a gale", "thirty degrees", "foggy"],
}

_WHO = {"E": ME, "J": FRIEND}


def messages() -> list:
    """Every message, in order: (when, who, words). `words` begins with "@" for one that has none."""
    drawn, written = chat._Drawn(1958), []
    taken = set()
    for matter in MATTERS:
        for day, hour, minute, lines in matter["threads"]:
            taken.add(day)
            at = datetime.datetime.combine(datetime.date.fromisoformat(day), datetime.time(hour, minute, drawn.below(60)))
            for who, words in lines:
                written.append((at, _WHO[who], words))
                at += datetime.timedelta(seconds=40 + drawn.below(200))
    for matter in MATTERS:
        for year, month in matter["months"]:
            days = [datetime.date(year, month, day) for day in range(1, 32) if chat._is_a_day(year, month, day)]
            of_month = sum(1 for at, _who, _words in written if (at.year, at.month) == (year, month))
            while of_month < A_MONTH:
                day = drawn.of(days)
                if day.isoformat() in taken:
                    continue
                # two of three are about what these months are about, where something is to be said of it on that day
                of_the_matter = [(who, lines) for begins, ends, who, lines in matter["exchanges"]
                                 if (begins or "0") <= day.isoformat() <= (ends or "9")]
                who, lines = drawn.of(of_the_matter) if of_the_matter and drawn.below(3) else (None, drawn.of(ANY_TIME))
                first = _WHO[who] if who else drawn.of((ME, FRIEND))
                fill = {name: drawn.of(several) for name, several in WORDS.items()}
                at = datetime.datetime.combine(day, datetime.time(7 + drawn.below(15), drawn.below(60), drawn.below(60)))
                for who, words in lines:
                    speaker = first if who == "A" else (FRIEND if first == ME else ME)
                    words = words.format(**fill)
                    written.append((at, speaker, words[:1].upper() + words[1:]))
                    at += datetime.timedelta(seconds=25 + drawn.below(400))
                of_month += len(lines)
    return sorted(written, key=lambda message: message[0])


# The page is the `chat` scenario's, of these messages and these two people.
chat.ME, chat.FRIEND, chat.messages = ME, FRIEND, messages


def counted() -> dict:
    """What a question about the whole of the conversation has to get right, counted from what is written above."""
    return chat.counted()


# ----- The minutes -----

SOCIETY = "Harbour Lane Allotment Society"
# Each meeting of the committee: its day, how many were there, what the treasurer said was in the
# account, how many plots were vacant and how many people waited for one, and what the meeting was
# mostly about, which is another thing every month.
MEETINGS = [
    ("14 January 2025", 8, "4,812.40", 3, 21, "The burst water pipe", [
        "The pipe along the east path burst in the frost of 6 January and the water has been off at the mains since. "
        "Dunmore Plumbing quoted 2,340 to replace sixty metres of it in plastic, with four new standpipes.",
        "A second quote, from a firm in Kessel, was 2,910. The committee accepted Dunmore's by eight votes to none. "
        "The work is to be done in the week of 10 February, and the water stays off on the east side until then."]),
    ("11 February 2025", 9, "4,655.10", 3, 22, "The rents from April", [
        "The treasurer proposed that the rent of a full plot go from 48 to 54 a year from 1 April, and of a half plot "
        "from 26 to 29, the first rise in six years. The cost of the new pipe was the reason given.",
        "After a long discussion the rise was carried by seven votes to two. Members over seventy-five keep the old "
        "rent. The invoices go out in the first week of March."]),
    ("11 March 2025", 7, "2,480.75", 2, 22, "The break-in", [
        "Three sheds were forced on the night of 9 March, on plots 4, 17 and 18. Tools worth about 600 were taken, "
        "among them a petrol strimmer. The police were told the next morning and gave the reference HL-2291.",
        "The committee agreed to fit a lock with a code to the main gate, at a cost of 310, and to change the code "
        "every March. Members are asked to mark their tools and to keep nothing of value in a shed."]),
    ("8 April 2025", 9, "5,930.20", 1, 24, "The compost bays", [
        "Eleven volunteers built the three new compost bays by the car park on 12 April, from timber that cost 180. "
        "The old heap behind plot 30 is closed and will be levelled in the autumn.",
        "The seed swap on the same day was the busiest yet, with about forty members. The bays are for green waste "
        "only: no cooked food, no bindweed and no diseased plants."]),
    ("13 May 2025", 8, "5,744.60", 1, 25, "Bees on plot 31", [
        "Ruth Calloway of plot 31 asked to keep two hives of bees. Two neighbours had written in favour and one "
        "against, who has a child with an allergy.",
        "The committee agreed, by six votes to two, on these conditions: the hives stand behind a two-metre screen at "
        "the far end of the plot, Mrs. Calloway shows her insurance each January, and the matter is looked at again "
        "after a year."]),
    ("10 June 2025", 9, "5,601.35", 2, 25, "Plans for the summer fete", [
        "The fete is on Saturday 19 July from eleven until four. There are to be nine stalls, among them plants, "
        "cakes, honey and a tombola, and the scouts lend two marquees.",
        "A budget of 250 was agreed for hire and printing. Henry Abbot runs the raffle, whose first prize is a "
        "wheelbarrow of tools given by Kessel Garden Supplies."]),
    ("8 July 2025", 8, "5,340.90", 2, 26, "Last things before the fete", [
        "Forty-two members have put their names down to help at the fete. The road is closed to cars from ten, and "
        "the field behind the church is the car park.",
        "The secretary has the licence for the raffle. If it rains hard the stalls move into the church hall, which "
        "is booked for the day at no charge."]),
    ("12 August 2025", 7, "6,402.15", 2, 26, "The fete, and the hosepipe ban", [
        "The fete raised 1,126 after costs, the most in the society's history, with about three hundred visitors. "
        "The committee thanked the helpers and gave 100 of it to the scouts.",
        "A hosepipe ban has been in force since 4 August. The society bought twelve water butts at 35 each for the "
        "sheds nearest the gate, and watering is by can only until the ban ends."]),
    ("9 September 2025", 9, "5,918.50", 3, 27, "The lease from the council", [
        "The council offered a new lease of the land for fifteen years from 1 January 2026, at 1,200 a year where it "
        "has been 950. The society may not sublet and must keep the hedges on the lane.",
        "The chair and the treasurer signed it on 5 September, as the committee had agreed by post. The old lease "
        "would have ended in March."]),
    ("14 October 2025", 8, "5,870.25", 3, 27, "The annual show", [
        "The show on 4 October had ninety-four entries in eighteen classes. The cup for the best kept plot went to "
        "Ivo Brandt of plot 12, and the heaviest pumpkin weighed 61 kilos.",
        "The judges asked for a class for children next year, which was agreed. The show cost 85 and took 140 in "
        "entry fees and teas."]),
    ("11 November 2025", 10, "5,925.25", 4, 28, "The annual general meeting", [
        "At the annual general meeting on 8 November, with fifty-three members present, Henry Abbot stood down as "
        "chair after nine years. Dolores Finch was elected in his place without a vote against.",
        "Samir Qureshi stays as treasurer and Anneke Voss as secretary. The accounts for the year were accepted, "
        "and the members thanked Mr. Abbot with a bench that is to stand by the gate."]),
    ("9 December 2025", 9, "5,790.80", 4, 29, "A plot for wheelchair users", [
        "The new chair proposed to turn the vacant plot 2, next to the car park, into six raised beds with a paved "
        "path between them, for members who use a wheelchair or cannot kneel.",
        "The cost is put at 3,600. The committee agreed to ask the Greenfield Trust for a grant of 3,000 before its "
        "closing date of 31 January, and to find the rest from the fete's money."]),
]


def minutes() -> str:
    lines = [f"# {SOCIETY}", "", "## Minutes of the committee, 2025", "",
             "The committee meets on the second Tuesday of every month at half past seven, in the church hall on "
             "Harbour Lane. These are the minutes of its twelve meetings in 2025, as the secretary wrote them.", ""]
    for number, (day, present, balance, vacant, waiting, matter, said) in enumerate(MEETINGS):
        lines += [f"## Meeting of {day}", "",
                  f"Present: {present} members of the committee. The minutes of the last meeting were read and signed.", "",
                  f"The treasurer reported {balance} in the account. {'One plot is' if vacant == 1 else f'{vacant} plots are'} "
                  f"vacant, and {waiting} people are on the waiting list.", "",
                  f"### {matter}", "", *[line for paragraph in said for line in (paragraph, "")]]
        following = MEETINGS[number + 1][0] if number + 1 < len(MEETINGS) else "13 January 2026"
        lines += [f"The next meeting is on {following}.", ""]
    return "\n".join(lines)


def write(folder: Path = DOCUMENTS) -> list:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "minutes_2025.md").write_text(minutes(), encoding="utf-8")
    # (the workbook is that scenario's file as it is: written anew, it would have another time in it)
    return [chat.write(folder / "messages.html"), folder / "minutes_2025.md",
            Path(shutil.copyfile(expenses.DOCUMENTS / WORKBOOK, folder / WORKBOOK))]


if __name__ == "__main__":
    print(*write(), counted(), sep="\n")
