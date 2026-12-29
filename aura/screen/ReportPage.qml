// A report of something wrong, in three steps. A page of the face (Face.qml), which the settings open; the
// face gives it what it shows and passes on what is done on it.
//
// First the user's Telegram handle, typed, and the page says that this is what it wants and why. Then what
// went wrong: said (the page listens as soon as the handle is in) or typed, and shown in a field of its own
// to be read before it leaves the device. What was heard can be put right with the keys. Then Send.
//
// A report is listened to through pauses, longer than a question is: nobody waits for an answer, and whoever
// says what went wrong thinks while he speaks. So the page says that she goes on listening once something
// has been said, and has a row that ends it, "Done". It stands where Send will stand, and cannot be tapped
// for Send by a finger that taps twice: between the two the words are with Whisper, and the page has no rows.
//
// Under the rows, while there are words to send, a switch: whether the user's own goes with the report, his
// recent conversations, the summary reports and the maps of his documents. It is for debugging, and off each
// time the page opens and after each report (the user, 27 December: not by default, "but option to add it
// should be made available on the form of a toggle for debugging purposes").
//
// Every piece of glass has its place in numbers. The two rows this page had at first stood in a Column,
// which is nothing wide until a row in it is shown and is then moved to the middle: the rows went with it
// without being told, and bent the backdrop 360 to their right (tools/ui/look.py now says so).
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    // Where the report has got to: "handle" (the keys, for the Telegram handle), "listening", "noting" (what
    // was said is being made into words), "typing" (the keys, for the words), "ready" (the words are there
    // to be sent), "missed" (nothing was heard), "sending", "sent", or "saved" (kept until there is a network).
    property string phase: ""
    property bool begun: false               // while it listens: something has been said
    property string words: ""                // what was heard or typed; while the handle is typed, why it was not taken
    property string handle: ""               // the Telegram handle, once it has been taken
    property bool muted: false               // the microphone is off: nothing will be heard
    property bool own: false                 // his conversations, summary reports and maps go with the report
    property alias typed: keys.text          // what has been typed, of the handle or of the words
    signal handleTapped(string handle)       // Next, with the handle as it was typed
    signal typeTapped()                      // the keys are wanted for the words
    signal wordsTyped(string words)          // Done, with the words as they were typed
    signal sendTapped()
    signal ownTapped(bool on)                // the switch: whether his own goes too
    signal againTapped()                     // say it, or say it again
    signal doneTapped()                      // while it listens: that was all of it
    signal backTapped()

    readonly property bool naming: phase === "handle"
    readonly property bool writing: phase === "typing"
    readonly property bool keyed: naming || writing
    readonly property bool over: phase === "sent" || phase === "saved"
    readonly property bool composing: phase !== "" && !keyed && !over
    readonly property bool has: phase === "ready" || phase === "sending"     // there are words in the field
    // Why the handle was not taken is shown from when Next is tapped until the next key.
    property bool told: false
    onWordsChanged: if (phase === "handle") told = words !== ""
    // A handle is typed from nothing. The words are typed on from what was heard, to be put right, and a
    // sentence that is begun begins with a capital. (It asks `phase` itself: `naming` and `writing` follow
    // it, and may not have yet when this runs.)
    onPhaseChanged: {
        if (phase === "handle")
            keys.text = ""
        else if (phase === "typing")
            keys.text = words
        keys.signs = false
        keys.capital = phase === "typing" && keys.text === ""
        told = false
    }

    // --- With the keys: the handle, or the words -----------------------------------------------------------
    Type {
        visible: page.keyed
        anchors.horizontalCenter: parent.horizontalCenter; y: page.naming ? 140 : 128
        text: page.naming ? "Report a problem" : "What went wrong?"; display: true; size: Look.head
    }
    Type {
        objectName: "asked"
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 200
        text: page.told && page.words !== "" ? page.words : "Type your Telegram handle, for the reply"
        size: Look.note; color: page.told && page.words !== "" ? Look.warm : Look.dim
    }
    // The handle, with the sign Telegram writes before one. One typed with the sign has it once.
    Rectangle {
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 244
        width: 560; height: 72; radius: Look.medium
        color: Look.field; border.width: 2; border.color: Look.edge
        Item {
            anchors.fill: parent; anchors.leftMargin: 32; anchors.rightMargin: 32
            clip: true
            Row {
                anchors.verticalCenter: parent.verticalCenter
                x: Math.min((parent.width - width) / 2, parent.width - width)     // of one too long, its end
                spacing: 4
                Type { text: "@"; size: Look.body; weight: Look.strong; color: Look.faint }
                Type { objectName: "name"; text: keys.text.replace(/^@+/, ""); size: Look.body; weight: Look.strong; textFormat: Text.PlainText }
                Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 3; height: 40; radius: 1.5; color: Look.ink }
            }
        }
    }
    // The words, on three lines; of more than three, the last three, which are what is being typed.
    Rectangle {
        visible: page.writing
        anchors.horizontalCenter: parent.horizontalCenter; y: 190
        width: 560; height: 128; radius: Look.medium
        color: Look.field; border.width: 2; border.color: Look.edge
        Type { id: hand; visible: false; size: Look.note; weight: Look.strong }   // the type the words are written in
        Item {
            anchors.fill: parent; anchors.margins: 10; anchors.leftMargin: 30; anchors.rightMargin: 30
            clip: true
            // (A TextEdit, for the mark that shows where the next letter goes; nothing is typed into it but
            // by the keys below.)
            TextEdit {
                objectName: "written"
                width: parent.width
                y: Math.min(0, parent.height - height)
                enabled: false; readOnly: true; activeFocusOnPress: false
                text: keys.text; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap
                color: Look.ink; font: hand.font
                cursorVisible: page.writing; cursorPosition: length
                cursorDelegate: Rectangle { width: 3; radius: 1.5; color: Look.ink }
            }
        }
    }
    Keyboard {
        id: keys
        objectName: "keys"
        visible: page.keyed
        anchors.horizontalCenter: parent.horizontalCenter; y: 340
        enter: page.naming ? "Next" : "Done"
        // The shortest handle Telegram gives is five signs; of the words, any are enough.
        ready: page.naming ? text.replace(/^@+/, "").length >= 5 : text.trim().length > 0
        onEntered: {
            if (page.naming) {
                page.told = true
                page.handleTapped(text)
            } else {
                page.wordsTyped(text)
            }
        }
        onTextChanged: page.told = false
    }

    // --- Without them: what was said, and what to do with it ------------------------------------------------
    Type {
        visible: !page.keyed
        anchors.horizontalCenter: parent.horizontalCenter; y: 140
        text: "Report a problem"; display: true; size: Look.head
    }
    // The words, in a field of their own, as large as they fit. Until there are words, what the page is doing.
    Rectangle {
        objectName: "said"
        visible: page.composing
        anchors.horizontalCenter: parent.horizontalCenter; y: 212
        width: 620; height: 196; radius: Look.medium
        color: page.has ? Look.field : "transparent"; border.width: 2; border.color: page.has ? Look.edge : Look.rim
        Type {
            objectName: "saidWords"
            anchors.fill: parent; anchors.margins: 22; anchors.leftMargin: 32; anchors.rightMargin: 32
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            wrapMode: Text.WordWrap; elide: Text.ElideRight
            fontSizeMode: Text.Fit; minimumPixelSize: 24
            text: page.has ? page.words
                : page.phase === "missed" ? "I didn't hear that"
                : page.phase === "noting" ? "One moment"
                : page.muted ? "The microphone is muted"
                : page.begun ? "I'm listening" : "Say what went wrong"
            size: Look.title; weight: Look.strong; textFormat: Text.PlainText
            color: page.has ? Look.ink : Look.dim
        }
    }
    Type {
        objectName: "note"
        visible: page.composing
        anchors.horizontalCenter: parent.horizontalCenter; y: 424
        text: page.phase === "ready" ? (page.handle !== "" ? "From @" + page.handle + ", with the device's recent log"
                                                           : "Sent with the device's recent log")
            : page.phase === "sending" ? "Sending"
            : page.phase === "missed" ? "Say it again, or type it"
            : page.phase === "noting" ? "Writing down what you said"
            : page.muted ? "It can be typed"
            : page.begun ? "Take your time, and tap Done at the end" : "Listening"
        size: Look.note; color: Look.dim; textFormat: Text.PlainText
    }
    Icon {
        visible: page.phase === "sent"
        anchors.horizontalCenter: parent.horizontalCenter; y: 232
        name: "check"; size: 92
    }
    Type {
        objectName: "over"
        visible: page.over
        width: 640; anchors.horizontalCenter: parent.horizontalCenter; y: page.phase === "sent" ? 344 : 262
        horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
        text: page.phase === "sent" ? "Sent, thank you" : "Saved, to be sent when the device is online"
        size: Look.title; weight: Look.strong
    }
    GlassRow {
        objectName: "send"
        visible: page.phase === "ready"
        x: 180; y: 476; height: 108
        backdrop: page.backdrop; icon: "send"; label: "Send"; lit: true
        onTapped: page.sendTapped()
    }
    // While the page listens: that was all of it. Lit once something has been said.
    GlassRow {
        objectName: "done"
        visible: page.phase === "listening" && !page.muted
        x: 180; y: 476; height: 108
        backdrop: page.backdrop; icon: "check"; label: "Done"; lit: page.begun
        onTapped: page.doneTapped()
    }
    // Under Send, side by side: say it again, or put it right with the keys. With nothing to send they are
    // where Send would be, and while the page listens the keys alone are offered, as wide as Send, under Done.
    GlassRow {
        objectName: "again"
        visible: page.phase === "ready" || page.phase === "missed" || page.over
        x: 180; y: page.phase === "ready" ? 600 : 476
        width: page.over ? 720 : 352; height: 108
        backdrop: page.backdrop; icon: "mic"; label: page.over ? "Report another" : "Again"
        onTapped: page.againTapped()
    }
    GlassRow {
        objectName: "type"
        visible: page.phase === "listening" || page.phase === "ready" || page.phase === "missed"
        x: page.phase === "listening" ? 180 : 548; y: page.phase === "ready" || (page.phase === "listening" && !page.muted) ? 600 : 476
        width: page.phase === "listening" ? 720 : 352; height: 108
        backdrop: page.backdrop; icon: "keyboard"
        label: page.phase === "listening" ? "Type it instead" : page.phase === "ready" ? "Edit" : "Type"
        onTapped: page.typeTapped()
    }
    // The switch and what it sends, the whole of it tapped. Inside the ring at its corners.
    Item {
        objectName: "own"
        visible: page.phase === "ready"
        x: 200; y: 720; width: 680; height: 92
        opacity: ownTouch.pressed ? 0.5 : 1
        Type {
            objectName: "ownSays"
            x: 0; width: 520; anchors.verticalCenter: parent.verticalCenter
            wrapMode: Text.WordWrap
            text: "Add my conversations, summary reports and document summaries"
            size: Look.note; color: page.own ? Look.ink : Look.dim
        }
        Toggle {
            objectName: "ownSwitch"
            enabled: false                   // the whole line is what is tapped
            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            on: page.own
        }
        TapHandler {
            id: ownTouch
            gesturePolicy: TapHandler.ReleaseWithinBounds
            longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
            onTapped: page.ownTapped(!page.own)
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: page.keyed ? 768 : 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
