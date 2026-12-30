"""Have her write the summary report of a scenario's documents, as she does on the puck, and count it.

    .venv-sim/bin/python tools/simulate/write_digest.py tools/simulate/business
    .venv-sim/bin/python tools/simulate/write_digest.py tools/simulate/case --maps

The documents go through the app's ingest, the LLM is loaded as the boot loads it, and the app's
writer (aura/llm/digest_writer.py) writes the summary with nothing to give way to. Then it is
counted by digest_score.py: how many of the things the scenario planted it names, and which of its
figures are in no document and were not worked out. With --maps the long documents are read
through for their maps first, as they would have been on a puck by night.

Output goes to scratch/digest/<time>/ (or --out): digest.json, score.json and app.log.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import simulate
from simulate import REPO, tell
import digest_score


def begun_from(earlier: Path, redo: str) -> dict:
    """What an earlier run's digest.json had, kept as far as the step `redo`: the plan is kept for
    "findings", and the plan and the findings for "sections"."""
    kept = json.loads(earlier.read_text())
    keep = {"state": "writing", "kind": kept.get("kind"), "topics": kept.get("topics") or []}
    if redo == "findings":
        keep["topics"] = [{**topic, "done": False} for topic in keep["topics"]]
        keep["findings"] = []
    else:
        keep["findings"] = kept.get("findings") or []
    return keep


def run(scenario: Path, out: Path, maps: bool, index: Path = None, begun: dict = None, settings: list = ()) -> dict:
    data = out / "data"
    simulate.use_data_folder(data)
    report: dict = {"scenario": str(scenario), "set": simulate.set_constants(list(settings))}
    if report["set"]:
        tell("Set for this run: " + ", ".join(f"{name} = {value!r}" for name, value in report["set"].items()))
    report["documents"] = simulate.index_documents(scenario, data, index)
    from llm.engine import llm_engine
    began = time.time()
    if not llm_engine.load():
        raise SystemExit(f"write_digest: the LLM did not load; see {out / 'app.log'}")
    tell(f"The LLM loaded in {time.time() - began:.1f} s.")
    simulate.read_through(report, maps)

    from ingest import api
    from llm import digest
    from llm.digest_writer import Writer

    def asked(system: str, user: str, tokens: int) -> str:
        from llm import digest_writer as w
        over = []
        answer = llm_engine.chat_direct(system, user, max_tokens=tokens, thinking=w.THINKS_TOKENS,
                                        temperature=w.THINKS_TEMPERATURE if w.THINKS_TOKENS else 0.0, refused=over.append)
        if over:
            raise w.TooLong(over[0])
        return answer

    writer = Writer(asked, api.Documents(data), data,
                    lambda step, done: tell(f"  {step}: {done} %"))
    began = time.time()
    kept = writer.write(begun or {"state": digest.WRITING})
    kept["took_s"] = round(time.time() - began, 1)
    return kept


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the summary report of a scenario's documents and count it.")
    parser.add_argument("scenario", type=Path, help="folder with documents/ and make_documents.py's PLANTED")
    parser.add_argument("--maps", action="store_true", help="read the long documents through for their maps first")
    parser.add_argument("--set", action="append", default=[], metavar="MODULE.NAME=VALUE",
                        help="for this run, give a constant of the app this value (JSON): llm.digest_writer.THINKS_TOKENS=0")
    parser.add_argument("--out", type=Path, help="folder for the output (must not exist)")
    parser.add_argument("--index", type=Path, metavar="FILE",
                        help="write of what an ingest made (an earlier run's data/embeddings/ingest.db, its maps beside it)")
    parser.add_argument("--from", dest="earlier", type=Path, metavar="DIGEST",
                        help="an earlier run's digest.json: its plan (and findings) are kept, and --redo is written again")
    parser.add_argument("--redo", choices=("findings", "sections"), default="sections",
                        help="with --from, the step written again and every one after it (sections: the passages "
                             "the findings came from are not there, so a figure must be in a finding)")
    arguments = parser.parse_args()
    out = (arguments.out or REPO / "scratch" / "digest" / time.strftime("%Y%m%d-%H%M%S")).resolve()
    out.mkdir(parents=True)
    tell(f"Output: {out}\nTimes are this machine's, not the board's.\n")
    with simulate.app_output_in(out):
        kept = run(arguments.scenario.resolve(), out, arguments.maps, arguments.index and arguments.index.resolve(),
                   arguments.earlier and begun_from(arguments.earlier, arguments.redo), arguments.set)
    simulate.the_model_is_let_go()
    (out / "digest.json").write_text(json.dumps(kept, indent=2) + "\n")
    if kept.get("state") != "ready":
        print(f"No summary: {kept.get('why')}. Details: {out}")
        return 1
    counted = digest_score.score(kept, arguments.scenario)
    (out / "score.json").write_text(json.dumps(counted, indent=2) + "\n")
    print()
    for section in kept["sections"]:
        print(f"{section['title']}\n{section['text']}\n")
    print(f"Named {len(counted['named'])} of {counted['planted']} planted things: {', '.join(counted['named']) or 'none'}")
    print(f"Figures: {counted['figures']}; in no document and not worked out: {', '.join(counted['not_in_documents']) or 'none'}")
    print(f"Sentences left out by the check: {kept.get('left_out', 0)}. Took {kept['took_s']:.0f} s. Details: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
