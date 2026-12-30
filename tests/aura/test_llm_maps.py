"""Tests for the map of a document (aura/llm/maps.py): which documents have one, how a document is
cut into parts, where a map is kept and when it is no longer used. That the listing says how far a
reading is, is held to the new ingest's listing in tests/aura/test_llm_library.py.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_maps.py -q
"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from llm import about, maps                                                               # noqa: E402

A_CONVERSATION = {"kind": "conversation", "messages": 40, "people": {"Ana": 22, "Ben": 18}}


def of(file: str, count: int, chars: int = 300, headings=None, pages: int = 0) -> list:
    """`count` passages of `file`, each of `chars` characters, under `headings` (one for each, or
    one for all, or none), spread over `pages` pages."""
    def heading(number):
        return headings if isinstance(headings, str) else headings[number] if headings else ""
    return [{"file": file, "heading": heading(number), "text": (f"Sentence {number} of {file}. " * 50)[:chars - 1].strip(),
             "parts": [[0, number * pages // count + 1 if pages else None, number + 1, 1]]}
            for number in range(count)]


def test_a_long_document_and_a_conversation_are_to_have_a_map_and_a_short_one_or_one_that_was_not_read_none():
    passages = (of("paper.pdf", 12) + of("letter.txt", 11) + of("chat.html", 3) + of("locked.pdf", 20))
    files = {"paper.pdf": {}, "letter.txt": {}, "chat.html": {"facts": A_CONVERSATION},
             "locked.pdf": {"error": "it needs a password"}}
    assert maps.wanted(files, passages) == {"chat.html": 3, "paper.pdf": 12}
    assert maps.wanted({}, []) == {}


def test_a_document_is_cut_into_parts_of_about_the_same_length_none_longer_than_the_model_reads_at_once():
    its = of("paper.pdf", 40, chars=500)               # 20,000 characters: four parts
    parts = maps.parts_of(its)
    assert [(part["first"], part["last"]) for part in parts] == [(0, 9), (10, 19), (20, 29), (30, 39)]
    assert [part["called"] for part in parts] == ["part 1 of 4", "part 2 of 4", "part 3 of 4", "part 4 of 4"]
    assert all(len(maps.text_of(its, part)) <= maps.PART_CHARS for part in parts)
    # ... every passage in one part, in the document's order, and none twice
    assert [number for part in parts for number in range(part["first"], part["last"] + 1)] == list(range(40))
    # A document that fits in one part is one part.
    assert [(part["first"], part["last"]) for part in maps.parts_of(of("short.txt", 12, chars=100))] == [(0, 11)]
    assert maps.parts_of([]) == []


def test_a_part_begins_where_a_heading_does_when_one_begins_near_and_is_called_by_its_headings():
    headings = ["Who we are"] * 9 + ["Fees"] * 16 + ["Kiln hire"] * 5 + ["The studio"] * 10
    its = of("prospectus.md", 40, chars=500, headings=headings, pages=8)
    parts = maps.parts_of(its)
    # The even cut falls at 10, 20 and 30: "Fees" begins at 9 and "The studio" at 30, and nothing begins near 20.
    assert [(part["first"], part["last"]) for part in parts] == [(0, 8), (9, 19), (20, 29), (30, 39)]
    assert [part["called"] for part in parts] == ["part 1 of 4: Who we are", "part 2 of 4: Fees",
                                                  "part 3 of 4: Fees to Kiln hire", "part 4 of 4: The studio"]
    assert parts[0]["pages"] == [1, 2] and parts[-1]["pages"] == [7, 8]
    # The model is given each heading once, where it begins, and under it what stands there.
    text = maps.text_of(its, parts[2])
    assert text.startswith("## Fees\nSentence 20 of prospectus.md.") and text.count("## Fees") == 1 and "## Kiln hire\n" in text


def test_a_conversations_parts_are_its_months_and_a_long_month_is_several():
    its = (of("chat.html", 4, chars=500, headings="June 2025") + of("chat.html", 30, chars=500, headings="July 2025")
           + of("chat.html", 2, chars=500, headings="August 2025"))
    parts = maps.parts_of(its, conversation=True)
    assert [part["called"] for part in parts] == ["June 2025", "July 2025, part 1 of 3", "July 2025, part 2 of 3",
                                                  "July 2025, part 3 of 3", "August 2025"]
    assert [(part["first"], part["last"]) for part in parts] == [(0, 3), (4, 13), (14, 23), (24, 33), (34, 35)]
    assert parts[0]["pages"] is None
    # Its messages say their own day: the month is what the part is called, and is not written again.
    assert "##" not in maps.text_of(its, parts[1], conversation=True)


def test_a_map_is_kept_beside_the_index_and_is_made_when_what_the_whole_is_about_is_written(tmp_path):
    its = of("paper.pdf", 14)
    files = {"paper.pdf": {"size": 900, "mtime_ns": 5}}
    made = maps.new("paper.pdf", files["paper.pdf"], its)
    assert made["passages"] == 14 and made["whole"] is None and [part["about"] for part in made["parts"]] == [None]
    assert maps.missing(tmp_path, files, its) == ["paper.pdf"] and maps.made(tmp_path, files, its) == {}

    made["parts"][0]["about"] = "It is about a kiln."
    maps.save(tmp_path, made)
    # Still being made: it is found, to be gone on with, and is not used.
    assert maps.load(tmp_path, "paper.pdf", files["paper.pdf"], 14) == made and not maps.is_made(made)
    assert maps.missing(tmp_path, files, its) == ["paper.pdf"]

    made["whole"], made["section"] = "A paper about a kiln.", "work"
    maps.save(tmp_path, made)
    assert maps.made(tmp_path, files, its) == {"paper.pdf": made} and maps.missing(tmp_path, files, its) == []
    # In the folder of the index, under a name that is not the document's, and nothing left beside it.
    assert [file.parent for file in maps.maps_dir(tmp_path).iterdir()] == [tmp_path / "embeddings" / "maps"]
    assert all("paper" not in file.name and file.suffix == ".json" for file in maps.maps_dir(tmp_path).iterdir())


def test_workbook_layout_invalidates_a_map_even_at_the_same_passage_count_and_after_a_move(tmp_path):
    name = "sales.xlsx"
    before = {"size": 1800, "mtime_ns": 5}
    after = {**before, "facts": {"sheet_layout": "1"}}
    old = {**maps.new(name, before, of(name, 14)), "whole": "Old layout."}
    maps.save(tmp_path, old)
    assert maps.load(tmp_path, name, after, 14) is None
    moved = "Work/sales.xlsx"
    assert maps.made(tmp_path, {moved: after}, of(moved, 14)) == {}
    current = {**maps.new(name, after, of(name, 14)), "whole": "New layout."}
    maps.save(tmp_path, current)
    assert maps.load(tmp_path, name, after, 14) == current
    assert maps.made(tmp_path, {moved: after}, of(moved, 14))[moved]["whole"] == "New layout."


def test_the_map_of_a_document_moved_to_a_folder_goes_with_it(tmp_path):
    """The user, 26 December: documents are moved from one folder to another. Reading a long one through
    again took the Orin NX fourteen minutes."""
    files = {"paper.pdf": {"size": 900, "mtime_ns": 5}}
    made = {**maps.new("paper.pdf", files["paper.pdf"], of("paper.pdf", 14)), "whole": "A paper.", "section": "work"}
    maps.save(tmp_path, made)
    moved = {"Work/Papers/paper.pdf": {"size": 900, "mtime_ns": 5}}
    its = of("Work/Papers/paper.pdf", 14)
    assert maps.made(tmp_path, moved, its) == {"Work/Papers/paper.pdf": {**made, "file": "Work/Papers/paper.pdf"}}
    assert [file.name for file in maps.maps_dir(tmp_path).iterdir()] == [maps.map_file(tmp_path, "Work/Papers/paper.pdf").name]
    assert maps.tidy(tmp_path, moved, its) == 0 and maps.missing(tmp_path, moved, its) == []


def test_a_map_is_not_given_to_another_document_of_the_same_size(tmp_path):
    files = {"paper.pdf": {"size": 900, "mtime_ns": 5}}
    maps.save(tmp_path, {**maps.new("paper.pdf", files["paper.pdf"], of("paper.pdf", 14)), "whole": "A paper.", "section": "work"})
    for other in ({"Work/paper.pdf": {"size": 900, "mtime_ns": 6}},     # written at another moment: another file
                  {"Work/paper.pdf": {"size": 901, "mtime_ns": 5}}):
        assert maps.made(tmp_path, other, of("Work/paper.pdf", 14)) == {}
    assert maps.made(tmp_path, {"Work/paper.pdf": {"size": 900, "mtime_ns": 5}}, of("Work/paper.pdf", 15)) == {}, "other passages"
    assert maps.tidy(tmp_path, {"Work/paper.pdf": {"size": 900, "mtime_ns": 6}}, of("Work/paper.pdf", 14)) == 1


def test_a_map_is_of_the_file_as_it_was_read_and_is_removed_when_the_file_changes_or_is_gone(tmp_path):
    its = of("paper.pdf", 14)
    files = {"paper.pdf": {"size": 900, "mtime_ns": 5}}
    made = {**maps.new("paper.pdf", files["paper.pdf"], its), "whole": "A paper.", "section": "work"}
    maps.save(tmp_path, made)
    assert maps.tidy(tmp_path, files, its) == 0 and maps.made(tmp_path, files, its)

    changed = {"paper.pdf": {"size": 901, "mtime_ns": 6}}
    assert maps.made(tmp_path, changed, its) == {} and maps.missing(tmp_path, changed, its) == ["paper.pdf"]
    assert maps.made(tmp_path, files, of("paper.pdf", 15)) == {}          # read another way: other passages
    assert maps.tidy(tmp_path, changed, its) == 1 and list(maps.maps_dir(tmp_path).iterdir()) == []

    maps.save(tmp_path, made)
    assert maps.tidy(tmp_path, {}, []) == 1                                  # the document was removed
    maps.save(tmp_path, made)
    map_file = maps.map_file(tmp_path, "paper.pdf")
    map_file.write_text(map_file.read_text()[:40])                           # half a file
    assert maps.load(tmp_path, "paper.pdf", files["paper.pdf"], 14) is None
    assert maps.tidy(tmp_path, {}, []) == 1 and maps.tidy(tmp_path / "nowhere", {}, []) == 0


def test_whoever_has_read_the_maps_can_tell_that_one_was_written_or_removed_since(tmp_path):
    """Also when two are written within one tick of the disk's clock, which leaves the folder's time
    as it was: in a Linux container the search did not see a map that was written a moment after
    another (17 December)."""
    assert maps.as_they_are(tmp_path) == ()
    its = of("paper.pdf", 14)
    made = maps.new("paper.pdf", {"size": 900, "mtime_ns": 5}, its)
    seen = [maps.as_they_are(tmp_path)]
    for whole in (None, "A paper.", "A paper about kilns.", "A paper about kilns."):
        maps.save(tmp_path, {**made, "whole": whole})
        seen.append(maps.as_they_are(tmp_path))
        assert seen[-1] == maps.as_they_are(tmp_path)                      # looked at twice, it is the same
    assert all(before != after for before, after in zip(seen, seen[1:])), "each writing is another file"
    maps.note(tmp_path, {"paper.pdf": {"read_through": 0.5, "ready_in_s": 9}})
    assert maps.as_they_are(tmp_path) == seen[-1], "how far a reading is, is no map"
    maps.map_file(tmp_path, "paper.pdf").unlink()
    assert maps.as_they_are(tmp_path) == ()


def test_how_far_a_reading_is_is_noted_for_whoever_lists_the_documents(tmp_path):
    assert maps.noted(tmp_path) == {}
    maps.note(tmp_path, {"paper.pdf": {"read_through": 0.25, "ready_in_s": 140}, "chat.html": {"read_through": 0.0, "ready_in_s": None}})
    assert maps.noted(tmp_path) == {"paper.pdf": {"read_through": 0.25, "ready_in_s": 140},
                                    "chat.html": {"read_through": 0.0, "ready_in_s": None}}
    # The note is no map, and is not removed with the maps of documents that are gone.
    assert maps.tidy(tmp_path, {}, []) == 0 and maps.noted(tmp_path)
    maps.note(tmp_path, None)
    assert maps.noted(tmp_path) == {} and not maps.note_file(tmp_path).exists()
    maps.note(tmp_path, None)                                                # no note to remove: nothing happens
    maps.note_file(tmp_path).write_text("[1, 2")
    assert maps.noted(tmp_path) == {}


def test_the_passage_about_a_document_says_what_it_is_about_where_it_has_a_map():
    its = of("paper.pdf", 14, pages=5, headings="Kilns")
    without = about.passages(its)[1]["text"]
    assert "What it is about" not in without
    written = about.passages(its, {}, {"paper.pdf": {"whole": "A paper about wood-fired kilns.\nIt compares three."}})[1]["text"]
    assert written.splitlines()[:2] == ["paper.pdf is one of my documents: a PDF of 5 pages.",
                                        "What it is about: A paper about wood-fired kilns. It compares three."]
    assert written.splitlines()[2:] == without.splitlines()[1:]             # and then as it was
    # A map of another document, or one with nothing written of the whole, changes nothing.
    assert about.passages(its, {}, {"other.pdf": {"whole": "x"}, "paper.pdf": {"whole": ""}})[1]["text"] == without


def test_the_sections_are_one_word_each_and_the_last_is_for_anything_else():
    keys = [key for key, _name, _holds in maps.SECTIONS]
    assert len(set(keys)) == len(keys) and all(key.isalpha() and key.islower() for key in keys)
    assert keys[-1] == maps.OTHER and "people" in keys
    assert json.dumps(maps.SECTIONS)                                         # plain text, as the model is told it
