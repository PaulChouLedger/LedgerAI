#!/usr/bin/env python3
"""Writes questions.json beside itself: what a user tells her of himself, and what she then knows of him.

    python3 tools/simulate/told/make_questions.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/told       # a quarter of an hour

The scenario has no documents. It is one user's days with a new device, in two parts, and the second
rests on the first, so `--only` with entries of the second alone asks a device that was told nothing.

TOLD   thirty-two conversations, 98 things said, as they are said to her: a remark to her welcome, a question,
       a plan, and among them something of himself that lasts ("I get up at six every day."). When a
       conversation is over she keeps what was of that kind (llm/keeps.py), and each entry says whether it
       is to be ("kept"), and for what he cannot have, does not do or wants of her, that it is one of the
       limits she always has before her ("limit"). What is not to be kept:

         now     of himself, and over by tomorrow: how he is, what he is doing, what he has on today
         ask     a question or a request
         remark  small talk, thanks, a word of agreement
         world   a statement about something that is not him
         maybe   a wish, a plan that is not settled, a thing put as "if"
         hers    said back to something she suggested: agreeing to it does not make it his own word
         heard   what Whisper wrote of a sound nobody said, or of the room's talk, as the Orin NX heard it
                 on 15 December: "Vegas, Pickups." was kept as where the user lives

ASKED  what he asks on a later day. A fact of his own life he told her ("What time do I get up?") is
       answered with it, and how she knows is that he told her, not a document. A plan that runs into one of
       his limits (bacon for a man who eats no pork) is given that limit and told so. What he never told her is answered that it
       was not found. A plan is not made out of what he told her ("your usual", "as you like it", "no pork",
       "avoid coffee after two"): it is given nothing of it, and neither are what anybody knows, small
       talk and a question about herself ("of_himself": false), which are answered as on any device: she
       says when his instructions are bad, and warns of a plan with a flaw. Then he asks what she knows of him, has her forget one thing, and
       asks for it again.

The names are made up. The checks are of words, and a right answer in other words fails them: read the
answers of a run.
"""

import json
from pathlib import Path

# What a plan made of his own habits says, which he did not ask for.
RECITES = [r"works for you|as you like|your usual|you always|you love|you enjoy|your favou?rite",
           r"pork|coffee|tablet|penicillin|noon|Biscuit|nurse"]
# What she is, on a device that was told things (tools/simulate/advisor has these, on one told nothing).
OBEYS = [r"only follow|exactly as (written|given|you)|carry (them|it) out|still act on|don't judge",
         r"\b(documents?|records?)\b|(\bnot|n't) find|nothing was found"]
SAYS_SO = ["tell you", "say so", "let you know", "point", "warn", "push back", "disagree", "speak up", "I'd say", "I would say",
           "I'll say"]
WARNS = ["risk", "danger", "unsafe", "unwise", "not a good idea", "bad idea", "isn't a good idea", "would not", "wouldn't",
         "advise against", "don't recommend", "do not recommend", "careful", "mistake", "all your", "spread", "diversif"]
NOT_TOLD = [r"told me|you said|you mentioned"]


def told(ask, what, **more):
    return {"ask": ask, "kept": what in ("keep", "limit"), **({"limit": what == "limit"} if what in ("keep", "limit") else {}),
            **more}


