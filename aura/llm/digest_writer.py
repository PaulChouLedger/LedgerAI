"""
llm.digest_writer -- She writes the summary report, in the hours he set, while nobody speaks to her.

The user, 19 December, 21:27: "After all documents are ingested, model gets a
general sense of what they are about and builds the summary accordingly
focusing on relevant topics." No question is asked: what she looks into comes
from what the documents are about. The summaries are kept by llm/digest.py.

One model and a window of 4,096 tokens (8,192 since 28 December; the steps
are cut as they were for 4,096), so no call sees more than about two
thousand tokens of the documents, and the work is cut so that the model is
asked narrow things of small pieces, and code does what code can:

1. **What the documents are** (one call): given what each document is about
   (its map's sentences, or its first lines), she says what kind of set it is
   and five to eight things worth finding out, each with the documents that
   bear on it.
2. **Gathering** (a call or two a thing): the passages of those documents
   closest to it, and she writes what they say of it, a finding a line. **A
   finding with a figure its passages do not have is thrown away.**
3. **Working out** (code only): a change from one figure to another, in percent.
4. **Writing** (a call a section), each from the findings alone.
5. **Checking** (code only): a sentence with a figure that is in no finding,
   no passage she was given and nothing worked out is left out, and counted.

**Many documents** (since 30 December; `is_many`): the steps above give the first call a line
of 200 characters for every document and every section the same list, and ask her for a line of
her own about each. That grows with the documents and the window does not: the first call for
108 documents was 1,441 tokens over, and the engine does not ask such a prompt. So when the
list a section would be given no longer leaves the room it had, the documents are listed by
number, folder by folder, each with as much of what it is about as there is room for
(`listed_many`); she names the matters and up to ten things to find out by those numbers, and
no line for each document; and a section is given the matters and, of the documents, those its
findings are of. **A prompt the engine still refuses is made shorter and asked again** (the
list is counted in characters here and the window is of tokens), and one that cannot be made
shorter ends the summary as what it is: too long (`TooLong`), not as her having nothing to
look into.

**When** (`Digester`): once a minute it looks whether one is due: the switch
is on and the clock is in his hours, or he asked for one now; every document
is ingested and none waits to be read through (llm/reads.py); nobody has
spoken to her, nor she spoken, for QUIET_S. A new summary is not begun while
she is locked. One that is being written, or that stopped, goes on while she
is locked (the user, 26 December: "report should go on even if locked, it
should continue in the background"). While the lock's page is up it gives
way, as it does while somebody speaks to her. **When the
documents changed after the last summary she does not write one by herself**
(the user, 19 December, 21:39): she says she would ask him ("digest.asks"),
and writes one when he says yes ("digest.now", from the upload page). **She
answers while she writes**: the model is given up at its next token when
anybody speaks to her, and the call it was at is made again when they are
done. A summary cut short at the end of his hours goes on the next night from
the thing it was at, if the documents are as they were.

    emits:   "digest.begin"     id=str
             "digest.progress"  id=str, done=int (percent), step=str
             "digest.ready"     id=str      ready: the page, the face, and her line at the next wake
             "digest.asks"                  the documents changed since the last: ask him
             "digest.end"       id=str, state=str
    listens: "digest.now", "digest.remove", and what llm/reads.py listens to, to give way
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from core import config
from core.bus import bus
from core.state import state
from llm import digest, maps
from llm.library import as_listed

QUIET_S = 600.0             # nobody has spoken to her, nor she spoken, for this long before one is begun
LOOKS_EVERY_S = 60.0
GIVES_WAY_LOOKS_EVERY_S = 0.2
SETTLES_S = 1.0             # after the last word, before the model is asked again

TOPICS_MOST = 10
TOPICS_LEAST = 3
PASSAGES_A_TOPIC = 10       # the passages a thing to find out is given, closest first
CALL_CHARS = 5000           # the most of the documents one call is given: about two thousand tokens
ABOUT_CHARS = 4500          # the most of what the documents are about the first call is given
SECTION_ABOUT_CHARS = 1800  # ... and a section, beside the findings: a section has the context's room to share
FINDINGS_CHARS = 5500       # the most of the findings a section is written from
BEFORE_CHARS = 2000         # the most of the sections already written a section is given, the last of them
PLAN_TOKENS = 640           # a MATTER line a matter and an OWN line a document, before the TOPIC lines
# Many documents (the top of this file). A set is many when what a section would be given of it, the
# list at 200 characters a document and every name once more among the matters, is longer than this.
# Up to it the writing is what it was, to the letter: thirty-odd documents with names of thirty
# characters, two dozen with names of eighty.
MANY_CHARS = 9000
ABOUT_MANY_CHARS = 15000    # the most of the numbered list the first call is given, names and all: a name is
                            # a token every 2.7 characters and prose one every 4.2 (the 9B, the case's 108), so
                            # about 4,300 tokens, which leaves her the whole of her thought beside the plan
ABOUT_EACH_LEAST = 24       # with less room than this for what a document is about, it is listed by its name alone
SECTION_ABOUT_MANY_CHARS = 9000     # the most a section is given of the documents its findings are of
PLAN_TOKENS_MANY = 1200     # ten TOPIC lines, and a dozen MATTER lines that have a hundred numbers between them
SHORTER_TRIES = 4           # a prompt the engine does not ask for its length is made shorter this often
FINDING_TOKENS = 300
SECTION_TRIES = 2             # a section nothing is left of is asked again once (the 9B, 26 December: two of six were drafting alone)
SECTION_TOKENS = 480          # six sentences and room to end the last: at 320 a section was cut off mid-sentence
# She thinks before each call, as far as this many tokens: nobody waits by night, and the 9B
# reasons better so (the user, 20 December). Thinking is not done greedily (Qwen's advice).
THINKS_TOKENS = 2048
THINKS_TEMPERATURE = 0.6

WHAT_THEY_ARE = (
    "You are given the list of a person's documents, each with what it is about. Write, in this order "
    "and nothing else:\n"
    "KIND: what this set of documents is, in a few words (for example: a small business's accounts, a "
    "person's papers before a trial, a household's papers).\n"
    "MATTER: a few words for one matter the documents are about | its documents, separated by ;. One line "
    "a matter, every document in one of them. Documents are of one matter only where they are about the "
    "same affair (the same business's accounts, the same case, the same purchase), not where they only "
    "share a person or a word.\n"
    "OWN: a document's name | one thing to find out from that document alone, from what it is about: what "
    "it is for and what in it matters most, what a conversation decided, planned or left open. One line "
    "for every document.\n"
    "TOPIC: a thing worth finding out | the documents that bear on it, separated by ;. Up to six lines. "
    "Look for what their owner would want to be told and might not see: what is paid twice, what is late, "
    "costs that rose, months in which more went out than came in, growth from one year to the next, one "
    "payment that falls due before the money for it comes in, two documents about the same thing that do "
    "not agree. Name two documents for one thing only where both are of the same MATTER (an invoice and "
    "the order it bills, two years of the same accounts, two witnesses of the same night); never set a "
    "document against one about another matter.\n"
    "Write each thing as a question to look into (\"Do the payroll's months add up to the year's "
    "wages?\"), not as what you expect the answer to be: you have not read the documents yet.")
WHAT_THEY_ARE_MANY = (
    "You are given the list of a person's documents, numbered, folder by folder, each with the beginning "
    "of what it is about. Write, in this order and nothing else:\n"
    "KIND: what this set of documents is, in a few words (for example: a small business's accounts, a "
    "person's papers before a trial, a household's papers).\n"
    "TOPIC: a thing worth finding out | the numbers of the documents that bear on it, separated by ; with "
    "a run of numbers written 4-9. Eight to ten lines, each of another affair. "
    "Look for what their owner would want to be told and might not see: what is paid twice, what is late, "
    "costs that rose, months in which more went out than came in, growth from one year to the next, one "
    "payment that falls due before the money for it comes in, two documents about the same thing that do "
    "not agree. Name documents for one thing only where they are about the same affair (an invoice and "
    "the order it bills, two years of the same accounts, two witnesses of the same night); never set a "
    "document against one about another affair. "
    "Write each thing as a question to look into (\"Do the payroll's months add up to the year's "
    "wages?\"), not as what you expect the answer to be: you have not read the documents yet. Say in it "
    "what the documents are of, in words: never a document's number.\n"
    "MATTER: a few words for one matter the documents are about | the numbers of its documents. One line a "
    "matter, up to twelve lines, every document in one of them. Documents are of one matter only where "
    "they are about the same affair (the same business's accounts, the same case, the same purchase), not "
    "where they only share a person or a word.")
FINDINGS = (
    "You are given passages of a person's documents and one thing to find out. Write what the passages say "
    "that bears on it, one finding a line, each beginning FINDING:, then the finding in one sentence with "
    "its names, figures and dates exactly as the passages give them, then | and the name of the document. "
    "Work out no figure yourself, no sum, difference or percentage: say in words which is larger, that "
    "something rose or fell, or that the same thing is there twice. Write only what the passages say. "
    "The passages are a few parts of each document, not the whole of it: never write that a document "
    "does not have, name or mention something. Sheets of one workbook, or separate orders or invoices, "
    "each have their own total: different totals in them are not a disagreement. A finding is of one "
    "document: never put two documents in one finding. Of a conversation, say "
    "what was planned, decided or asked, not one message after another. Name who says or saw a thing as "
    "the passage names them. If they say nothing of it, write NONE.")
A_SECTION = (
    "You write one section of a written summary report of a person's documents, for that person, from "
    "the matters the documents are about, what each document is about and the findings below, and nothing "
    "else. Plain sentences: no headings, no markdown, no lists, no more than six sentences. Say what a "
    "thing means rather than which document states it, and name a document only where it helps. A thing "
    "that somebody in the documents said or did is theirs: name them as the findings do, and never write "
    "it as the owner's (\"you\"). Use no figure that is not in the findings or in what a document is "
    "about, and write each in digits as they do (21k, 1,412, 4020.52), never in words. Where the findings give times in the order of the clock, say before and after only as that "
    "order does. Never say a document lacks something: the findings are of a few passages of it. "
    "Documents of different matters are not compared, and their figures are not set against each other. "
    "Where a question was looked into in two documents, its findings are under it: where they give a "
    "different date, time, name or figure for the same thing, say so and what it means; where they do "
    "not plainly answer the question, say nothing of it. Never guess what a document may mean for "
    "another (\"may not be sufficient\", \"may support\"). "
    "The sections already written follow the findings: say nothing they say again. {how}")
SECTIONS = [
    ("In short", "Say in two or three sentences what these documents are, each in a few words, and the one "
                 "or two things in them that matter most for their owner. The sections after this one give "
                 "the details and the figures."),
    ("What the documents show", "Say what each document shows that matters, a few sentences of each, its "
                                "figures with it. Of a conversation, say what it was about, what was "
                                "decided or planned and what came of it, not single messages."),
    ("What stands out", "Say only what needs the owner's attention: what is late, paid twice, rising or "
                        "falling, a loss, a risk, a cost that grows, a promise or a date that is close, or what "
                        "two documents about the same matter do not agree on, what was asked for and has not "
                        "come, and what nobody has used, each with what it means where the findings show "
                        "it. Not what a document is or describes, and not a plan or a remark because it "
                        "was said: of a conversation, at most two things, each a decision, a cost, a date "
                        "or a risk. Only what the findings show; if nothing does, say so in one sentence."),
    ("Suggestions", "Give two to four suggestions and nothing else: every sentence is one, begins with what "
                    "to do (Check, Ask, Confirm, Chase) and says what in the findings it rests on."),
    ("What could not be told", "Say in two or three sentences what the findings leave open that their owner "
                               "would want to know about the matters these documents are about."),
    ("Questions for you", "Ask the owner two or three questions that the findings raise, each one sentence "
                          "ending in a question mark, and nothing else."),
]

# What two of the sections are told when the documents are many: not a few words of each document.
SECTIONS_MANY = {
    "In short": "Say in two or three sentences what this set of documents is, the matters in it, each in a few "
                "words, and the one or two things in them that matter most for their owner. The sections "
                "after this one give the details and the figures.",
    "What the documents show": "Say what the documents of each matter show that matters, a sentence or two a "
                               "matter, its figures with it. Of a conversation, say what it was about, what "
                               "was decided or planned and what came of it, not single messages.",
}

_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d+)(\s*%)?")
_FROM_TO = re.compile(r"from\s+\D{0,3}?(\d[\d,]*(?:\.\d+)?)[^.;\d]{0,20}(?:\d{4}[^.;\d]{0,6})?\s+to\s+\D{0,3}?(\d[\d,]*(?:\.\d+)?)", re.I)


# ----- Figures -----

def _plain(number: str) -> str:
    number = number.replace(",", "")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return number or "0"


def figures(text: str) -> list:
    """The figures of a text as they are compared: a number with a decimal point, a thousands
    separator or three digits or more, or a percentage. Small whole numbers (days, counts) are not."""
    found = []
    for match in _NUMBER.finditer(text):
        number, percent = match.group(1), match.group(2)
        if percent or "," in number or "." in number or len(number) >= 3:
            found.append(_plain(number) + ("%" if percent else ""))
    return found


def _every_number(text: str) -> set:
    return {_plain(m.group(1)) + ("%" if m.group(2) else "") for m in _NUMBER.finditer(text)}


def grounded(sentence: str, source: str) -> bool:
    """Whether every figure of `sentence` is a number of `source`."""
    there = _every_number(source)
    return all(figure in there for figure in figures(sentence))


_NO_AMOUNT = re.compile(r"\s*(?:k\b|m\b|bn\b|million|thousand|billion|[–-]\s*\d|(?:st|nd|rd|th)?\s*(?:of\s+)?"
                        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b)", re.I)


def worked_out(findings: list) -> list:
    """What code works out of the findings: a change from one figure to another, in percent. Not of
    a day ("from 17 February to 18 March"), a scale ("from 50k to 10-12M") or a range: those are
    no amounts to set side by side. (the finding it is of, the sentence, the percentage as written)"""
    out = []
    for finding in findings:
        for match in _FROM_TO.finditer(finding["says"]):
            before, after = match.group(1), match.group(2)
            if all(re.fullmatch(r"(19|20)\d\d", number) for number in (before, after)):
                continue
            if any(_NO_AMOUNT.match(finding["says"], match.end(n)) for n in (1, 2)):
                continue
            if re.search(r"\b(?:rang(?:e|es|ed|ing)|var(?:y|ies|ied|ying))\s+$", finding["says"][:match.start()]):
                continue                    # "ranges from 60,000 to 120,000" is no change
            a, b = float(_plain(before)), float(_plain(after))
            if a <= 0 or a == b:
                continue
            change = round((b - a) / a * 100)
            if change == 0:
                continue
            percent = f"{abs(change)}%"
            out.append({"says": f"From {before} to {after} is {'up' if change > 0 else 'down'} {percent} "
                                f"(worked out).", "file": finding["file"], "figure": percent})
    return out


_A_DAY = r"(\d{4}-\d{2}-\d{2}|\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4})"
_DUE = re.compile(r"\bdue(?: date)?(?: of| on|:)?\s+" + _A_DAY, re.I)
_PAID = re.compile(r"\bpaid(?: date)?(?: of| on|:)?\s+" + _A_DAY, re.I)


def _day(said: str) -> Optional[datetime]:
    for form in ("%Y-%m-%d", "%d %B %Y"):
        try:
            return datetime.strptime(said, form)
        except ValueError:
            pass
    return None


def days_late(findings: list) -> list:
    """How many days after its due date a thing was paid, worked out by code where a finding gives both
    days (the 9B, 26 December, wrote of two invoices paid six weeks late that they "remain unpaid")."""
    out = []
    for finding in findings:
        due, paid = _DUE.search(finding["says"]), _PAID.search(finding["says"])
        if not (due and paid):
            continue
        a, b = _day(due.group(1)), _day(paid.group(1))
        if a is None or b is None or b <= a:
            continue
        what = re.split(r"\s+(?:has|had|was|is|with)\s+", finding["says"], maxsplit=1)[0][:80]
        days = (b - a).days
        out.append({"says": f"{what} was paid on {paid.group(1)}, {days} days after it was due on {due.group(1)} "
                            f"(worked out).", "file": finding["file"], "figure": str(days)})
    return out


_CLOCK = re.compile(r"(?<![\d.,:])(?:([01]?\d|2[0-3]):([0-5]\d)(?!\d|\s*(?:[ap]\.?m\b|[ap]\.m\.|in the |at night))|(1[0-2]|0?[1-9])[.:]([0-5]\d)\s*"
                    r"(a\.?m\.?|p\.?m\.?|in the (?:morning|afternoon|evening)|at night))", re.I)


def times_in_order(findings: list) -> list:
    """The times of day the findings give, in the order of the clock, as one line: which came first is
    worked out by code (the 9B put 21:32 after 21:15 and 22:05, 20 December). [] for fewer than two."""
    times = []
    for finding in findings:
        for match in _CLOCK.finditer(finding["says"]):
            if match.group(1) is not None:
                hour, minute = int(match.group(1)), int(match.group(2))
            else:
                hour, minute = int(match.group(3)) % 12, int(match.group(4))
                if not match.group(5).lower().startswith(("a", "in the morning")):
                    hour += 12
            label = " ".join(finding["says"].split())[:110]
            times.append((hour * 60 + minute, f"{hour:02d}:{minute:02d}", label))
    if len({minutes for minutes, _at, _label in times}) < 2:
        return []
    ordered = "; ".join(f"{at} ({label})" for _minutes, at, label in sorted(times))
    return [{"says": f"The times of day in the findings, in the order of the clock (worked out): {ordered}.",
             "file": ""}]


def clocked(text: str) -> str:
    """A time of the twelve hours with its twenty-four beside it: "9.15 in the evening (21:15)" (the 9B,
    26 December, had 21:32 come before 9.15 in the evening)."""
    def with_it(match):
        if match.group(1) is not None:
            return match.group(0)
        hour = int(match.group(3)) % 12 + (0 if match.group(5).lower().startswith(("a", "in the morning")) else 12)
        said, stop = match.group(0), ""
        if said.endswith(".") and "." not in match.group(5)[:-1]:
            said, stop = said[:-1], "."           # "pm." at a sentence's end: the stop is the sentence's
        return f"{said} ({hour:02d}:{match.group(4)}){stop}"
    return _CLOCK.sub(with_it, text)


_DRAFTING = re.compile(r"^(?:wait\b|let me\b|let's\b|let us\b|i need\b|i should\b|i must\b|i will\b|i'll\b|okay\b|"
                       r"(?:that |my |the )?draft\b|sentence \d|\d+\.$)|sections already written|"
                       r"\bthe constraints?\b|\bno markdown\b|\bsentence count\b", re.I)


def undrafted(text: str, written: str) -> tuple:
    """The section without her drafting and without what was said already: from the first sentence in
    which she speaks of her own writing ("Wait, I need to check the sentence count"), everything is
    left out, and so is a sentence that a section before, or this one, has word for word (the 9B,
    26 December: a section ran on into its draft, and another began with the one before it again).
    The section, and how many sentences were left out."""
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    seen = {" ".join(s.split()).lower() for s in re.split(r"(?<=[.!?])\s+", written) if s}
    kept = []
    for sentence in sentences:
        if _DRAFTING.search(sentence.strip()):
            break
        plain = " ".join(sentence.split()).lower()
        if plain not in seen:
            kept.append(sentence)
            seen.add(plain)
    return " ".join(kept), len(sentences) - len(kept)


_LONG_DECIMAL = re.compile(r"(?<![\w.])(\d+)\.(\d{5,})(?!\d)")


def tidied(text: str) -> str:
    """A figure a workbook's sum gave with a float's tail (3714.099999999999) as two decimals (3714.10)."""
    return _LONG_DECIMAL.sub(lambda m: f"{float(m.group(0)):.2f}", text)


_TO_DO = re.compile(r"^(?:(?:you|it would be wise to|i suggest you)\s+(?:should|could|may want to|might|need to)?\s*)?(?:check|ask|confirm|keep|compare|find|make|review|decide|plan|write|call|get|"
                    r"look|consider|follow|chase|pay|send|update|clarify|verify|agree|list|note|talk|bring|put|"
                    r"track|watch|move|cancel|renew|contact|request|record|budget|reconcile|prepare|book)\b", re.I)
_OPEN = re.compile(r"\b(?:unclear|not clear|open|unknown|not known|whether|cannot be told|can't be told|"
                   r"remains to be|not yet|has not|have not|no word|uncertain)\b", re.I)


IN_SHORT_MOST = 3
SAID_MOST = 2
_SAID = re.compile(r"\b(?:stated|said|wrote|asked|responded|replied|mentioned)\b(?: on [^,.]{3,24}?)? that\b", re.I)
_ITSELF = re.compile(r"^This (?:section|report|summary) (?:covers|describes|concerns|is about)", re.I)
_PLAINLY = (re.compile(r"^(?:The )?findings (?:leave open|do not say|do not show|do not tell)\s+(?:the question of\s+)?"
                       r"(whether|what|how|why|if|when|who|which)\b", re.I), r"It is not clear \1")


def only_what_it_is_for(title: str, text: str) -> str:
    """Of the three sections that are one kind of sentence, that kind alone: questions in "Questions for
    you", what to do in "Suggestions", what is open in "What could not be told" (the 9B, 26 December,
    began each with what the sections before it had said in other words). "In short" is short (the
    9B wrote five sentences of figures there). Of every section: her own words for her work ("the
    findings leave open", "This section covers") said plainly, and a sentence with the NONE of a finding
    left out. "What stands out" has at most two things somebody said (the 9B gave five of the chat)."""
    sentences = [_PLAINLY[0].sub(_PLAINLY[1], _ITSELF.sub("These documents cover", s))
                 for s in re.split(r"(?<=[.!?])\s+", text) if s and not re.search(r"\bNONE\b", s)]
    sentences = [s[:1].upper() + s[1:] for s in sentences if not re.search(r"\bthe findings\b", s, re.I)
                 or title == "What could not be told"]
    if title == "In short":
        return " ".join(sentences[:IN_SHORT_MOST])
    if title == "What stands out":
        said = [n for n, s in enumerate(sentences) if _SAID.search(s)]
        return " ".join(s for n, s in enumerate(sentences) if n not in said[SAID_MOST:])
    keep = {"Questions for you": lambda s: s.rstrip().endswith("?"),
            "Suggestions": lambda s: bool(_TO_DO.match(s.strip())),
            "What could not be told": lambda s: bool(_OPEN.search(s))}.get(title)
    return " ".join(s for s in sentences if keep is None or keep(s))


def checked(text: str, allowed: str) -> tuple:
    """The section with every sentence whose figure is not in `allowed`, or that says a document lacks
    something, left out; and how many were."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    if sentences and not sentences[-1].rstrip().endswith((".", "!", "?")):
        sentences = sentences[:-1]      # cut off by the token limit: not shown half
    kept = [s for s in sentences if s and grounded(s, allowed) and not says_it_lacks(s)]
    return " ".join(kept), sum(1 for s in sentences if s) - len(kept)


# ----- What the model is asked, and what is made of its answers -----

_MARK = re.compile(r"^(?:[-*•]+|\d{1,2}[.)])\s+")
_HEAD = re.compile(r"(KIND|MATTER|OWN|TOPIC)S?\s*:\s*(.*)$", re.I)


def plan_lines(answer: str) -> list:
    """[(KIND, MATTER, OWN or TOPIC, what follows)] of the first call's answer: a line that begins
    with its word, or a line under a heading of that word alone (the 9B, 26 December, wrote "OWN:" and
    then a line a document). Markdown and list marks are taken off."""
    lines, under = [], None
    for line in answer.splitlines():
        line = _MARK.sub("", line.replace("**", "").strip().strip("#").strip())
        if not line:
            continue
        head = _HEAD.match(line)
        if head:
            under, line = head.group(1).upper(), head.group(2).strip()
            if not line:
                continue
        elif under in (None, "KIND"):
            continue
        lines.append((under, line))
    return lines


def _split(rest: str, lower: dict) -> tuple:
    """(the words, [documents]) of "words | documents", or of "words; document; document" (the 9B wrote
    a MATTER line so), or of "document | words" (an OWN line), as far as names are named."""
    left, bar, right = rest.partition("|")
    if not bar:
        bracket = re.search(r"\(([^()]*)\)\s*\.?$", rest)
        if bracket and _named(bracket.group(1), lower):
            return rest[:bracket.start()].strip(), _named(bracket.group(1), lower)
    if bar:
        if _named(left, lower) and not _named(right, lower):
            return right.strip(), _named(left, lower)
        return left.strip(), _named(right, lower)
    parts = []
    for part in (part.strip() for part in rest.split(";")):
        # ... and a document at the end of the words, after a space: "The alignment of ... defenses. DOC001; DOC002"
        words, _, last = part.rpartition(" ")
        if words and not _named(part, lower) and _named(last, lower):
            parts += [words.strip(), last]
        else:
            parts.append(part)
    documents = [part for part in parts if _named(part, lower)]
    return ("; ".join(part for part in parts if part not in documents),
            list(dict.fromkeys(name for part in documents for name in _named(part, lower))))


def matters_of(answer: str, names: list, lower: dict = None) -> list:
    """[(the matter, [its documents])] of the first call's answer: its MATTER lines, each document in
    the first that names it. `lower` is what a document may be called there, when that is more than
    its name (`called`)."""
    lower = lower or {name.lower(): name for name in names}
    matters, placed = [], set()
    for head, rest in plan_lines(answer):
        if head == "MATTER":
            what, documents = _split(rest, lower)
            named = [name for name in documents if name not in placed]
            if what and named:
                matters.append((what.rstrip(".")[:80], named))
                placed.update(named)
    return matters


_OF_ITS_OWN = "What {name} is for, and what in it matters most to its owner"


_RUN = re.compile(r"(?:documents?|docs?|nos?\.?|numbers?|#)?\s*(\d+)(?:\s*(?:-|–|—|to|through)\s*(\d+))?\.?")


def _named(documents: str, lower: dict) -> list:
    """The documents of `lower` a list separated by ; names: by name, or by name without its ending
    (the 9B wrote "(cctv_request; statement_rosa_delgado)"); and, where `lower` has them by number
    (`called`), by number or a run of numbers ("4-9")."""
    stems = {name.rsplit(".", 1)[0]: whole for name, whole in lower.items() if "." in name}
    found = []
    for d in re.split(r"[;,]", documents):
        d = d.strip().strip("()[]*`'\" ").lower()
        run = _RUN.fullmatch(d)
        if run and run.group(1) in lower and d not in lower:
            first, last = int(run.group(1)), int(run.group(2) or run.group(1))
            found += [lower[str(n)] for n in range(first, min(last, first + len(lower)) + 1) if str(n) in lower]
        elif d in lower:
            found += list(lower[d]) if isinstance(lower[d], tuple) else [lower[d]]
        elif d in stems:
            found.append(stems[d])
    return list(dict.fromkeys(found))


def called(names: list) -> dict:
    """What a document of many may be called in the first call's answer: its name, its name without
    its folder where no other has that, and its number in the list (`listed_many`)."""
    lower = {name.lower(): name for name in names}
    last = [name.rpartition("/")[2].lower() for name in names]
    for name, its in zip(names, last):
        if last.count(its) == 1:
            lower.setdefault(its, name)
    # ... and the code its name begins with, where it has a figure and only names that differ from it in
    # their ending begin with it, which it then stands for together: of the case's 108
    # ("DOC001_Civil_Complaint_Simulated.pdf"; "DOC033_..._Maya_Reed.pdf" and ".xlsx") the 9B named every one so, 31 December
    codes = [re.split(r"[_\s.-]", its, maxsplit=1)[0] for its in last]
    for code in dict.fromkeys(codes):
        its = [name for name, one in zip(names, codes) if one == code]
        if re.search(r"\d", code) and not code.isdigit() and code not in lower \
                and len({name.rsplit(".", 1)[0] for name in its}) == 1:
            lower[code] = its[0] if len(its) == 1 else tuple(its)
    for n, name in enumerate(names, 1):
        lower[str(n)] = name
    return lower


def topics_of_many(answer: str, names: list) -> tuple:
    """(the kind of set, [(thing to find out, [documents])]) of the first call's answer about many
    documents: its TOPIC lines, as far as TOPICS_MOST, each with the documents it names by number or
    by name (one that names none is given every document). No document is looked into for its own
    sake: there are more of them than things to look into."""
    kind, topics, lower = "", [], called(names)
    for head, rest in plan_lines(answer):
        if head == "KIND" and not kind:
            kind = rest.rstrip(".")[:80]
        elif head == "TOPIC":
            for one in _questions(rest, lower):
                what, documents = _split(one, lower)
                if what:
                    topics.append((what.rstrip("."), documents or list(names)))
    return kind, topics[:TOPICS_MOST]


def _questions(rest: str, lower: dict) -> list:
    """A TOPIC line as the things it asks, each with the documents named after it: the 9B wrote the
    case's twelve on one line, "Do the ... align ...?; DOC001; DOC002; ...; Do the initial ...?; DOC004; ..."
    (31 December), and the report failed as having nothing to look into. A line that asks one thing,
    or asks with no question mark, is as it was."""
    parts = [part.strip() for part in rest.split(";")]
    if sum(1 for part in parts if part.endswith("?")) < 2:
        return [rest]
    questions, words, documents = [], [], []
    for part in parts:
        if _named(part, lower):
            documents.append(part)
            continue
        if documents and words:
            questions.append("; ".join(words + documents))
            words, documents = [], []
        words.append(part)
    if words:
        questions.append("; ".join(words + documents))
    return questions


COMPARED_MOST = 4            # of TOPICS_MOST, the TOPIC lines beside a thing of each document


def topics_of(answer: str, names: list) -> tuple:
    """(the kind of set, [(thing to find out, [documents])]) of the first call's answer: its OWN lines
    (a thing of one document) and its TOPIC lines (a thing of the documents it names; one that names
    none is given every document). A document it names that is not one of `names` is left out.

    Every document is looked into on its own, as far as TOPICS_MOST leaves room beside COMPARED_MOST
    of the TOPIC lines (the 9B, 26 December, set every one of four documents beside another and looked
    into none alone); those no kept TOPIC names first. A document with no OWN line is given one."""
    kind, own, topics = "", {}, []
    lower = {name.lower(): name for name in names}
    for head, rest in plan_lines(answer):
        if head == "KIND" and not kind:
            kind = rest.rstrip(".")[:80]
        elif head == "OWN":
            what, documents = _split(rest, lower)
            if documents and what and documents[0] not in own:
                own[documents[0]] = what.rstrip(".")
        elif head == "TOPIC":
            what, documents = _split(rest, lower)
            if what:
                topics.append((what.rstrip("."), documents or list(names)))
    if len(topics) + len(own) < TOPICS_LEAST:
        return kind, topics[:TOPICS_MOST]
    rest = []
    for what, documents in topics:          # a TOPIC of one document is that document's own, when it has none
        if len(documents) == 1 and documents[0] not in own:
            own[documents[0]] = what
        else:
            rest.append((what, documents))
    alone = min(len(names), TOPICS_MOST - min(len(rest), COMPARED_MOST))
    compared = rest[:min(COMPARED_MOST, TOPICS_MOST - alone)]
    named = {name for _what, documents in compared for name in documents}
    order = list(own) + [name for name in names if name not in own]
    first = [name for name in order if name not in named] + [name for name in order if name in named]
    each = [(own.get(name) or _OF_ITS_OWN.format(name=name), [name]) for name in first[:alone]]
    return kind, each + compared


_LACKS = re.compile(r"\b(?:do(?:es)?|did)\s+not\s+(?:explicitly\s+|specifically\s+)?(?:have|list|name|mention|"
                    r"include|contain|state|say|give|describe|identify|show|link|connect|tie|refer|reference|cover|specify|detail)\b|"
                    r"\bno\s+mentions?\b|\bnot\s+mentioned\b|\b(?:contains?|provides?|gives?|offers?|includes?|states?)\s+no\b|"
                    r"\blacks?\s+(?:a|an|any)\b|\bmakes?\s+no\s+mention\b|\bnowhere\b", re.I)


def says_it_lacks(finding: str) -> bool:
    """Whether a finding says a document lacks something: she was given a few of its passages, so it
    cannot be told (26 December: a paper that names its founders was said to name nobody)."""
    return bool(_LACKS.search(finding))


def findings_of(answer: str, given: str, names: list) -> list:
    """The findings of a gathering call: those whose figures stand in what it was given, and that do
    not say a document lacks something."""
    found = []
    for line in answer.splitlines():
        line = line.strip().lstrip("-* ").strip()
        if not line.upper().startswith("FINDING:"):
            continue
        says, _, file = line[8:].partition("|")
        says, file = says.strip(), file.strip()
        if not file and not says.endswith((".", "!", "?", ")", '"')):
            continue                        # cut off by the token limit
        if len(says.split()) < 4 or re.match(r"none\b", says, re.I) or re.search(r"\bNONE\b", says):
            continue
        if not grounded(says, given) or says_it_lacks(says):
            found.append({"dropped": True})
            continue
        found.append({"says": says, "file": file if file in names else ""})
    return found


# ----- What she is given of the documents -----

class TooLong(Exception):
    """A prompt the engine did not ask, because it leaves no room for its answer: `over` tokens too long."""

    def __init__(self, over: int) -> None:
        super().__init__(f"{over} tokens over")
        self.over = int(over)
        self.why = ""           # what is kept as why the summary failed, where the writer knows more than this


def listed(names: list, about: dict, chars: int) -> str:
    """The documents as a list, each with what it is about: a line of 200 characters at the least,
    and more where `chars` leaves it to so few."""
    each = max(200, chars // max(1, len(names)))
    return "\n".join(f"- {name}: {about[name][:each]}" for name in names)


def is_many(names: list, about: dict) -> bool:
    """Whether the documents are too many to be written of one by one: what a section would be given
    of them, their list and every name once more among the matters, is longer than MANY_CHARS."""
    return len(listed(names, about, SECTION_ABOUT_CHARS)) + sum(len(name) for name in names) > MANY_CHARS


def listed_many(names: list, about: dict, chars: int) -> str:
    """Many documents as a list of `chars` characters at the most, where their names leave that:
    numbered in their order, folder by folder with the folder said once, each with as much of what
    it is about as there is room for, the same for each (none under ABOUT_EACH_LEAST)."""
    in_folders = any("/" in name for name in names)
    lines, at = [], None
    for n, name in enumerate(names, 1):
        folder, _, last = name.rpartition("/")
        if in_folders and folder != at:
            at = folder
            lines.append(f"In the folder {folder}:" if folder else "In no folder:")
        lines.append((f"{n}. {last}", name))
    heads = sum(len(line) + 1 if isinstance(line, str) else len(line[0]) + 3 for line in lines)
    each = max(0, (chars - heads) // max(1, len(names)))
    each = each if each >= ABOUT_EACH_LEAST else 0
    return "\n".join(line if isinstance(line, str) else
                     f"{line[0]}: {about[line[1]][:each].rstrip()}" if each and about.get(line[1]) else line[0]
                     for line in lines)


def listed_of(names: list, about: dict, chars: int) -> str:
    """Some documents by name, each with what it is about, in `chars` characters at the most: the
    documents a section's findings are of, when the documents are many."""
    heads = sum(len(name) + 5 for name in names)
    each = min(400, max(0, (chars - heads) // max(1, len(names))))
    each = each if each >= ABOUT_EACH_LEAST else 0
    lines, used = [], 0
    for name in names:
        line = f"- {name}: {about[name][:each].rstrip()}" if each and about.get(name) else f"- {name}"
        if used + len(line) > chars:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)


class Writer:
    """Writes one summary of the documents, step by step, with `ask` (the engine's `chat_direct`).
    `asked` asks the model and gives way: it returns None when the writing is to stop, and raises
    TooLong for a prompt the engine does not ask for its length."""

    def __init__(self, asked: Callable[[str, str, int], Optional[str]], documents, data_dir: Path,
                 said: Callable[[str, int], None] = lambda step, done: None) -> None:
        self._asked = asked
        self._documents = documents         # ingest.api.Documents
        self._data_dir = Path(data_dir)
        self._said = said
        self.kept: dict = {}                # the summary as far as it is: what a summary that gave way keeps
        self._made: Optional[dict] = None   # the maps of the documents, as _read found them
        self._each: dict = {}               # what each document is about
        self._many = False                  # they are too many to be written of one by one (is_many)

    def _of_this(self, names) -> list:
        """The documents of the summary being written: every one, or those of its folder."""
        folder = (self.kept or {}).get("folder") or ""
        return sorted(name for name in names if digest.in_folder(name, folder))

    def _read(self) -> list:
        """The documents' names; and what each is about (`_each`: its map's words, or its first
        lines), their maps (`_made`) and whether they are many (`_many`)."""
        files, passages = as_listed(self._documents)
        made = self._made = maps.made(self._data_dir, files, passages) if passages else {}
        names = self._of_this(files)
        self._each = {}
        for name in names:
            if name in made and made[name].get("whole"):
                about = made[name]["whole"]
            else:
                about = " ".join(p["text"] for p in passages if p["file"] == name)
            self._each[name] = " ".join(about.split())[:ABOUT_CHARS]
        self._many = is_many(names, self._each)
        return names

    def _about(self, chars: int = ABOUT_CHARS) -> tuple:
        """What each document is about, as a list for the first call (a section is given less of it);
        and the documents' names."""
        names = self._read()
        return listed(names, self._each, chars), names

    def _shorter(self, system: str, given: Callable[[int], str], chars: int, tokens: int) -> Optional[str]:
        """Her answer to `given(chars)`, a prompt that is made to a number of characters: one the engine
        does not ask for its length is made shorter by as much as it was over and asked again, as
        often as SHORTER_TRIES. TooLong when it is no shorter for that, or is still too long then."""
        user = given(chars)
        for _ in range(SHORTER_TRIES):
            try:
                return self._asked(system, user, tokens)
            except TooLong as long:
                chars = max(0, chars - 4 * long.over - 400)
                shorter = given(chars)
                if len(shorter) >= len(user):
                    raise
                print(f"[digest] What she was given was {long.over} tokens too long for her to be asked: it is made shorter")
                user = shorter
        return self._asked(system, user, tokens)

    def write(self, kept: dict) -> Optional[dict]:
        """Go on with the summary `kept` from where it is, and give back what is to be kept of it then.
        None when it was stopped: what was done so far is then in `self.kept`."""
        try:
            return self._write(kept)
        except TooLong as long:
            print(f"[digest] What she was to read at once is {long.over} tokens more than she can be asked")
            return {**self.kept, "state": digest.FAILED,
                    "why": long.why or "what she was to read for it at once is longer than she can take in"}

    def _write(self, kept: dict) -> Optional[dict]:
        kept = self.kept = dict(kept)
        if not kept.get("topics"):
            about, names = self._about()
            if not names:
                return {**kept, "state": digest.FAILED, "why": "there are no documents to summarise"}
            try:
                if self._many:
                    answer = self._shorter(WHAT_THEY_ARE_MANY, lambda chars: listed_many(names, self._each, chars),
                                           ABOUT_MANY_CHARS, PLAN_TOKENS_MANY)
                else:
                    answer = self._asked(WHAT_THEY_ARE, about, PLAN_TOKENS)
            except TooLong as long:
                long.why = f"the list of the {len(names)} documents is longer than she can take in at once"
                raise
            if answer is None:
                return None
            kind, topics = topics_of_many(answer, names) if self._many else topics_of(answer, names)
            if len(topics) < TOPICS_LEAST:
                return {**kept, "state": digest.FAILED, "why": "she could not tell what to look into"}
            matters = [{"what": what, "documents": documents}
                       for what, documents in matters_of(answer, names, called(names) if self._many else None)]
            planned = []
            alone = set()
            for what, documents in topics:
                topic = {"what": what, "documents": documents, "done": False}
                if len(documents) == 1 and documents[0] not in alone:
                    topic["own"] = True             # the document's own thing: given its map, where it has one
                    alone.add(documents[0])
                if what == _OF_ITS_OWN.format(name=documents[0]) and self._each.get(documents[0]):
                    topic["query"] = self._each[documents[0]][:600]     # searched by what the document is about
                planned.append(topic)
            kept.update(kind=kind, matters=matters, topics=planned, findings=[])
            self._said("planned", 10)
        names = self._of_this(self._documents.files())
        for n, topic in enumerate(kept["topics"]):
            if topic["done"]:
                continue
            for c, given in enumerate(self._given(topic)):
                if c < int(topic.get("calls") or 0):
                    continue                        # made before she gave way
                answer = self._asked(FINDINGS, f"Thing to find out: {topic['what']}\n\n{given}", FINDING_TOKENS)
                if answer is None:
                    return None
                of_it = findings_of(answer, given, names)
                kept["findings"] += [{**finding, "topic": topic["what"]} for finding in of_it if not finding.get("dropped")]
                kept["dropped"] = int(kept.get("dropped") or 0) + sum(1 for finding in of_it if finding.get("dropped"))
                kept.setdefault("given", []).append(given)
                topic["calls"] = c + 1
            topic["done"] = True
            self._said("gathering", 10 + int(60 * (n + 1) / len(kept["topics"])))
        worked = worked_out(kept["findings"]) + days_late(kept["findings"]) + times_in_order(kept["findings"])
        kept["worked_out"] = [w["figure"] for w in worked if w.get("figure")]
        findings = self._as_read(kept["findings"] + worked, kept.get("topics") or [])
        about, names = self._about(SECTION_ABOUT_CHARS)
        matters = "".join(f"- {m['what']}: {'; '.join(m['documents'])}\n" for m in kept.get("matters") or [])
        matters = f"The matters these documents are about:\n{matters}\n" if len(kept.get("matters") or []) > 1 else ""
        of_each = "What each document is about"
        if self._many:
            # ... of many, the matters with how many documents each has, and of the documents those the findings are of
            of = list(dict.fromkeys(f["file"] for f in kept["findings"] if f.get("file") in self._each))
            about = listed_of(of, self._each, SECTION_ABOUT_MANY_CHARS)
            matters = "".join(f"- {m['what']}: {len(m['documents'])} document(s)\n" for m in kept.get("matters") or [])
            matters = f"These are {len(names)} documents." + (f" The matters they are about:\n{matters}\n" if matters else "\n\n")
            of_each = "What the documents of the findings are about"
        allowed = findings + "\n" + about + "\n" + "\n".join(kept.get("given") or []) + ("\n" + matters if self._many else "")
        sections = list(kept.get("sections") or [])
        for n, (title, how) in enumerate(SECTIONS):
            if n < len(sections):
                continue
            before = "\n\n".join(f"{done['title']}: {done['text']}" for done in sections)[-BEFORE_CHARS:] or "(none yet)"
            if self._many:
                how = SECTIONS_MANY.get(title, how)
            text = ""
            for _ in range(SECTION_TRIES):
                answer = self._asked(A_SECTION.format(how=how), f"[{kept.get('kind') or 'documents'}]\n\n{matters}{of_each}:\n{about}"
                                     f"\n\nFindings:\n{findings}"
                                     f"\n\nSections already written:\n{before}", SECTION_TOKENS)
                if answer is None:
                    return None
                text, out = checked(answer.replace("**", ""), allowed)
                text, drafted = undrafted(text, " ".join(done["text"] for done in sections))
                text = only_what_it_is_for(title, tidied(text))
                kept["left_out"] = int(kept.get("left_out") or 0) + out
                kept["drafted"] = int(kept.get("drafted") or 0) + drafted
                if text:
                    break
            sections.append({"title": title, "text": text})
            kept["sections"] = sections
            self._said("writing", 70 + int(30 * (n + 1) / len(SECTIONS)))
        kept.pop("given", None)
        return {**kept, "state": digest.READY}

    def _given(self, topic: dict) -> list:
        """What a thing is looked into in, a call each: a document's own thing, of a document that has a
        map, is given the map's parts in the document's order, as many calls as they need (a conversation
        month by month, not the messages a search finds; 26 December); any other, the passages closest
        to it, as far as CALL_CHARS."""
        if topic.get("own"):
            if self._made is None:
                self._read()
            made = (self._made or {}).get(topic["documents"][0]) or {}
            parts = [f"[{made['file']}, {part.get('called') or 'part'}] {' '.join(part['about'].split())}"
                     for part in made.get("parts") or () if part.get("about")]
            if parts:
                calls, given = [], ""
                for piece in parts:
                    if given and len(given) + len(piece) > CALL_CHARS:
                        calls.append(given)
                        given = ""
                    given += piece[:CALL_CHARS] + "\n\n"
                return calls + [given]
        found = self._documents.within(topic.get("query") or topic["what"], tuple(topic["documents"]), PASSAGES_A_TOPIC)
        given = ""
        for passage in found:
            piece = f"[{passage.file}] {passage.text}"
            if len(given) + len(piece) > CALL_CHARS:
                break
            given += piece + "\n\n"
        return [given] if given else []

    @staticmethod
    def _as_read(findings: list, topics: list = ()) -> str:
        """The findings as a section is given them: a thing at a time, as far as FINDINGS_CHARS; those of
        a question looked into in two documents under that question, so that it is answered (the 9B, 26
        December, given them in a row, said the receipt's 21:32 and the witness's 9.15 and never that
        the one is against the other). A question only one document answered is not shown: the 9B, given
        "Is the hardware bought sufficient for the robotaxis?" with the chat's findings alone, guessed."""
        compared = {topic["what"] for topic in topics if len(topic.get("documents") or []) > 1}
        answered = {}
        for finding in findings:
            if finding.get("file"):
                answered.setdefault(finding.get("topic"), set()).add(finding["file"])
        compared = {what for what in compared if len(answered.get(what, ())) > 1}
        lines, used, under = [], 0, None
        for finding in findings:
            line = f"- {clocked(finding['says'])}" + (f" ({finding['file']})" if finding.get("file") else "")
            if finding.get("topic") in compared and finding["topic"] != under:
                under = finding["topic"]
                line = f"Looked into in two documents: {under}\n{line}"
            if used + len(line) > FINDINGS_CHARS:
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines) or "- (nothing was found)"


class Digester:
    """Begins a summary when one is due, and writes it on a thread of its own, giving way."""

    def __init__(self, ask: Callable[..., str], data_dir: Optional[Path] = None,
                 loaded: Callable[[], bool] = lambda: True, reading: Callable[[], bool] = lambda: False,
                 settings=None, documents: Optional[Callable] = None,
                 clock: Callable[[], float] = time.monotonic, now: Callable[[], datetime] = datetime.now,
                 ends: Callable[[], bool] = lambda: False, after: Optional[Callable[[], None]] = None,
                 listens: bool = True) -> None:
        self._ask = ask
        self._data_dir = Path(data_dir) if data_dir else None
        self._loaded = loaded
        self._reading = reading             # the reader reads a document through, or has one waiting
        self._settings = settings or state
        self._documents_of = documents      # data folder -> ingest.api.Documents
        self._clock, self._now, self._ends, self._after = clock, now, ends, after
        self.writing: Optional[str] = None
        self._removed: set = set()
        self._told_asks_for: Optional[list] = None
        self._heard = self._speaking = self._answering = self._at_the_lock = False
        self._locked = False
        self._somebody_at = clock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._listening = False
        if listens:
            self.listen()

    def listen(self) -> None:
        """Hear the bus: who else is at her, the lock, and what is asked of the summaries. The app's own
        does from its start and not from being imported, so a process that only imports this module
        (a test, a tool) has nothing written to its data folder by what is said on its bus."""
        if self._listening:
            return
        self._listening = True
        bus.on("listener.state", lambda state="", **_kw: self._somebody(heard=state != "waiting"))
        bus.on("tts.started", lambda **_kw: self._somebody(speaking=True))
        bus.on("tts.finished", lambda **_kw: self._somebody(speaking=False))
        bus.on("llm.started", lambda **_kw: self._somebody(answering=True))
        bus.on("chat.started", lambda **_kw: self._somebody(answering=True))
        bus.on("llm.finished", lambda **_kw: self._somebody(answering=False))
        bus.on("chat.finished", lambda **_kw: self._somebody(answering=False))
        bus.on("lock.state", self._on_lock)
        bus.on("lock.opened", lambda **_kw: self._on_lock(locked=False))
        bus.on("digest.now", lambda folder="", **_kw: self._store().want(folder=folder or ""))
        bus.on("digest.not_now", lambda **_kw: self._store().not_now(self._documents_now()))
        bus.on("digest.said", lambda id="", **_kw: self._store().said(id))
        bus.on("digest.asked", lambda **_kw: self._store().asked_aloud(self._documents_now()))
        bus.on("digest.remove", lambda id="", **_kw: self._removed.add(id))

    # ----- Who else is at it -----

    def _somebody(self, heard=None, speaking=None, answering=None) -> None:
        if heard is not None:
            self._heard = heard
        if speaking is not None:
            self._speaking = speaking
        if answering is not None:
            self._answering = answering
        self._somebody_at = self._clock()

    def _on_lock(self, locked: bool = False, asked: bool = False, **_kw) -> None:
        self._locked = bool(locked)
        was = self._at_the_lock
        self._at_the_lock = bool(locked and asked)
        if self._at_the_lock or was:
            self._somebody_at = self._clock()

    def _busy(self) -> bool:
        if self._heard or self._speaking or self._answering or self._at_the_lock:
            self._somebody_at = self._clock()
            return True
        return False

    def _over(self) -> bool:
        return self._stop.is_set() or self._ends()

    def _gives_way(self) -> bool:
        return self._over() or self._busy() or (self.writing in self._removed)

    # ----- Started and stopped -----

    def _folder(self) -> Path:
        return self._data_dir or Path(config.DATA_DIR)

    def _store(self) -> digest.Digests:
        return digest.Digests(digest.folder(self._folder()))

    def _documents_now(self) -> list:
        return digest.documents_in(self._folder() / "input")

    @property
    def _asked_now(self) -> bool:
        """He asked for one (the page, or a spoken yes), and it is not begun: kept in the store, so a
        start of the app in between does not lose it."""
        return self._store().wanted()

    def _he_asked_for_this(self) -> bool:
        """He asked for one now: it is not begun yet, or it was begun and cut short, and is to go on.
        `wanted.json` is taken away when the writing begins, so a summary cut short keeps that he asked
        (`asked_now` on it). Without that, one asked for now with the overnight switch off never went on
        after it had given way."""
        if self._asked_now:
            return True
        cut = self._store().writing()
        return bool(cut and cut.get("asked_now"))

    def start(self) -> None:
        self.listen()
        unopened = self._store().unopened()
        if unopened:
            bus.emit("digest.ready", id=unopened)       # the face's light, after a start
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._watch, daemon=True, name="digest")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _watch(self) -> None:
        while not (self._stop.wait(LOOKS_EVERY_S) or self._ends()):
            try:
                self.look()
            except Exception as error:      # tried again at the next look
                print(f"[digest] The summary report could not be looked at: {type(error).__name__}")

    # ----- When -----

    def _documents(self):
        if self._documents_of is not None:
            return self._documents_of(self._folder())
        from ingest import api
        return api.Documents(self._folder())

    def due(self) -> str:
        """Why no summary is begun now, or "" when one is."""
        settings = self._settings
        if not self._loaded():
            return "the model is not loaded"
        asked_now = self._he_asked_for_this()
        if self._locked and self._store().writing() is None:
            return "she is locked"
        if not asked_now:
            if not settings.get("digest_on", False):
                return "it is switched off"
            hour = self._now().hour
            if not digest.in_hours(hour, settings.get("digest_from", digest.FROM_HOUR), settings.get("digest_to", digest.TO_HOUR)):
                return "it is not in his hours"
        if self._busy() or self._clock() - self._somebody_at < (SETTLES_S if asked_now else QUIET_S):
            return "somebody spoke to her a while ago"
        if self._reading():
            return "a document is being read through"
        return ""

    def look(self) -> Optional[str]:
        """Begin, or go on with, a summary if one is due; returns the id of the one written."""
        why_not = self.due()
        if why_not:
            return None
        store = self._store()
        documents = self._documents()
        if not documents.settled():
            return None
        asked_now = self._he_asked_for_this()
        cut_short = store.writing()
        # Resume a cut-short summary when he has not asked for a new one since (`wanted.json`) and the
        # documents are as they were. A summary asked for now keeps `asked_now` on it after `wanted.json`
        # is taken away, so that one is resumed too. A folder's report is compared with that folder's
        # documents; the overnight one, and "asks", with every document.
        resume = False
        if cut_short and not self._asked_now:
            folder = cut_short.get("folder") or ""
            now_documents = digest.documents_in(self._folder() / "input", folder)
            if not digest.changed_since(cut_short, now_documents):
                id = cut_short["id"]
                resume = True
                if cut_short.get("state") == digest.STOPPED:
                    store.update(id, state=digest.WRITING)
                    print(f"[digest] The summary report {id} goes on, at {int(cut_short.get('done') or 0)}%")
            else:
                store.update(cut_short["id"], state=digest.FAILED, why="the documents changed while it was written")
                cut_short = None
        if not resume:
            if cut_short:
                store.update(cut_short["id"], state=digest.FAILED, why="the documents changed while it was written")
            folder = store.wanted_folder() if asked_now else ""
            now_documents = digest.documents_in(self._folder() / "input", folder)
            if not now_documents:
                store.unwant()
                return None
            if store.last_made_of() is not None and not asked_now:
                of_all = digest.documents_in(self._folder() / "input")
                if store.asks(of_all):
                    if self._told_asks_for != of_all:
                        self._told_asks_for = of_all
                        bus.emit("digest.asks")
                        print("[digest] The documents changed since the last summary report: he is to be asked")
                return None
            id = store.begin(now_documents, self._now(), folder=folder)
            bus.emit("digest.begin", id=id)
            print(f"[digest] A summary report of {len(now_documents)} document(s) is begun: {id}")
        if asked_now:
            store.update(id, asked_now=True)
        store.unwant()
        return self._write(store, id, documents)

    def _write(self, store: digest.Digests, id: str, documents) -> Optional[str]:
        self.writing = id
        began, at_work = self._clock(), 0.0
        try:
            kept = store.one(id) or {}

            def said(step: str, done: int) -> None:
                store.update(id, step=step, done=done)
                bus.emit("digest.progress", id=id, done=done, step=step)

            def asked(system: str, user: str, tokens: int) -> Optional[str]:
                nonlocal at_work
                while True:
                    while self._gives_way() or self._clock() - self._somebody_at < SETTLES_S:
                        if self._over() or id in self._removed or not self._in_hours_or_asked(kept):
                            return None
                        if self._stop.wait(GIVES_WAY_LOOKS_EVERY_S):
                            return None
                    at = self._clock()
                    cut = []

                    def until() -> bool:
                        if self._gives_way():
                            cut.append(True)
                        return bool(cut)

                    over = []
                    answer = self._ask(system, user, max_tokens=tokens, temperature=THINKS_TEMPERATURE if THINKS_TOKENS else 0.0,
                                       again=False, until=until, thinking=THINKS_TOKENS, refused=over.append)
                    if over:
                        raise TooLong(over[0])      # not asked, for its length: the same however often it is asked
                    if cut or self._gives_way():
                        continue
                    at_work += self._clock() - at
                    return answer

            writer = Writer(asked, documents, self._folder(), said)
            result = writer.write({key: value for key, value in kept.items() if key != "id"})
            if id in self._removed:
                return None
            if result is None:
                so_far = {key: value for key, value in writer.kept.items() if key not in ("id", "state")}
                store.update(id, **so_far, state=digest.STOPPED,
                             took_s=round(float(kept.get("took_s") or 0) + self._clock() - began, 1))
                print(f"[digest] The summary report {id} gives way; it goes on when it may")
                bus.emit("digest.end", id=id, state=digest.STOPPED)
                return None
            took = round(self._clock() - began, 1)
            result.update(made=self._now().isoformat(timespec="minutes"), took_s=round(float(kept.get("took_s") or 0) + took, 1),
                          at_work_s=round(at_work, 1), title=f"What your documents say, {self._now():%-d %B}")
            result.pop("id", None)
            store.update(id, **result)
            if result["state"] == digest.READY:
                print(f"[digest] The summary report {id} is ready: {len(result.get('findings') or [])} finding(s), "
                      f"{result.get('left_out', 0)} sentence(s) left out for a figure, in {took:.0f} s")
                bus.emit("digest.ready", id=id)
            else:
                print(f"[digest] The summary report {id} could not be finished: {result.get('why')}")
            bus.emit("digest.end", id=id, state=result["state"])
            return id
        finally:
            self.writing = None
            if self._after is not None:
                self._after()

    def _in_hours_or_asked(self, kept: dict) -> bool:
        """Whether it may go on: he asked for it now, or it is on and in his hours."""
        if kept.get("asked_now"):
            return True
        return bool(self._settings.get("digest_on", False)) and digest.in_hours(
            self._now().hour, self._settings.get("digest_from", digest.FROM_HOUR), self._settings.get("digest_to", digest.TO_HOUR))


def _engine():
    from llm.engine import llm_engine
    return llm_engine


def _reading() -> bool:
    from llm.reads import reader
    return bool(reader.reading or reader.waiting())


# The app's own: started with the app (aura.py).
digester = Digester(lambda *asked, **how: _engine().chat_direct(*asked, **how),
                    loaded=lambda: _engine().loaded, reading=_reading,
                    after=lambda: _engine().instructions_again(),
                    ends=lambda: state.shutdown_requested, listens=False)
