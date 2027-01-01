// The watch face. At rest: a dark face with the time large, Aura a thin ring of light at the edge, and the
// controls. In a conversation the ring thickens, the clock goes small to the top, and the middle is the
// conversation: what the user said on the left, what Aura says on the right. While she starts it is
// AuraVision's mark and name, and the ring as far round as she has come; when it closes, they give way to the clock. Told to
// shut down, it is the seconds that are left, and the ring goes as they go. Asleep, and when the seconds are
// over, it is dark. The settings control opens the settings in place of the clock and the conversation, and
// they open the Wi-Fi page; the ring stays, and goes on saying what she is doing.
//
// The face turns. The panel is round and lies flat, so there is no side of it that is the top: a finger on
// the ring, at the edge, turns everything round the middle with it, as the bezel of a watch is turned, and
// what is on the face stays under the finger. Let go while it is moving, the face runs on and comes to rest.
// `turned` is how far round it is.
//
// The look is AuraVision's (auravision.co): the room at night, with one warm light. The dial is flat black,
// what is written a warm white, and the ring is the ember; what is lit on a page is of the same tone. The
// clouds of warm light that moved behind the dial are off, so the ground costs nothing to draw; the ring
// and what is lit keep their tone. While she starts it is the mark, the psi in its ring, with the name
// under it. What the pages and the face have in common (sizes of type, tones, how round a thing is) is
// AuraKit's Look.
//
// It draws what it is told and decides nothing: screen/face.py works out `mode`, `heard` and `answer` from
// what the app does, and screen/screen.py sets them here and hears the taps. So it can be drawn in any state
// without the app:  tools/ui/look.py aura/screen/Face.qml --picture x.png --set mode=thinking --set "heard=..."
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: face
    width: 1080; height: 1080
    property real t: 0                       // seconds its movement has run
    property bool moving: true

    // What Aura is doing:
    //   boot        starting: the ring is `progress` of the way round, and `status` stands under her name
    //   rest        waiting for the wake phrase
    //   listening   the wake phrase was heard; the user's words are still to come, or have just been written down
    //   thinking    the answer is being worked out
    //   speaking    she is saying `answer`
    //   after       she has finished; the conversation stays on the face for a while
    //   asleep      dark, until she is spoken to or the face is tapped
    //   locked      the lock's page: a lock, what opens her, and the keypad or the way to it; dark, as when
    //               she sleeps, once the page is no longer up (`asked`)
    //   unlocking   she was opened: the lock opens, and then the face is there
    //   shutdown    she shuts down in `seconds`: the ring goes to `progress` through the second that is running
    //   off         the seconds are over: dark
    //   erasing     everything of the user's is erased in `seconds`: shown as the shutdown's are
    //   erased      it is, and she starts again as a new device
    property string mode: "rest"
    property string heard: ""                // what the user said, once it has been written down
    property string answer: ""               // the sentence Aura is saying, or said last
    property var turns: []                   // the conversation, each {who: "user" or "aura", says}: what the bubbles say
    onTurnsChanged: {
        // Row by row, so that the list is not made anew under a finger or at each sentence she says.
        for (let i = 0; i < turns.length; i++) {
            const one = { "who": String(turns[i].who), "says": String(turns[i].says) }
            if (i >= turnsSaid.count) {
                turnsSaid.append(one)
                if (one.who === "user") conversation.follows = true     // he asks again: the newest words come back
            } else if (turnsSaid.get(i).who !== one.who || turnsSaid.get(i).says !== one.says) turnsSaid.set(i, one)
        }
        while (turnsSaid.count > turns.length) turnsSaid.remove(turnsSaid.count - 1)
        if (turns.length === 0) conversation.follows = true
        if (moving) flows.restart()
        if (conversation.follows) Qt.callLater(conversation.positionViewAtEnd)
    }
    // The conversation moves: a bubble comes in or goes to a new size and the list follows it, for a third of a
    // second after its words change, or a finger moves the list. screen.py has the face drawn at every refresh
    // meanwhile, whatever she is doing (the user, 1 January: "the dynamic growing and scrolling is choppy").
    // While she listens and thinks it is drawn at every second refresh otherwise (face.py, `drawn_every`), and
    // that is when his bubble comes in, gets its words, and hers comes under it: fifteen pictures of a third
    // of a second's movement in place of thirty.
    readonly property bool flowing: flows.running || conversation.moving
    Timer { id: flows; interval: 450 }
    // The index of the last turn of his, or of hers.
    function lastTurn(who) { for (let i = turns.length - 1; i >= 0; i--) if (turns[i].who === who) return i; return -1 }
    property real level: 0                   // how loud her voice is at this moment, 0 to 1
    property bool muted: false               // the microphone is off: nothing is heard and nothing is said
    property bool following: false           // the five seconds after an answer: she listens, and what is on the face stays
    property real progress: 1                // how far round the ring is while she starts or shuts down, 0 to 1
    property string status: ""               // while she starts: what she is doing, in a few words
    property bool late: false                // her start is late: a control that starts the board again is under them
    // Her start begins with her mark alone, large and in the middle of the face, and then the mark goes to
    // its place on the page while her name, the words and the ring come in. The first frame is what
    // screen.py keeps as a picture, and the session has that picture on the panel before the app's window
    // is there and while the app is started again: the page comes up with the mark where the picture has
    // it, and it is seen to go from there. With the name, the words and the ring in it the picture was
    // one of a page on which something moves, standing still for as long as a restart takes, and looked
    // frozen (the user, 14 December). screen.py says when the first frame has been shown.
    property bool markAlone: false
    property real come: markAlone ? 0 : 1
    // The rest comes in when the mark is nearly at its place: her name is written where the large mark's
    // lower part was, and would have been written over it.
    readonly property real came: Math.max(0, (come - 0.7) / 0.3)
    Behavior on come { enabled: face.moving; NumberAnimation { duration: 700; easing.type: Easing.InOutCubic } }
    property bool sure: false                // it was tapped once, and asks to be tapped again
    property string trouble: ""              // she started without something: what she cannot do, where the day stands
    property string troubleSays: ""          // and in a sentence, on the page a tap on that opens
    // Locked (the app's lock says each, boot/lock.py):
    property bool asked: false               // the lock's page is up; it is not once nobody has been there for a minute
    property string proof: ""                // what the page asks for: "voice" or "passcode"
    property bool keys: false                // digits can open her: the keypad, or the way to it
    property bool hears: false               // a voice can, and is listened for
    property bool keying: false              // the keypad is on the page
    property int seconds: 0                  // while she shuts down: the seconds that are left
    property bool restarting: false          // and she starts again when they are over
    // The page that is open over the face, or none: "settings", the five it opens ("general", "wifi",
    // "security", "memory", "power"), "report" and "zone" (which General opens), "files" and "sound".
    property string page: ""
    // The page that is seen: the one that is open, and one that was closed until it has gone, as the face
    // comes back under it. From one page to another the one gives way to the other. (The user, 1 January:
    // "UI flashes when switching screens". Until then a page that was closed was gone in one frame and the
    // face came up out of the black after it, and one page stood in another's place in one frame.)
    property string pageSeen: ""
    property string pageWas: ""              // the one before it, while it gives way
    property string pageBefore: ""           // what `page` was before it was last changed
    property real changed: 1                 // 0 to 1: how far the one has given way to the other
    NumberAnimation { id: changing; target: face; property: "changed"; from: 0; to: 1; duration: 220 }
    onPageChanged: {
        const from = pageBefore
        pageBefore = page
        if (page === "") return              // closed: it is seen until it has gone
        if (moving && from !== "" && from !== page && paging > 0.5) {
            pageWas = from; pageSeen = page; changing.restart()
        } else {
            changing.stop(); pageWas = ""; pageSeen = page; changed = 1
        }
    }
    // How much of a page is seen, by its name. The one that gives way stays longer than the other takes to
    // come: drawn over it, the new one covers it, and two pages half there each are a face a fifth darker.
    function pageShows(name) {
        return name === pageSeen ? paging * changed : name === pageWas ? paging * (1 - changed * changed * changed) : 0
    }
    // What the files page shows, which it still shows while it goes: closed, the app has no view for it.
    property string filesSeen: ""
    onFilesChanged: if (files !== "") filesSeen = files
    property int volume: 0                   // how loud the loudspeaker is set, 0 to 100, for the sound page
    // For the Security page (SecurityPage.qml says what each is); `prompt`, `denied` and `attempt` are also
    // what the lock says of the last thing said or typed while she is locked.
    property bool lock: false
    property string unlocks: "voice"
    property bool coded: false
    property bool voiced: false
    // For General's row that holds her to her owner's voice (GeneralPage.qml says what each is).
    property bool gated: false
    property bool ownerOnly: false
    property string ownerWhy: ""
    property string securing: ""
    property string proves: "voice"
    property string prompt: ""
    property bool denied: false
    property int attempt: 0
    property bool setup: false               // she is being set up for the first time: the name, then Security
    // For the Wi-Fi page, and the settings' row that opens it (WifiPage.qml says what each is).
    property var networks: []
    property string network: ""
    property string address: ""
    property bool radio: true
    property bool looking: false
    property string choosing: ""
    property string step: ""
    property bool hidden: false
    property bool signIn: false
    property string online: ""
    property string portal: ""               // the sign-in page, for its own page (PortalPage.qml)
    property string about: ""
    property string joining: ""
    property string refused: ""
    property alias typed: wifi.typed         // what has been typed of a password; the page's own
    // For the files page (FilesPage.qml says what each is).
    property string files: ""
    property string way: ""                  // of the files page, while connecting: "" asks, "phone" or "computer"
    property string where: ""
    property string puck: ""                 // the name in the address a computer types, before ".local"
    property string user: ""                 // the user's name, as the app has it
    property bool naming: false              // General is asking for a name
    property string whose: "puck"            // which: the puck's, or the user's
    property string nameWhy: ""              // why the one that was typed was not taken
    // For the time zone's page, and General's row that opens it (ZonePage.qml says what each is).
    property string zone: ""                 // the zone the board is in, as the app names it
    property string zoneIs: ""
    property string zoneOffset: ""
    property string seek: ""
    property string sought: ""
    property int found: 0
    property string foundSays: ""
    property string region: ""
    property string regionIs: ""
    property var places: []
    property string zoning: ""
    property string zoneWhy: ""
    property bool offered: false
    // For the memory's page, and the settings' row that opens it (MemoryPage.qml says what each is).
    property bool remembers: false           // the app has said what she keeps of what the user told her
    property bool keeping: true
    property int told: 0
    property string folder: ""
    property string folderIs: ""
    property var things: []
    property string thing: ""
    property string thingSays: ""
    property string thingTold: ""
    property bool thingLimit: false
    property bool everything: false
    property string toldSays: ""
    property string toldWhy: ""
    property var qr: []
    property string code: ""
    property string connected: ""
    property int paired: 0
    property var documents: []
    property string within: ""               // the folder the files page has open; "" for the top
    property int putOff: 0                   // documents left to be read through while she is asleep
    property bool readNow: false             // she was asked to read those now
    property string removing: ""             // the document the files page shows alone, to be removed
    property bool picking: false             // the documents are being chosen, to be removed together
    property var picked: []                  // the names of the ones that are chosen
    property bool many: false                // the files page asks whether the chosen ones are to be removed
    property string filesSay: ""             // what it says over the list: how many are chosen, and what came of removing them
    property bool room: false                // a picture shows the code; on the device the page decides
    // She reads long documents through and answers nothing until she has (llm/reads.py): what the face says
    // of it at rest, in the clock's place.
    property bool reading: false
    property string readSays: ""             // "Reading your document"
    property string readyIn: ""              // "Ready in about 4 minutes"
    property real readFar: 0                 // how far she is, 0 to 1: the ring is as far round
    property string readLater: ""            // what the control that has her stop says: "Read it later"
    property bool readEnding: false          // it was tapped, and she has not stopped yet
    property bool readOver: false            // she has read them through, and the face says so while she does
    // For the report page (ReportPage.qml says what each is).
    property string report: ""
    property string words: ""
    property string handle: ""               // the Telegram name that goes with a report
    property bool own: false                 // and his conversations, summary reports and maps go with it
    property bool begun: false               // while a report is listened for: something has been said
    property alias written: reporting.typed  // what has been typed of the handle or of the report; the page's own
    property string update: ""               // the commit of a pack that is ready, or none
    property string updateSays: ""           // how it stands with the update, as General's row says it
    property string asleepAfter: "15 minutes"   // how long she stays open with nothing happening, as the Security page says it
    property bool finish: false              // what the last pack installed holds from the board's next start
    property bool fetching: false            // a pack is being fetched or put in place, or she is about to start again with it
    property bool summary: false             // a summary report is ready, and has not been opened on the upload page yet
    property string clock: "9:41"
    property string day: "Thursday 10 December"
    // How far round the face is turned, in degrees, clockwise: where its top is. A finger on the ring turns
    // it (below), and screen.py keeps where it was left.
    property real turned: 0
    readonly property bool turning: bezel.held || running.running       // by a finger, or still running on
    readonly property real grip: 438         // from the middle: a finger put down from here outwards turns the face
    signal filesTapped()
    signal muteTapped()
    signal settingsTapped()
    signal backTapped()                      // on a page: back to where it was opened from
    signal soundTapped()                     // the loudspeaker's control: how loud she speaks
    signal volumeMoved(int level)            // on the sound page
    signal generalTapped()                   // on the settings: the page each row opens
    signal wifiTapped()
    signal securityTapped()
    signal powerTapped()
    signal reportTapped()                    // on General
    signal lockTapped()                      // on the Security page: locked at the start, or no longer
    signal unlocksTapped()                   // what opens her: the other of the two
    signal asleepAfterTapped()               // how long she stays open: the next of the choices
    signal passcodeTapped()                  // a new passcode
    signal voiceTapped()                     // the voice, learned anew
    signal codeEntered(string code)          // six digits, there or on the lock's page
    signal keypadTapped()                    // on the lock's page: the keypad, in place of her owner's voice
    signal byVoiceTapped()                   // and back to the voice
    signal nextTapped()                      // in the first setup: on, without this
    signal sleepTapped()                     // on the Power page
    signal restartTapped()
    signal startAgainTapped()                // while she starts, and is late: the control under the words
    signal troubleTapped()                   // at rest: the line that says what she started without
    signal resetTapped()                     // there, and on the lock's page: the page that erases everything
    signal eraseHeld()                       // on that page: its control was held to its end
    signal handleTapped(string handle)       // on the report page: the Telegram handle that was typed
    signal typeTapped()                      // the report is to be typed, or what was heard put right
    signal wordsTyped(string words)          // and the words that were typed
    signal sendTapped()
    signal ownTapped(bool on)                // on the report page: whether his own goes with the report
    signal againTapped()
    signal doneTapped()                      // on the report page: what was said so far is the report
    signal updateTapped()
    signal shutDownTapped()
    signal networkTapped(string name)        // on the Wi-Fi page: a network in the list
    signal joinTapped(string password)       // and the password typed for the one that was chosen
    signal wifiNextTapped(string typed)      // a network's name or an office network's user name, typed
    signal otherTapped()                     // "Other network", under the list
    signal signInTapped()                    // the row that opens the network's sign-in page
    signal portalLoaded()                    // the sign-in page's browser loaded a page
    signal forgetTapped()                    // the control that forgets the network the device is on
    signal switchTapped(bool on)             // the switch that turns the Wi-Fi off and on
    signal connectTapped()                   // on the files page: let another phone or computer in
    signal phoneTapped()                     // send from a phone
    signal computerTapped()                  // send from a computer
    signal documentsTapped()                 // list the documents instead
    signal nameTapped()                      // on General: the puck's name
    signal puckNamed(string name)            // the name that was typed
    signal userTapped()                      // on General: the user's name
    signal userNamed(string name)            // the name that was typed
    signal zoneTapped()                      // on General: the time zone
    signal ownerOnlyTapped()                 // on General: the switch that holds her to her owner's voice
    signal readNowTapped()                   // the files page: read the documents that were left until she is asleep now
    signal readLaterTapped()                 // at rest, while she reads documents through: stop, and read them later
    signal placeTapped(string name)          // on its page: a region, or a place, in the list
    signal seekTapped()                      // the control that looks for a place by its name
    signal placeTyped(string text)           // what has been typed of the name
    signal foundEntered()                    // the key that enters: list the places that have it
    signal zoneKept()                        // in the first setup: the zone the board has is the right one
    signal zoneOther()                       // and it is not: the list
    signal memoryTapped()                    // on the settings: what she keeps of what the user told her
    signal thingTapped(string name)          // on its page: a section, or a thing, in the list
    signal keepTapped()                      // the switch: she keeps what she is told, or no longer
    signal forgetThingTapped()               // under the thing that is shown alone
    signal forgetAllTapped()                 // "Forget everything", under the sections
    signal forgetAllHeld()                   // and the control of the page that asks, held to its end
    signal forgetDevicesTapped()             // forget every phone and computer that was let in
    signal documentTapped(string name)       // a document in the files page's list
    signal removeTapped()                    // remove the document that is shown alone, or the ones that were chosen
    signal selectTapped()                    // "Select", under the documents: they are chosen from now on
    signal pickTapped(string name)           // the bin at the end of a document's row: the same, with it chosen
    signal allTapped()                       // choose every document, or none
    signal chosenTapped()                    // the control that removes the chosen ones: ask first
    signal touched()                         // a page was touched in a way that is no tap: it stays open
    signal turnedTo(real degrees)            // the face was turned and has come to rest there, 0 to 360
    signal tapped()                          // anywhere on the face; asleep it wakes her, and while she shuts
                                             // down it calls that off (screen.py)
    signal restoreHeld()                     // a finger held on the glass: the restore page, at the next start

    // How smoothly it is drawn, for whoever asks (screen.py): frames since `frames` was last set to 0, and the
    // longest wait between two of them, in ms. With `lastFrame` set to 0 the wait for the next is not counted.
    // A wait is as long as the animation says the frame took (`frameTime`, counted by a clock nothing sets),
    // not the board's clock at one frame less the board's clock at the one before: started from power off,
    // the board's clock is put right by the network a few seconds after she has started, and that was counted
    // as a wait ("the longest wait between two was 1619.69 s", the Orin NX, 12 December). The board's clock
    // only says when a wait ended.
    property int frames: 0
    property real longestWait: 0
    property real lastFrame: 0
    property string waits: ""                // each wait of over 50 ms: "when it ended (ms since 1970):ms "
    // It also moves the face on: `t` goes with each frame. At rest it goes in steps instead (`calm`, below).
    FrameAnimation {
        running: face.moving && !face.calm
        onTriggered: {
            const waited = 1000 * frameTime
            if (face.lastFrame > 0 && face.frames > 0) {
                face.longestWait = Math.max(face.longestWait, waited)
                if (waited > 50)
                    face.waits += Date.now() + ":" + Math.round(waited) + " "
            }
            face.lastFrame = Date.now()
            face.frames += 1
            face.t = (face.t + frameTime) % 3600
        }
    }
    // At rest, with nothing open, nothing held and nothing read through, all that moves is the ring's colours,
    // once round in twelve seconds. Drawn at every refresh that is the ring and its glow made anew sixty times
    // a second to move half a degree: the GPU was at 8 to 11 % on the Orin NX at rest, with the face as it is
    // (the user, 26 December, against 5 % on a new board). So at rest `t` goes ten times a second, three
    // degrees of a soft turn at a time, and between the steps nothing on the face changes and nothing is
    // drawn. Dark, nothing of it is seen, and it does not go at all. A step is a frame, and the time between
    // two is not a wait.
    readonly property bool calm: dark || (mode === "rest" && !paged && !reading && !turning && !sure && !fetching)
    readonly property int calmSteps: 10                                 // a second
    onCalmChanged: lastFrame = 0
    Timer {
        interval: 1000 / face.calmSteps; repeat: true
        running: face.moving && face.calm && !face.dark
        onTriggered: { face.t = (face.t + interval / 1000) % 3600; face.frames += 1 }
    }

    readonly property bool booting: mode === "boot"
    readonly property bool erasing: mode === "erasing" || mode === "erased"
    readonly property bool leaving: mode === "shutdown" || erasing
    readonly property bool locking: mode === "locked" || mode === "unlocking"
    readonly property bool dark: mode === "asleep" || mode === "off" || (mode === "locked" && !asked)
    // The one page there is while she is locked is the one that erases everything, for whoever cannot open her.
    readonly property bool paged: page !== "" && !booting && !leaving && !dark && (!locking || page === "reset")
    readonly property bool talking: mode !== "rest" && !booting && !leaving && !dark && !paged && !locking
    readonly property bool userShown: talking && (mode === "listening" || heard !== "")
    readonly property bool auraShown: talking && (mode === "thinking" || answer !== "")
    readonly property bool conversed: talking && turns.length > 0
    // She reads documents through, and the face is at rest: it says so where the clock is large otherwise.
    // When she has read them it says so while she does, and goes to the clock when she has said it.
    readonly property bool readShown: reading && !paged && (mode === "rest" || (readOver && mode === "speaking"))
    // 1 while she starts, 0 once she has: her name is there for its first half, the clock for its second.
    property real starting: booting ? 1 : 0
    // 1 while she shuts down: the seconds in the clock's place.
    property real going: leaving ? 1 : 0
    // The panel's light is out (screen.py says so, on a board that switches it): nobody sees the picture, so
    // the black is there or is not, and takes no time over it. Woken, her face is whole in the next frame, and
    // the light is put on when that frame is on the screen.
    property bool unlit: false
    // 1 while the face is dark.
    property real darkness: dark ? 1 : 0
    // 1 while she is locked or is being opened: neither the clock nor the controls.
    property real shut: locking ? 1 : 0
    Behavior on shut { enabled: face.moving; NumberAnimation { duration: 400; easing.type: Easing.InOutCubic } }
    // 1 while the lock's page is on the face.
    property real locks: locking && !dark ? 1 : 0
    Behavior on locks { enabled: face.moving; NumberAnimation { duration: 400; easing.type: Easing.InOutCubic } }
    // 1 while that page has the keypad on it, in the lock's place.
    property real keyed: mode === "locked" && keying ? 1 : 0
    Behavior on keyed { enabled: face.moving; NumberAnimation { duration: 250 } }
    // 0 while she is locked, 1 once she is opened: how far the lock's shackle has come out of it. It waits
    // a moment, so that a keypad that was on the page has gone and the lock is seen to open.
    property real opened: mode === "unlocking" ? 1 : 0
    Behavior on opened {
        enabled: face.moving
        SequentialAnimation {
            PauseAnimation { duration: 160 }
            NumberAnimation { duration: 520; easing.type: Easing.OutBack; easing.overshoot: 1.6 }
        }
    }
    // 1 while a page is open: the page in place of the clock and the controls.
    property real paging: paged ? 1 : 0
    // How much of the ring is drawn: as much as she has come while she starts, as much as there is time left
    // while she shuts down, and all of it otherwise.
    // While she reads documents through it is as far round as she has read, whatever is on the face: a
    // conversation, a page. Until she has read something there is none of it, and the faint track alone.
    readonly property bool readRound: reading && !booting && !leaving && !locking
    property real drawnRound: booting || leaving ? progress : readRound ? readFar : 1
    // 0 at rest, 1 in a conversation: where the clock is, and how much colour is in the dial.
    property real wake: userShown || auraShown || conversed ? 1 : 0
    // 1 while the face says that she reads documents through.
    property real reads: readShown ? 1 : 0
    // The same for the ring, which goes from one thing it shows to the next at one pace (`hearing`, `saying`).
    property real readRing: readShown ? 1 : 0
    // 1 while the clock is small and at the top: in a conversation, and while the face says that she reads.
    // One movement for both, so that the clock stays where it is when she is spoken to while she reads.
    property real small: userShown || auraShown || conversed || readShown ? 1 : 0
    // 1 while the ring is not whole because she reads: where the rest of it will be is drawn faintly.
    property real track: readRound ? 1 : 0
    // How much of each the ring shows.
    // While a report that was said is made into words she listens no more, and works: the ring says so.
    readonly property bool noting: page === "report" && report === "noting"
    // On the Security page she listens for the owner's voice while a sentence in it is asked for and while she
    // learns it, whenever she is not speaking herself: it is the app's lock that has the listener record then
    // (boot/lock.py), with no wake phrase, and the listener says nothing of it until a recording begins.
    readonly property bool awaited: page === "security" && (securing === "voice" || (securing === "prove" && proves === "voice"))
                                    && mode !== "speaking" && !muted
    property real hearing: !noting && (mode === "listening" || following || awaited
                                       || (mode === "locked" && asked && hears && !keying)) ? 1 : 0
    property real working: mode === "thinking" || noting ? 1 : 0
    property real saying: mode === "speaking" ? 1 : 0
    property real voice: level
    property real silenced: muted && !booting && !leaving ? 1 : 0
    Behavior on starting { enabled: face.moving; NumberAnimation { duration: 900; easing.type: Easing.InOutCubic } }
    Behavior on going { enabled: face.moving; NumberAnimation { duration: 400; easing.type: Easing.InOutCubic } }
    Behavior on darkness { enabled: face.moving && !face.unlit; NumberAnimation { duration: 1200; easing.type: Easing.InOutCubic } }
    // A page and the conversation come in the same way: quickly, and slowly to rest (Look.settles).
    Behavior on paging { enabled: face.moving; NumberAnimation { duration: 300; easing.type: Easing.BezierSpline; easing.bezierCurve: Look.settles } }
    // At a quarter of the ring a second: it follows her smoothly, and catches up in a second with what came early.
    // While she shuts down, a tenth of the ring a second: it goes as the seconds go.
    // (While she reads through it is quick: the whole ring of the face at rest is back at its beginning in a
    // second, where it would be four seconds on its way.)
    Behavior on drawnRound { enabled: face.moving; SmoothedAnimation { velocity: face.leaving ? 0.1 : face.reading ? 1 : 0.25 } }
    Behavior on wake { enabled: face.moving; NumberAnimation { duration: 450; easing.type: Easing.BezierSpline; easing.bezierCurve: Look.settles } }
    Behavior on reads { enabled: face.moving; NumberAnimation { duration: 450; easing.type: Easing.BezierSpline; easing.bezierCurve: Look.settles } }
    Behavior on small { enabled: face.moving; NumberAnimation { duration: 450; easing.type: Easing.BezierSpline; easing.bezierCurve: Look.settles } }
    Behavior on track { enabled: face.moving; NumberAnimation { duration: 450 } }
    Behavior on readRing { enabled: face.moving; NumberAnimation { duration: 300 } }
    Behavior on hearing { enabled: face.moving; NumberAnimation { duration: 300 } }
    Behavior on working { enabled: face.moving; NumberAnimation { duration: 300 } }
    Behavior on saying { enabled: face.moving; NumberAnimation { duration: 300 } }
    Behavior on voice { enabled: face.moving; NumberAnimation { duration: 90 } }
    Behavior on silenced { enabled: face.moving; NumberAnimation { duration: 300 } }
    property real gripped: bezel.held ? 1 : 0                // a finger has the ring, and turns the face with it
    Behavior on gripped { enabled: face.moving; NumberAnimation { duration: 160 } }
    // The ring's pulse: 0 to 1 and back, once in two seconds.
    readonly property real pulse: 0.5 + 0.5 * Math.sin(face.t * Math.PI)

    // The conversation has the room from under the date to above the controls, 318 to 724. What the user said
    // may take 250 of it; once Aura has words of her own it is held to two lines, so that hers have 240 at
    // the least. Each bubble's limits keep it inside the ring whatever was said.
    readonly property real roomFrom: 318
    readonly property real roomTo: 724
    readonly property real between: 24

    Rectangle { anchors.fill: parent; color: "black" }
    // Everything on the face, turned as far as the face is. What is not in it is the same whichever way it
    // is turned: the black under it, the dark of her sleep, and the round edge.
    Item {
        id: dial
        objectName: "dial"
        anchors.fill: parent
        rotation: face.turned
        Item {
            id: backdrop
            anchors.fill: parent
            // Flat black, and nothing drawn over it that moves. The clouds (`ColourField`) were the
            // dial's ground until 13 December; the glass still bends this, and it is the same black.
            Rectangle { anchors.fill: parent; color: "black" }
            // Where the ring will be, while she starts and while she reads documents through, and where it
            // was, while she shuts down.
            Halo {
                anchors.centerIn: parent; size: 1134
                visible: opacity > 0; opacity: 0.16 * Math.max(face.starting, face.going, face.track) * face.came
                thickness: 3; glow: 0
            }
            // The ring: thin at rest; thick and pulsing while she listens, as bright with a page up as on the
            // face (the user at the panel, 15 December: the ring did not always pulse when she listened; on the
            // Security page it was at rest while she waited for his voice); steady while she thinks; as thick as
            // her voice is loud while she speaks. As drawn its outer edge is 474 from the middle and, at its
            // thickest, 28, its inner edge 448 (Halo says why it is not what these numbers say).
            // While she starts it is as far round as she has come, and while she shuts down as far as there is
            // time left; then it moves with her voice if she says something. While she starts it also breathes,
            // thicker and brighter and back once in two seconds, from her first second to her last: it goes
            // round only as each model is loaded, and one that takes minutes left a still arc over still
            // words, which is a page that has stopped (the user's word, 16 December). While the face says
            // that she reads documents through it is as far round as she has read, still: it neither swells
            // nor does its glow breathe (the user, 31 December, with a film of the panel: "distortion from
            // pulsating bar in the back", the glow's band outside the bar). It moves as she reads. It is as still
            // while she says that she has read them, with the face saying so: her voice does not move it then
            // (the user, 1 January: at a reading's end the "screen flashed and went back to home screen"; the ring
            // swelled with her voice over the face at rest, twice as bright as the page had been). Spoken to
            // while she reads, it goes from the one to the other without growing dim between. In a finger's grip
            // it is a little thicker and brighter, whatever she is doing: it has been taken hold of.
            Halo {
                objectName: "ring"
                anchors.centerIn: parent; size: 1134; turn: face.t * 30
                // Muted it is not seen, and is not made anew as it turns. While she reads and has read nothing yet it
                // runs back to the top and is gone: a stub left there, breathing, looked warped (the user, 31 December).
                visible: opacity > 0 && !(face.readRound && sweep < 1)
                sweep: 360 * face.drawnRound
                thickness: Math.min(28, 5 + 2 * face.wake + face.hearing * (11 + 10 * face.pulse) + face.working * (5 + 3 * face.pulse)
                                        + face.saying * (1 - face.readRing) * (5 + 16 * face.voice)
                                        + (face.starting + face.going) * (5 + 8 * face.voice)
                                        + 5 * face.starting * face.pulse + face.readRing * 5
                                        + face.locks * (8 * face.voice + 8 * face.opened) + 5 * face.gripped)
                glow: 0.35 + face.hearing * (0.4 + 0.25 * face.pulse) + face.working * 0.3
                      + face.saying * (1 - face.readRing) * (0.3 + 0.35 * face.voice)
                      + (face.starting + face.going) * 0.35 + 0.25 * face.starting * face.pulse
                      + face.readRing * 0.3
                      + 0.45 * face.locks * face.opened + 0.3 * face.gripped
                opacity: (0.55 + 0.45 * Math.max(face.wake, face.hearing, face.saying, face.starting, face.going, face.locks, face.gripped,
                                                 Math.min(1, face.readRing + face.hearing + face.saying)))
                         * (1 - face.silenced) * face.came
                         * (face.readRound ? Math.min(1, sweep / 6) : 1)    // its last degrees fade as it runs back to nothing
            }
            // Muted: the ring is one dull red, and still.
            Halo {
                anchors.centerIn: parent; size: 1134
                visible: face.silenced > 0; opacity: 0.8 * face.silenced
                thickness: 5; glow: 0.3
                colours: ["#ff5a3c", "#b53a24", "#ff5a3c", "#b53a24"]
            }
        }

        // While she starts: AuraVision's mark and name, as the website has them, and under them what she is
        // doing. The mark is there from the first frame; the rest comes in after it (`come`, `came`).
        Item {
            anchors.fill: parent
            visible: opacity > 0.01; opacity: Math.max(0, 2 * face.starting - 1)
            // Alone it is large and in the middle of the face (the user at the panel, 15 December, of the
            // picture that stands there while the app is not: "needs larger logo in the middle of the
            // screen"); as the rest comes in it goes to its place over her name, at the size it has there.
            Mark {
                objectName: "mark"
                readonly property real middle: 540 - 140 * face.come         // of the mark, from the top of the face
                anchors.horizontalCenter: parent.horizontalCenter; y: middle - size / 2
                size: 512 - 304 * face.come                                  // alone, the picture point for point
            }
            Type {
                objectName: "name"
                anchors.horizontalCenter: parent.horizontalCenter; anchors.horizontalCenterOffset: font.letterSpacing / 2
                y: 560; opacity: face.came
                text: "AURAVISION"; display: true; size: 40; font.letterSpacing: 20
            }
            Type {
                objectName: "status"
                anchors.horizontalCenter: parent.horizontalCenter; y: 660; opacity: face.came
                text: face.status; size: Look.note; color: Look.dim
            }
            // Late, the app says, and it waits on (up to ten minutes): the one thing there is to do about
            // it. A tap makes it ask, and a second tap starts the board again.
            GlassRow {
                objectName: "startover"
                visible: face.late
                anchors.horizontalCenter: parent.horizontalCenter; y: 736
                width: face.sure ? 540 : 340; height: 92
                backdrop: backdrop; icon: "rotate-cw"; label: face.sure ? "Tap again to restart" : "Restart"; lit: face.sure
                onTapped: face.startAgainTapped()
            }
        }
        // Locked: the lock's page, which comes when everything is loaded and before the face does, and
        // again when she has slept. A lock, that she is locked, and what the app's lock says: what opens
        // her, or why what was said or typed did not. Where digits can open her as well as a voice, a
        // control brings the keypad up in the lock's place, and one there takes it away again.
        Item {
            objectName: "lock"
            anchors.fill: parent
            visible: opacity > 0.01; opacity: face.locks * (1 - face.paging)
            enabled: face.mode === "locked" && face.asked && !face.paged
            Item {
                anchors.fill: parent
                visible: opacity > 0.01; opacity: 1 - face.keyed
                enabled: !face.keying
                Padlock {
                    objectName: "padlock"
                    anchors.horizontalCenter: parent.horizontalCenter; y: 214
                    opened: face.opened
                }
                Type {
                    objectName: "locked says"
                    anchors.horizontalCenter: parent.horizontalCenter; y: 500
                    text: face.opened > 0.5 ? "Unlocked" : "Locked"; display: true; size: Look.head
                }
                Type {
                    objectName: "lock prompt"
                    anchors.horizontalCenter: parent.horizontalCenter; y: 566
                    width: 600; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                    opacity: 1 - Math.min(1, 2 * face.opened)
                    text: face.prompt !== "" ? face.prompt : face.hears ? "Say a sentence to unlock" : ""
                    size: Look.note; color: face.denied ? Look.warm : Look.dim
                    textFormat: Text.PlainText      // the lock's words, as they are written
                }
                // What can be done here: the keypad, where digits open her, and erasing everything, for
                // whoever has neither her voice nor the passcode.
                // (Each is given its place in numbers: glass that a Row moves is not told that it was moved.)
                GlassButton {
                    objectName: "unlock_by_passcode"
                    visible: face.keys && face.mode === "locked"
                    x: 376; y: 756
                    backdrop: backdrop; icon: "key-round"; label: "Passcode"; size: 148
                    onTapped: face.keypadTapped()
                }
                GlassButton {
                    objectName: "to_the_reset"
                    visible: face.mode === "locked"
                    x: face.keys ? 556 : 466; y: 756
                    backdrop: backdrop; icon: "trash"; label: "Reset"; size: 148
                    onTapped: face.resetTapped()
                }
            }
            Proof {
                objectName: "locked"
                visible: opacity > 0.01; opacity: face.keyed
                enabled: face.keying
                by: "passcode"; title: "Locked"; prompt: face.prompt !== "" ? face.prompt : "Enter the passcode"
                refused: face.denied; attempt: face.attempt; t: face.t
                onEntered: (code) => face.codeEntered(code)
                onTouched: face.touched()
                GlassButton {
                    objectName: "unlock_by_voice"
                    visible: face.hears
                    x: 420; y: 828
                    backdrop: backdrop; icon: "audio-lines"; size: Look.control
                    onTapped: face.byVoiceTapped()
                }
                GlassButton {
                    objectName: "to_the_reset_from_the_keys"
                    x: face.hears ? 556 : 488; y: 828
                    backdrop: backdrop; icon: "trash"; size: Look.control
                    onTapped: face.resetTapped()
                }
            }
        }
        // While she shuts down: the seconds that are left where the time was, and how to call it off. The
        // seconds before everything is erased are shown the same way, and then that it is.
        Item {
            anchors.fill: parent
            visible: opacity > 0.01; opacity: face.going
            Type {
                objectName: "seconds"
                visible: face.seconds > 0
                anchors.horizontalCenter: parent.horizontalCenter; y: 236
                text: face.seconds; size: 310; weight: 200; font.letterSpacing: -12
            }
            Type {
                visible: face.seconds <= 0
                anchors.horizontalCenter: parent.horizontalCenter; y: 370
                text: face.erasing ? "Erased" : "Goodbye"; size: 120; weight: 200
            }
            Type {
                anchors.horizontalCenter: parent.horizontalCenter; y: 584
                objectName: "counting to"
                text: face.mode === "erased" ? "Starting again as a new device" : face.mode === "erasing" ? "Erasing everything"
                    : face.restarting ? "Restarting" : "Shutting down"
                size: Look.body; color: face.mode === "erasing" ? Look.warm : Look.dim
            }
            Type {
                objectName: "call it off"
                visible: face.mode !== "erased"
                anchors.horizontalCenter: parent.horizontalCenter; y: 800
                text: "Tap to cancel"; size: Look.body; weight: Look.strong
            }
        }
        // The time: large in the middle at rest, small at the top in a conversation and while the face says
        // that she reads documents through.
        Item {
            anchors.fill: parent
            visible: opacity > 0.01; opacity: (1 - Math.min(1, 2 * face.starting)) * (1 - face.going) * (1 - face.paging) * (1 - face.shut)
            Type {
                anchors.horizontalCenter: parent.horizontalCenter; y: 236 - 144 * face.small
                text: face.clock; size: 310 - 186 * face.small; weight: 200; font.letterSpacing: -12 + 8 * face.small
            }
            Type {
                objectName: "day"
                visible: face.trouble === "" || face.small > 0.5
                anchors.horizontalCenter: parent.horizontalCenter; y: 584 - 344 * face.small
                text: face.day; size: Look.body - (Look.body - Look.note) * face.small; color: Look.dim
            }
            // She reads long documents through, and answers nothing until she has (the user, 16 and 17
            // December: "Aura should be suspended while ingestion takes place and user should be warned aura
            // cannot be used during that time with approximate time needed"). At rest the face says so where
            // the time is large otherwise: what she reads, about when she is ready, as she says it aloud, and
            // a control that has her stop and read them when she is next asleep. How far she is, the ring
            // says. Spoken to, the conversation is here in its place, and this again when it has gone.
            // When she has read them it says so, as she does, and its control goes; when she has said it, it
            // goes and the clock grows, in one movement. Its words are there until it has gone: the app has
            // none for it from the moment the reading is over, and they went in one frame, over a control left
            // with its moon alone. Words that change while it is seen go and the new ones come, in a third of
            // a second.
            Item {
                id: readingSays
                objectName: "reading"
                anchors.fill: parent
                // Faint for the first half of the way: the clock is large over where the words are until then.
                visible: opacity > 0.01; opacity: face.reads * face.reads
                enabled: face.readShown && !face.dark
                property string says: ""
                property string ready: ""
                property string later: ""
                property string saysNext: ""
                property string readyNext: ""
                property real worded: 1              // 0 while its words change
                readonly property string laterNow: face.readEnding ? "Stopping" : face.readLater
                onLaterNowChanged: if (laterNow !== "") later = laterNow
                function told() {
                    if (face.readSays !== "") saysNext = face.readSays
                    if (face.readyIn !== "") readyNext = face.readyIn
                    if (saysNext === says && readyNext === ready) return
                    if (face.moving && face.reads > 0.5 && (says !== "" || ready !== "")) {
                        if (!turnsOver.running) turnsOver.start()
                    } else {
                        turnsOver.stop(); says = saysNext; ready = readyNext; worded = 1
                    }
                }
                Connections {
                    target: face
                    function onReadSaysChanged() { readingSays.told() }
                    function onReadyInChanged() { readingSays.told() }
                }
                SequentialAnimation {
                    id: turnsOver
                    NumberAnimation { target: readingSays; property: "worded"; to: 0; duration: 130 }
                    ScriptAction { script: { readingSays.says = readingSays.saysNext; readingSays.ready = readingSays.readyNext } }
                    NumberAnimation { target: readingSays; property: "worded"; to: 1; duration: 200 }
                }
                Type {
                    objectName: "reads"
                    anchors.horizontalCenter: parent.horizontalCenter; y: 352 + 40 * (1 - face.reads)
                    text: readingSays.says; size: Look.body; color: Look.dim; opacity: readingSays.worded
                }
                Type {
                    objectName: "ready in"
                    anchors.horizontalCenter: parent.horizontalCenter; y: 408 + 40 * (1 - face.reads)
                    text: readingSays.ready; size: Look.title; weight: Look.strong; opacity: readingSays.worded
                }
                GlassRow {
                    objectName: "later"
                    property real offered: face.reading && !face.readOver ? 1 : 0       // (it does not come back as the words go)
                    Behavior on offered { enabled: face.moving; NumberAnimation { duration: 250 } }
                    visible: face.reads > 0.01 && offered > 0.01
                    anchors.horizontalCenter: parent.horizontalCenter; y: 540 + 40 * (1 - face.reads)
                    width: 440; height: 100
                    enabled: face.reading && !face.readEnding && !face.readOver
                    opacity: (readingSays.later === "Stopping" ? 0.6 : 1) * offered
                    backdrop: backdrop; icon: "moon"; label: readingSays.later
                    onTapped: face.readLaterTapped()
                }
            }
            // She started without something she needs: where the day stands at rest, what she cannot do,
            // in the one warm light. A tap on it opens the page that says it whole and starts her again.
            Item {
                objectName: "trouble"
                visible: face.trouble !== "" && face.small <= 0.5
                enabled: !face.booting && !face.leaving && !face.dark && !face.paged && !face.locking
                anchors.horizontalCenter: parent.horizontalCenter; y: 560
                width: said.width + 52; height: 92
                opacity: there.pressed ? 0.5 : 1
                Type {
                    id: said
                    objectName: "cannot"
                    anchors.verticalCenter: parent.verticalCenter
                    text: face.trouble; size: Look.body; weight: Look.strong; color: Look.light
                }
                Icon {
                    anchors.left: said.right; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter
                    name: "chevron-right"; size: 40; color: Look.light
                }
                TapHandler { id: there; gesturePolicy: TapHandler.ReleaseWithinBounds; longPressThreshold: 0; onTapped: face.troubleTapped() }
            }
        }

        // The conversation: every turn of it, his on the left in pale glass and hers on the right in dark,
        // the earliest at the top (the user, 30 December: "conversation bubbles get cut off and not entire
        // conversation is displayed"; until then it had two bubbles, the last exchange, and of her answer the
        // sentence she was saying, cut at an ellipsis). A bubble is as tall as its words; the list keeps the
        // newest in view as she speaks, until a finger takes it back up, and follows again once it is
        // brought to the end. Dots until words come. The bubbles of the turn now are "heard" and "answer".
        ListView {
            id: conversation
            objectName: "conversation"
            // As wide as keeps a corner it is cut at inside the ring (at most 440 from the middle; the ring's inside is 447).
            x: 160; y: face.roomFrom + 40 * (1 - face.wake)
            width: 760; height: face.roomTo - face.roomFrom
            visible: opacity > 0.01; opacity: face.conversed ? 1 : 0
            Behavior on opacity { enabled: face.moving; NumberAnimation { duration: 250 } }
            enabled: face.conversed
            clip: true
            // (No spacing of the list's: a row has its gap over itself, and it comes with the row. The list's own
            // was there whole in the frame a row was added, and every turn above went up by it in that frame.)
            boundsBehavior: Flickable.StopAtBounds
            // Every row stays made while the conversation lasts: a row scrolled out of the cache is destroyed
            // with its glass, and made again when a finger brings it back.
            cacheBuffer: 100000
            model: ListModel { id: turnsSaid }
            property bool follows: true
            readonly property Item behind: backdrop     // a row's own `backdrop` would be the bubble's
            // Where a bubble is cut at the top of the list: not only are there turns above (a bubble that is full fills
            // the list, and its first words are not to be under the fade).
            // How much of it is seen: the fade is no taller, so that it lies over that bubble and no other.
            readonly property real cutAbove: {
                contentHeight
                const row = itemAt(0, contentY + 1)
                return row !== null && row.y + row.gap < contentY - 1 ? row.y + row.height - contentY : 0
            }
            onMovementStarted: { follows = false; face.touched() }
            onMovementEnded: follows = atYEnd
            onContentHeightChanged: if (follows) positionViewAtEnd()
            onHeightChanged: if (follows) positionViewAtEnd()
            delegate: Item {
                id: turn
                required property int index
                required property string who
                required property string says
                // A new row comes in: it grows from nothing and the turns above make way, as the list follows its end
                // (the user, 31 December: a bubble that came at once "flashes ... instead of having a smooth transition").
                property real come: face.moving ? 0 : 1
                Behavior on come { enabled: face.moving; NumberAnimation { duration: 350; easing.type: Easing.InOutCubic } }
                Component.onCompleted: come = 1
                readonly property real gap: index > 0 ? face.between * come : 0
                width: conversation.width; height: gap + bubble.height * come
                opacity: come
                SpeechBubble {
                    id: bubble
                    y: turn.gap
                    eases: face.moving
                    objectName: turn.index === face.lastTurn(turn.who) ? (turn.who === "user" ? "heard" : "answer") : "before"
                    backdrop: conversation.behind; pale: turn.who === "user"; t: face.t
                    followsMovement: true
                    // It grows with the words, however many, and the list follows its end: what does not fit is above,
                    // under the fade, and a finger brings it down (the user, 31 December, 14:58).
                    words: turn.says; keepsTheEnd: false
                    widest: 716; tallest: 100000; smallest: size
                    x: turn.who === "user" ? 0 : turn.width - width
                }
            }
        }
        // More of it above: the top of the list fades into the black, so a bubble is seen to go on up there.
        Item {
            objectName: "more above"
            x: conversation.x; y: conversation.y; width: conversation.width
            height: conversation.cutAbove < 24 ? conversation.cutAbove + 20 : Math.min(64, conversation.cutAbove)    // rows are 24 apart
            visible: conversation.visible && conversation.cutAbove > 0
            opacity: conversation.opacity
            Rectangle {
                anchors.fill: parent
                gradient: Gradient {
                    GradientStop { position: 0; color: "black" }
                    // A sliver of a bubble is no more than a line at the list's edge: it is covered whole.
                    GradientStop { position: 1; color: conversation.cutAbove < 24 ? "black" : "transparent" }
                }
            }
        }

        // The controls, at rest and in a conversation. They come with the clock. The two in the middle are
        // her sound: what she says (how loud) and what she hears (muted or not). The row is as wide as the
        // ring leaves room for at that height.
        Row {
            anchors.horizontalCenter: parent.horizontalCenter; y: 756; spacing: 32
            visible: opacity > 0.01
            opacity: (1 - Math.min(1, 2 * face.starting)) * (1 - face.going) * (1 - face.darkness) * (1 - face.paging) * (1 - face.shut)
            enabled: !face.booting && !face.leaving && !face.dark && !face.paged && !face.locking
            GlassButton {
                objectName: "files"; anchors.verticalCenter: parent.verticalCenter
                backdrop: backdrop; icon: "folder-open"; size: Look.control
                mark: face.summary           // a summary report is ready: the way to it is in there
                onTapped: face.filesTapped()
            }
            GlassButton {
                objectName: "sound"
                backdrop: backdrop; icon: "volume-2"; label: "Sound"; size: 148
                onTapped: face.soundTapped()
            }
            GlassButton {
                objectName: "mute"
                backdrop: backdrop; icon: "mic-off"; label: face.muted ? "Muted" : "Mute"; size: 148; lit: face.muted
                onTapped: face.muteTapped()
            }
            GlassButton {
                objectName: "settings"; anchors.verticalCenter: parent.verticalCenter
                backdrop: backdrop; icon: "settings"; size: Look.control
                mark: face.update !== ""     // an update is ready to be put in place: its row is in there, under General
                busy: face.fetching; turn: face.t * 300      // and while it is fetched and put in place, a wheel
                onTapped: face.settingsTapped()
            }
        }
        // A page comes in as the face goes, and goes as the face comes back (`pageSeen`). It takes a tap only
        // once it has arrived: until then a finger on it does nothing, and the back control is not hit where
        // mute was.
        SettingsPage {
            visible: opacity > 0.01; opacity: face.pageShows("settings")
            enabled: opacity > 0.99
            backdrop: backdrop; network: face.network; looking: face.looking; radio: face.radio
            update: face.update; finish: face.finish; lock: face.lock
            updateSays: face.updateSays; fetching: face.fetching
            remembers: face.remembers; keeping: face.keeping; told: face.told
            onGeneralTapped: face.generalTapped()
            onWifiTapped: face.wifiTapped()
            onSecurityTapped: face.securityTapped()
            onMemoryTapped: face.memoryTapped()
            onPowerTapped: face.powerTapped()
            onBackTapped: face.backTapped()
        }
        GeneralPage {
            id: general
            visible: opacity > 0.01; opacity: face.pageShows("general")
            enabled: opacity > 0.99
            backdrop: backdrop; update: face.update; puck: face.puck; naming: face.naming; nameWhy: face.nameWhy
            updateSays: face.updateSays; finish: face.finish; user: face.user; whose: face.whose
            busy: face.fetching; turn: face.t * 300      // once round in 1.2 s
            setup: face.setup; zone: face.zoneIs
            gated: face.gated; ownerOnly: face.ownerOnly; voiced: face.voiced; ownerWhy: face.ownerWhy
            onOwnerOnlyTapped: face.ownerOnlyTapped()
            onZoneTapped: face.zoneTapped()
            onNameTapped: face.nameTapped()
            onPuckNamed: (name) => face.puckNamed(name)
            onUserTapped: face.userTapped()
            onUserNamed: (name) => face.userNamed(name)
            onReportTapped: face.reportTapped()
            onUpdateTapped: face.updateTapped()
            onBackTapped: face.backTapped()
            onNextTapped: face.nextTapped()
            onTouched: face.touched()
        }
        ZonePage {
            visible: opacity > 0.01; opacity: face.pageShows("zone")
            enabled: opacity > 0.99
            backdrop: backdrop; zoneIs: face.zoneIs; zoneOffset: face.zoneOffset
            seek: face.seek; sought: face.sought; found: face.found; foundSays: face.foundSays
            region: face.region; regionIs: face.regionIs; places: face.places
            zoning: face.zoning; why: face.zoneWhy; setup: face.setup; offered: face.offered
            onPlaceTapped: (name) => face.placeTapped(name)
            onSeekTapped: face.seekTapped()
            onPlaceTyped: (text) => face.placeTyped(text)
            onFoundEntered: face.foundEntered()
            onKeepTapped: face.zoneKept()
            onOtherTapped: face.zoneOther()
            onBackTapped: face.backTapped()
            onNextTapped: face.nextTapped()
            onTouched: face.touched()
        }
        SecurityPage {
            visible: opacity > 0.01; opacity: face.pageShows("security")
            enabled: opacity > 0.99
            backdrop: backdrop; lock: face.lock; unlocks: face.unlocks; coded: face.coded; voiced: face.voiced
            phase: face.securing; proves: face.proves; prompt: face.prompt; refused: face.denied; attempt: face.attempt
            setup: face.setup; t: face.t; asleepAfter: face.asleepAfter
            onLockTapped: face.lockTapped()
            onUnlocksTapped: face.unlocksTapped()
            onAsleepAfterTapped: face.asleepAfterTapped()
            onPasscodeTapped: face.passcodeTapped()
            onVoiceTapped: face.voiceTapped()
            onCodeEntered: (code) => face.codeEntered(code)
            onBackTapped: face.backTapped()
            onNextTapped: face.nextTapped()
            onTouched: face.touched()
        }
        PowerPage {
            visible: opacity > 0.01; opacity: face.pageShows("power")
            enabled: opacity > 0.99
            backdrop: backdrop
            onSleepTapped: face.sleepTapped()
            onRestartTapped: face.restartTapped()
            onShutDownTapped: face.shutDownTapped()
            onResetTapped: face.resetTapped()
            onBackTapped: face.backTapped()
        }
        TroublePage {
            visible: opacity > 0.01; opacity: face.pageShows("trouble")
            enabled: opacity > 0.99
            backdrop: backdrop
            title: face.trouble; says: face.troubleSays
            onRestartTapped: face.restartTapped()
            onBackTapped: face.backTapped()
        }
        MemoryPage {
            visible: opacity > 0.01; opacity: face.pageShows("memory")
            enabled: opacity > 0.99
            backdrop: backdrop; keeping: face.keeping; told: face.told
            folder: face.folder; folderIs: face.folderIs; things: face.things
            thing: face.thing; thingSays: face.thingSays; thingTold: face.thingTold; thingLimit: face.thingLimit
            everything: face.everything; says: face.toldSays; why: face.toldWhy
            onThingTapped: (name) => face.thingTapped(name)
            onKeepTapped: face.keepTapped()
            onForgetTapped: face.forgetThingTapped()
            onAllTapped: face.forgetAllTapped()
            onAllHeld: face.forgetAllHeld()
            onBackTapped: face.backTapped()
            onTouched: face.touched()
        }
        ResetPage {
            visible: opacity > 0.01; opacity: face.pageShows("reset")
            enabled: opacity > 0.99
            backdrop: backdrop
            onEraseHeld: face.eraseHeld()
            onBackTapped: face.backTapped()
            onTouched: face.touched()
        }
        SoundPage {
            visible: opacity > 0.01; opacity: face.pageShows("sound")
            enabled: opacity > 0.99
            backdrop: backdrop; volume: face.volume
            onVolumeMoved: (level) => face.volumeMoved(level)
            onBackTapped: face.backTapped()
        }
        ReportPage {
            id: reporting
            visible: opacity > 0.01; opacity: face.pageShows("report")
            enabled: opacity > 0.99
            backdrop: backdrop; phase: face.report; words: face.words; handle: face.handle; muted: face.muted
            begun: face.begun; own: face.own
            onOwnTapped: (on) => face.ownTapped(on)
            onDoneTapped: face.doneTapped()
            onHandleTapped: (handle) => face.handleTapped(handle)
            onTypeTapped: face.typeTapped()
            onWordsTyped: (words) => face.wordsTyped(words)
            onSendTapped: face.sendTapped()
            onAgainTapped: face.againTapped()
            onBackTapped: face.backTapped()
        }
        WifiPage {
            id: wifi
            visible: opacity > 0.01; opacity: face.pageShows("wifi")
            enabled: opacity > 0.99
            backdrop: backdrop
            networks: face.networks; network: face.network; address: face.address; looking: face.looking
            radio: face.radio; choosing: face.choosing; about: face.about; joining: face.joining; refused: face.refused; turn: face.t * 300; setup: face.setup
            step: face.step; hidden: face.hidden; signIn: face.signIn; online: face.online
            onNetworkTapped: (name) => face.networkTapped(name)
            onJoinTapped: (password) => face.joinTapped(password)
            onGoOnTapped: face.nextTapped()
            onNextTapped: (typed) => face.wifiNextTapped(typed)
            onOtherTapped: face.otherTapped()
            onSignInTapped: face.signInTapped()
            onForgetTapped: face.forgetTapped()
            onSwitchTapped: (on) => face.switchTapped(on)
            onBackTapped: face.backTapped()
            onTouched: face.touched()
        }
        PortalPage {
            visible: opacity > 0.01; opacity: face.pageShows("portal")
            enabled: opacity > 0.99
            backdrop: backdrop; url: face.portal; shown: face.page === "portal"
            onLoaded: face.portalLoaded()
            onBackTapped: face.backTapped()
            onTouched: face.touched()
        }
        FilesPage {
            visible: opacity > 0.01; opacity: face.pageShows("files")
            enabled: opacity > 0.99
            backdrop: backdrop; view: face.filesSeen; way: face.way; where: face.where; qr: face.qr; code: face.code
            reveal: face.room
            connected: face.connected; paired: face.paired; network: face.network; documents: face.documents
            within: face.within; putOff: face.putOff; readNow: face.readNow; removing: face.removing; summary: face.summary
            picking: face.picking; picked: face.picked; many: face.many; says: face.filesSay
            onSelectTapped: face.selectTapped()
            onPickTapped: (name) => face.pickTapped(name)
            onAllTapped: face.allTapped()
            onChosenTapped: face.chosenTapped()
            onConnectTapped: face.connectTapped()
            onPhoneTapped: face.phoneTapped()
            onComputerTapped: face.computerTapped()
            onDocumentsTapped: face.documentsTapped()
            onForgetTapped: face.forgetDevicesTapped()
            onDocumentTapped: (name) => face.documentTapped(name)
            onRemoveTapped: face.removeTapped()
            onBackTapped: face.backTapped()
            onReadNowTapped: face.readNowTapped()
            onTouched: face.touched()
        }
    }
    // Asleep, and when she has shut down: dark.
    Rectangle { anchors.fill: parent; color: "black"; visible: opacity > 0; opacity: face.darkness }
    TapHandler {
        onTapped: face.tapped()
        longPressThreshold: 8
        onLongPressed: face.restoreHeld()
    }
    // The glass is round, and what the panel reports from beyond its edge is not a finger on the face.
    containmentMask: QtObject {
        function contains(point: point): bool { return Math.hypot(point.x - face.width / 2, point.y - face.height / 2) <= face.width / 2 }
    }

    // The ring is where the face is taken hold of. A finger put down on it, from `grip` outwards (nothing
    // that is tapped reaches so far), and moved, turns the face by the angle the finger goes round the
    // middle, so what was under the finger stays under it; it may then go anywhere on the face. A finger
    // that does not move is a tap, as anywhere (it wakes her, it calls a shutdown off), and one put down
    // further in is not this at all, wherever it goes. Not while the face is dark: there is nothing to turn.
    //
    // Not everything the panel reports is a finger. On 13 December the Orin NX's panel reported a touch
    // that nobody made, for twenty minutes and more: 602 to 612 from the middle, which is beyond the edge
    // of the round glass (540), never lifted, and at another place 54 times a second, within a degree and
    // a half. It was on the ring as the ring was then (anything from `grip` outwards), so the face went
    // with it: it trembled, at rest and while she spoke, and was drawn 60 times a second through all of
    // it. So the ring ends where the glass does, and a touch on it that trembles is let go of (`trembles`).
    Item {
        id: bezel
        anchors.fill: parent
        enabled: !face.dark
        containmentMask: QtObject {
            function contains(point: point): bool { return bezel.onTheRing(point) }
        }
        property bool held: false            // the face goes with the finger
        property real was: 0                 // the angle the finger was at, the last time it was looked at
        property var lately: []              // [ms, turned] of the last tenth of a second: how fast it is turned
        property real along: 0               // how far round the finger has gone since it was put down, degrees
        property var trail: []               // `along` at each of its last steps, `steps` of them and the one before
        property real letGoAt: 0             // `along` where a touch that trembled was let go of
        readonly property int steps: 32
        readonly property real again: 2.5    // degrees a touch that was let go of must go round to take the ring again
        function fromTheMiddle(point) { return Math.hypot(point.x - width / 2, point.y - height / 2) }
        function onTheRing(point) { const out = fromTheMiddle(point); return out >= face.grip && out <= width / 2 }
        function angle(point) { return Math.atan2(point.y - height / 2, point.x - width / 2) * 180 / Math.PI }
        function follow(point) {
            const now = angle(point)
            let more = now - was
            more -= 360 * Math.round(more / 360)         // the short way round, past where 180 meets -180
            was = now
            if (fromTheMiddle(point) < 90)               // at the middle a hair's breadth is half a turn
                return
            along += more
            if (!held) {                                 // let go of, because it trembled: until it goes somewhere
                if (Math.abs(along - letGoAt) < again)
                    return
                held = true                              // from here on: what it went meanwhile is not caught up
                trail = [along]
                lately = []
                return
            }
            face.turned += more
            const at = Date.now()
            lately = lately.filter((then) => at - then[0] <= 100).concat([[at, face.turned]])
            trail = trail.slice(-steps).concat([along])
            if (trail.length > steps && trembles()) {
                held = false
                letGoAt = along
                rest()
            }
        }
        // A touch that is at another place at every step and goes nowhere is not a finger turning the ring.
        // In its last `steps` steps it went a degree and a half or more, there and back, without ever being
        // two degrees from anywhere it had been, and ended less than a third of that way from where it
        // began. The touch nobody made (above) did so within 54 steps, a second, wherever it was looked at
        // in half a minute of it, and was never 1.5 degrees from where it had been. A finger that goes
        // round, however slowly, ends as far from where it began as it went; one that stands still on the
        // ring is at one place.
        function trembles() {
            let went = 0, least = trail[0], most = trail[0]
            for (let step = 1; step < trail.length; step++) {
                went += Math.abs(trail[step] - trail[step - 1])
                least = Math.min(least, trail[step])
                most = Math.max(most, trail[step])
            }
            return went >= 1.5 && most - least < 2 && Math.abs(trail[trail.length - 1] - trail[0]) < went / 3
        }
        // Degrees a second as the finger left it; nothing if it had stopped before it was lifted.
        function speed() {
            const at = Date.now()
            const of = lately.filter((then) => at - then[0] <= 100)
            if (of.length < 2 || at - of[of.length - 1][0] > 50 || of[of.length - 1][0] - of[0][0] < 16)
                return 0
            return 1000 * (of[of.length - 1][1] - of[0][1]) / (of[of.length - 1][0] - of[0][0])
        }
        function rest() {
            face.turned = ((face.turned % 360) + 360) % 360
            face.turnedTo(face.turned)
        }
        // A finger put down on the ring stops a face that is running on, there.
        PointHandler { onActiveChanged: if (active) running.stop() }
        DragHandler {
            target: null
            grabPermissions: PointerHandler.TakeOverForbidden      // what a finger already moves is not taken from it
            // It was put down on the ring and has moved. Not `held`: a touch that was let go of because it
            // trembled is still looked at, for when it goes somewhere.
            property bool taken: false
            onActiveChanged: {
                if (active) {
                    if (!bezel.onTheRing(centroid.pressPosition))
                        return                                      // put down further in, and come out to the ring
                    bezel.held = true
                    bezel.was = bezel.angle(centroid.pressPosition)
                    bezel.lately = []
                    bezel.along = 0
                    bezel.trail = [0]
                    taken = true
                    face.touched()
                    bezel.follow(centroid.position)
                } else if (taken) {
                    taken = false
                    if (!bezel.held)
                        return                                      // it was let go of before it was lifted, and is at rest
                    bezel.held = false
                    // It runs on as fast as it was let go, and slows to rest: the curve begins at three
                    // times its length over its time, so the length is a third of the speed times the time.
                    const speed = Math.max(-720, Math.min(720, bezel.speed()))
                    if (face.moving && Math.abs(speed) > 45) {
                        running.to = face.turned + speed * running.duration / 3000
                        running.start()
                    } else {
                        bezel.rest()
                    }
                }
            }
            onCentroidChanged: if (active && taken) bezel.follow(centroid.position)
        }
        NumberAnimation {
            id: running
            target: face; property: "turned"
            duration: 800; easing.type: Easing.OutCubic
            onStopped: if (!bezel.held) bezel.rest()
        }
    }
    RoundScreen {}
}
