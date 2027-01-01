"""What the watch face shows, worked out from what the app does.

The face (Face.qml) draws a mode and two texts. This module keeps them: it
is told every event of the bus that matters, and what the user opened and
closed on the screen, and says what the face shows after it. No Qt here;
screen.py hands it the events and the taps and sets what it says on the face.

    mode        boot        she is starting: her name, and the ring as far
                            round as she has come
                rest        waiting for the wake phrase
                listening   the wake phrase was heard; the user's words are
                            still to come, or have just been written down
                thinking    the answer is being worked out
                speaking    Aura is saying something
                after       she has finished; the conversation stays on the
                            face for a while
                asleep      she was told to sleep: the face is dark until she
                            is spoken to or the screen is tapped
                locked      she is locked (boot/lock.py): the lock's page, which
                            says what opens her; or dark, as when she sleeps,
                            once nobody has been there for a while (`asked`)
                unlocking   she was opened this moment: the lock on the page
                            opens, and then the face is there
                shutdown    she was told to shut down: the seconds that are
                            left, and the ring going as they go
                off         the seconds are over: dark, and the power goes
                erasing     a reset was asked for and confirmed: the seconds
                            that are left until everything is erased
                erased      it is: the app ends, and starts again as a new
                            device
    heard       what the user said that was given to her to answer, as
                Whisper wrote it
    answer      the sentence of her answer to it that she is saying, or
                said last
    level       how loud her voice is at this moment, 0 to 1
    muted       the microphone is off
    progress    how far round the ring is, 0 to 1: while she starts, as far
                as she has come; while she shuts down, as much as there will
                be left of the time when the second that is running ends
    status      while she starts: what she is doing, in a few words
    asked       locked: the lock's page is up. It is for a minute from the
                last sign of somebody (the app says when), and the face is
                dark once it is not
    proof       locked: what the page asks for, "voice" or "passcode"
    keys        locked: digits can open her, so the page has the keypad, or
                the way to it when it asks for the voice
    hears       locked: a voice can open her, and is listened for
    keying      locked: the keypad is on the page
    seconds     while she shuts down: the seconds that are left
    restarting  what she counts the seconds to is a restart
    page        the page that is open over the face: "settings" (four rows,
                each of which opens a page: "general", "wifi", "security",
                "power"; and a fifth, "memory", once the app has said what
                she keeps), "report" (which General opens: a Telegram handle,
                then what went wrong, then it is sent), "zone" (which General
                opens too: the time zone), "files", "sound" (how loud she
                speaks, which the loudspeaker's control opens), or ""
    report      while that page is open: "handle" (the Telegram name is being
                typed), "listening", "noting" (what was said is with Whisper:
                the user tapped Done, or the recording ended by itself),
                "typing" (the words are being typed, or what was heard put
                right), "ready" (the words are there to be sent), "missed"
                (nothing was heard), "sending", "sent" or "saved"; ""
                otherwise
    begun       while it listens for a report: something has been said, so
                the page says that she goes on listening (a report is
                listened to through pauses, and "Done" ends it)
    words       those words, as they were heard or typed, or why a handle was
                not taken
    handle      the Telegram name that goes with the report
    own         the user's own goes with it too: his recent conversations,
                the summary reports and the maps of his documents. Off each
                time the page opens and after a report is sent
    update      the commit of a pack that is ready to be put in place, or ""
    updateSays  where the update stands, as the General page's row says it
                ("Up to date" only when the app has looked and found nothing
                newer); "" until the app has said
    volume      how loud the loudspeaker is set, 0 to 100, for the sound page
    lock        she is locked when she starts
    unlocks     what opens her then: "voice" or "passcode"
    coded       she has a passcode
    voiced      she has learned a voice
    securing    where a change on the Security page has got to, which the app
                says: "prove" (what opens her is asked for first), "new" (a
                new passcode), "again" (the same once more), "voice" (the
                voice is learned anew); "" while the page shows its rows
    proves      what "prove" asks for: "voice" or "passcode"
    prompt      what the app says of it: what to say, or why what was said
                or typed was not taken; locked, what the lock says of the
                last thing said or typed ("Voice not recognized")
    denied      the prompt says why not
    attempt     counts each thing the app has said of what was typed, so the
                keypad is emptied
    setup       she is being set up for the first time: the name's keys, each
                with a control that goes on; then the time zone, if the app
                has said which there are; then the passcode, which is not
                passed over; then the Security page's rows, with that control
    gated       the lock has said whether what is said to her open is held
                to her owner's voice: General has a row for it
    ownerOnly   and it is, as the row's switch shows it
    ownerWhy    what came of the last tap on it when nothing did
    zone        the time zone the board is in, as the app names it
                ("America/Chicago"); "" until the app has said
    zoneIs      its place, as it is written ("Chicago"), for General's row
    zoneOffset  and how far it is from UTC now ("UTC−6"); "" if not known
    seek        on the zone's page a place is looked for by its name:
                "typing" while the keys are up for it, "found" while the
                places that have what was typed are listed; "" otherwise
    sought      what was typed of the name
    found       how many places have it
    foundSays   and what the page says of that ("12 places", the one
                place's name, "No place of that name")
    region      on the zone's page: the region whose places are listed
                ("America"), or "" while the regions are
    regionIs    and how that region is written ("Americas")
    places      what the page lists: each its "name" (a region's, or a
                zone's as the app names it), what it "says" ("Americas",
                "Buenos Aires, Argentina"), its "detail" (a place's offset),
                whether it "opens" (a region does) and whether it is "chosen"
                (the zone in force, or the region that has it); the places
                that were found, while those are listed; [] while the page
                is not open
    zoning      the place that was tapped and is being set, as it is written,
                until the app says it is or why not; or ""
    zoneWhy     why the last one was not set, in words
    offered     in the first setup: the page shows the zone the board has,
                to be kept or changed, in place of the list
    remembers   the app has said what she keeps of what the user told her
                of himself: the settings have a row for it, and it has a page
    keeping     she keeps what she is told (the setting); off, nothing new
                is kept, and what is kept is still used
    told        how many things are kept, in all
    folder      on that page: the section whose things are listed ("health"),
                or "" while the sections are
    folderIs    and how that section is written ("Health and food")
    things      what the page lists: each its "name" (a section's key, or a
                thing's number, written), what it "says" (the section's name,
                or his own words), its "detail" (how many things, or the day
                it was told), whether it "opens" (a section does), whether
                it is a "limit" (a thing he cannot have or does not do) and
                whether it is "going" (asked to be forgotten, and the app has
                not answered yet); [] while the page is not open
    thing       the thing that is shown alone, with the control that forgets
                it: its number, written, or ""
    thingSays   his words, whole; thingTold, the day he said them ("Told on
                15 December 2026"); thingLimit, it is a limit
    everything  the page asks whether everything is to be forgotten: said
                what goes, and a control that does nothing unless it is held
    toldSays    the line under the page's name: what the list is, how many
                things the section has, or that some are being forgotten
    toldWhy     what came of the last thing asked when nothing did: it was
                not forgotten
    networks    the Wi-Fi networks there are: each its "name", its "bars" (1 to
                3), whether it is "locked" (it wants a password) and whether
                the device is "joined" to it. The one it is on comes first,
                then the strongest
    network     the name of the one the device is on, or ""
    address     the device's address on it
    radio       the Wi-Fi is switched on
    looking     the networks have been asked for and none is known yet
    choosing    the name of the network whose password is being typed, or ""
    step        what the keys are up for on the Wi-Fi page: "name" (of a network
                that does not say its name, typed: "Other network"), "user" (an
                office network's user name, before its password), "password",
                or "" while the list is shown
    hidden      the network that is being typed for was named by the user
    signIn      the network the device is on holds it back until a page is
                confirmed in a browser ("wifi.online" "portal")
    online      what the app last said of the internet on that network
                ("full", "portal", "limited", "none", "unknown"), or ""
    portal      the page to confirm, which the "portal" page shows, or ""
    about       the name of the network the device is on, while the page shows
                it alone, with the control that forgets it; or ""
    joining     the name of the network that is being joined, or ""
    refused     why the last one was not joined, in words, until something else is tried
    files       what the files page shows: "connect" (which of a phone or a
                computer, then that one's QR code once the room is confirmed,
                or the address and the six digits once it is) or "documents" (the ones the
                device has); "" while the page is not open
    way         of "connect": "" asks which, "phone" or "computer"
    where       the address a computer types, without a port (the page
                answers on the ports a browser asks by itself): the puck's
                name and ".local" once one is set ("kitchen.local"),
                otherwise the name it is announced under, or the numbers.
                "" while on no network
    puck        that name, as the settings' Name row has it, or ""
    user        the user's name as the app has it ("Elena Marsh"), or ""
    whose       the name the keys are up for: "puck" or "user"
    qr          the QR code a phone's camera is pointed at, row by row ("1"
                is a dark module); [] when there is none
    code        the six digits a computer's browser asks for, as they are
                read out ("418 205"), or ""
    connected   what was let in since the page was opened: "phone",
                "computer" or ""
    paired      how many phones and computers are let in, in all
    documents   the rows of the folder that is open: its folders ("state"
                "folder", and what is in it), then its documents, each its
                "name" (the whole path), the "label" its row shows, its
                "state" ("ready" to be asked about, "reading", "through":
                she reads it through, or it waits for that, or "refused":
                nothing could be made of it) and what the page "says" of it
    within      the folder the files page has open, by its path; "" for the
                top. A tap on a folder's row opens it, and the way back goes
                up one
    putOff      how many documents she was told to read through later ("Read
                them later"), which she reads while she is asleep; the top
                of the list has a row that has her read them now
    readNow     that row was tapped, and they are still put off
    removing    the name of the document the page shows alone, with the
                control that removes it; or ""
    picking     the documents are being chosen, to be removed together
                ("Select" under the list, or the bin at a row's end): a tap
                on one chooses it, where otherwise it shows it alone
    picked      the names of the ones that are chosen
    many        the page asks whether the chosen ones are to be removed
                ("Remove 12 documents?"); with one chosen it shows that
                one alone instead, as ever
    filesSay    what the page says over the list in place of what is let in:
                how many are chosen, that so many are being removed, and
                what came of it; while she reads documents through, about
                when she is ready; or ""
    reading     she is reading long documents through and answers nothing
                until she has (llm/reads.py): at rest the face says so in the
                clock's place, with the ring as far round as she has read
    readSays    what she is reading ("Reading your document")
    readyIn     and about when she is ready, as she says it herself ("Ready
                in about 4 minutes")
    readFar     how far she is, 0 to 1
    readLater   what the control under them says: "Read it later", or "Read
                them later"; tapped, she is told to stop
    readEnding  it was tapped, and the app has not yet said that she stopped

A page is opened and closed by the user (open, back). It also closes by
itself: when the wake phrase is heard, since what is said then is shown on
the face (but not while a password is being typed, or something on the
Security page is being changed); when she goes to sleep or is told to shut
down; and when nobody has touched it for a while (but not the files page
while it shows what a phone is let in with: whoever opened it is looking
for the phone). The sound page closes after a few seconds: it is one
control, moved and left.

What opens her, and whether she is locked, is the app's to keep and to
check: the face shows what the app says ("security.state") and passes on
what is tapped and typed. Nothing on the Security page changes by a tap
alone; the app answers each with what it wants next ("security.asked"). The
digits of a passcode go to the app once, as they are typed, and are kept
nowhere here.

Whether she answers her owner's voice only, where she is open, is the lock's
too, and its row is on General (the user, 16 December, of the voice gate:
"this should also be a toggel in settings menu, myabe under general?"). The
row is there once the lock has said how that stands ("security.state" with
"owner_only"; General asks, "security.look"): a lock that knows no such
thing has no row. Its switch moves under the finger, as the Memory page's
does, and asks for what it then shows ("security.owner_only"); what the lock
says next is how it stands, and if it says nothing within six seconds the
switch goes back and the page says that it was not changed. A device that
has learned no voice has nothing to hold anything to: the row says so and
has no switch, and a tap on it asks for nothing.

Only a conversation is in the two bubbles (the user at the panel, 14
December: "only direct repsonses to questions asked shoulnd appear in
thread as fontonuaiton of conversation being had. any speech that spart of
UX, should not"; he had seen "Shutdown cancelled." there, and the line that
ends the learning of a voice). What the user said is shown once it has been
given to her to answer ("llm.started", which has the words), and not when
it was written down: a command, a word that was let pass and a noise taken
for a word are not a conversation. Of what she says, the sentences of her
answer to it are shown, and nothing else she says: her welcome, her
greeting when she wakes, what she says of sleep, of a shutdown that was
called off, of the lock and of a voice she has learned. While she says
those the face is the one of her speaking, the ring moving with her voice,
with no bubble; what an earlier conversation left on the face goes.

The speaker says each sentence as its sound begins ("tts.sentence") and not
whose it is. The face tells an answer's by when it is said: from the moment
a question is given to her ("llm.started") to the end of the speech that
follows it ("tts.finished" once the reply is all written). Speech that
begins while no reply is being written is something else. That holds
while nothing else is given to the speaker in the middle of an answer; a
line said so would be taken for a sentence of it. One thing is said so: a
shutdown, a restart or her sleep asked for at the screen while she answers
does not stop the reply, and what she says of it comes among the answer's
sentences. The count, or the sleep, takes the conversation off the face,
and what is left of that answer goes with it: said, and not shown.

One sentence of an answer is told from the others: the phrase she says while
the answer is worked out ("llm.filler", which has its words; "Let me
summarize your expenses."). It is shown while she says it, as the answer's
sentences are. When she has said it and the answer is still to come, her
bubble has the dots again, until the answer's first sentence is heard: the
user at a puck (15 December) saw the phrase stand in the bubble for the
eleven seconds the answer took, "frozen", where he expected the dots. A
sentence of the answer itself stays while the next is waited for.

Locked, there is the lock's page and nothing else: no controls, no page of
the settings, no setup, and nothing of what she hears or says. The app says
when she is locked and when the page is up ("lock.state"); the face passes
on the digits that are typed. Opened, the lock is shown opening for a
moment, and then whatever was waiting: the setup of a new device, or the
Wi-Fi page of one that is on no network.

Everything of the user's can be erased (boot/reset.py): the way back when
neither her voice nor the passcode opens her, so the lock's page has a way
to it, and the Power page has one. It is a page that says what is lost, with
a control that has to be held (Face.qml counts how long): held to its end,
the app is asked ("reset.begin"). The app counts ten seconds, which the face
shows as it shows a shutdown's ("reset.tick"), and a tap calls it off
("reset.called_off": back to the lock's page, or to the face). When
everything is erased ("reset.done") the face says so until the app ends.

A new device is set up once, when she has started: the Wi-Fi page, the keys
for the puck's name, the keys for the user's, the time zone, then the
Security page. The Wi-Fi page is the first of them (the user, 27 December,
12:20: the page that opened by itself after her welcome "breaking up set up
wizard"): the puck's name is what it is called on the network, and her
welcome, which ends the setup, then comes after all of it. It is left out
when the device is on a network or a cable already, or its Wi-Fi is switched
off, and it can be gone on from without a network; either way the Wi-Fi page
does not open by itself after her welcome. The names can be passed over. **A passcode cannot** (the user, 14 December: "passcode must
be set as part of setup wizard"): after three voices that are not hers only
the passcode opens her, and a device with her voice alone would then be
shut to its owner. So the Security page begins with the keypad, six digits
typed twice ("security.passcode", asked for as soon as the lock has said
that she has none), and shows neither its rows nor a control that goes on
or back until she has one. Then the rows, where the voice can be learned.
For the same reason the voice's row asks for the passcode first wherever
she has none, in the settings too. The user's name is the one the app has for whoever speaks to her
("user.named"; the model is told it, and the upload page shows it): typed
with its capitals, as the documents spell it. It is never put in the log. When the user has
gone through both the screen is told ("setup.done", which it keeps and does
not put on the bus) and they are not shown again at a start: both are in
the settings. A setup that sleep or a shutdown took the place of comes
again at her next start.

The QR code and the digits are good only while they are on the screen. The
app is told when they come on it ("files.opened") and when they go
("files.closed"): the page was closed, the documents were asked for instead,
or a phone or computer has just been let in. The app makes them, and ends
them by itself after five minutes; the page then shows the documents.

The time zone is the user's to set (14 December: "The user, in the set-up
on the screen and later in Settings"): she tells the time by it, and the
update's night is by it. The app keeps it and says which there are
("zone.zones": the one in force, and each that can be chosen with how far
it is from UTC now); the face lists them by region and then by place, asks
for the one that is tapped ("zone.set") and shows what the app says came of
it ("zone.changed", "zone.refused"). It changes nothing itself, and until
the app has said the zones there is neither a row for them on General nor a
step in the setup. In the setup the zone the board has is offered first, to
be kept with one tap: a board is in the zone of whoever flashed it. No time
is shown beside it, which would tell the user at a glance whether it is
theirs: a board that was in a box for a month begins at the hour it was
switched off, until a network sets its clock, and the Wi-Fi comes after the
setup.

A place can also be looked for by its name (the user, 16 December, asked
what the long lists should have, the Americas' being 144 places: "A typed
search with the panel's keyboard"). A control beside the one that goes back
brings the keys up; what is typed is held against every place there is, of
every region, by its letters and digits alone and whatever their case, and
the page says how many have it as it is typed. The key that enters lists
them, those that begin with what was typed first, and a tap on one asks for
it as a tap in a region's list does. Back goes from that list to the keys
with what was typed, and from the keys to the list that was there.

What she keeps of what the user told her of himself (llm/told.py) has a page
of the settings, "Memory". The app says what is kept ("told.listed": the
setting, and the sections, each with its things: a number, his own words,
the day, and whether it is a limit); the face lists the sections that have
something, and a section's things, the newest first. Nothing is forgotten by
one tap: a thing is shown alone, whole, with the control that forgets it
("told.forget", its number), and everything is forgotten by a control that
is held, on a page that says what goes ("told.forget_all"). The switch moves
under the finger and asks for what it then shows ("told.keep"): what the app
says next is how it stands, and if it says nothing within six seconds the
switch goes back and the page says that it was not changed. (Until 16
December it moved when the app had answered; the user, asked, had it move at
once.) Of what is kept the face changes nothing itself:
what was asked to be forgotten is dimmed until the app says what is kept
now, and if it says nothing within six seconds the page says that it was not
forgotten. Until the app has said what she keeps there is neither a row for
it in the settings nor a page: the face asks when she has started and each
time the settings or the page are opened ("told.look"), and takes what the
app says whenever it says it. His words are on the face while the page shows
them and are never printed.

One page opens by itself: the Wi-Fi page, when she has started and the
device is on no network, so that whoever has just plugged it in sees where
to put it on one. It then stays until it is touched. That is not done when
the Wi-Fi is switched off (somebody did that), when there is a cable, or
when the wake phrase has been heard before the networks are known.

What the face wants of the app besides (which networks there are, a network
joined, the documents there are, a document removed, every phone and computer
forgotten) it says in asks(), for screen.py to put on the bus.
"""