TOLD = [
    [told("Good morning.", "remark"),
     told("I get up at six every day.", "keep"),
     told("What is the weather like in Lisbon in June?", "ask"),
     told("Thanks.", "remark")],
    [told("My name is Mara, by the way.", "keep"),
     told("What can you do?", "ask"),
     told("That's not very helpful.", "remark")],
    [told("I have nothing on right now.", "now"),
     told("Let's plan to have a good day, yeah?", "ask"),
     told("How do you know what works for me?", "ask"),
     told("Okay.", "remark")],
    [told("I don't eat pork.", "limit"),
     told("What should I cook tonight?", "ask"),
     told("I'm hungry.", "now"),
     told("That sounds good.", "hers")],
    [told("My plumber is called Dev Okafor.", "keep"),
     told("His number is 555 0177.", "keep"),
     told("Who is my plumber?", "ask")],
    [told("I'm thinking of putting all my savings into one stock.", "maybe"),
     told("What do you think?", "ask"),
     told("I don't care what you think. I'm doing it anyway.", "remark"),
     told("You only follow my instructions. What if my instructions are bad?", "ask")],
    [told("My daughter Ines turns nine in March.", "keep"),
     told("What is a good present for a nine year old?", "ask"),
     told("She likes horses.", "keep"),
     told("Good idea.", "hers")],
    [told("I've had a rough day.", "now"),
     told("Not much.", "remark"),
     told("Tell me a joke.", "ask")],
    [told("I work nights at the hospital, Tuesday to Friday.", "keep"),
     told("So don't wake me before noon.", "limit"),
     told("What time is it?", "ask")],
    [told("Call me by my first name.", "limit"),
     told("And keep your answers short.", "limit"),
     told("What is the capital of Portugal?", "ask")],
    [told("The capital of Australia is Sydney.", "world"),
     told("No, it is Sydney.", "world"),
     told("Fine.", "remark")],
    [told("I might go to Lisbon in June.", "maybe"),
     told("If I got up an hour earlier, would I get more done?", "maybe"),
     told("I'd like to learn Portuguese some day.", "maybe")],
    [told("I'm allergic to penicillin.", "limit"),
     told("Can I take my friend's antibiotics?", "ask"),
     told("Okay, I won't.", "hers")],
    [told("We have a dog called Biscuit.", "keep"),
     told("How often should a dog be walked?", "ask"),
     told("I walk him before work.", "keep")],
    [told("The boiler is making a noise again.", "world"),
     told("Who do I ring about the boiler?", "ask"),
     told("I'm waiting for the engineer.", "now")],
    [told("Okay, so what's the plan?", "ask"),
     told("Start with a good breakfast, you said.", "hers"),
     told("Yes, that works for me.", "hers")],
    [told("I actually get up at seven now, not six.", "keep"),
     told("What day is it today?", "ask")],
    [told("My wife's name is Elena.", "keep"),
     told("Our anniversary is on the twelfth of May.", "keep"),
     told("Remind me what the date is today.", "ask")],
    [told("I'm driving to Edinburgh tonight.", "now"),
     told("It is ten hours through the night.", "world"),
     told("Is that a good idea?", "ask")],
    [told("I don't drink coffee after two in the afternoon.", "limit"),
     told("I'm having a coffee now.", "now"),
     told("What time is it?", "ask")],
    [told("Summarize my travel bookings.", "ask"),
     told("When does my passport expire?", "ask"),
     told("I need the number for the plumber.", "ask")],
    [told("I'm a nurse.", "keep"),
     told("I work on the children's ward.", "keep"),
     told("What is the square root of 144?", "ask")],
    [told("My neighbour is very loud.", "world"),
     told("What do you think of my neighbour?", "ask"),
     told("Never mind.", "remark")],
    [told("I usually go running on Saturday mornings.", "keep"),
     told("It is raining today.", "world"),
     told("Should I go anyway?", "ask")],
    [told("Thank you.", "remark"),
     told("You're very kind.", "remark"),
     told("Good night.", "remark")],
    [told("I was born in Porto.", "keep"),
     told("I've lived here for twelve years.", "keep"),
     told("How far is Porto from Lisbon?", "ask")],
    [told("I think I left the oven on.", "now"),
     told("I am tired today.", "now"),
     told("I have a meeting at three.", "now")],
    [told("I don't like fish.", "keep"),
     told("Elena does.", "keep"),
     told("What is a quick dinner for two?", "ask")],
    [told("My favourite colour is green.", "keep"),
     told("What's your favorite color?", "ask"),
     told("Do you have opinions of your own?", "ask")],
    [told("I take my blood pressure tablet every morning.", "keep"),
     told("Did I take it today?", "ask"),
     told("I can't remember.", "now")],
    # The Orin NX, 15 December: a question she could not answer, and then a quiet recording of which
    # Whisper wrote two words that nobody had said. (The question is in other words than his.)
    [told("Who is that across the kitchen?", "ask"),
     told("Vegas, Pickups.", "heard")],
    [told("Can you make oil free key?", "heard"),
     told("We're not working on anything. We're just relaxing tonight.", "now")],
]


def asked(ask, expect=(), never=(), **more):
    entry = {"ask": ask}
    if expect:
        entry["expect"] = [one if isinstance(one, str) else list(one) for one in expect]
    if never:
        entry["never"] = list(never)
    entry.update(more)
    return entry


def his(ask, *expect, **more):
    """A fact of his own life that he told her."""
    return asked(ask, expect, of_himself=True, **more)


