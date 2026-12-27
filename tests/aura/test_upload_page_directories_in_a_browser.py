"""Whole folders dropped or chosen on the upload page, as a browser runs them: they arrive with their folders.

The user, 27 December, 03:41: a whole directory dropped from the computer, its folders and subfolders matched
by Aura's; and at 03:44: "We should be prepared for thousands of documents to be dropped". The lead's task of
that morning asks: folders that are there already gone on with; same names replaced and said first; hidden
ones left out quietly, the rest that are left out counted, with which; before it goes, how many in how many
folders; one progress for the whole and not a row a file; going on after a lost connection or the same folder
dropped again, without sending what the puck has; Chrome's 100 entries a call read until none; 5,000 files.

What a browser gives for a dropped folder (`DataTransferItem.webkitGetAsEntry`, its reader's `readEntries`) is
stood in for by objects shaped as Chrome's, whose folders give at most 100 entries a call, as Chrome's do; the
drop is the page's own handler, and the files go to the real server (aura/device/upload.py) and are read by
the real ingest. Chrome without a window. Every name is made up. Safari and Firefox are not run.

Skipped on a machine without Chrome, and so in the Linux container.
"""
import json
import time

from test_upload_page_in_a_browser import CHROME, Chrome, chrome, device, page, upload, pytestmark     # noqa: F401  the browser, and what skips

# Stand-ins for dropped entries, and the page's drop given them. A tree is {name: text, or a dict for a folder}.
FAKES = """
window.fakeTree = (name, tree) => {
  if (typeof tree === 'string') return { name: name, isFile: true, isDirectory: false,
                                         file: (ok, failed) => setTimeout(() => ok(new File([tree], name, { type: 'text/plain' })), 0) };
  if (tree === null) return { name: name, isFile: false, isDirectory: true,
                              createReader: () => ({ readEntries: (ok, failed) => setTimeout(() => failed(new Error('no')), 0) }) };
  const inside = Object.entries(tree).map(([n, t]) => fakeTree(n, t));
  return { name: name, isFile: false, isDirectory: true, createReader: () => {
    let given = 0;
    window.readCalls = (window.readCalls || 0);
    return { readEntries: (ok, failed) => {
      const some = inside.slice(given, given + 100);         // at most 100 a call, as Chrome
      given += some.length; window.readCalls += 1;
      setTimeout(() => ok(some), 0);
    } };
  } };
};
window.dropTrees = trees => {
  const items = Object.entries(trees).map(([n, t]) => { const entry = fakeTree(n, t); return { kind: 'file', webkitGetAsEntry: () => entry, getAsFile: () => null }; });
  const e = new Event('drop', { cancelable: true });
  e.dataTransfer = { files: [], items: items };
  document.getElementById('drop').dispatchEvent(e);
};
"""

PLAN = """(() => { const plan = document.getElementById('plan'); if (plan.hidden) return null;
  const go = document.getElementById('plan-go');
  return { says: document.getElementById('plan-says').textContent,
           notes: [...document.getElementById('plan-notes').children].map(n => n.tagName === 'DETAILS'
              ? { fold: n.querySelector('summary').textContent, which: [...n.querySelectorAll('li')].map(l => l.textContent) } : n.textContent),
           go: go.hidden ? null : go.textContent, not: document.getElementById('plan-not').textContent }; })()"""

LOT = """(() => ({ all: document.getElementById('batch').hidden ? null : document.getElementById('all').textContent,
            rows: document.getElementById('each').children.length,
            again: document.getElementById('again').hidden ? null : document.getElementById('again').textContent,
            notes: document.getElementById('notes').textContent }))()"""


def dropped(page, trees):
    page.run(FAKES)
    page.run("dropTrees(%s)" % json.dumps(trees))
    page.until("!document.getElementById('plan').hidden && !document.getElementById('plan-go').hidden || "
               "document.getElementById('plan-not').textContent === 'Close'", "the plan of what was dropped")
    return page.run(PLAN)


def on_the_puck(device):
    return sorted(str(path.relative_to(device.input)) + ("/" if path.is_dir() else "") for path in device.input.rglob("*"))


def test_a_dropped_folder_arrives_with_its_folders_and_hidden_ones_are_left_out_quietly(page, device):
    plan = dropped(page, {"Projects": {"plan.txt": "The kitchen is done in May.\n",
                                       "Tax": {"2025.txt": "The return is due in April.\n", "scan.exe": "MZ",
                                               ".DS_Store": "x", "Locked": None},
                                       ".git": {"config.txt": "nothing"},
                                       "Empty": {}}})
    assert plan == {"says": "Send 2 documents in 4 folders to Files?",
                    "notes": [{"fold": "2 are left out", "which": ["Projects/Tax/scan.exe: file type not accepted",
                                                                   "a folder could not be read from the computer"]}],
                    "go": "Send", "not": "Cancel"}, "hidden ones are not counted or named; one that cannot be read is"
    page.run("document.getElementById('plan-go').click()")
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "both sent")
    assert on_the_puck(device) == ["Projects/", "Projects/Empty/", "Projects/Tax/", "Projects/Tax/2025.txt", "Projects/Tax/Locked/", "Projects/plan.txt"]
    device.read()
    page.run("showDocuments()")
    page.until("document.getElementById('all').textContent === '2 of 4 documents are ready'", "what came of them, the two in folders read")
    assert "scan.exe" in page.run("document.getElementById('each').textContent"), "which was not taken, when it is over"
    assert ".DS_Store" not in page.run("document.body.textContent")