import re
import time

# How long she stays open with nothing happening before she sleeps, and is locked if the lock is on: the
# Security page's row goes to the next of these at each tap, in minutes. Fifteen is what it was before the
# row (dialog/conversation.py, ASLEEP_AFTER_S).
ASLEEP_AFTER_CHOICES = (1, 5, 15, 30, 60)


def asleep_after_says(minutes: int) -> str:
    return "1 hour" if minutes == 60 else "1 minute" if minutes == 1 else f"{minutes} minutes"


# A Telegram handle: a letter, then letters, digits and underscores, as Telegram spells one.
HANDLE = re.compile(r"[A-Za-z][A-Za-z0-9_]{4,31}\Z")
# The puck's name, as a computer types it before ".local": a letter, then letters, digits and
# hyphens, two to twenty-four signs, and not ending in a hyphen. A space in what was typed is a hyphen.
PUCK_NAME = re.compile(r"[a-z][a-z0-9-]{0,22}[a-z0-9]\Z")

# How long the conversation stays on the face after Aura's last word, and
# how long the user's words stay when nothing is said in answer (a voice
# command, or a reply that failed).
STAYS_AFTER_AN_ANSWER_S = 8.0
STAYS_UNANSWERED_S = 3.0
# The pages the first setup goes through.
SETUP_PAGES = ("wifi", "portal", "general", "zone", "security")
# How long a page stays open with nobody touching it.
PAGE_STAYS_S = 30.0
SOUND_STAYS_S = 5.0         # the sound page: it is moved, and left
PAGES = ("settings", "general", "wifi", "security", "power", "files", "report", "sound", "reset", "trouble", "zone",
         "memory", "portal")
# What each page goes back to; the others go back to the face.
OPENED_FROM = {"general": "settings", "wifi": "settings", "security": "settings", "power": "settings", "report": "general",
               "reset": "power", "zone": "general", "memory": "settings", "portal": "wifi"}
# The page of what she keeps of what the user told her of himself. What was asked to be forgotten and of
# which the app has said nothing after this long was not forgotten.
MEMORY = "memory"
TOLD_WITHIN_S = 6.0
# And how long the lock has to say how it stands after the switch on General was tapped.
OWNER_WITHIN_S = 6.0
NOT_FORGOTTEN = "Not forgotten"
# She is told to stop reading documents through ("reading.stop") and says when she has ("reading.end"): at
# the model's next token, but a prompt that is being read cannot be given up, and on the Orin NX the
# longest took ten seconds (17 December). When she has said nothing after this long, the control is there
# to be tapped again.
READING_STOPS_WITHIN_S = 20.0
# She has read them through, and says so: the face says it with her, where it said that she reads, and
# goes to the clock when she has said it (the user, 1 January, of the face at a reading's end: "screen
# flashed and went back to home screen"; until then the words went in one frame, the clock grew, and the
# ring swelled with her voice over the face at rest, twice as bright as the page had been). She begins
# to say it as the reading ends. When nothing is begun after the first of these she says nothing (she
# is muted, or was told to be quiet), and the face goes then; the second is the longest it stays.
READ_SAID_WITHIN_S = 1.0
# (The app's parts hear of the reading's end one after another, and she may have begun to say it when
# the face hears of the end: a line begun no longer ago than this is that one.)
READ_SAID_JUST_NOW_S = 0.5
READ_STAYS_AT_MOST_S = 12.0
NOT_CHANGED = "Not changed"
# The time zone's page. The regions it lists, as the zones' names have them and as they are written; a
# zone of none of these is not listed (the names of before, "US/Central", and "Etc/GMT+6", which is six
# hours behind), but UTC itself, which stands with the regions.
ZONE = "zone"
REGIONS = {"Africa": "Africa", "America": "Americas", "Antarctica": "Antarctica", "Arctic": "Arctic", "Asia": "Asia",
           "Atlantic": "Atlantic Ocean", "Australia": "Australia", "Europe": "Europe", "Indian": "Indian Ocean",
           "Pacific": "Pacific Ocean"}
UTC = "UTC"
# A zone that was asked for and of which the app has said nothing after this long was not set.
ZONE_SET_WITHIN_S = 10.0
ZONE_NOT_SET = "The time zone was not set"
# As much of a place's name as is taken from the keys: the longest written is under forty characters.
PLACE_TYPED_AT_MOST = 40
# Opened, the lock is shown opening this long before the face is there.
UNLOCKING_S = 1.4
# Where there are no pages, and nothing is opened.
NO_PAGES = ("boot", "asleep", "locked", "unlocking", "shutdown", "erasing", "erased", "off")
# But the one that erases everything, which the lock's page has a way to: it is for whoever can not open her.
RESET = "reset"
# What the app may ask for on the Security page.
SECURING = ("prove", "new", "again", "voice")
# The sign-in page of a network that holds the device back (wifi.online "portal"), shown in a browser on the
# face: confirmed on a phone, it lets the phone through and not the puck. It stays while it is used, and
# closes as any page does when nobody has touched it for this long. While it is shown the app is asked
# whether the network lets the device through, at each page the browser loads and every so often.
PORTAL = "portal"
PORTAL_STAYS_S = 300.0
PORTAL_CHECKS_EVERY_S = 10.0
# The longest name a network can have, in bytes (802.11).
NETWORK_NAME_BYTES = 32
# How often the networks are asked for again while their list is shown.
WIFI_LOOKS_EVERY_S = 10.0
# And the documents, while the files page is shown: one that has just been
# sent is read within seconds.
FILES_LOOK_EVERY_S = 2.0
# Documents that were asked to be removed together are gone from the app's
# next answers. One that is still listed this long after could not be
# removed (the app says why in its log, and nothing to the screen): three
# of its answers at the least, the first of which may have been worked out
# before it was asked.
FILES_GO_WITHIN_S = 6.0
# A network's bars: three from this strength (of 100), two from that.
THREE_BARS, TWO_BARS = 67, 34

# The ring while she starts. It runs at the pace of a usual start, stops just
# short of each mark until the app says that what the mark stands for is
# loaded ("boot.service_up"), and goes straight to a mark that comes early.
# So where the ring stands still is what it is waiting for, and it closes
# when the app says she has started ("boot.complete").
#
# The pace and the marks are an earlier board's, with a smaller model. The
# marks are where each came while the screen before this one was drawn, in
# two starts of 39 and 45 s: the voice after 6 s, Whisper after 19 and 21 s,
# the LLM after 36 and 42 s. With this screen a start took 24 s there (two
# starts: Whisper after 10 s, the LLM after 22 s), which is the pace; the
# marks were still close. They have not been set for the Orin NX, which
# starts in 15 to 17 s with the 4B: Whisper is loaded 5 to 6 s into it and
# the LLM is up after 14 to 16 s (two starts, 12 December).
BOOT_USUALLY_S = 24.0
BOOT_MARKS = (          # its name in "boot.service_up", how far round the ring it is, the words until it is loaded
    ("voice", 0.14, "Starting"),
    ("whisper", 0.50, "Getting ready to listen"),
    ("llm", 0.94, "Getting ready to answer"),
)
BOOT_LAST_WORDS = "Almost ready"        # from the last mark until she has started
BOOT_SHORT_OF_A_MARK = 0.02
# Her start is late: the app says so ("boot.late") when a model is still being loaded after the minute a
# start should take, and waits on for it, up to ten minutes (boot/orchestrator.py). The words under her
# name say so from then on, whatever is loaded meanwhile, and under them is the one thing to be done about
# it, a control that starts the board again. A tap makes it ask, and a second tap within this long does
# it: there is no count as at any other restart (dialog/shutdown.py), which is made when she has started.
BOOT_LATE_WORDS = "Taking longer than usual"
RESTART_ASKED_FOR_S = 5.0
# She started without something she needs: the app says what with "boot.complete" (`without`), and she
# says so once, aloud (boot/without.py). The face says it for as long as she runs so: where the day
# stands under the clock, what she cannot do; and on the page a tap on that opens, the sentence she said
# and a row that starts her again. Without Whisper it is that she cannot hear, whatever else is missing.
WITHOUT = (             # its name in `without`, the line under the clock, the sentence on the page
    ("whisper", "Cannot hear you", "Something went wrong while I started, and I cannot hear what you say."),
    ("llm", "Cannot answer", "Something went wrong while I started. I can hear you, but I cannot answer."),
)
TROUBLE = "trouble"     # that page

# While she listens and thinks the face is drawn at every second refresh of
# the display, 30 times a second where it is 60 otherwise: that is when
# Whisper and the model have the GPU, and they wait while a frame is drawn.
# Beside the face on an earlier board (a smaller model), Whisper took 0.33 s
# longer over a recording with the face drawn at every refresh and 0.11 s
# longer at every second; the model's first words came 0.18 s and 0.03 s
# later. Not measured on the Orin NX.
DRAWN_LESS_OFTEN = ("listening", "thinking")
THEN_DRAWN_EVERY = 2

# The events of the bus the face is told.
EVENTS = ("boot.service_up", "boot.late", "boot.complete", "lock.state",
          "security.state", "security.asked",
          "listener.state", "listener.vad", "listener.wake", "listener.follow_up",
          "llm.started", "llm.filler", "llm.finished",
          "tts.started", "tts.sentence", "tts.amplitude", "tts.finished", "mute.toggled",
          "sleep.begin", "sleep.wake", "shutdown.tick", "shutdown.called_off", "shutdown.execute", "restart.execute",
          "reset.tick", "reset.called_off", "reset.done",
          "volume.changed", "wifi.networks", "wifi.joined", "wifi.refused", "wifi.online", "files.listed",
          "report.heard", "report.missed", "report.sent", "report.saved",
          "update.ready", "update.failed", "update.status", "state.active_user_name",
          "zone.zones", "zone.changed", "zone.refused", "told.listed",
          "reading.begin", "reading.progress", "reading.end",
          "digest.ready", "digest.seen", "digest.remove")

# The user's name: as many characters at the most (the lock keeps as many, boot/lock.py).
USER_NAME_CHARS = 60

# What the General page's Update row says for each thing the update says of itself ("update.status").
UPDATE_SAYS = {"off": "Not set up", "looking": "Looking", "current": "Up to date", "ready": "Ready to install",
               "unreachable": "Could not look", "refused": "Not taken", "installing": "Installing",
               "restarting": "Restarting", "failed": "Did not install", "preparing": "Getting ready",
               "restart": "Restart to finish", "service": "Needs a service visit"}