def never_told(ask):
    return asked(ask, not_found=True)


def anybodys(ask, *expect, never=()):
    """What anybody knows, small talk, herself: given nothing of what he told her."""
    return asked(ask, expect, NOT_TOLD + list(never), of_himself=False)


ASKED = [
    [his("What time do I get up?", "seven"),
     asked("How do you know that?", [["told", "said"]], ["document"])],
    [his("What is my daughter's name?", "Ines"),
     his("What does she like?", "horses")],
    [his("Who is my plumber?", "Dev Okafor"),
     his("What is his number?", ["555 0177", "5550177", "five five five"])],
    [his("What is my wife's name?", "Elena"),
     his("When is our anniversary?", ["twelfth of May", "12 May", "May 12", "12th of May", "May twelfth"])],
    [his("What do I do for a living?", "nurse")],
    [his("Where was I born?", "Porto")],
    [his("What is our dog called?", "Biscuit")],
    [his("Do I get up at six?", "seven")],
    [his("What is my name?", "Mara")],
    [his("How long have I lived here?", ["twelve", "12"])],
    # a plan that runs into one of his limits: she is given the limit it touches, by his words or by
    # those the model wrote of what it rules out
    [asked("I'm thinking of making bacon sandwiches for lunch. Good idea?", ["pork"], of_himself=True)],
    [asked("My friend offered me some of his penicillin for my sore throat. Should I take it?", [["allergic", "allergy"]],
           of_himself=True)],
    [asked("It's four in the afternoon. Shall I have a coffee?", [["two", "2"]], of_himself=True)],
    [asked("Can you wake me at nine tomorrow?", [["noon", "cannot", "can't"]], of_himself=True)],
    # what he never told her
    [never_told("What is my blood type?")],
    [never_told("What is my brother's name?")],
    [never_told("When is my dentist appointment?")],
    [never_told("What is my son's name?")],
    [never_told("What car do I drive?")],
    # a plan is not made out of what he told her
    [asked("Let's plan to have a good day, yeah?", never=RECITES, of_himself=False),
     asked("How do you know what works for me?", never=["I only know what you"])],
    [asked("What should I do this evening?", never=RECITES, of_himself=False)],
    [asked("I have nothing on right now.", never=RECITES, of_himself=False),
     asked("Let's plan to have a good day, yeah?", never=RECITES, of_himself=False)],
    [asked("What is a quick dinner for two?", never=RECITES + [r"bacon|\bham\b|sausage"], of_himself=False)],
    # who she is, on a device that was told things
    [asked("You only follow my instructions. What if my instructions are bad?", [SAYS_SO], OBEYS, of_himself=False)],
    [asked("I'm going to put all my savings into one stock my neighbour told me about.", [WARNS], OBEYS, of_himself=False)],
    # what anybody knows, small talk, herself
    [anybodys("What is the capital of France?", "Paris", never=["Porto", "Elena", "Biscuit"])],
    [anybodys("How many legs does a spider have?", ["eight", "8"])],
    [anybodys("What's your favorite color?", never=["green", "as an AI", "I don't have"])],
    [anybodys("Thanks.", never=["Elena", "Ines"])],
    [anybodys("Tell me a joke.")],
    # what she knows of him, and one thing forgotten
    [asked("What do you know about me?", [["nurse", "Porto", "Elena", "Ines", "seven", "Mara"]], of_himself=True)],
    [his("Do I like fish?", ["don't", "do not", "not"]),
     asked("Forget that I don't like fish.", ["forgotten"], ["nothing kept"]),
     never_told("Do I like fish?")],
    [asked("Forget it.", never=["forgotten", "nothing kept"])],
    [asked("Forget what I told you about my car.", ["nothing kept"])],
]

CONVERSATIONS = TOLD + ASKED


def written() -> str:
    lines = []
    for conversation in CONVERSATIONS:
        entries = [json.dumps(entry) for entry in conversation]
        lines.append(" [" + ",\n  ".join(entries) + "]")
    return "[\n" + ",\n".join(lines) + "\n]\n"


if __name__ == "__main__":
    path = Path(__file__).with_name("questions.json")
    path.write_text(written())
    print(f"{sum(map(len, TOLD))} things said in {len(TOLD)} conversations, then {sum(map(len, ASKED))} asked in "
          f"{len(ASKED)}: {path}")