def test_into_the_open_folder_a_folder_that_is_there_is_gone_on_with_and_same_names_are_said_first(page, device):
    (device.input / "Business" / "Projects").mkdir(parents=True)
    (device.input / "Business" / "Projects" / "plan.txt").write_text("An old plan.\n")
    device.read()
    page.run("showDocuments()")
    page.until("folders.includes('Business/Projects')", "the folders, listed")
    page.run("openFolder('Business')")
    plan = dropped(page, {"Projects": {"plan.txt": "A new plan.\n", "costs.txt": "The tiles cost 900.\n"}})
    assert plan["says"] == "Send 2 documents in 1 folder to Business?"
    assert plan["notes"] == ["1 takes the place of a document of the same name."]
    page.run("document.getElementById('plan-go').click()")
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "both sent")
    assert (device.input / "Business" / "Projects" / "plan.txt").read_text() == "A new plan.\n"
    assert (device.input / "Business" / "Projects" / "costs.txt").exists()
    assert not page.run(LOT)["notes"], "the folder that was there is no failure"


def test_cancel_sends_nothing_and_a_folder_of_nothing_to_send_says_so(page, device):
    plan = dropped(page, {"Pictures": {"cat.exe": "MZ", ".hidden.txt": "x"}})
    assert plan["says"] == "Make 1 folder in Files?" and plan["go"] == "Make them"
    page.run("document.getElementById('plan-not').click()")
    assert page.run(PLAN) is None and on_the_puck(device) == []


def test_a_folder_of_more_than_a_hundred_is_read_to_its_end_and_goes_with_one_bar(page, device):
    plan = dropped(page, {"Big": {f"note {n:03}.txt": f"Note {n}.\n" for n in range(250)}})
    assert plan["says"] == "Send 250 documents in 1 folder to Files?"
    assert page.run("window.readCalls") == 4, "100, 100, 50, and the call that gives none"
    page.run("document.getElementById('plan-go').click()")
    page.until("document.getElementById('all').textContent.startsWith('Sending ')", "on its way")
    going = page.run(LOT)
    assert going["rows"] == 0, "no row for each of 250"
    assert going["all"].endswith("left. Keep this page open until they are sent."), going["all"]
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "all sent")
    assert len(list((device.input / "Big").iterdir())) == 250
    assert page.run(LOT)["rows"] == 0


def test_a_lost_connection_goes_on_with_the_rest_and_the_folder_dropped_again_sends_only_the_rest(page, device):
    page.run(FAKES)
    # The connection goes after two files.
    page.run("""window.realSend = send; window.sends = 0;
      send = (f, folder, sent) => ++window.sends > 2 ? Promise.resolve({ why: 'the connection to Aura was lost', lost: true }) : realSend(f, folder, sent);""")
    tree = {"Trip": {f"day {n}.txt": f"Day {n} of the trip.\n" for n in range(1, 6)}}
    dropped(page, tree)
    page.run("document.getElementById('plan-go').click()")
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "two sent, three lost")
    device.read()
    page.run("showDocuments()")
    page.until("!document.getElementById('again').hidden", "what was not sent, once the two are read")
    assert page.run(LOT)["again"] == "Send 3 again"
    assert len(list((device.input / "Trip").iterdir())) == 2
    assert json.loads(page.run("localStorage.getItem('aura.sent')")) == ["Trip/day 1.txt", "Trip/day 2.txt"]
    # The same folder dropped again, as after the page was closed: only what the puck does not have goes.
    page.run("send = realSend; showDocuments()")
    page.until("listed.length === 2", "the two that went, listed")
    plan = dropped(page, tree)
    assert plan["says"] == "Send 3 documents in 1 folder to Files?"
    assert plan["notes"] == ["2 are on Aura already, and are not sent again."]
    page.run("document.getElementById('plan-go').click()")
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "the rest sent")
    assert len(list((device.input / "Trip").iterdir())) == 5
    page.until("localStorage.getItem('aura.sent') === null", "forgotten once all of it has gone")


def test_five_thousand_dropped_are_planned_quickly_and_a_folder_of_thousands_draws_two_hundred_rows(page, device):
    tree = {"Archive": {f"Year {y}": {f"letter {n:04}.txt": "A letter.\n" for n in range(500)} for y in range(2016, 2026)}}
    page.run(FAKES)
    began = time.monotonic()
    plan = dropped(page, tree)
    took = time.monotonic() - began
    assert plan["says"] == "Send 5000 documents in 11 folders to Files?"
    assert took < 10, f"planned in {took:.1f} s"
    page.run("document.getElementById('plan-not').click()")
    # The list of a folder with thousands draws a page of rows, and the rest when asked.
    (device.input / "Letters").mkdir()
    for n in range(3000):
        (device.input / "Letters" / f"letter {n:04}.txt").write_text("A letter.\n")
    page.run("showDocuments()")
    page.until("listed.length === 3000", "the 3,000, listed")
    assert page.run("(() => { const t = performance.now(); openFolder('Letters'); return performance.now() - t; })()") < 1000
    rows = page.run("document.querySelectorAll('#documents > div').length")
    more = page.run("(document.querySelector('#documents .more') || {}).textContent")
    assert (rows, more) == (200, "Show 200 more of 2800")
    page.run("document.querySelector('#documents .more').click()")
    assert page.run("document.querySelectorAll('#documents > div').length") == 400
    page.run("openFolder('')")
    assert page.run("[...document.querySelectorAll('#documents .folder span')].map(s => s.textContent)") == ["3000 documents"]