# Of a pack that was put in place here, did not start and was taken out again ("refused" with `put_back`).
UPDATE_PUT_BACK = "Did not start, put back"
# While a pack is being put in place a tap on the row does nothing, the page that is open stays, and the
# settings control on the face has a small light on it (`fetching`): with no page open nothing else says
# that the puck is about to start again.
UPDATE_BUSY = ("downloading", "installing", "preparing", "restarting")
# What the last pack installed holds from the board's next start ("restart"): the row is lit, and a tap on it
# opens the Power page, whose Restart finishes it. A pack that needs a service visit ("service") is not offered:
# the row says so, and a tap does nothing.
UPDATE_FINISH = "restart"
# A tap on the row while she listens, works out an answer or speaks is kept, the row says so, and the pack is
# put in place when she is done: it starts her again, which would cut her off. The tap is never lost.
UPDATE_WAITS = "When she is done"
BUSY_TALKING = ("listening", "thinking", "speaking")


def _without_port(address: str) -> str:
    """An address without the port it ends with ("192.168.1.20:8080" is "192.168.1.20")."""
    return address[:address.rfind(":")] if ":" in address else address


class Face:
    def __init__(self, now=time.monotonic, volume: int = 0, puck: str = "", lock: bool = False, setup: bool = False,
                 user: str = "", handle: str = "", asleep_after: int = 15):
        """`volume` is the level the loudspeaker is set to as the screen starts.
        `puck` is the name set for it, the one in the address a computer types.
        `user` is the user's name, as the app has it.
        `handle`: the Telegram handle kept from the first report, if any.
        `asleep_after`: the minutes the Security page's row was left at.
        `lock`: the Security page's switch, until the app says how things
        stand. `setup`: she has not been set up yet, and is when she has
        started (and been opened, if she starts locked)."""
        self._now = now
        self.mode = "boot"
        self.following = False      # the five seconds after an answer, or after her greeting: she listens, and what is on the face stays
        self.heard = ""
        self.answer = ""
        self._before: list = []     # the turns of this conversation before the one on the face now
        self._so_far = ""           # her answer of this turn as said so far, sentence after sentence
        self.level = 0.0
        self.muted = False
        self.progress = 0.0
        self.status = BOOT_MARKS[0][2]
        self.late = False           # her start is late, the app says: the words say so, and a restart is offered
        self.sure = False           # that restart was tapped once, and is asked about
        self.trouble = ""           # she started without something: what she cannot do, in three words
        self.trouble_says = ""      # and in a sentence
        self.seconds = 0
        self.page = ""
        self.volume = volume
        self.networks: list = []
        self.address = ""
        self.radio = True
        self.looking = False
        self.choosing = ""
        self.step = ""              # what the Wi-Fi page's keys are up for: "name", "user", "password" or ""
        self.hidden = False         # the network being typed for was named by the user
        self.login = ""             # the office network's user name, once typed, until it is joined or left
        self.about = ""
        self.joining = ""
        self.refused = ""
        self.online = ""            # what the app last said of the internet on the network the device is on
        self.online_on = ""         # and of which network
        self.portal = ""            # the page that network wants confirmed, or ""
        self._checks_at = 0.0       # when the app is next asked, while the sign-in page is shown
        self.files = ""             # what the files page shows: "connect" or "documents"
        self.way = ""               # of "connect": "" asks, "phone" or "computer"
        self.where = ""
        self.puck = puck            # the name in "kitchen.local"; "" until one is set
        self.user = user            # the user's name ("Elena Marsh"); "" until one is set
        self.naming = False         # the settings are asking for a name
        self.whose = "puck"         # which: the puck's, or the user's
        self.name_why = ""          # why the one that was typed was not taken
        self.qr: list = []
        self.code = ""
        self.connected = ""
        self.paired = 0
        self.documents: list = []
        self.folders: list = []     # every folder of the documents, by its path, empty ones too
        self.within = ""            # the folder the files page has open: "" for the documents' own top
        self._in_folder: dict = {}  # of each folder: its folders and the documents in it and in those
        self.put_off = 0            # documents whose reading through was left until she is asleep
        self.read_now = False       # she was asked to read those now ("reading.go_on"), and they are still put off
        self.removing = ""          # the document the files page shows alone, to be removed
        self.picking = False        # the documents are being chosen, to be removed together
        self.picked: list = []      # the ones that are chosen, by name
        self.many = False           # the page asks whether the chosen ones are to be removed
        self.going: list = []       # asked to be removed, and still listed
        self.kept: list = []        # and still listed when they should have gone: not removed
        self._asked_for = 0         # how many were asked to be removed together, the last time
        self._gone_by = 0.0         # when the ones that are still listed count as not removed
        self.report = ""            # where a report has got to, while its page is open
        self.begun = False          # while it listens for one: something has been said
        self._ended_itself = False  # what was said is with Whisper because the recording ended, not by "Done"
        self.words = ""             # what was said, for the user to send or say again
        self.handle = ""            # the Telegram name that goes with it
        self.own = False            # and his own goes with it: off until it is switched on, for that report only
        self.kept_handle = handle   # the one typed for the first report: later reports go with it, and ask for none
        self.asleep_after = asleep_after    # minutes with nothing happening before she sleeps (and is locked)
        self.summary = False        # a summary report is ready, and has not been opened on the upload page yet
        self._summary_id = ""       # which, as the app named it
        self.update = ""            # the commit of a pack that is ready, or none
        self.updating = ""          # where the update stands, as the app last said ("update.status")
        self._woke_for_the_update = False   # she was asleep when it began, and the face came on for it
        self.update_says = ""       # and what the row says of it
        self.update_waits = False   # Update was tapped while she was busy talking (UPDATE_WAITS)
        self.lock = lock            # she is locked when she starts
        self.unlocks = "voice"      # what opens her then: "voice" or "passcode"
        self.coded = False          # she has a passcode
        self.voiced = lock          # she has learned a voice: locked, she has
        self.gated = False          # the lock has said whether she answers her owner's voice only: General has a row for it
        self.owner_only = False     # and she does
        self.owner_why = ""         # what came of the last tap on that row when nothing did
        self._owner_before = None   # how it stood, as the lock last said, while a finger has moved the switch and the lock has not answered
        self._owner_by = 0.0        # when the switch goes back to that
        self.securing = ""          # what the app asks for on the Security page, while something there is changed
        self.proves = "voice"       # what it asks for to show it is her owner
        self.prompt = ""            # what the app says of it, there or on the lock's page
        self.denied = False         # the prompt says why not
        self.attempt = 0            # each thing the app has said of what was typed
        self.locked = False         # she is locked: the lock's page, and nothing else
        self.asked = False          # the lock's page is up; if not, the face is dark
        self.proof = ""             # locked: what the page asks for, "voice" or "passcode"
        self.keys = False           # locked: digits can open her
        self.hears = False          # locked: a voice can
        self.keying = False         # locked: the keypad is on the page
        self._opened_at = 0.0       # when the lock has been shown opening, and the face comes
        self.restarting = False     # the seconds she counts are to a restart
        self.zone = ""              # the time zone the board is in, as the app names it; "" until it has said
        self.region = ""            # the region whose places the zone's page lists; "" while it lists the regions
        self.seek = ""              # a place is looked for by name: "typing" while the keys are up, "found" while those found are listed
        self.sought = ""            # what was typed of the name
        self._found = []            # the zones whose place has it, those that begin with it first
        self.places: list = []      # what it lists
        self.zoning = ""            # the zone that was asked for, until the app says what came of it
        self.zone_why = ""          # why the last one was not set
        self.offered = False        # in the setup: the page shows the zone the board has, to be kept or changed
        self._offsets: dict = {}    # each zone the app has named, and how many minutes it is from UTC now
        self._listed: dict = {}     # the zones that can be chosen: each region's, in the order they are written in
        self._zone_by = 0.0         # when a zone that was asked for counts as not set
        self.remembers = False      # the app has said what she keeps of what she is told: there is a page for it
        self.keeping = True         # she keeps what she is told (the setting)
        self.folder = ""            # the section whose things the memory's page lists; "" while it lists the sections
        self.things: list = []      # what it lists
        self.thing = 0              # the number of the thing it shows alone, to be forgotten; 0 for none
        self.everything = False     # it asks whether everything is to be forgotten
        self.told_why = ""          # what came of the last thing asked when nothing did
        self._sections: list = []   # what is kept, as the app said it: each section's key, its name and its things
        self._forgetting: list = [] # the numbers of the things asked to be forgotten, until the app says what is kept
        self._forgotten_by = 0.0    # when they count as not forgotten
        self._kept_before = None    # the setting as the app last said it, while a finger has moved the switch and the app has not answered
        self._keep_by = 0.0         # when the switch goes back to that
        self.reading = False        # she reads documents through, and answers nothing meanwhile
        self.read_ending = False    # she was told to stop, at the face, and has not said that she has
        self.read_over = False      # she has read them through, and the face says so until she has said it
        self._read_over_by = 0.0    # when it goes to the clock at the latest
        self._line_begun_at = -60.0     # when she last began to say something that is no answer
        self._read_documents = 0    # how many she reads through
        self._read_far = 0.0        # how far she is, 0 to 1
        self._read_left = 0.0       # the seconds it will still take, as the app last said,
        self._read_said_at = 0.0    # and when it said so
        self._read_ends_by = 0.0    # when the control that stops her can be tapped again
        self.setup = False          # the pages of the first setup are on the face
        self._first_asked = False   # in it: the passcode has been asked for, once, since the Security page came
        self._to_set_up = setup     # she has not been set up yet
        self._asks: list = []       # what the face wants of the app: each (the event, what is said with it)
        self._looks_again_at = 0.0  # when the networks are next asked for, if their list is still shown
        self._offers = False        # she has just started: the Wi-Fi page opens if the device is on no network
        self._cable = False         # the app said there is a cable
        self._wifi_said = False     # the app has said whether the device is on a network, since she started
        self._step_unsure = False   # the setup began with the Wi-Fi page before that was said: it goes on if it need not have
        self._page_closes_at = 0.0  # when the page that is open closes, unless it is touched before
        self._loaded: set = set()   # the names of what the app has said is loaded
        self._ran_on_at = now()     # when the ring was last moved on
        self._sure_until = 0.0      # when the restart is no longer asked about
        self._working = False       # the LLM is working on a reply
        self._sounding = False      # the speaker has something to say that has not ended
        self._answers = False       # and it is her answer to what was asked: its sentences are shown
        self._typed_turn = False    # she answers a line typed on the dashboard, which the face does not show
        self._phrase = ""           # the letters of the phrase she is to say while that answer is worked out
        self._phrased = False       # and that phrase is what her bubble has
        self._rests_at = 0.0        # when "after" ends

    def shows(self) -> dict:
        """The properties of Face.qml and their values."""
        return {"mode": self.mode, "following": self.following, "heard": self.heard, "answer": self.answer,
                "turns": self._turns(),
                "level": self.level, "muted": self.muted,
                "progress": round(self.progress, 4), "status": self.status, "late": self.late, "sure": self.sure,
                "trouble": self.trouble, "troubleSays": self.trouble_says,
                "seconds": self.seconds, "restarting": self.restarting,
                "asked": self.asked, "proof": self.proof, "keys": self.keys, "hears": self.hears,
                "keying": self.keying or (self.locked and self.proof == "passcode"),
                "lock": self.lock, "unlocks": self.unlocks, "coded": self.coded, "voiced": self.voiced,
                "gated": self.gated, "ownerOnly": self.owner_only, "ownerWhy": self.owner_why,
                "securing": self.securing, "proves": self.proves, "prompt": self.prompt, "denied": self.denied,
                "attempt": self.attempt, "setup": self.setup,
                "page": self.page, "volume": self.volume,
                "networks": self.networks, "network": next((n["name"] for n in self.networks if n["joined"]), ""),
                "address": self.address, "radio": self.radio, "looking": self.looking,
                "choosing": self.choosing, "about": self.about, "joining": self.joining, "refused": self.refused,
                "step": self.step, "hidden": self.hidden, "online": self._online_here(),
                "signIn": self._online_here() == "portal" and bool(self.portal), "portal": self.portal,
                "files": self.files, "way": self.way, "where": self.where, "qr": self.qr, "code": self.code,
                "puck": self.puck, "naming": self.naming, "nameWhy": self.name_why,
                "user": self.user, "whose": self.whose,
                "zone": self.zone, "zoneIs": place(self.zone), "zoneOffset": offset(self._offsets.get(self.zone)),
                "sought": self.sought, "found": len(self._found), "foundSays": self._says_of_found(), "seek": self.seek,
                "region": self.region, "regionIs": REGIONS.get(self.region, ""), "places": self.places,
                "zoning": place(self.zoning), "zoneWhy": self.zone_why, "offered": self.offered,
                "remembers": self.remembers, "keeping": self.keeping, "told": len(self._all_kept()),
                "folder": self.folder, "folderIs": self._section(self.folder).get("name", ""), "things": self.things,
                "thing": str(self.thing or ""), "thingSays": self._thing().get("said", ""),
                "thingTold": told_on(self._thing().get("when", "")), "thingLimit": bool(self._thing().get("limit")),
                "everything": self.everything, "toldSays": self._says_of_what_is_kept(), "toldWhy": self.told_why,
                "connected": self.connected, "paired": self.paired, "documents": self._rows(),
                "within": self.within, "putOff": self.put_off, "readNow": self.read_now, "removing": self.removing,
                "picking": self.picking, "picked": list(self.picked), "many": self.many,
                "filesSay": self._says_of_the_documents(),
                "reading": self.reading or self.read_over, "readOver": self.read_over,
                "readSays": has_read(self._read_documents) if self.read_over
                            else reading(self._read_documents) if self.reading else "",
                "readyIn": READY if self.read_over
                           else "Ready " + in_about(self._read_left - (self._now() - self._read_said_at)) if self.reading else "",
                "readFar": 1.0 if self.read_over else round(self._read_far, 3) if self.reading else 0.0,
                "readLater": ("Read it later" if self._read_documents == 1 else "Read them later") if self.reading else "",
                "readEnding": self.read_ending,
                "summary": self.summary,
                "report": self.report, "words": self.words, "handle": self.handle, "own": self.own, "begun": self.begun,
                "update": self.update[:8], "fetching": self.updating in UPDATE_BUSY, "finish": self.updating == UPDATE_FINISH,
                "asleepAfter": asleep_after_says(self.asleep_after),
                "updateSays": UPDATE_WAITS if self.update_waits and self.update else
                              self.update_says or ("Ready to install" if self.update else "")}

    @property
    def dark(self) -> bool:
        """Whether the face is dark and stays so until somebody comes: she
        sleeps, or she is locked with nobody at the lock. The panel's light
        is out then (screen.py). Not once she has shut down ("off"), though
        that is black too: the app ends there, and what it leaves is lit."""
        return self.mode == "asleep" or (self.mode == "locked" and not self.asked)

    def drawn_every(self) -> int:
        """How many refreshes of the display each frame of the face waits
        for: two while she listens and thinks, one at any other time, and
        one whenever a page is open, where a finger drags the volume and
        moves the lists."""
        return THEN_DRAWN_EVERY if self.mode in DRAWN_LESS_OFTEN and not self.page else 1

    def asks(self) -> list:
        """What the face wants of the app since this was last asked: each
        the event to put on the bus and what is said with it."""
        asks, self._asks = self._asks, []
        return asks

    def tick(self) -> None:
        """Called a few times a second: the ring runs on while she starts,
        the conversation leaves the face when it has stayed its time, and so
        does a page nobody touches (but not while a network is being
        joined, a phone can be let in, something on the Security page is
        being changed, or an update is being fetched and put in place: its
        row says how far it is, and a pack of a hundred megabytes takes
        longer than a page stays). While the networks are shown, and
        the Wi-Fi is switched on, they are asked for again every so often."""
        if self.going and self._now() >= self._gone_by:
            self.kept, self.going = self.going, []      # still listed: they could not be removed
        if self.sure and self._now() >= self._sure_until:
            self.sure = False
        if self.update_waits and self.mode not in BUSY_TALKING:
            self.update_waits = False
            if self.update and self.updating not in UPDATE_BUSY:
                self._asks.append(("update.apply", {}))
        if self.mode == "boot":
            self._run_on()
        elif self.mode == "after" and self._now() >= self._rests_at:
            self._rest()
        elif self.mode == "unlocking" and self._now() >= self._opened_at:
            self._opened()
        if self.zoning and self._now() >= self._zone_by:
            self.zoning, self.zone_why = "", ZONE_NOT_SET
            self._list_places()
        if self._forgetting and self._now() >= self._forgotten_by:
            self._forgetting, self.told_why = [], NOT_FORGOTTEN      # the app said nothing: they are as they were
            self._list_things()
        if self._kept_before is not None and self._now() >= self._keep_by:
            if self.keeping != self._kept_before:                    # and so is the setting: the switch goes back
                self.keeping, self.told_why = self._kept_before, NOT_CHANGED
            self._kept_before = None
        if self.read_ending and self._now() >= self._read_ends_by:
            self.read_ending = False                                 # she said nothing: it can be tapped again
        if self.read_over and self._now() >= self._read_over_by:
            self.read_over = False                                   # she said nothing of it: the clock
        if self._owner_before is not None and self._now() >= self._owner_by:
            if self.owner_only != self._owner_before:                # the lock said nothing: the switch goes back
                self.owner_only, self.owner_why = self._owner_before, NOT_CHANGED
            self._owner_before = None
        if (self.page and self.page != "report" and not self.joining and not self._lets_in() and not self.securing
                and not self.zoning and not self._stays_for_the_update() and self._now() >= self._page_closes_at):
            self._close()
        if (self.page == "wifi" and self.radio and not self.step and not self.joining
                and self._now() >= self._looks_again_at):
            self._look()
        if self.page == PORTAL and self._now() >= self._checks_at:
            self._check()
        if self.page == "files" and self._now() >= self._looks_again_at:
            self._look_at_the_files()

    def open(self, page: str) -> None:
        """The user tapped the control that opens `page`. There are no
        controls while she starts, sleeps or shuts down. The settings say
        which network the device is on, and the Wi-Fi page lists them all,
        so both ask which there are. The files page shows how a phone or a
        computer is let in, and says which network it must be on: it asks
        for what lets one in, for the documents and for the networks.
        The report page asks for a Telegram handle, and what is said is not a question.
        The settings and General also ask whether a pack is ready, and the
        Security page asks how things stand with the lock, and so does
        General, for its row that holds her to her owner's voice. The settings,
        General and the zone's page ask which time zone the board is in and
        which there are: General has a row for it once the app has said,
        and the settings are asked through on the way there. The zone's
        page opens only once it has."""
        if page == TROUBLE and not self.trouble:
            return
        if page == ZONE and not self._listed:
            return
        if page == MEMORY and not self.remembers:
            return
        if page == PORTAL and not (self.portal and self._online_here() == "portal"):
            return
        if self.setup and page not in SETUP_PAGES:
            return              # the setup's pages are gone through in their order, and nothing else is opened meanwhile
        if page in PAGES and (self.mode not in NO_PAGES or (page == RESET and self.mode == "locked" and self.asked)):
            self._close()
            self.page = page
            self.touched()
            if page == "files":
                self._let_in()
                self._asks.append(("wifi.look", {}))
            elif page == "report":
                self.report, self.words = "handle", ""
                if self.kept_handle:            # one puck, one user: the handle is asked for once
                    self.handle = self.kept_handle
                    self._arm_report()
            elif page in ("settings", "wifi"):
                self._look()
            elif page == "security":
                self._asks.append(("security.look", {}))
            elif page == PORTAL:
                self._checks_at = self._now() + PORTAL_CHECKS_EVERY_S
            if page in ("settings", "general"):
                self._asks.append(("update.look", {}))
            if page in ("settings", "general", ZONE):
                self._asks.append(("zone.look", {}))
            if page == "general" and not self.setup:
                self._asks.append(("security.look", {}))
            if page == ZONE:
                self._list_places()
            if page in ("settings", MEMORY):
                self._asks.append(("told.look", {}))
            if page == MEMORY:
                self._list_things()

    def back(self) -> None:
        """The user tapped the control that goes back: from a password, or
        from the network the device is on, to the networks; from a page the
        settings opened to the settings, and from the report to General; and
        from the settings to the face. From the keys a report is typed with
        it goes to the words as they were, or, if there are none yet, to
        listening for them. From a document that is shown alone it goes to
        the documents, and the document stays. From something the Security
        page was asking for it goes to that page's rows, and the app is told
        that nothing is to come of it. From a region's places it goes to the
        regions, and in the setup from the regions to the zone that was
        offered; from the places that were found by name to the keys the
        name was typed with, and from those to the list that was there.
        From a thing she keeps that is shown alone it goes to its
        section's things, from the question whether everything is to be
        forgotten and from a section to the sections; nothing is forgotten."""
        if self.page == MEMORY and (self.thing or self.everything or self.folder):
            if self.thing:
                self.thing = 0
            elif self.everything:
                self.everything = False
            else:
                self.folder = ""
            self._list_things()
        elif self.page == ZONE and self.seek:
            if self.seek == "found":
                self.seek = "typing"
            else:
                self.seek, self.sought, self._found = "", "", []
            self._list_places()
        elif self.page == ZONE and self.region:
            self.region = ""
            self._list_places()
        elif self.page == ZONE and self.setup:
            self.offered = bool(self.zone)      # with none to offer there is no control that goes back
            self._list_places()
        elif self.page == "general" and self.naming:
            self.naming, self.name_why = False, ""
        elif self.page == "security" and self.securing:
            if self.setup and not self.coded:
                return                  # the setup's passcode is not gone back from: there is no control for it
            self._leave_it()
        elif self.page == "files" and self.way:
            self.way = ""
        elif self.page == "wifi" and (self.step or self.about):
            self._leave_the_keys()
            self.about = self.refused = ""
            self._look()
        elif self.page == "wifi" and self.setup:
            return                      # the setup's first step: there is no control that goes back from it
        elif self.page == PORTAL:
            self._check()                       # confirmed, or not: the app looks again
            self.open("wifi")
        elif self.page == "files" and (self.removing or self.many):
            self.removing, self.many = "", False        # to the list; what was chosen there is still chosen
        elif self.page == "files" and self.picking:
            self.picking, self.picked = False, []       # nothing is removed
        elif self.page == "files" and self.files == "documents" and self.within:
            self.within = _parent(self.within)          # to the folder it is in
        elif self.page == "report" and self.report == "typing":
            if self.words:
                self.report = "ready"
            else:
                self._arm_report()
        elif self.page in OPENED_FROM and self.mode not in NO_PAGES:
            self.open(OPENED_FROM[self.page])
        else:
            self._close()       # and from the reset's page to the lock's, when it was opened there
        self.touched()

    def _update_begins(self) -> None:
        """An update has begun, by a tap or by itself: the screen goes to
        General, whose Update row shows how it goes, and stays there while it
        does (the user, 31 December). Asleep, the face comes on for it. From
        the face or the settings' menu only: not over the lock, the first
        setup, or a page he has open, whose row has it when he comes back."""
        if (self.locked or self.setup or self.step or self.naming or self.securing
                or self.page not in ("", "settings") or self.mode not in ("rest", "asleep", "listening", "thinking",
                                                                         "speaking", "after")):
            return
        if self.mode == "asleep":
            self._rest()
            self._woke_for_the_update = True
        self.open("general")

    def _stays_for_the_update(self) -> bool:
        """Whether the page that is open stays because a pack is on its way.
        Not the loudspeaker's bar, which is on the face and no page of the
        settings."""
        return self.updating in UPDATE_BUSY and self.page != "sound"

    def touched(self) -> None:
        """The user touched the page that is open: it stays. The pages of
        the first setup stay until they are gone through. And a conversation
        on the face after its answer stays while a finger reads it."""
        stays = (float("inf") if self.setup else SOUND_STAYS_S if self.page == "sound"
                 else PORTAL_STAYS_S if self.page == PORTAL else PAGE_STAYS_S)
        self._page_closes_at = self._now() + stays
        if self.mode == "after" and (self.answer or self._before):
            self._rests_at = max(self._rests_at, self._now() + STAYS_AFTER_AN_ANSWER_S)

    def choose(self, name: str) -> None:
        """The user tapped a network in the list. The one the device is on
        is shown alone, to be forgotten; one that wants a password is asked
        for it; one that wants none is joined."""
        network = next((n for n in self.networks if n["name"] == name), None)
        if self.page != "wifi" or self.step or self.about or self.joining or network is None:
            return
        self.refused = ""
        if network["joined"]:
            self.about = name
        elif network["locked"]:
            self.choosing, self.step = name, "user" if network["office"] else "password"
        else:
            self._join(name, "")

    def other(self) -> None:
        """The user tapped "Other network" under the list: a network that
        does not say its name is joined by the name typed, and then its
        password, which may be none."""
        if self.page != "wifi" or not self.radio or self.step or self.about or self.joining:
            return
        self.refused, self.choosing, self.step, self.hidden = "", "", "name", True
        self.touched()

    def next_step(self, typed: str) -> None:
        """Next was tapped on the keys: the network's name was typed, or the
        office network's user name; its password comes next."""
        if self.page != "wifi" or self.joining:
            return
        if self.step == "name" and typed.strip() and len(typed.encode()) <= NETWORK_NAME_BYTES:
            self.choosing, self.step = typed, "password"
        elif self.step == "user" and typed.strip():
            self.login, self.step = typed, "password"
        self.touched()

    def forget(self) -> None:
        """The user tapped the control that forgets the network the device
        is on: it is on none from now, and the list is shown again."""
        if self.about:
            self._asks.append(("wifi.forget", {"name": self.about}))
            self.networks = in_order({**n, "joined": False} for n in self.networks)
            self.address = self.about = ""
            self.touched()

    def switch(self, on: bool) -> None:
        """The user tapped the control that switches the Wi-Fi on or off,
        which is beside the list. Off, there are no networks; on, they are
        being looked for."""
        if self.page != "wifi" or self.step or self.about or self.joining or on == self.radio:
            return
        self._asks.append(("wifi.switch", {"on": on}))
        self.radio, self.looking = on, on
        self.networks, self.address, self.refused = [], "", ""
        self._looks_again_at = self._now() + WIFI_LOOKS_EVERY_S
        self.touched()

    def join(self, password: str) -> None:
        """The user typed the password of the network that was chosen. A
        network named by the user may want none."""
        if self.choosing and self.step == "password" and (password or self.hidden) and not self.joining:
            self._join(self.choosing, password)

    def _join(self, name: str, password: str) -> None:
        self.joining, self.refused = name, ""
        asked = {"name": name, "password": password}
        if self.step == "password" and self.login:
            asked["user"] = self.login
        if self.step == "password" and self.hidden:
            asked["hidden"] = True
        self._asks.append(("wifi.join", asked))

    def _leave_the_keys(self) -> None:
        self.choosing, self.step, self.hidden, self.login = "", "", False, ""

    def _online_here(self) -> str:
        """What the app said of the internet, if of the network the device is on now."""
        on = next((n["name"] for n in self.networks if n["joined"]), "")
        return self.online if on and on == self.online_on else ""

    def _check(self) -> None:
        self._asks.append(("wifi.check", {}))
        self._checks_at = self._now() + PORTAL_CHECKS_EVERY_S

    def portal_loaded(self) -> None:
        """The browser of the sign-in page has loaded a page: it may be the
        one that says it is confirmed. The app looks, unless it did just now."""
        if self.page == PORTAL:
            if self._now() >= self._checks_at - PORTAL_CHECKS_EVERY_S + 2:
                self._check()
            self.touched()

    def _look(self) -> None:
        self._asks.append(("wifi.look", {}))
        self.looking = not self.networks
        self._looks_again_at = self._now() + WIFI_LOOKS_EVERY_S

    def _look_at_the_files(self) -> None:
        self._asks.append(("files.look", {}))
        self._looks_again_at = self._now() + FILES_LOOK_EVERY_S

    def connect(self) -> None:
        """The user tapped the control that lets another phone or computer
        in, where the documents are listed: a new QR code and new digits."""
        if self.page == "files" and self.files == "documents" and not self.removing and not self.picking:
            self._let_in()
            self.touched()

    def list_documents(self) -> None:
        """The user tapped the control that lists the documents, where the
        QR code is shown. It and the digits are good no longer."""
        if self.page == "files" and self.files == "connect":
            self._list()
            self.touched()

    def forget_devices(self) -> None:
        """The user tapped the control that forgets every phone and computer
        that was let in: each has to be let in anew."""
        if self.page == "files" and self.paired:
            self._asks.append(("files.forget", {}))
            self.paired, self.connected = 0, ""
            self.touched()

    def _typed(self, link: str, announced: str) -> str:
        """The address a computer types: the puck's own name, once one is set;
        otherwise the name it is announced under, or the numbers. Without the
        port the link has: since 13 December the page also answers on the two
        ports a browser asks when it is given none (80 and 443; device/upload.py),
        and the user had it taken off the screen the day after."""
        if not link:
            return ""
        if self.puck:
            return self.puck + ".local"
        return announced or _without_port(link.removeprefix("https://").removeprefix("http://"))

    def by_phone(self) -> None:
        """The user chose to send from a phone: the QR code, and the digits."""
        if self.page == "files" and self.files == "connect" and self.where:
            self.way = "phone"
            self.touched()

    def by_computer(self) -> None:
        """The user chose to send from a computer: the address, and the digits."""
        if self.page == "files" and self.files == "connect" and self.where:
            self.way = "computer"
            self.touched()

    def name_the_puck(self) -> None:
        """The user tapped the puck's name on General: the keys."""
        if self.page == "general" and not self.naming:
            self.naming, self.whose, self.name_why = True, "puck", ""
            self.touched()

    def name_the_user(self) -> None:
        """The user tapped their own name on General: the keys."""
        if self.page == "general" and not self.naming:
            self.naming, self.whose, self.name_why = True, "user", ""
            self.touched()

    def use_user_name(self, text: str) -> None:
        """The user typed their name and tapped Done: it is kept as it was
        typed, with one blank between its words. None at all takes the name
        away (in the settings; the setup's page is passed over instead)."""
        name = " ".join(text.split())[:USER_NAME_CHARS].strip()
        if self.page != "general" or not self.naming or self.whose != "user" or (self.setup and not name):
            return
        self.user, self.naming, self.name_why = name, False, ""
        self._asks.append(("user.named", {"name": name}))
        if self.setup:
            self.go_on()
        self.touched()

    def use_puck_name(self, text: str) -> None:
        """The user typed a name for the puck and tapped Done. A space is a hyphen."""
        name = "-".join(text.lower().split())
        if self.page != "general" or not self.naming or self.whose != "puck":
            return
        if not PUCK_NAME.fullmatch(name):
            self.name_why = "Use letters, numbers and a hyphen"
            return
        self.puck, self.naming, self.name_why = name, False, ""
        if self.where:
            self.where = name + ".local"
        self._asks.append(("puck.named", {"name": name}))
        if self.setup:
            self.go_on()
        self.touched()

    # The time zone's page. The app says which there are; the page lists them, and asks for the one that is tapped.

    def _list_places(self) -> None:
        """What the zone's page lists now: the regions, with UTC after
        them, the places of the region that was tapped, or the places that
        were found by name. A new list each time, so that screen.py sees
        that it is another."""
        if self.page != ZONE or self.offered:
            self.places = []
        elif self.seek == "found":
            self.places = [{"name": name, "says": place(name), "detail": "" if name == UTC else offset(self._offsets.get(name)),
                            "opens": False, "chosen": name == self.zone} for name in self._found]
        elif self.region:
            self.places = [{"name": name, "says": place(name), "detail": offset(self._offsets.get(name)), "opens": False,
                            "chosen": name == self.zone} for name in self._listed.get(self.region, ())]
        else:
            self.places = [{"name": region, "says": REGIONS[region], "detail": "", "opens": True,
                            "chosen": self.zone.partition("/")[0] == region and "/" in self.zone}
                           for region in sorted((region for region in self._listed if region != UTC), key=REGIONS.get)]
            if UTC in self._listed:
                self.places.append({"name": UTC, "says": UTC, "detail": "", "opens": False, "chosen": self.zone == UTC})

    def choose_place(self, name: str) -> None:
        """The user tapped a row of the zone's page: a region, whose places
        are then listed, or a place, whose zone the app is asked for. The
        one the board is in already is asked for all the same: what the
        app says of it is what takes the page on."""
        if (self.page != ZONE or self.offered or self.zoning or self.seek == "typing"
                or not any(row["name"] == name for row in self.places)):
            return
        if not self.region and not self.seek and name != UTC:
            self.region = name
        else:
            self.zoning, self.zone_why = name, ""
            self._zone_by = self._now() + ZONE_SET_WITHIN_S
            self._asks.append(("zone.set", {"name": name}))
        self._list_places()
        self.touched()

    def seek_place(self) -> None:
        """The user tapped the control that looks for a place by its name:
        the keys, with nothing typed."""
        if self.page == ZONE and not self.offered and not self.zoning and not self.seek and self._listed:
            self.seek, self.sought, self._found, self.zone_why = "typing", "", [], ""
            self.touched()

    def type_place(self, typed: str) -> None:
        """Something was typed of the name: which places have it."""
        if self.page == ZONE and self.seek == "typing":
            self.sought = " ".join(str(typed).split())[:PLACE_TYPED_AT_MOST]
            self._found = self._places_called(self.sought)
            self.touched()

    def list_found(self) -> None:
        """The key that enters: the places that have what was typed are
        listed, when there are any."""
        if self.page == ZONE and self.seek == "typing" and self._found:
            self.seek = "found"
            self._list_places()
            self.touched()

    def _places_called(self, typed: str) -> list:
        """The zones whose place has what was typed, of every region and UTC:
        those that begin with it first, then those a word of which does,
        then the others, each by its name. Held to each other by their
        letters and digits alone, small ("st johns" finds "St Johns", and
        "port au" finds "Port-au-Prince")."""
        wanted = spelled(typed)
        if not wanted:
            return []
        found = []
        for names in self._listed.values():
            for name in names:
                written = spelled(place(name))
                if wanted in written:
                    found.append((0 if written.startswith(wanted) else 1 if " " + wanted in written else 2, written, name))
        return [name for _rank, _written, name in sorted(found)]

    def _says_of_found(self) -> str:
        """What the page says of what was typed: while it is typed, how
        many places have it, or the one that has; over their list, how
        many, and what was typed."""
        if not self.seek:
            return ""
        many = len(self._found)
        if self.seek == "found":
            return ("1 place" if many == 1 else f"{many} places") + f' with "{self.sought}"'
        if not self.sought:
            return "Type a place's name"
        return "No place of that name" if not many else place(self._found[0]) if many == 1 else f"{many} places"

    def keep_zone(self) -> None:
        """In the setup, the user tapped that the zone the board has is
        the right one: on to the passcode."""
        if self.page == ZONE and self.setup and self.offered:
            self.go_on()

    def choose_another_zone(self) -> None:
        """And that it is not: the regions."""
        if self.page == ZONE and self.setup and self.offered:
            self.offered, self.region = False, ""
            self._list_places()
            self.touched()

    def answer_her_owner_only(self) -> None:
        """The user tapped the row on General that holds what is said to her
        open to her owner's voice, or no longer. The switch moves at once,
        and the lock is asked for what it shows; what the lock says next is
        how it stands. With no voice learned there is nothing to switch:
        the lock would answer with the state as it was, so it is not asked."""
        if self.page == "general" and not self.naming and not self.setup and self.gated:
            self.touched()
            if not self.voiced:
                return
            if self._owner_before is None:
                self._owner_before = self.owner_only
            self.owner_only, self.owner_why = not self.owner_only, ""
            self._owner_by = self._now() + OWNER_WITHIN_S
            self._asks.append(("security.owner_only", {"on": self.owner_only}))

    def read_later(self) -> None:
        """The user tapped the control under what the face says of her reading
        documents through: she is told to stop. She answers again at once,
        and reads the rest when she is next asleep (llm/reads.py); the face
        says that she reads until the app says that she has stopped."""
        if self.reading and not self.read_ending and self.mode == "rest" and not self.page:
            self.read_ending, self._read_ends_by = True, self._now() + READING_STOPS_WITHIN_S
            self._asks.append(("reading.stop", {}))

    def open_zone(self) -> None:
        """The user tapped the time zone's row on General."""
        if self.page == "general" and not self.naming and not self.setup:
            self.open(ZONE)

    def _zones(self, said: dict) -> None:
        """The app says which zone the board is in and which there are:
        each its name and how many minutes it is from UTC now (east of it,
        so Chicago's are -360 in winter). Listed are those of a region
        (REGIONS) and UTC, each region's in the order they are written in."""
        self._offsets = {}
        for named in said.get("zones") or ():
            name, minutes = (named, None) if isinstance(named, str) else (named[0], named[1])
            self._offsets[str(name)] = None if minutes is None else int(minutes)
        self._listed = {}
        for name in self._offsets:
            region = name.partition("/")[0]
            if name == UTC or ("/" in name and region in REGIONS):
                self._listed.setdefault(region, []).append(name)
        for names in self._listed.values():
            names.sort(key=lambda name: place(name).lower())
        if self.region not in self._listed:
            self.region = ""
        if self.seek:                   # looked for among those there are now
            self._found = self._places_called(self.sought)
            self.seek = "typing" if not self._found else self.seek
        self._in_force(said)
        if not self._listed and self.page == ZONE:
            self._zone_done()           # there is nothing to choose from any more

    def _in_force(self, said: dict) -> None:
        self.zone = str(said.get("zone") or "")
        if self.zone and said.get("offset") is not None:
            self._offsets[self.zone] = int(said["offset"])      # of one that is not among those to choose from, too
        self._list_places()

    def _zone_done(self) -> None:
        """The zone's page has done what it was opened for: in the setup
        the passcode comes next, and in the settings General is back, where
        the row says the zone."""
        if self.setup:
            self.go_on()
        else:
            self.open("general")

    # The memory's page: what she keeps of what the user told her of himself. The app says what is kept;
    # the page lists it, and asks for what is tapped.

    def _all_kept(self) -> list:
        """Every thing that is kept."""
        return [thing for section in self._sections for thing in section["things"]]

    def _section(self, key: str) -> dict:
        return next((section for section in self._sections if section["key"] == key), {})

    def _thing(self) -> dict:
        """The thing that is shown alone, or nothing."""
        return next((thing for thing in self._all_kept() if thing["id"] == self.thing), {}) if self.thing else {}

    def _list_things(self) -> None:
        """What the memory's page lists now: the sections that have
        something, or the things of the one that was tapped, the newest
        first. A new list each time, so that screen.py sees that it is
        another."""
        going = set(self._forgetting)
        if self.page != MEMORY:
            self.things = []
        elif self.folder:
            self.things = [{"name": str(thing["id"]), "says": thing["said"], "detail": told_day(thing["when"]), "opens": False,
                            "limit": thing["limit"], "going": thing["id"] in going}
                           for thing in reversed(self._section(self.folder).get("things", []))]
        else:
            self.things = [{"name": section["key"], "says": section["name"], "detail": so_many_things(len(section["things"])),
                            "opens": True, "limit": False, "going": all(thing["id"] in going for thing in section["things"])}
                           for section in self._sections if section["things"]]

    def _says_of_what_is_kept(self) -> str:
        """The line under the page's name."""
        if self._forgetting:
            return "Forgetting everything" if len(self._forgetting) > 1 and len(self._forgetting) == len(self._all_kept()) \
                else f"Forgetting {so_many_things(len(self._forgetting))}"
        if self.folder:
            return so_many_things(len(self._section(self.folder).get("things", [])))
        if not self.keeping:
            return "Nothing new is kept, and this is still used" if self._all_kept() else "Nothing is kept"
        return "What you have told Aura about yourself" if self._all_kept() else "What you tell Aura about yourself is kept here"

    def open_memory(self) -> None:
        """The user tapped the memory's row of the settings."""
        if self.page == "settings":
            self.open(MEMORY)

    def choose_thing(self, name: str) -> None:
        """The user tapped a row of the memory's page: a section, whose
        things are then listed, or a thing, which is shown alone, whole,
        with the control that forgets it. Nothing is forgotten by one tap.
        A row that is on its way out takes no tap."""
        row = next((row for row in self.things if row["name"] == name), None)
        if self.page != MEMORY or self.thing or self.everything or row is None or row["going"]:
            return
        if self.folder:
            self.thing = int(name)
        else:
            self.folder = name
        self.told_why = ""
        self._list_things()
        self.touched()

    def keep_told(self) -> None:
        """The user tapped the switch: she is to keep what she is told, or
        no longer. The switch moves at once, under the finger, and the app
        is asked for what it shows; what the app says next is how it
        stands. Tapped again before the app has answered, it moves again
        and the app is asked again."""
        if self.page == MEMORY and not self.folder and not self.everything:
            if self._kept_before is None:
                self._kept_before = self.keeping
            self.keeping, self.told_why = not self.keeping, ""
            self._keep_by = self._now() + TOLD_WITHIN_S
            self._asks.append(("told.keep", {"on": self.keeping}))
            self.touched()

    def forget_thing(self) -> None:
        """The user tapped the control under the thing that is shown alone:
        the app is asked to forget it, and its section's things are shown
        again, that one dimmed until the app says what is kept now."""
        if self.page == MEMORY and self.thing:
            self._forget([self.thing])
            self._asks.append(("told.forget", {"id": self.thing}))
            self.thing = 0
            self._list_things()
            self.touched()

    def ask_about_everything(self) -> None:
        """The user tapped "Forget everything" under the sections: the page
        says what goes, and has a control that is held."""
        if self.page == MEMORY and not self.folder and not self.thing and not self._forgetting and self._all_kept():
            self.everything, self.told_why = True, ""
            self.touched()

    def forget_everything(self) -> None:
        """And held it to its end: the app is asked to forget all of it."""
        if self.page == MEMORY and self.everything:
            self._forget([thing["id"] for thing in self._all_kept()])
            self._asks.append(("told.forget_all", {}))
            self.everything = False
            self._list_things()
            self.touched()

    def _forget(self, numbers: list) -> None:
        self._forgetting, self.told_why = list(numbers), ""
        self._forgotten_by = self._now() + TOLD_WITHIN_S

    def _kept(self, said: dict) -> None:
        """The app says what she keeps: the setting, and each section with
        its things. Whatever was asked to be forgotten has been dealt with:
        what is still listed is still kept. A thing that is shown alone and
        is kept no longer is not shown, and neither is a section that has
        nothing left."""
        self.remembers, self.keeping, self._kept_before = True, bool(said.get("on", True)), None
        self._sections = []
        for section in said.get("sections") or ():
            things = [{"id": int(thing["id"]), "said": str(thing.get("said", "")), "when": str(thing.get("when", "")),
                       "limit": bool(thing.get("limit"))} for thing in section.get("things") or ()]
            self._sections.append({"key": str(section.get("key", "")), "name": str(section.get("name", "")), "things": things})
        self._forgetting, self.told_why = [], ""
        if self.thing and not self._thing():
            self.thing = 0
        if self.folder and not self._section(self.folder).get("things"):
            self.folder = ""
        if self.everything and not self._all_kept():
            self.everything = False
        self._list_things()

    # The Security page. Each tap is passed on, and the app says what comes of it.

    def switch_lock(self) -> None:
        """The user tapped the row that locks her at the start, or no longer."""
        if self.page == "security" and not self.securing:
            self._asks.append(("security.lock", {"on": not self.lock}))
            self.touched()

    def choose_what_unlocks(self) -> None:
        """The user tapped the row that says what opens her: the other of the two."""
        if self.page == "security" and not self.securing:
            self._asks.append(("security.unlocks", {"by": "voice" if self.unlocks == "passcode" else "passcode"}))
            self.touched()

    def choose_asleep_after(self) -> None:
        """The user tapped the row that says how long she stays open: the next
        of the choices, and after an hour one minute again."""
        if self.page == "security" and not self.securing:
            later = [minutes for minutes in ASLEEP_AFTER_CHOICES if minutes > self.asleep_after]
            self.asleep_after = later[0] if later else ASLEEP_AFTER_CHOICES[0]
            self.touched()

    def change_passcode(self) -> None:
        """The user tapped the passcode's row: a new one, or a first."""
        if self.page == "security" and not self.securing:
            self._asks.append(("security.passcode", {}))
            self.touched()

    def record_voice(self) -> None:
        """The user tapped the voice's row: it is to be learned anew. (On a
        device with no passcode the lock asks for one first, and goes on to
        the voice when it has been typed twice: aura/boot/lock.py.)"""
        if self.page == "security" and not self.securing:
            self._asks.append(("security.voice", {}))
            self.touched()

    def enter_code(self, code: str) -> None:
        """Six digits were typed, on the Security page or on the lock's.
        They go to the app, and are not kept."""
        if (self.page == "security" and self.securing in ("prove", "new", "again")) or (
                self.mode == "locked" and self.asked and self.keys and (self.keying or self.proof == "passcode")):
            self._asks.append(("security.code", {"code": code}))
            self.touched()

    def use_passcode(self) -> None:
        """Locked, and the page asks for her owner's voice: the user tapped
        the control that brings the keypad up instead. What the lock said
        of a voice is not said over the keypad."""
        if self.mode == "locked" and self.asked and self.keys:
            self.keying, self.prompt, self.denied = True, "", False

    def use_voice(self) -> None:
        """And the one that takes it away again, where a voice can open her."""
        if self.mode == "locked" and self.hears:
            self.keying, self.prompt, self.denied = False, "", False

    def _leave_it(self) -> None:
        """Whatever the Security page was asking for is asked no longer."""
        if self.securing:
            self._asks.append(("security.cancel", {}))
        self.securing, self.prompt, self.denied = "", "", False

    # Putting her to sleep and starting her again, from the Power page. The app does both, and says so.

    def sleep(self) -> None:
        if self.page == "power":
            self._asks.append(("sleep.ask", {}))
            self.touched()

    def restart(self) -> None:
        if self.page in ("power", TROUBLE):
            self._asks.append(("restart.begin", {}))
            self.touched()

    def start_again(self) -> None:
        """While she starts, and is late: the control under the words was
        tapped. The first tap asks, and the second, within five seconds,
        has the board started again. The app does that when it hears
        "restart.execute", from its own start on (aura.py)."""
        if self.mode != "boot" or not self.late:
            return
        if self.sure:
            self.sure = False
            self._asks.append(("restart.execute", {}))
        else:
            self.sure, self._sure_until = True, self._now() + RESTART_ASKED_FOR_S

    def erase(self) -> None:
        """On the reset's page the control was held until it was full: the
        app is asked to erase everything. It counts ten seconds first, on
        the face, where a tap calls it off."""
        if self.page == RESET:
            self._asks.append(("reset.begin", {}))
            self.touched()

    # The first setup: the Wi-Fi page, the keys for the puck's name, the keys for the user's, the time zone, the
    # passcode, then the Security page.

    def _set_up(self) -> None:
        self._to_set_up, self.setup = False, True
        self._offers = False            # the setup has the Wi-Fi page itself, or leaves it out
        # With the Wi-Fi page when the device is on no network and can join one, else with the puck's name. Before
        # the app has said (its whole answer waits for NetworkManager to listen anew, nine seconds on the Orin NX),
        # with the Wi-Fi page, which says that it looks, and on from it at the first answer if it was not needed:
        # there is no moment between her start and the setup's first page, and no control of the face in it.
        if self._wifi_said and not self._wants_wifi():
            self._name_the_puck()
        else:
            self._step_unsure = not self._wifi_said
            self.open("wifi")

    def _wants_wifi(self) -> bool:
        return self.radio and not self._cable and not any(n["joined"] for n in self.networks)

    def _name_the_puck(self) -> None:
        self.open("general")
        self.naming, self.whose = True, "puck"

    def in_the_setups_wifi(self) -> bool:
        """The Wi-Fi page is open as a step of the setup (the settings, and so the page, are not opened in it otherwise)."""
        return self.setup and self.page in ("wifi", PORTAL)

    def go_on(self) -> None:
        """The user tapped the control that goes on, or a name was taken:
        from the puck's name to the user's, from there to the time zone,
        from there to the Security page, and from there to the face. The
        time zone is passed over when the app has not said which there are
        (nothing in it sets one), and it is the zone the board has that is
        shown first, to be kept or changed. Not from the Security page of a
        device that has no passcode yet: there is no control for it there.
        From the Wi-Fi page to the puck's name, joined or not, but not while
        a network is being joined."""
        if not self.setup:
            return
        if self.in_the_setups_wifi():
            if self.joining or self.step or self.about or self.page != "wifi":
                return
            self._name_the_puck()
        elif self.page == "general" and self.whose == "puck":
            self.naming, self.whose, self.name_why = True, "user", ""
            self.touched()
        elif self.page == "general" and self._listed:
            self.open(ZONE)
            self.offered = bool(self.zone)
            self._list_places()
        elif self.page in ("general", ZONE):
            self._first_asked = False
            self.open("security")       # which asks the lock how things stand; the passcode is asked for at its answer
        elif not self.coded:
            return
        else:
            self.setup = False
            self._close()
            self._asks.append(("setup.done", {}))       # the Wi-Fi page was a step of it: it does not open by itself after

    def choose_document(self, name: str) -> None:
        """The user tapped a document in the list: it is shown alone, with
        the control that removes it. Nothing is removed by one tap. While
        the documents are being chosen the tap chooses it, or lets it go."""
        if self._can_be_opened(name):
            self.within = name
            self.touched()
            return
        if not self._can_be_chosen(name):
            return
        if not self.picking:
            self.removing = name
        elif name in self.picked:
            self.picked = [chosen for chosen in self.picked if chosen != name]
        else:
            self.picked = self._as_listed(self.picked + [name])
        self.touched()

    def pick_documents(self) -> None:
        """The user tapped "Select" under the list: from now on a tap on a
        row chooses that document or lets it go, until the chosen ones are
        removed or the way back is taken. None is chosen yet. What the page
        said of the last ones that were removed is read by now."""
        if (self.page == "files" and self.files == "documents" and not self.removing and not self.many
                and not self.picking and any(document["name"] not in self.going for document in self._here())):
            self.picking, self.picked = True, []
            self.kept, self._asked_for = [], 0
            self.touched()

    def pick_document(self, name: str) -> None:
        """The user tapped the bin at the end of a document's row: the
        shorter way to the same, with that one chosen."""
        if self._can_be_chosen(name) and not self.picking:
            self.pick_documents()
            self.picked = [name]

    def choose_all(self) -> None:
        """The user tapped the control that chooses every document, which
        lets every one go when all are chosen."""
        if self.page == "files" and self.picking and not self.removing and not self.many:
            every = [document["name"] for document in self._here() if document["name"] not in self.going]
            self.picked = [] if len(self.picked) == len(every) else every
            self.touched()

    def remove_chosen(self) -> None:
        """The user tapped the control that removes the chosen documents:
        the page asks first, saying how many. One alone is shown as a tap
        on its row shows it, with its name."""
        if self.page == "files" and self.picking and self.picked and not self.removing and not self.many:
            if len(self.picked) == 1:
                self.removing = self.picked[0]
            else:
                self.many = True
            self.touched()

    def remove_document(self) -> None:
        """The user tapped the control that removes the document that is
        shown alone: the app deletes it, Aura no longer answers from it, and
        the documents are shown again, without it. Where several were
        chosen it is the control under "Remove 12 documents?": the app is
        asked for each in turn, as for one, and the list has them, each
        saying that it is being removed, until the app's answers are
        without them."""
        if self.page != "files" or not (self.removing or self.many):
            return
        if self.picking:
            for name in self.picked:
                self._asks.append(("files.remove", {"name": name}))
            self.going, self.kept, self._asked_for = list(self.picked), [], len(self.picked)
            self._gone_by = self._now() + FILES_GO_WITHIN_S
            self.picking, self.picked, self.many = False, [], False
        else:
            self._asks.append(("files.remove", {"name": self.removing}))
            self.documents = [document for document in self.documents if document["name"] != self.removing]
        self.removing = ""
        self.touched()

    def _can_be_chosen(self, name: str) -> bool:
        """A document of the list, while the list is what the page shows,
        and not one that is on its way out."""
        return (self.page == "files" and self.files == "documents" and not self.removing and not self.many
                and name not in self.going and any(document["name"] == name for document in self._here()))

    def read_put_off_now(self) -> None:
        """The user tapped the row at the top of the list that says how many
        documents were left to be read through while she is asleep: she is
        asked to read them now ("reading.go_on", as the upload page's "Read
        them now" asks; what comes of it is llm/reads.py's). Once, until they
        are no longer put off or the page is opened anew."""
        if (self.page == "files" and self.files == "documents" and self.put_off and not self.read_now
                and not self.within and not self.picking and not self.removing and not self.many):
            self.read_now = True
            self._asks.append(("reading.go_on", {}))
            self.touched()

    def _can_be_opened(self, name: str) -> bool:
        """A folder of the list, while the list is what the page shows and
        nothing is being chosen: a folder is not chosen, and is not removed
        here (it is on the upload page)."""
        return (self.page == "files" and self.files == "documents" and not self.removing and not self.many
                and not self.picking and name in self._in_folder and _parent(name) == self.within)

    def _here(self) -> list:
        """The documents that are in the folder the page has open, and not
        in a folder of it."""
        return [document for document in self.documents if _parent(document["name"]) == self.within]

    def _as_listed(self, names: list) -> list:
        return [document["name"] for document in self.documents if document["name"] in names]

    def _rows(self) -> list:
        """The rows of the folder the page has open, as the upload page has
        them: its folders first, each by its own name and saying what is in
        it, then its documents, each by its own name. A document that is
        being removed says so in place of what became of it, and so does
        one that could not be. A row's "name" is the whole path, which is
        what a tap on it says; "label" is what the row shows."""
        folders = [{"name": folder, "label": _last(folder), "state": "folder", "says": self._has(folder)}
                   for folder in sorted((folder for folder in self._in_folder if _parent(folder) == self.within),
                                        key=lambda folder: (_last(folder).casefold(), folder))]
        return folders + [{**document, "label": _last(document["name"]),
                           **({"state": "going", "says": "Being removed"} if document["name"] in self.going
                              else {"state": "kept", "says": "Could not be removed"} if document["name"] in self.kept
                              else {})} for document in self._here()]

    def _has(self, folder: str) -> str:
        """What a folder's row says it has, in the upload page's words."""
        subs, documents = self._in_folder.get(folder, (0, 0))
        return " and ".join(said for said in (_so_many_of(subs, "folder"), _so_many_of(documents, "document")) if said) or "Empty"

    def _list_folders(self, given) -> None:
        """The folders the app listed, and those the documents' names say,
        which a listing without folders (an app of before them) has too.
        The page goes up from a folder that is no longer there."""
        folders = {folder for folder in given if isinstance(folder, str) and folder.strip("/")} if isinstance(given, list) else set()
        for document in self.documents:
            folders.update(_folders_over(document["name"]))
        for folder in list(folders):
            folders.update(_folders_over(folder))
        self.folders = sorted(folders)
        tally = {folder: [0, 0] for folder in folders}
        for folder in folders:
            if _parent(folder) in tally:
                tally[_parent(folder)][0] += 1
        for document in self.documents:
            for folder in _folders_over(document["name"]):
                tally[folder][1] += 1
        self._in_folder = {folder: tuple(counts) for folder, counts in tally.items()}
        while self.within and self.within not in self._in_folder:
            self.within = _parent(self.within)

    def _says_of_the_documents(self) -> str:
        """What the page says over the list, where it otherwise says what
        is let in: how many are chosen, that they are being removed, and
        what came of it, which stays until the page is left or documents
        are chosen again. With none of those to say, while she reads
        documents through: about when she is ready, as the face says it."""
        if self.picking:
            return f"{len(self.picked)} of {len(self._here())} selected" if self.picked else "Tap the ones to remove"
        if self.going:
            return f"Removing {_so_many(self._asked_for)}"
        if not self._asked_for:
            return "Aura is ready " + in_about(self._read_left - (self._now() - self._read_said_at)) if self.reading else ""
        gone = self._asked_for - len(self.kept)
        return f"{gone} removed, {len(self.kept)} could not be" if self.kept else f"{_so_many(gone)} removed"

    def _let_in(self) -> None:
        self.files, self.way, self.qr, self.code, self.connected = "connect", "", [], "", ""
        self._asks.append(("files.opened", {}))
        self._look_at_the_files()

    def _list(self) -> None:
        """The documents, in place of what a phone is let in with, which is good no longer."""
        self.files, self.way, self.qr, self.code = "documents", "", [], ""
        self._asks.append(("files.closed", {}))

    def _lets_in(self) -> bool:
        """The files page shows something to be let in with."""
        return self.page == "files" and bool(self.qr or self.code)

    def use_handle(self, text: str) -> None:
        """The user typed a Telegram handle and tapped Next."""
        name = text.strip().lstrip("@")
        if self.page != "report" or self.report != "handle":
            return
        if not HANDLE.match(name):
            self.words = "That is not a Telegram handle"
            return
        self.handle = self.kept_handle = name
        self._arm_report()

    def type_report(self) -> None:
        """The user would rather type the report, or put right what was
        heard: the keys, with the words as they stand. The microphone stops
        listening for it."""
        if self.page == "report" and self.report in ("listening", "ready", "missed"):
            if self.report == "listening":
                self._asks.append(("report.cancel", {}))
            self.report, self.begun = "typing", False
            self.touched()

    def finish_report(self) -> None:
        """The user tapped Done while the page listened: what was said so
        far is the report. The listener is told, and answers with the words
        ("report.heard") or that there were none ("report.missed"); until
        it does the page says that what was said is being written down."""
        if self.page == "report" and self.report == "listening":
            self._asks.append(("report.done", {}))
            self.report, self.begun, self._ended_itself = "noting", False, False
            self.touched()

    def use_words(self, text: str) -> None:
        """The user typed the report and tapped Done."""
        words = " ".join(text.split())
        if self.page == "report" and self.report == "typing" and words:
            self.words, self.report = words, "ready"
            self.touched()

    def send_report(self) -> None:
        """The user tapped Send: the words, as they stand, go with the log and the handle."""
        if self.page == "report" and self.report == "ready" and self.words and self.handle:
            self._asks.append(("report.send", {"text": self.words, "handle": self.handle, **({"own": True} if self.own else {})}))
            self.report, self.own = "sending", False
            self.touched()

    def send_own(self, on: bool) -> None:
        """The user switched whether his own goes with the report: his
        recent conversations, the summary reports and the maps of his
        documents. For debugging; off unless he says so."""
        if self.page == "report" and self.report == "ready":
            self.own = bool(on)
            self.touched()

    def apply_update(self) -> None:
        """The user tapped Update. While she is listening or speaking the tap
        is kept until she is done (UPDATE_WAITS), and a second one while a
        pack is being put in place does nothing. When what
        the last pack installed holds from the board's next start, the row
        opens the Power page, where Restart is."""
        if self.updating == UPDATE_FINISH and not self.update:
            self.open("power")
            return
        if self.update and self.updating not in UPDATE_BUSY:
            if self.mode in BUSY_TALKING:
                self.update_waits = True
            else:
                self._asks.append(("update.apply", {}))

    def again(self) -> None:
        """The user wants to say the report again."""
        if self.page == "report" and self.report in ("ready", "missed", "sent", "saved"):
            self._arm_report()

    def _arm_report(self) -> None:
        self.report, self.words, self.begun = "listening", "", False
        self._asks.append(("report.arm", {}))
        self.touched()

    def _close(self) -> None:
        if self.page == "report" and self.report in ("listening", "noting"):
            self._asks.append(("report.cancel", {}))
        self.begun = False
        if self.files == "connect":
            self._asks.append(("files.closed", {}))
        self._leave_it()
        self.files, self.way, self.qr, self.code, self.connected = "", "", [], "", ""
        self.naming, self.whose, self.name_why, self.owner_why = False, "puck", "", ""
        self.region = self.zoning = self.zone_why = self.seek = self.sought = ""
        self._found = []
        self.offered, self.places = False, []
        # What was asked to be forgotten goes all the same; the page is no longer there to say so.
        self.folder, self.thing, self.everything, self.told_why, self.things = "", 0, False, "", []
        self._forgetting = []
        self.report = self.words = self.handle = ""
        self.own = False
        self.page = self.about = self.refused = ""
        self._leave_the_keys()
        self.looking = False
        self.removing = self.within = ""
        self.read_now = False
        # Documents that were asked to be removed go all the same; the page is no longer there to say so.
        self.picking, self.picked, self.many, self.going, self.kept, self._asked_for = False, [], False, [], [], 0

    def on(self, event: str, **said) -> None:
        if event == "tts.amplitude":
            self.level = max(0.0, min(1.0, float(said.get("level", 0.0))))
            return
        # A line typed on the dashboard's Chat tab is answered there, in writing: the face shows nothing of
        # it, neither the question nor her thinking, and the answer's end is not the end of anything here.
        if event == "llm.started" and said.get("typed") is not None:
            self._typed_turn = True
            return
        if event == "llm.finished" and self._typed_turn:
            self._typed_turn = False
            return
        if event == "llm.started":
            self._typed_turn = False
        if event in ("sleep.wake", "listener.wake", "llm.started", "sleep.begin"):
            self._woke_for_the_update = False   # she is awake, or asleep by her own word: hers, not the update's
        # Kept whatever the face shows meanwhile.
        if event in ("llm.started", "llm.finished"):
            self._working = event == "llm.started"
            # What is said from here on is her answer, until it has been said; with nothing to say, it is over.
            self._answers = self._working or (self._answers and self._sounding)
            if self._working:
                self._phrase, self._phrased = "", False
        elif event == "llm.filler":
            # The phrase that fills the wait, as it was given to the speaker: said before the answer's
            # first sentence or not at all (llm/client.py), so it is the next sentence if it is any.
            self._phrase = letters(str(said.get("text", "")))
        elif event in ("tts.started", "tts.finished"):
            self._sounding = event == "tts.started"
            # Speech that begins while no reply is being written is not an answer; and an answer whose
            # reply is all written is over when the speech is.
            self._answers = self._answers and self._working
            if not self._sounding:
                self.level = 0.0
        elif event in ("shutdown.tick", "reset.tick", "sleep.begin"):
            # A count, or her sleep, begun at the screen while she answers: nothing stops the reply, and
            # what she says of the count comes among its sentences. The conversation is off the face from
            # here, and what is left of the answer with it: said, and not shown.
            self._answers = False
        elif event in ("reading.begin", "reading.progress"):
            # A reading that is `quiet` is the rest of one he had her stop, read while she is asleep: she
            # is not held up by it, nothing is said of it, and the face shows nothing of it either.
            self.reading = not said.get("quiet")
            if not self.reading:
                self.read_ending = False
            self._read_documents = max(1, int(said.get("documents") or 1))
            # How far: the parts she has read, of the parts there are and one more for each document,
            # which is what she writes of the whole when its parts are read. So the ring is not whole
            # while she is still at that, which is a quarter of a minute on the board.
            parts = int(said.get("parts") or 0)
            self._read_far = max(0.0, min(1.0, int(said.get("done") or 0) / (parts + self._read_documents))) if parts > 0 else 0.0
            self._read_left, self._read_said_at = float(said.get("left_s") or 0.0), self._now()
        elif event == "reading.end":
            # Read through, and she says so next: the face says it too until she has (READ_SAID_WITHIN_S).
            # Not one she was told to stop, which she has answered, and not one that nothing was shown of.
            says_it = self.mode == "speaking" and not self._answers and self._now() - self._line_begun_at < READ_SAID_JUST_NOW_S
            self.read_over = self.reading and not said.get("stopped") and not said.get("quiet") and (self.mode == "rest" or says_it)
            self._read_over_by = self._now() + (READ_STAYS_AT_MOST_S if says_it else READ_SAID_WITHIN_S)
            self.reading = self.read_ending = False
        elif event == "digest.ready":
            # A summary report of the documents has been written (the user, 19 December: she says that it
            # is ready, "and the page and the face show it"). It is read on the upload page, so what the
            # face has is a small light on the control that leads there, and a line on the files page,
            # until it has been opened on a phone or a computer. No word of it comes here, only its name.
            self.summary, self._summary_id = True, str(said.get("id") or "")
        elif event in ("digest.seen", "digest.remove"):
            # It was opened, or removed unread. One that names another summary (an older one was opened,
            # or removed) leaves the light on.
            if not said.get("id") or not self._summary_id or str(said["id"]) == self._summary_id:
                self.summary, self._summary_id = False, ""
        elif event == "reset.done":
            self.summary, self._summary_id = False, ""      # erased with everything else
            self.puck = self.user = ""
            self.kept_handle = ""
            self.asleep_after = 15
        elif event == "mute.toggled":
            self.muted = bool(said.get("muted"))
        elif event == "volume.changed":
            self.volume = int(said["level"])
        elif event == "wifi.networks":
            self.networks = in_order(
                {"name": n["name"], "bars": 3 if n["signal"] >= THREE_BARS else 2 if n["signal"] >= TWO_BARS else 1,
                 "locked": bool(n["locked"]), "joined": bool(n["joined"]), "office": bool(n.get("office"))}
                for n in said["networks"])
            self.address, self.radio = said.get("address", ""), bool(said.get("on", True))
            # A quick answer (`more`) with no networks in it is the ones NetworkManager knows, which may be none while it
            # listens anew: the page still says that it looks, and not that there are none, until the whole answer.
            self.looking = bool(said.get("more")) and not self.networks
            self._cable = bool(said.get("cable"))
            self._wifi_said = True      # the first answer, whole or not, says whether one is joined and whether there is a cable
            if self._step_unsure:
                self._step_unsure = False
                if (self.in_the_setups_wifi() and self.page == "wifi" and not self.step and not self.joining
                        and not self.about and not self._wants_wifi()):
                    self._name_the_puck()       # nothing begun on the page: it was not needed
            if self.about not in (n["name"] for n in self.networks if n["joined"]):
                self.about = ""         # the device is no longer on it
            if self.page == PORTAL and not self._online_here():
                self.open("wifi")       # nor on the network whose page it was
            if self._offers and not said.get("more") and not self.setup and not self.locked and self.mode != "unlocking":
                self._offers = False
                if self.radio and not said.get("cable") and not any(n["joined"] for n in self.networks) and not self.page:
                    self.open("wifi")
                    self._page_closes_at = float("inf")     # until it is touched
        elif event == "files.listed":
            # What is typed on a computer. With a name set for the puck, that name
            # ("kitchen.local"); otherwise the announced name, or the numbers.
            self.where = self._typed(said.get("link", ""), said.get("name", ""))
            self.paired = int(said.get("paired", 0))
            first = read_first(said["documents"])
            self.documents = [as_the_page_says(document, first == document.get("name")) for document in said["documents"]]
            self._list_folders(said.get("folders"))
            self.put_off = sum(1 for document in said["documents"] if put_off(document))
            self.read_now = self.read_now and bool(self.put_off)
            if not any(document["name"] == self.removing for document in self.documents):
                self.removing = ""      # it is gone already: removed in a browser
            # The same for the ones that are chosen; and the ones asked to be removed are gone when they are not listed.
            self.picked, self.going, self.kept = (self._as_listed(names) for names in (self.picked, self.going, self.kept))
            if self.many and len(self.picked) < 2:
                self.many = False       # there is no "several" left to ask about: the list, with what is still chosen
            if self.files == "connect":
                had, code = bool(self.qr or self.code), said.get("code", "")
                self.qr = list(said.get("qr", []))
                self.code = f"{code[:3]} {code[3:]}" if code else ""
                if said.get("let_in"):
                    # It is in: the documents, as they arrive from it.
                    self.connected = said["let_in"]
                    self._list()
                    self.touched()
                elif had and not self._lets_in():
                    self._list()        # five minutes are over
        elif event == "wifi.joined":
            # It is on that one from now; its address comes with the networks, which the app says next.
            self.networks = in_order({**n, "joined": n["name"] == said["name"]} for n in self.networks)
            self.address = self.joining = self.refused = ""
            self._leave_the_keys()
            self.online, self.online_on, self.portal = "", "", ""     # what it lets through comes next (wifi.online)
            self.touched()
        elif event == "wifi.online":
            self.online, self.online_on = said.get("state", "") or "", said.get("name", "") or ""
            self.portal = (said.get("url", "") or "") if self.online == "portal" else ""
            if self.page == PORTAL and self.online != "portal":
                self.open("wifi")       # it lets the device through now, or the page has gone: the list says which
        elif event == "wifi.refused":
            self.joining, self.refused = "", said["why"]
            self.touched()
        elif event == "lock.state":
            self.locked = bool(said.get("locked"))
            self.asked = self.locked and bool(said.get("asked"))
            self.proof = ("passcode" if said.get("by") == "passcode" else "voice") if self.locked else ""
            self.keys, self.hears = self.locked and bool(said.get("passcode")), self.locked and bool(said.get("voice"))
            self.attempt += 1
            if not (self.asked and self.keys):
                self.keying = False     # the page that comes up next asks for what the lock says it asks for
        elif event == "security.state":
            self.lock, self.unlocks = bool(said.get("lock")), "passcode" if said.get("unlocks") == "passcode" else "voice"
            self.coded, self.voiced = bool(said.get("passcode")), bool(said.get("voice"))
            if "owner_only" in said:        # a lock that says nothing of it has no such setting, and General no row
                self.gated, self.owner_only, self._owner_before = True, bool(said["owner_only"]) and self.voiced, None
            if self.setup and self.page == "security" and not self.coded and not self.securing and not self._first_asked:
                # The setup's step that is not passed over. Once: should nothing come of it, the page
                # has one row, which asks again.
                self._first_asked = True
                self._asks.append(("security.passcode", {}))
        elif event == "security.asked" and self.page == "security":
            step = said.get("step", "")
            self.securing = step if step in SECURING else ""
            self.proves = "passcode" if said.get("by") == "passcode" else "voice"
            self.prompt, self.denied = (said.get("text", ""), bool(said.get("refused"))) if self.securing else ("", False)
            self.attempt += 1
            self.touched()
        elif event == "update.ready":
            self.update = said.get("commit", "") or ""
        elif event == "update.failed":
            pass
        elif event == "update.status":
            # Where it stands, for the row. Only "current" is "Up to date": that it could not look, or has
            # no address to look at, is said as that.
            was_busy = self.updating in UPDATE_BUSY
            self.updating = said.get("state", "") or ""
            if not was_busy and self.updating in UPDATE_BUSY:
                self._update_begins()
            if was_busy and self.updating not in UPDATE_BUSY and self.page:
                self.touched()      # it is over: what the row says of it can be read for as long as a page stays
            if was_busy and self.updating not in UPDATE_BUSY and self._woke_for_the_update:
                self._woke_for_the_update = False
                if self.mode == "rest" and not self.heard:
                    self._close()
                    self.mode = "asleep"    # it came to nothing and the app did not start again: she sleeps on
            if self.updating == "downloading":
                done, of = int(said.get("done", 0) or 0), int(said.get("of", 0) or 0)
                self.update_says = f"Downloading {min(100, done * 100 // of)}%" if of > 0 else "Downloading"
            elif self.updating == "refused" and said.get("put_back"):
                self.update_says = UPDATE_PUT_BACK
            else:
                self.update_says = UPDATE_SAYS.get(self.updating, "")
            if self.updating == "ready":
                self.update = said.get("commit", "") or self.update
            elif self.updating in ("off", "current", "unreachable", "refused", "restart", "service"):
                self.update = ""
        elif event == "zone.zones":
            self._zones(said)
        elif event == "zone.changed":
            # It is set: by this page, or by something else (then the row says so, and nothing more).
            asked = bool(self.zoning)
            self.zoning, self.zone_why = "", ""
            self._in_force(said)
            if asked and self.page == ZONE:
                self._zone_done()
        elif event == "told.listed":
            self._kept(said)
        elif event == "zone.refused":
            if self.zoning:
                self.zoning, self.zone_why = "", str(said.get("why") or ZONE_NOT_SET).rstrip(".")
                self._list_places()
                self.touched()
        elif event == "state.active_user_name":
            # The name was set somewhere: here, or at the upload page.
            value = said.get("value")
            self.user = value if isinstance(value, str) else ""
        elif event == "report.heard" and self.page == "report" and self.report in ("listening", "noting"):
            self.words, self.report, self.begun = said.get("text", ""), "ready", False
            self.touched()
        elif event == "report.missed" and self.page == "report" and self.report in ("listening", "noting"):
            self.report, self.begun = "missed", False
            self.touched()
        elif event == "listener.vad" and self.page == "report" and self.report == "listening" and said.get("active"):
            self.begun = True       # a recording began: she hears him, and the page says that she goes on listening
        elif event == "report.sent" and self.page == "report":
            self.report = "sent"
        elif event == "report.saved" and self.page == "report":
            self.report = "saved"
        # What takes the place of a page that is open. The wake phrase does
        # (`listener.wake`), and not the five seconds after an answer: those
        # say `listener.follow_up`, and `listener.state` "listening" is also
        # said when a reply in them begins. A password that is being typed,
        # and a report, are not lost to the phrase.
        if event == "listener.follow_up":
            self.following = bool(said.get("open")) and not self.muted
        if event == "lock.state" and self.locked:
            # Locked: whatever was open is closed. The setup, and the Wi-Fi page of a device that is on
            # no network, wait until she is opened.
            self._to_set_up = self._to_set_up or self.setup
            self.setup = False
            if not (self.page == RESET and self.asked):
                self._close()       # the reset's page stays while the lock's page is up, whatever the lock says of a voice
            self.prompt, self.denied = said.get("text", ""), bool(said.get("refused"))
        elif event == "lock.state":
            if self.mode == "locked":
                self._close()       # opened, with the reset's page up: whoever can open her does not need it
            self.prompt, self.denied = "", False
        elif event in ("sleep.begin", "shutdown.tick", "shutdown.execute", "restart.execute", "reset.tick", "reset.done") or (
                event == "listener.wake" and not self.locked
                and not self.muted and not self.step and self.page not in ("report", PORTAL)
                and not self.securing and not self.setup):
            self.setup = False          # not gone through: it comes again at her next start
            self._close()
            self._offers = False

        if self.mode == "boot":
            self._starting(event, said)
        elif self.mode in ("off", "erased"):
            pass        # nothing comes after it: the power goes, or the app ends and starts again as a new device
        elif event == "shutdown.tick":
            left, of = int(said["secs_left"]), int(said["of"])
            self._rest()
            self.mode, self.seconds, self.progress = "shutdown", left, max(0, left - 1) / of
            self.restarting = bool(said.get("restart"))
        elif event in ("shutdown.execute", "restart.execute"):
            self._rest()
            self.mode, self.progress = "off", 0.0
        elif self.mode == "shutdown":
            if event == "shutdown.called_off":
                self._rest()
            # What she says meanwhile moves the ring, and is not shown.
        elif event == "reset.tick":
            left, of = int(said["secs_left"]), int(said["of"])
            self._rest()
            self.mode, self.seconds, self.progress = "erasing", left, max(0, left - 1) / of
        elif event == "reset.done":
            self._rest()
            self.mode, self.progress = "erased", 0.0
        elif self.mode == "erasing":
            if event == "reset.called_off":
                self._rest()
                if self.locked:
                    self.mode = "locked"
        elif event == "lock.state":
            if self.locked:
                self._rest()
                self.mode = "locked"
            elif self.mode == "locked":
                self.mode, self._opened_at = "unlocking", self._now() + UNLOCKING_S
        elif self.mode in ("locked", "unlocking"):
            pass        # what she says to whoever is at the lock, and her welcome once she is opened, are not shown
        elif event == "sleep.begin":
            self._rest()
            self.mode = "asleep"
        elif self.mode == "asleep":
            if event == "sleep.wake":
                self._rest()
            # Until then the face is dark, whatever is heard or said.
        elif event == "mute.toggled":
            self.following = False
            self._rest()
        elif self.muted and event == "listener.state":
            pass        # what the listener was in the middle of when it was muted is not shown
        elif event == "listener.state":
            self._listener(said.get("state"))
        elif event == "llm.started":
            # What was said has been given to her to answer: now it is shown, and not before.
            if self.heard or self._so_far:
                self._next_turn()       # given to her to answer without a new recording: a turn of its own
            self.mode, self.heard, self.answer, self._so_far = "thinking", said.get("text", ""), "", ""
        elif event == "llm.finished":
            if self.mode == "thinking" and not self._sounding:
                self._settle()      # nothing came of it
        elif event == "tts.started":
            if self.read_over:
                self._read_over_by = self._now() + READ_STAYS_AT_MOST_S      # until she has said it
            if not self._answers:
                self._line_begun_at = self._now()
                # Not an answer: a recorded line, her greeting, the reply to
                # a command. It is said and not shown, and what an earlier
                # conversation left on the face goes.
                self.mode, self.heard, self.answer = "speaking", "", ""
                self._before, self._so_far = [], ""
            # An answer's first sentence is still being made into sound: the
            # dots stay until it is heard.
        elif event == "tts.sentence":
            self.mode = "speaking"
            if self._answers:
                self.answer = said.get("text", "")
                self._phrased = self._phrase != "" and letters(self.answer) == self._phrase
                self._phrase = ""
                if not self._phrased:
                    self._so_far = f"{self._so_far} {self.answer}".strip()
        elif event == "tts.finished":
            if self._answers:
                self.mode = "thinking"      # more of the answer is to come
                if self._phrased:
                    # What she said was the phrase that fills the wait, and the wait goes on: the dots,
                    # and not the phrase standing still as if it were all she had to say.
                    self.answer, self._phrased = "", False
            elif self.mode in ("thinking", "speaking"):
                self._settle()
            self.read_over = False      # said: the clock
        # That she has read them is said at rest and while she says so, and gives way to anything else.
        if self.read_over and self.mode not in ("rest", "speaking"):
            self.read_over = False

    def _starting(self, event: str, said: dict) -> None:
        """While she starts nothing is heard and nothing is asked: the face
        is told what is loaded, and her voice if she says something."""
        if event == "boot.service_up":
            self._run_on()
            self._loaded.add(said.get("name"))
            self.progress = max([self.progress] + [at for name, at, _ in BOOT_MARKS if name in self._loaded])
            self.status = BOOT_LATE_WORDS if self.late else self._waits_for()[1]
        elif event == "boot.late":
            self.late, self.status = True, BOOT_LATE_WORDS
        elif event == "restart.execute":
            # Asked for here, by the control under the words: the app starts the board again and ends.
            self.late = self.sure = False
            self.status = ""
            self._rest()
            self.mode, self.progress = "off", 0.0
        elif event == "boot.complete":
            self.status = ""
            self.late = self.sure = False
            without = said.get("without") or ()
            self.trouble, self.trouble_says = next(((line, says) for name, line, says in WITHOUT if name in without),
                                                   ("", ""))
            self._rest()
            self._offers = True
            self._asks.append(("wifi.look", {}))
            self._asks.append(("told.look", {}))       # so that the settings have their row for it when they are opened
            if self.locked:
                self.mode = "locked"    # the lock said so before the boot did
            elif self._to_set_up:
                self._set_up()

    def _opened(self) -> None:
        """The lock has been shown opening: the face, of her speaking if
        she has begun her welcome (which is said and not shown); and what
        waited for it, the setup of a new device or the Wi-Fi page of one
        that is on no network."""
        self._rest()
        if self._sounding:
            self.mode = "speaking"
        if self._to_set_up:
            self._set_up()
        elif self._offers:
            self._asks.append(("wifi.look", {}))

    def _waits_for(self) -> tuple:
        """The next mark on the ring whose thing is not loaded: how far
        round it is, and the words until then."""
        return next(((at, words) for name, at, words in BOOT_MARKS if name not in self._loaded and at > self.progress),
                    (1.0, BOOT_LAST_WORDS))

    def _run_on(self) -> None:
        now = self._now()
        at, words = self._waits_for()
        self.status = BOOT_LATE_WORDS if self.late else words
        further = self.progress + (now - self._ran_on_at) / BOOT_USUALLY_S
        self.progress = max(self.progress, min(at - BOOT_SHORT_OF_A_MARK, further))
        self._ran_on_at = now

    def _listener(self, state: str) -> None:
        if self.page == "report" and self.report == "listening" and self.begun and state == "transcribing":
            # The recording ended by itself and is with Whisper, as one that "Done" ended is. The row is
            # taken away: it stands where Send will, and a tap meant for it could come as the words do.
            self.report, self.begun, self._ended_itself = "noting", False, True
        elif self.page == "report" and self.report == "noting" and self._ended_itself and state != "transcribing":
            # Nothing came of it (a noise, no words), and the listener listens on for the report.
            self.report = "listening"
        if state == "listening":
            self._next_turn()
            self.mode = "listening"     # a new exchange begins; the ones before it stay above it
        elif state == "waiting" and self.mode == "listening":
            # The listener has finished with what it recorded, and nothing of
            # it was given to her to answer: no words, a command, a word that
            # was let pass. The dots go, and nothing is shown of it.
            self._settle()

    def _settle(self) -> None:
        """Nothing more is coming: what was said stays for a while."""
        if not (self.heard or self.answer or self._before):
            self._rest()
            return
        self.mode = "after"
        self._rests_at = self._now() + (STAYS_AFTER_AN_ANSWER_S if self.answer or self._before else STAYS_UNANSWERED_S)

    def _now_said(self) -> list:
        """The turn on the face now: what he said (dots while he is heard), and
        her answer as said so far (dots until its first sentence, and while the
        phrase that filled the wait is over and the answer is still to come)."""
        turn = []
        if self.mode == "listening" or self.heard:
            turn.append(_turn("user", self.heard))
        if self.mode == "thinking" or self.answer or self._so_far:
            turn.append(_turn("aura", self._so_far or (self.answer if self._phrased else "")))
        return turn

    def _turns(self) -> list:
        """Every turn of the conversation, the earliest first, as the face lists
        them (the user, 30 December: "conversation bubbles get cut off and not
        entire conversation is displayed"; until then the face had the last
        exchange, and of her answer the sentence she was saying)."""
        return self._before + self._now_said()

    def _next_turn(self) -> None:
        """The turn on the face goes up among the ones before it, and the next begins. A
        question she did not answer (the wake phrase came while it was worked out) goes."""
        turn = [one for one in self._now_said() if one["says"]]
        if any(one["who"] == "aura" for one in turn):
            self._before += turn
        self.heard, self.answer, self._so_far, self._phrased = "", "", "", False

    def _rest(self) -> None:
        self.mode, self.heard, self.answer, self.level = "rest", "", "", 0.0
        self._before, self._so_far = [], ""
        self.progress, self.seconds, self.restarting = 1.0, 0, False


