#!/usr/bin/env python3
"""
Ask the app a scenario's questions in text and check what comes back.

    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/household
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/household --search
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/household --only 14,150
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/household --ask "Who is the plumber?" --ask "What is his number?"
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/household --in-a-row
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/new_device        # a device with no documents
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/advisor           # what is said to an advisor

simulate.py says each question to the microphone and so takes half a minute
a question. This one starts where the transcript arrives: the documents go
through the app's ingest, and each question goes to the app's LLM client as
text, which searches the documents and has the model answer. No microphone,
no Whisper, no speaker. It is the tool for a set of questions large enough
to measure the search and the answers with, a few seconds a question.

With --search the model is not loaded and nothing is answered: each
question is searched for as the app would, and only what the scenario says
about the passages is checked ("source", "passage"). That takes seconds for
the whole set.

The questions are the scenario's questions.json (described at the top of
simulate.py); only "ask" entries are asked. An entry that is a list is one
conversation: its questions are asked in order with what was said before.
Every other question starts a conversation of its own. Entries are numbered
from 1, the questions of a conversation 150.1, 150.2 and so on; --only asks
the entries with these numbers.

A device is asked one thing after another, about this and then about that,
and the model has the last few questions and answers before it each time.
--in-a-row asks so: the questions that are asked on their own, in a mixed
order that is the same every time, as one conversation that goes on. The
conversations of the scenario are left out. What a question gets wrong here
and not when it is asked alone, the turns before it did.

The app is told who the user is by a name in its settings (the upload page
sets it on the device), and the model is told it with each question. Here a
question's "user" is that name while it is asked, so the same "When does my
passport expire?" can be asked as two people; --user gives the name for the
questions that have none. Without either the app has no name, as on a new
device.

A question's "on" is the day it is asked on ("2026-04-20"): the app's clock
says that day while it is asked, at noon, so "this month" can be asked in a
month the documents have and in one they have not, whenever the set is run.
Without it the clock is this machine's.

To try another value of one of the app's settings without editing its file,
--set gives a constant of a module of the app a value for this run (the
value is JSON), before the documents are indexed:

    ... ask.py tools/simulate/household --set llm.engine.PASSAGES=5 --set rag.documents.PASSAGE_CHARS=400

With --index the scenario's documents are not indexed: the index at that
path is asked, a board's own data/embeddings/index.npz, which its ingest made
from what was uploaded to it. It is copied into the output folder, and the
board's data is not touched.

    ... ask.py scratch/whitepaper --index ~/LedgerAI/data/embeddings/index.npz

A question that names where in the document its answer is ("where": the
page, the paragraph, the sentence; simulate.py's top describes it) is also
told which sentence the answer most likely rests on, as the app's search
works it out (aura/rag/where.py), and the summary says how often the two are
the same page, the same paragraph and the same sentence.

The summary also says where the wait for the first sentence went: the
search, the model reading the prompt (to its first token) and the model
writing the sentence. What comes before and after on a device (the
listener's wait for silence, Whisper, the voice) is simulate.py's to measure.

Output goes to scratch/ask/<time>/ (or --out): report.json and app.log. Exit
code 1 if a question did not come out as expected.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import statistics
import sys
import time
from pathlib import Path

import simulate
from simulate import REPO, tell


def entries_of(scenario: Path, only: set[int]) -> list[tuple[str, dict, bool]]:
    """The questions to ask, each as (number, question, whether it begins a conversation)."""
    asked = []
    for number, entry in enumerate(simulate.questions_of(scenario), 1):
        if only and number not in only:
            continue
        if isinstance(entry, list):
            asked += [(f"{number}.{part}", question, part == 1) for part, question in enumerate(entry, 1)]
        elif "ask" in entry:
            asked.append((str(number), entry, True))
    return asked


def in_a_row(asked: list[tuple[str, dict, bool]]) -> list[tuple[str, dict, bool]]:
    """The questions that are asked on their own, mixed, as one conversation that goes on."""
    alone = [entry for entry in asked if "." not in entry[0]]
    random.Random(1).shuffle(alone)
    return [(number, question, place == 0) for place, (number, question, _) in enumerate(alone)]


def describe(result: dict, whole: bool) -> str:
    """One question's result as lines of the report: one line if it came out
    as expected, everything if it did not or `whole` is set."""
    answer = result.get("answer")
    asked = f'"{result["asked"]}"' + (f' (asked by {result["user"]})' if result["user"] else "")
    wrong = [check for check in result["checks"] if not check["ok"]]
    if not wrong and not whole:
        phrase = result.get("phrase")
        heard = phrase and (phrase["text"] if phrase["said"] else phrase.get("in_its_place"))
        said = (f'({heard}) ' if heard else "") + f'"{answer["text"]}"' if answer else (", ".join(
            f"{passage['score']:.2f} {passage['file']}" for passage in result["passages"]["found"]) + (
            "; not sure of them: she is asked without them first" if result["passages"].get("not_sure") else "")) or "nothing found"
        return f'{result["number"]:>6}  ok      {asked}  ->  {said}'

    lines = [f'{result["number"]:>6}  {"FAILED" if wrong else "      "}  {asked}']
    passages = result["passages"]
    if passages is None:
        lines.append("            the documents were not searched")
    else:
        lines.append(f"            passages: {simulate.in_words_of(passages)}, in {passages['search_s']:.2f} s")
        lines += [f"              {passage['score']:.2f}  {passage['file']}"
                  + (f" ({passage['where']})" if passage.get("where") else "") + f": {passage['text'][:100]}..."
                  for passage in passages["found"]]
    if result.get("phrase"):
        lines.append("            " + the_phrase(result["phrase"]))
    if answer:
        lines.append(f'            answer: "{answer["text"]}"' if answer["text"] else "            no answer from the LLM")
        lines += [f'            from: {simulate.in_words(rests)} of {rests["file"]} ({rests["score"]:.2f}): "{" ".join(rests["text"].split())[:100]}"'
                  for rests in answer.get("from", [])[:1]]
    if result.get("where"):
        lines.append("            the scenario names: " + " or ".join(
            simulate.in_words(place) for place in result["where"]["expected"]))
    lines += [f"            {'ok' if check['ok'] else 'FAILED'}: {check['what']}" for check in result["checks"]]
    return "\n".join(lines)


def the_phrase(phrase: dict) -> str:
    """The phrase the small model wrote for a question while its answer was worked out, in words, and
    the plain one that was said in its place when it might not be said."""
    if not phrase["text"]:
        return f'no phrase of the small model\'s ({phrase["why"]}); in its place: "{phrase["in_its_place"]}"'
    return (f'the phrase: "{phrase["text"]}", written in {phrase["written_s"]:.2f} s' + (
        "" if phrase["said"] else f', NOT said ({phrase["why"] or "the answer was there first"})'
        + (f'; in its place: "{phrase["in_its_place"]}"' if phrase.get("in_its_place") else "")))


def summary(results: list[dict], answered: bool) -> list[str]:
    """What the run showed, in a few lines."""
    def ok(result: dict, which: str) -> bool:
        return all(check["ok"] for check in result[which])

    lines = []
    with_passage = [result for result in results if result["search_checks"]]
    if with_passage:
        lines.append(f"Search:  the passage was found for {sum(ok(result, 'search_checks') for result in with_passage)} "
                     f"of {len(with_passage)} questions that name one.")
    took = [result["passages"]["search_s"] for result in results if result["passages"]]
    if took:
        lines.append(f"         A search took {statistics.median(took):.2f} s (the longest {max(took):.2f} s).")
    if answered:
        wrong = [result for result in results if not ok(result, "checks")]
        lines.append(f"Answers: {len(results) - len(wrong)} of {len(results)} came out as expected. Of the "
                     f"{len(wrong)} that did not, {sum(not ok(result, 'search_checks') for result in wrong)} "
                     "did not have the passage.")
        first = [result["answer"]["first_sentence_s"] for result in results if result["answer"]["first_sentence_s"]]
        if first:
            lines.append(f"         The first sentence came after {statistics.median(first):.2f} s "
                         f"(the longest {max(first):.2f} s).")
        timed = [result["answer"] for result in results if result["answer"].get("reading_s") is not None]
        if timed:
            def middle(name: str) -> str:
                took = [answer[name] for answer in timed]
                return f"{statistics.median(took):.2f} s (the longest {max(took):.2f} s)"
            lines += ["         Of that: the search " + middle("search_s") + ", the model reading the prompt "
                      + middle("reading_s") + ",",
                      "         the model writing its first sentence " + middle("writing_s") + ". A prompt was "
                      f"{statistics.median(answer['prompt_tokens'] for answer in timed):.0f} tokens, and the model "
                      f"wrote {statistics.median(answer['tokens_a_second'] for answer in timed):.1f} tokens a second."]
        first = [result["passages"] for result in results if result["passages"] and result["passages"].get("first_without")]
        if first:
            after = [passages["first_without_s"] for passages in first if passages["first_without"] == "did not know"]
            lines.append(f"Asked without the passages first, the search not being sure of them: {len(first)}. She answered "
                         f"{len(first) - len(after)} of them so, and nothing was read for those"
                         + (f"; for the other {len(after)} she did not know, which took {statistics.median(after):.2f} s "
                            f"(the longest {max(after):.2f} s) before the passages were read." if after else "."))
        lines += phrases_said(results)
        said = [result for result in results if result.get("to_be_kept") is not None]
        if said:
            to_keep = [result for result in said if result["to_be_kept"]]
            lines.append(f"Kept:    {sum(bool(result['kept']) for result in to_keep)} of the {len(to_keep)} things said that "
                         f"were to be kept, and {sum(bool(result['kept']) for result in said if not result['to_be_kept'])} "
                         f"of the {len(said) - len(to_keep)} that were not.")
    return lines + simulate.where_the_answers_came_from(results)


def the_phrase_of(wrote: dict, asked: str, heard: list, given: bool) -> dict | None:
    """What a report keeps of the phrase said while the answer to `asked` was worked out: what the small
    model `wrote` for it (llm/filler.py) and whether it was said, `heard` being the phrases that were said
    meanwhile and `given` whether she was given passages in the end. Also when she was not: what was read
    and did not have it is asked again without it, and the phrase was said while she read. And the plain
    phrase that is said without the small model being asked, when the search was not sure of what she
    reads (llm/client.py, NAMES_IT_ONLY_WHEN_SURE). None when nothing was written or said."""
    if wrote.get("question") == asked and (given or heard):
        return {"text": wrote["phrase"], "written_s": round(wrote["took_s"], 2),
                "said": bool(heard) and not wrote["why"], "why": wrote["why"],
                # the plain phrase she said in place of one that may not be said
                "in_its_place": heard[0] if heard and wrote["why"] else ""}
    if heard:
        return {"text": "", "written_s": 0.0, "said": False, "why": "the small model was not asked for one",
                "in_its_place": heard[0]}
    return None


def phrases_said(results: list[dict]) -> list[str]:
    """For how many of the questions that were given passages a phrase was said while the answer was worked
    out, how long the small model took to write it, why the others were not said, and for how many of
    those the plain phrase was said in their place."""
    given = [result for result in results if result["passages"] and result["passages"]["found"]]
    wrote = [result["phrase"] for result in given if result.get("phrase")]
    if not wrote:
        return []
    said = [phrase for phrase in wrote if phrase["said"]]
    plain = [phrase for phrase in wrote if phrase.get("in_its_place")]
    took = [phrase["written_s"] for phrase in wrote if phrase["text"]]
    lines = [f"Phrases: of the {len(given)} questions that were given passages, a phrase was said for "
             f"{len(said) + len(plain)} while the answer was worked out"
             + (f", the small model's own for {len(said)}" if plain else "")
             + (f". Written in {statistics.median(took):.2f} s (the longest {max(took):.2f} s)." if took else ".")]
    why: dict = {}
    for phrase in wrote:
        if not phrase["said"]:
            reason = (phrase["why"] or "the answer was there first").split(":")[0]
            why[reason] = why.get(reason, 0) + 1
    if why or len(wrote) < len(given):
        lines.append("         Not said: " + ", ".join(
            [f"{count} {reason}" for reason, count in sorted(why.items(), key=lambda one: -one[1])]
            + ([f"{len(given) - len(wrote)} not written when the answer was over"] if len(wrote) < len(given) else []))
            + (f". The plain phrase was said in place of {len(plain)}." if plain else ". Nothing is said in their place."))
    again = [result for result in results if result.get("phrase") and result["passages"]
             and result["passages"].get("with_them")]
    if again:
        lines.append(f"         A phrase was also said for {len(again)} that were read, did not have it, and were asked "
                     "again without the passages.")
    return lines


def kept_checks(question: dict, thing) -> list[dict]:
    """Whether a thing said was kept as the scenario expects, when the conversation had ended: "kept" (it
    is, or is not), "section" and "limit". `thing` is what the app keeps of it, or None."""
    outcome = []
    if "kept" in question:
        outcome.append({"what": "it is kept" if question["kept"] else "it is not kept",
                        "ok": (thing is not None) == bool(question["kept"])})
    if "section" in question:
        sections = question["section"] if isinstance(question["section"], list) else [question["section"]]
        outcome.append({"what": f'it is filed under {" or ".join(sections)}',
                        "ok": thing is not None and thing.section in sections})
    if "limit" in question:
        outcome.append({"what": "it is a limit" if question["limit"] else "it is no limit",
                        "ok": thing is not None and thing.limit == bool(question["limit"])})
    return outcome


def clock_for(question: dict):
    """What the app reads the day and the time off while `question` is asked: the machine's clock, or
    noon of the day the entry says ("on": "2026-04-20"), so that "this month" is the same month
    whenever the set is run."""
    if "on" not in question:
        return time.localtime
    day = time.strptime(f"{question['on']} 12:00", "%Y-%m-%d %H:%M")
    return lambda: day


def run(scenario: Path, asked: list[tuple[str, dict, bool]], out: Path, answered: bool, whole: bool,
        settings: list[str], user: str | None, index: Path | None = None, told: Path | None = None,
        maps: bool = False) -> dict:
    """Index the scenario's documents, or take the index at `index`, and ask the questions. What the user
    has told her of himself is what is in the folder `told`, or in the scenario's own told/, or nothing."""
    data = out / "data"
    simulate.use_data_folder(data)
    told = told or (scenario / "told" if (scenario / "told").is_dir() else None)
    if told:
        shutil.copytree(told, data / "told")
    from core.bus import bus
    from core.state import state
    from llm.client import LLMClient
    import llm.engine as engine_module
    from llm.engine import llm_engine
    from llm.engine import LLMEngine

    report: dict = {"scenario": str(scenario), "set": simulate.set_constants(settings)}
    if report["set"]:
        tell("Set for this run: " + ", ".join(f"{name} = {value!r}" for name, value in report["set"].items()))
    report["documents"] = simulate.index_documents(scenario, data, index)
    report["questions"] = []

    searches: list = []         # (from, to, passages) each time the app looks in the documents
    sentences: list = []        # (when, text) of each sentence of the reply
    phrases: list = []          # the phrase said while the answer is worked out, when one was
    LLMEngine.find = simulate.timed(LLMEngine.find, lambda start, end, found: searches.append((start, end, found)))
    not_read: dict = {}         # of a search, by when it began: how many passages it found that were not read
    LLMEngine._gives = simulate.timed(LLMEngine._gives, simulate.settled(searches, not_read))
    bus.on("llm.sentence", lambda text, **_: sentences.append((time.time(), text)))
    bus.on("llm.filler", lambda text, **_: phrases.append(text))
    from llm.filler import filler

    if answered:
        began = time.time()
        if not llm_engine.load():
            raise SystemExit(f"ask: the LLM did not load; see {out / 'app.log'}")
        tell(f"The LLM loaded in {time.time() - began:.1f} s.")
        simulate.read_through(report, maps)
    else:
        simulate.read_through(report, False)
        llm_engine.load_search()
    tell("")

    from llm.told import NOTHING_TO_FORGET, SHE_FORGOT, asks_to_forget, told as she_keeps
    if told:
        tell(f"What the user has told her: {len(she_keeps.things())} things, from {told}")
    report["told"] = len(she_keeps.things())

    client, earlier = None, []
    conversation: list = []         # (question, result) of the conversation that is going on

    def the_conversation_is_over() -> None:
        """As when nothing has been said for a while: she keeps what the user told her of himself
        (llm/keeps.py), and what the scenario says of that is checked."""
        if client is None or not answered:
            return
        began = time.time()
        client.keeper.over()
        took = time.time() - began
        for question, result in conversation:
            # (a sentence that leans on the one before it is kept with it, as one thing)
            thing = next((one for one in she_keeps.things() if question["ask"] in one.said), None)
            result["kept"] = thing and {"section": thing.section, "limit": thing.limit, "line": thing.line,
                                        "words": thing.words, "also": thing.also}
            result["to_be_kept"] = question.get("kept")
            more = kept_checks(question, thing)
            result["checks"] += more
            if more or thing:
                is_kept = (f'kept under {thing.section}{", a limit" if thing.limit else ""}: "{thing.line}" '
                           f'({", ".join(thing.words)}; {", ".join(thing.also)})' if thing else "not kept")
                wrong = [check["what"] for check in more if not check["ok"]]
                tell(f"{result['number']:>6}  {'NOT ' + '; '.join(wrong) if wrong else 'ok':<6}  {is_kept}")
        if conversation and any(result.get("kept") is not None or "kept" in question for question, result in conversation):
            report.setdefault("keeping_s", []).append(round(took, 2))
        conversation.clear()

    for number, question, begins in asked:
        if begins:
            the_conversation_is_over()
            client, earlier = LLMClient(), []
            # In the app the small model that writes the phrases has long been loaded when the first
            # question comes: the client is made as the boot ends.
            if client is not None and filler.is_running():
                filler.ready.wait(60)
        searches.clear()
        sentences.clear()
        phrases.clear()
        state.active_user_name = name = question.get("user", user)
        engine_module._local = clock_for(question)
        asked_at = time.time()
        forget = asks_to_forget(question["ask"]) if answered else None
        if forget is not None:
            # Told to forget something he told her: the conversation does that (dialog/conversation.py), and
            # nothing is asked of the model. What she says of it is the answer.
            says, thing = she_keeps.forgets(forget)
            waiting = client.forgot(forget)
            sentences.append((time.time(), SHE_FORGOT.format(said=waiting[-1])
                              if thing is None and waiting and says == NOTHING_TO_FORGET else says))
        elif answered:
            client.stream_chat(question["ask"])
        else:
            found = llm_engine.find(question["ask"], earlier)
            # What the search is not sure of counts as not read, for what is asked after it (llm/engine.py,
            # SURE_FROM): she is asked without it first, and nothing here says whether she would know.
            llm_engine.gave = [] if llm_engine.not_sure else found
        finished_at = time.time()
        earlier.append(question["ask"])

        result: dict = {"number": number, "asked": question["ask"], "user": name, "asked_at": asked_at,
                        "passages": None}
        if searches:
            start, end, found = searches[0]
            result["passages"] = {"search_s": round(end - start, 3), "found": simulate.passages_found(found),
                                  # What the search was not sure of (llm/engine.py, SURE_FROM): with the model, whether
                                  # she answered without it; with the search alone, that she would be asked so first.
                                  "not_read": not_read.get(start, 0),
                                  "not_sure": "" if answered else llm_engine.not_sure,
                                  "first_without": llm_engine.timing.get("first_without") if answered and forget is None else None,
                                  "first_without_s": round(llm_engine.timing.get("first_without_s", 0.0), 2)
                                  if answered and forget is None else 0.0,
                                  # ... and how she began when she did not know: what was written of it when she was stopped
                                  "first_without_said": llm_engine.timing.get("first_without_said", "")
                                  if answered and forget is None else "",
                                  # ... and when what was read did not have it, and she was asked again without it
                                  "with_them": llm_engine.timing.get("with_them") if answered and forget is None else None,
                                  "with_them_s": round(llm_engine.timing.get("with_them_s", 0.0), 2)
                                  if answered and forget is None else 0.0}
        if answered:
            result["answer"] = {"text": " ".join(text for _, text in sentences),
                                "first_sentence_s": round(sentences[0][0] - asked_at, 2) if sentences else None,
                                "finished_s": round(finished_at - asked_at, 2)}
            # Where the wait for the first sentence went, as the engine timed the reply.
            timing = llm_engine.timing if forget is None else {}
            # How many of the things he told her of himself it was given, his limits among them (llm/told.py).
            result["of_himself"] = llm_engine.of_himself + llm_engine.of_his_limits if forget is None else 0
            if sentences and "first_token_s" in timing:
                result["answer"].update(
                    search_s=round(timing["search_s"], 3),
                    reading_s=round(timing["first_token_s"] - timing["search_s"], 2),
                    writing_s=round(max(sentences[0][0] - asked_at - timing["first_token_s"], 0.0), 2),
                    prompt_tokens=timing["prompt_tokens"], tokens=timing["tokens"],
                    tokens_a_second=round((timing["tokens"] - 1) / timing["written_s"], 1) if timing["written_s"] else 0.0)
            if searches and result["answer"]["text"]:
                result["answer"].update(simulate.rests_on(result["answer"]["text"], searches[0][2], question["ask"]))
            # The phrase the small model wrote meanwhile (llm/filler.py), for a question that was given passages:
            # what it was, how long after it was asked for, and whether it was said (and why not).
            phrase = the_phrase_of(filler.wrote, question["ask"], phrases, bool(searches and searches[0][2]))
            if phrase:
                result["phrase"] = phrase
                if phrase["text"]:
                    filler.wrote = {}
        result["where"] = simulate.where_it_was(question, result)
        result["search_checks"] = simulate.checks(question, result, answered=False)
        result["checks"] = simulate.checks(question, result, answered=answered)
        if answered and "of_himself" in question:
            result["checks"].append({"what": "it is given what he told her of himself" if question["of_himself"]
                                     else "it is given nothing of what he told her of himself",
                                     "ok": bool(result["of_himself"]) == bool(question["of_himself"])})
        report["questions"].append(result)
        conversation.append((question, result))
        tell(describe(result, whole))
    the_conversation_is_over()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the app a scenario's questions in text and check the answers.")
    parser.add_argument("scenario", type=Path, help="folder with documents/ and questions.json")
    parser.add_argument("--search", action="store_true", help="search only: no LLM, nothing is answered")
    parser.add_argument("--ask", action="append", metavar="QUESTION",
                        help="ask this in place of the scenario's questions (given more than once: one conversation)")
    parser.add_argument("--only", metavar="N,N", help="ask only the entries with these numbers")
    parser.add_argument("--in-a-row", action="store_true",
                        help="ask the questions that are asked on their own as one conversation that goes on")
    parser.add_argument("--set", action="append", default=[], metavar="MODULE.NAME=VALUE",
                        help="for this run, give a constant of the app this value (JSON)")
    parser.add_argument("--user", metavar="NAME", help="the name the app has for the user, for the questions that give none")
    parser.add_argument("--index", type=Path, metavar="FILE",
                        help="ask this index (a board's data/embeddings/index.npz) in place of the scenario's documents")
    parser.add_argument("--told", type=Path, metavar="FOLDER",
                        help="what the user has told her of himself, as the app keeps it (a data/told/ folder)")
    parser.add_argument("--maps", action="store_true",
                        help="have her read the long documents through first, for their maps (aura/llm/reads.py)")
    parser.add_argument("--out", type=Path, help="folder for the report (must not exist)")
    arguments = parser.parse_args()
    if arguments.maps and arguments.search:
        parser.error("--maps needs the model that writes them, and --search loads none")

    if arguments.ask:
        asked = [(str(part), {"ask": text}, part == 1) for part, text in enumerate(arguments.ask, 1)]
    else:
        asked = entries_of(arguments.scenario, {int(number) for number in (arguments.only or "").split(",") if number})
        if arguments.in_a_row:
            asked = in_a_row(asked)
    out = (arguments.out or REPO / "scratch" / "ask" / time.strftime("%Y%m%d-%H%M%S")).resolve()
    out.mkdir(parents=True)

    tell(f"Output: {out}\nTimes are this machine's, not the board's.\n")
    with simulate.app_output_in(out):
        report = run(arguments.scenario.resolve(), asked, out, answered=not arguments.search,
                     whole=bool(arguments.ask), settings=arguments.set, user=arguments.user,
                     index=arguments.index and arguments.index.resolve(),
                     told=arguments.told and arguments.told.resolve(), maps=arguments.maps)

    simulate.the_model_is_let_go()
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    wrong = [result["number"] for result in report["questions"] if not all(check["ok"] for check in result["checks"])]
    print("\n" + "\n".join(summary(report["questions"], answered=not arguments.search)))
    print(f"{len(report['questions']) - len(wrong)} of {len(report['questions'])} questions came out as expected"
          + (f"; not: {', '.join(wrong)}" if wrong else "") + f". Details: {out}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
