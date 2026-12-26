"""The upload page's folders as a browser runs them: documents kept in folders, and a report of one folder.

The user, 26 December, 03:32: "allow user to have a directory for documents uploaded with abikuty to make,
name, rename, delete folders. For example, a user could have a folder called "Business" and thats where all
business codumts are located. At that point user can select to build a report only on those documets by
selecting that directory". His answers that morning: folders in folders; a folder with documents in it asks,
when it is removed, whether they go too or are kept (then they are in the folder over it); documents are
moved from one folder to another; folders change the reports only.

The page runs against the real server (aura/device/upload.py, Aura connectivity's: `/folders/...`, `/move`,
`?folder=`), in Chrome without a window, let in the way a phone is. Every name is made up.

Skipped on a machine without Chrome, and so in the Linux container.
"""
import json
from datetime import datetime

from test_upload_page_in_a_browser import CHROME, Chrome, chrome, device, page, upload, pytestmark     # noqa: F401  the browser, and what skips

# What the Files view says of the folders, as somebody reads it.
LOOKS = """(() => {
  const rows = [...document.getElementById('documents').children].filter(row => row.tagName === 'DIV');
  return {
    here: document.getElementById('here').textContent,
    path: document.getElementById('path').hidden ? null : [...document.getElementById('path').children].map(e => e.tagName === 'BUTTON' ? '[' + e.textContent + ']' : e.textContent),
    tools: [...document.getElementById('tools').children].map(part => part.tagName === 'BUTTON' ? '[' + part.textContent + (part.disabled ? ', off' : '') + ']' : part.textContent),
    rows: rows.map(row => row.querySelector('input') ? ['typed: ' + row.querySelector('input').value, row.querySelector('span').textContent,
                                                        [...row.querySelectorAll('footer button')].map(b => b.textContent)]
                                                     : [row.className.split(' ')[0], row.children[0].textContent, row.children[1].textContent,
                                                        [...row.querySelectorAll('button')].map(b => b.getAttribute('aria-label') || b.textContent)]),
    none: (document.querySelector('#documents p') || { textContent: '' }).textContent,
  };
})()"""


def looks(page):
    return page.run(LOOKS)


def tap(page, within, words):
    """The thing to tap in `within` that says `words` (or is labelled so)."""
    assert page.run("(() => { const b = [...document.querySelectorAll(%s)].find(b => (b.getAttribute('aria-label') || b.textContent) === %s && b.getClientRects().length);"
                    " if (b) b.click(); return !!b; })()" % (json.dumps(within + " button"), json.dumps(words))), words


def type_name(page, name):
    page.run("(() => { const f = document.querySelector('#documents .name'); f.value = %s; f.dispatchEvent(new Event('input')); })()" % json.dumps(name))


def open_row(page, name):
    """A tap on a folder's row, away from its controls."""
    assert page.run("(() => { const row = [...document.querySelectorAll('#documents .folder')].find(r => r.children[0].textContent === %s);"
                    " if (row) row.querySelector('span').click(); return !!row; })()" % json.dumps(name)), name


def listed(page, script, what):
    page.run("showDocuments()")
    page.until(script, what)


def make(page, name):
    tap(page, "#tools", "New folder")
    type_name(page, name)
    tap(page, "#documents", "Make")
    page.until("!document.querySelector('#documents .naming')", "the folder, made")


# --- making, opening, renaming -------------------------------------------------------