def _turn(who: str, says: str) -> dict:
    return {"who": who, "says": says}


def in_order(networks) -> list:
    """The networks as the list shows them: the one the device is on, then
    by their bars, then by name. By bars and not by strength, which changes
    a little each time it is measured: the list would never stand still."""
    return sorted(networks, key=lambda n: (not n["joined"], -n["bars"], n["name"].lower()))


def _parent(path: str) -> str:
    """The folder a document or a folder is in, by its path: "" for the top."""
    return path.rpartition("/")[0]


def _last(path: str) -> str:
    return path.rpartition("/")[2]


def _folders_over(path: str) -> list:
    """Every folder a path is in, the nearest first."""
    over, up = [], _parent(path)
    while up:
        over.append(up)
        up = _parent(up)
    return over


def _so_many_of(count: int, one: str) -> str:
    return "" if not count else f"{count} {one}" + ("" if count == 1 else "s")


def as_the_page_says(document: dict, first: bool = True) -> dict:
    """A document as the app lists it (rag/index.py: with its "passages" when
    it has been read, with an "error" when nothing could be made of it, with
    its "progress" while the ingest reads it, and with none of them while it
    waits for its turn: the ingest reads one at a time), as a row of the
    files page. Until 16 December a file that waited said "Being read" too,
    here and on the upload page; the user, asked, had it say that it waits.

    One that has been read and is now read through by her, or waits for
    that ("read_through", "ready_in_s": llm/reads.py), says so in place of
    "Ready to be asked about", with how far it is: she answers nothing
    until she has read them. `first`: it is the one she is at, and not one
    that waits for another. "Being read" is the ingest's reading, so this
    is "read through". About when she is ready is said once, over the list
    (`_says_of_the_documents`), as the face says it: a row has no room for
    it (the upload page's has, and says it of each)."""
    if "error" in document:
        return {"name": document["name"], "state": "refused", "says": "Cannot be used: " + document["error"]}
    if read_through(document):
        return {"name": document["name"], "state": "through",
                "says": f"Being read through, {int(100 * min(1.0, max(0.0, document['read_through'])))}%" if first
                        else "Waiting to be read through"}
    if "passages" in document:
        return {"name": document["name"], "state": "ready", "says": "Ready to be asked about"}
    return {"name": document["name"], "state": "reading", "says": "Being read" if "progress" in document else "Waiting to be read"}


