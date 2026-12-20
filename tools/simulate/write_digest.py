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


def run(scenario: Path, out: Path, maps: bool) -> dict:
    data = out / "data"
    simulate.use_data_folder(data)
    report: dict = {"scenario": str(scenario)}
    report["documents"] = simulate.index_documents(scenario, data)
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
        return llm_engine.chat_direct(system, user, max_tokens=tokens, thinking=w.THINKS_TOKENS,
                                      temperature=w.THINKS_TEMPERATURE if w.THINKS_TOKENS else 0.0)

    writer = Writer(asked, api.Documents(data), data,
                    lambda step, done: tell(f"  {step}: {done} %"))
    began = time.time()
    kept = writer.write({"state": digest.WRITING})
    kept["took_s"] = round(time.time() - began, 1)
    return kept


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the summary report of a scenario's documents and count it.")
    parser.add_argument("scenario", type=Path, help="folder with documents/ and make_documents.py's PLANTED")
    parser.add_argument("--maps", action="store_true", help="read the long documents through for their maps first")
    parser.add_argument("--set", action="append", default=[], metavar="MODULE.NAME=VALUE",
                        help="for this run, give a constant of the app this value (JSON): llm.digest_writer.THINKS_TOKENS=0")
    parser.add_argument("--out", type=Path, help="folder for the output (must not exist)")
    arguments = parser.parse_args()
    out = (arguments.out or REPO / "scratch" / "digest" / time.strftime("%Y%m%d-%H%M%S")).resolve()
    out.mkdir(parents=True)
    tell(f"Output: {out}\nTimes are this machine's, not the board's.\n")
    with simulate.app_output_in(out):
        simulate.set_constants(arguments.set)
        kept = run(arguments.scenario.resolve(), out, arguments.maps)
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