def test_a_folder_is_made_named_and_opened_and_a_file_chosen_there_goes_into_it(page, device):
    assert looks(page)["tools"] == ["[New folder]"] and looks(page)["none"] == "No documents yet"
    tap(page, "#tools", "New folder")
    assert looks(page)["rows"] == [["typed: ", "New folder", ["Make", "Cancel"]]]
    assert page.run("document.activeElement.classList.contains('name')"), "the name is typed in at once"
    # A name the puck would not take is said at once, in the row.
    for name, why in (("", "Give it a name."), ("Tax/2025", "A name has no slash in it."), (".hidden", "A name does not begin with a dot.")):
        type_name(page, name)
        tap(page, "#documents", "Make")
        assert looks(page)["rows"][0][1] == why, name
    type_name(page, "Business")
    tap(page, "#documents", "Make")
    page.until("!document.querySelector('#documents .naming')", "the folder, made")
    assert (device.input / "Business").is_dir()
    assert looks(page)["rows"] == [["folder", "Business", "Empty", ["Rename Business", "Remove Business"]]]
    # One of that name already there: what the puck said, in the row that asked, with what was typed.
    tap(page, "#tools", "New folder")
    type_name(page, "Business")
    tap(page, "#documents", "Make")
    page.until("document.querySelector('#documents .naming span').textContent.startsWith('Not made')", "that it was not made")
    assert looks(page)["rows"][0] == ["typed: Business", "Not made: there is already something of that name", ["Make", "Cancel"]]
    tap(page, "#documents", "Cancel")

    open_row(page, "Business")
    assert looks(page)["here"] == "Business" and looks(page)["path"] == ["[Files]"]
    assert looks(page)["none"] == "Nothing in this folder yet"
    page.choose(("lease.txt", 200))
    page.until("[...document.querySelectorAll('#each b')].some(b => b.textContent === 'Business/lease.txt')", "the file, named by where it goes")
    page.until("document.querySelectorAll('#documents > div').length === 1", "the file in the folder's list")
    assert (device.input / "Business" / "lease.txt").is_file() and not (device.input / "lease.txt").exists()
    assert looks(page)["rows"][0][1] == "lease.txt", "named in its folder without the folder"

    # A folder in it, and the way back up from there.
    make(page, "Tax")
    assert (device.input / "Business" / "Tax").is_dir()
    open_row(page, "Tax")
    assert looks(page)["here"] == "Tax" and looks(page)["path"] == ["[Files]", "/", "[Business]"]
    tap(page, "#path", "Business")
    assert looks(page)["here"] == "Business"
    tap(page, "#path", "Files")
    assert looks(page)["here"] == "Files" and looks(page)["path"] is None
    assert looks(page)["rows"] == [["folder", "Business", "1 folder and 1 document", ["Rename Business", "Remove Business"]]]


def test_a_folder_is_renamed_in_its_row(page, device):
    (device.input / "Business").mkdir()
    (device.input / "Business" / "lease.txt").write_text("The lease ends in June.\n")
    listed(page, "document.querySelectorAll('#documents .folder').length === 1", "the folder")
    tap(page, "#documents", "Rename Business")
    assert looks(page)["rows"] == [["typed: Business", "Rename the folder", ["Save", "Cancel"]]]
    type_name(page, "Work")
    tap(page, "#documents", "Save")
    page.until("!document.querySelector('#documents .naming')", "renamed")
    assert (device.input / "Work" / "lease.txt").is_file() and not (device.input / "Business").exists()
    assert looks(page)["rows"] == [["folder", "Work", "1 document", ["Rename Work", "Remove Work"]]]


def test_a_folder_that_is_open_and_goes_away_takes_the_page_to_the_one_over_it(page, device):
    (device.input / "Business" / "Tax").mkdir(parents=True)
    listed(page, "document.querySelectorAll('#documents .folder').length === 1", "the folder")
    open_row(page, "Business")
    open_row(page, "Tax")
    (device.input / "Business" / "Tax").rmdir()
    listed(page, "document.getElementById('here').textContent === 'Business'", "the folder over it")


# --- removing ------------------------------------------------------------------------