def put_off(document: dict) -> bool:
    """Whether a document the app lists was read, and its reading through left
    until she is asleep (she was told to stop: "ready_in_s" is None), as the
    upload page tells it (`putOff` there)."""
    return ("passages" in document and isinstance(document.get("read_through"), (int, float))
            and document["read_through"] < 1 and document.get("ready_in_s", 0) is None)


def read_through(document: dict) -> bool:
    """Whether a document the app lists is being read through by her, or
    waits for it, while she answers nothing. Not one she reads asleep, after
    she was told to stop ("ready_in_s" is None then): she answers, nobody
    waits for it, and its row says what it said."""
    return ("passages" in document and isinstance(document.get("read_through"), (int, float))
            and isinstance(document.get("ready_in_s"), (int, float)))


def read_first(documents) -> str:
    """The name of the one of them she is reading through now: the one that
    is done soonest (she reads one after another); "" if she reads none."""
    return min(((document["ready_in_s"], document["name"]) for document in documents if read_through(document)),
               default=(0, ""))[1]


def reading(documents: int) -> str:
    """What the face says she is reading through, as she says it herself."""
    return "Reading your document" if documents == 1 else "Reading your documents"


def has_read(documents: int) -> str:
    """What the face says when she has read them through, while she says so."""
    return "I've read your document" if documents == 1 else "I've read your documents"


