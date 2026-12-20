"""What a document treats, heading by heading (aura/ingest/matters.py)."""

import ingest_stand_ins  # noqa: F401  (puts aura/ on the path)

from ingest import matters  # noqa: E402

MINUTES = [("Minutes of the committee, 2025", "The committee meets monthly. It keeps these minutes."),
           ("Meeting of 13 May 2025", "Present: 8 members of the committee. The minutes were read."),
           ("Bees on plot 31", "Ruth Calloway of plot 31 asked to keep two hives of bees. Two neighbours wrote."),
           ("Bees on plot 31", "A second passage under the same heading."),
           ("Meeting of 12 August 2025", "Present: 7 members of the committee."),
           ("The fete, and the hosepipe ban", "The fete raised 1,126 after costs. A hosepipe ban is in force.")]


def test_headings_are_what_a_document_treats_where_they_name_more_than_its_parts():
    assert matters.headings(MINUTES, ["part 1 of 2", "part 2 of 2"]) == [
        "Minutes of the committee, 2025", "Meeting of 13 May 2025", "Bees on plot 31", "Meeting of 12 August 2025",
        "The fete, and the hosepipe ban"], "each once, in its order"


def test_a_documents_parts_or_its_times_are_no_matters():
    months = [("May 2026", "..."), ("May 2026", "..."), ("June 2026", "...")]
    assert matters.headings(months, ["May 2026", "June 2026"]) == [], "a conversation's months are its parts"
    sheets = [("March", "..."), ("April", "..."), ("May-June", "...")]
    assert matters.headings(sheets, ["March", "April", "May-June"]) == [], "a workbook's sheets are its parts"
    chapters = [(f"Chapter {n}", "...") for n in range(1, 15)]
    assert matters.headings(chapters, ["part 1 of 1"]) == [], "\"Chapter 3\" names nothing it treats"
    assert matters.headings([("Notes", "..."), ("Notes", "...")], ["part 1 of 1"]) == [], "one heading is no more than one part"


def test_each_heading_has_the_first_sentence_under_it():
    assert matters.under_headings(MINUTES, ["part 1 of 2", "part 2 of 2"], 3000) == [
        "Minutes of the committee, 2025: The committee meets monthly.",
        "Meeting of 13 May 2025: Present: 8 members of the committee.",
        "Bees on plot 31: Ruth Calloway of plot 31 asked to keep two hives of bees.",
        "Meeting of 12 August 2025: Present: 7 members of the committee.",
        "The fete, and the hosepipe ban: The fete raised 1,126 after costs."]


def test_in_little_room_the_sentences_are_shortened_and_no_heading_is_left_out():
    short = matters.under_headings(MINUTES, ["part 1 of 2", "part 2 of 2"], 260)
    assert [line.split(":")[0] for line in short] == matters.headings(MINUTES, ["part 1 of 2", "part 2 of 2"])
    assert len("\n".join(short)) <= 260 + 20 and short[2] == "Bees on plot 31: Ruth Calloway of plot ..."
    assert matters.under_headings(MINUTES, ["part 1 of 2", "part 2 of 2"], 100)[2] == "Bees on plot 31", \
        "with no room for a sentence, the heading alone"