def test_an_empty_folder_is_removed_after_one_question(page, device):
    (device.input / "Old").mkdir()
    listed(page, "document.querySelectorAll('#documents .folder').length === 1", "the folder")
    tap(page, "#documents", "Remove Old")
    assert looks(page)["rows"] == [["folder", "Old", "Remove this folder?", ["Remove", "Keep"]]]
    tap(page, "#documents", "Keep")
    assert looks(page)["rows"][0][2] == "Empty" and (device.input / "Old").is_dir()
    tap(page, "#documents", "Remove Old")
    tap(page, "#documents", "Remove")
    page.until("!document.querySelector('#documents .folder')", "the folder, gone")
    assert not (device.input / "Old").exists()


def test_a_folder_with_documents_asks_whether_they_go_too_or_are_kept_in_the_folder_over_it(page, device):
    for name in ("Business", "Receipts"):
        (device.input / name).mkdir()
        (device.input / name / "march.txt").write_text("Paid in March.\n")
    (device.input / "march.txt").write_text("Another March.\n")
    listed(page, "document.querySelectorAll('#documents .folder').length === 2", "the folders")
    tap(page, "#documents", "Remove Business")
    assert looks(page)["rows"][0] == ["folder", "Business", "Remove this folder? It has 1 document. Kept, what is in it goes to Files.",
                                      ["Remove them too", "Keep them", "Cancel"]]
    tap(page, "#documents", "Keep them")
    page.until("document.querySelectorAll('#documents .folder').length === 1", "the folder, gone")
    assert not (device.input / "Business").exists()
    assert (device.input / "march (2).txt").read_text() == "Paid in March.\n", "kept, with a name of its own beside the one there"
    tap(page, "#documents", "Remove Receipts")
    tap(page, "#documents", "Remove them too")
    page.until("!document.querySelector('#documents .folder')", "the folder, gone")
    assert sorted(p.name for p in device.input.iterdir()) == ["march (2).txt", "march.txt"]


# --- moving --------------------------------------------------------------------------

def test_documents_chosen_are_moved_into_a_folder(page, device):
    for name in ("lease.txt", "invoice.txt", "notes.txt"):
        (device.input / name).write_text("Made up.\n")
    (device.input / "Business" / "Tax").mkdir(parents=True)
    listed(page, "document.querySelectorAll('#documents > div').length === 4", "the folder and the three")
    tap(page, "#tools", "Select")
    assert looks(page)["tools"] == ["0 selected", "[Select all]", "[Move to, off]", "[Remove, off]", "[Done]"]
    page.run("[...document.querySelectorAll('#documents .pick')].filter(r => r.children[0].textContent !== 'notes.txt').forEach(r => r.click())")
    assert looks(page)["tools"][0] == "2 selected"
    tap(page, "#tools", "Move to")
    assert looks(page)["tools"] == ["Move 2 documents to", "[Business]", "[Business / Tax]", "[Cancel]"]
    tap(page, "#tools", "Business / Tax")
    page.until("document.getElementById('tools').firstChild.textContent === '2 documents moved to Business / Tax'", "what came of it")
    assert sorted(p.name for p in (device.input / "Business" / "Tax").iterdir()) == ["invoice.txt", "lease.txt"]
    assert [row[1:3] for row in looks(page)["rows"]][0] == ["Business", "1 folder and 2 documents"]
    assert [row[1] for row in looks(page)["rows"]] == ["Business", "notes.txt"]
    # In a folder, the top is a place to go to as well; and one that cannot go keeps them all where they were.
    open_row(page, "Business")
    open_row(page, "Tax")
    (device.input / "lease.txt").write_text("Another lease.\n")
    tap(page, "#tools", "Select")
    tap(page, "#tools", "Select all")
    tap(page, "#tools", "Move to")
    assert looks(page)["tools"] == ["Move 2 documents to", "[Files]", "[Business]", "[Cancel]"]
    tap(page, "#tools", "Files")
    page.until("document.getElementById('tools').firstChild.textContent.startsWith('Not moved')", "that they were not moved")
    assert looks(page)["tools"][0] == "Not moved: there is already something of that name"
    assert sorted(p.name for p in (device.input / "Business" / "Tax").iterdir()) == ["invoice.txt", "lease.txt"]