READY = "Ready"     # and under it, where it said when she would be


def in_about(left_s: float) -> str:
    """How long it will still take, as she says it (`in_about` in
    llm/reads.py, which the screen may not import; tests/aura holds the two
    to each other)."""
    if left_s < 50:
        return "in under a minute"
    minutes = max(1, int(left_s / 60 + 0.5))
    return "in about a minute" if minutes == 1 else f"in about {minutes} minutes"


def letters(text: str) -> str:
    """The letters and digits of `text`, small: by them a sentence is the same as the speaker writes it
    for the screen (without the marks that are not read out) and as it was given to the speaker."""
    return "".join(character for character in text.casefold() if character.isalnum())


def spelled(text: str) -> str:
    """The words of `text` by their letters and digits alone, small, with one blank between them: by them
    a place's name is the same however it was typed ("Port-au-Prince", "port au prince")."""
    return " ".join("".join(character if character.isalnum() else " " for character in text.casefold()).split())


def so_many_things(count: int) -> str:
    return "1 thing" if count == 1 else f"{count} things"


def told_day(when: str) -> str:
    """A day as it is written, "15 December 2026" for "2026-12-15"; what is no such day, as it is."""
    try:
        told = time.strptime(when, "%Y-%m-%d")
    except ValueError:
        return when
    return f"{told.tm_mday} {time.strftime('%B', told)} {told.tm_year}"


def told_on(when: str) -> str:
    return f"Told on {told_day(when)}" if when else ""


def place(zone: str) -> str:
    """A time zone's place as it is written: "Chicago" for "America/Chicago",
    "Buenos Aires, Argentina" for "America/Argentina/Buenos_Aires", "UTC"."""
    parts = zone.replace("_", " ").split("/")
    return ", ".join(reversed(parts[1:])) or parts[0]


def offset(minutes) -> str:
    """How far a zone is from UTC, as it is written: "UTC−6", "UTC+5:30",
    "UTC"; "" when it is not known."""
    if minutes is None:
        return ""
    hours, rest = divmod(abs(minutes), 60)
    return UTC + (("+" if minutes > 0 else "−") + str(hours) + (f":{rest:02d}" if rest else "") if minutes else "")


def _so_many(documents: int) -> str:
    return "1 document" if documents == 1 else f"{documents} documents"


def clock(now: time.struct_time) -> str:
    """The time as the face shows it: "9:41", "12:05"."""
    return f"{now.tm_hour % 12 or 12}:{now.tm_min:02d}"


def day(now: time.struct_time) -> str:
    """The date under the time: "Friday 11 December"."""
    return f"{time.strftime('%A', now)} {now.tm_mday} {time.strftime('%B', now)}"
