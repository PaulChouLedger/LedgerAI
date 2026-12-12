// A report of something wrong, in three steps. A page of the face (Face.qml), which the settings open; the
// face gives it what it shows and passes on what is done on it.
//
// First the user's Telegram handle, typed, and the page says that this is what it wants and why. Then what
// went wrong: said (the page listens as soon as the handle is in) or typed, and shown in a field of its own
// to be read before it leaves the device. What was heard can be put right with the keys. Then Send.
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
    // Where the report has got to: "handle" (the keys, for the Telegram handle), "listening", "typing" (the
    // keys, for the words), "ready" (the words are there to be sent), "missed" (nothing was heard),
    // "sending", "sent", or "saved" (kept until there is a network).
    property string phase: ""
    property string words: ""                // what was heard or typed; while the handle is typed, why it was not taken
    property string handle: ""               // the Telegram handle, once it has been taken
    property bool muted: false               // the microphone is off: nothing will be heard
    property alias typed: keys.text          // what has been typed, of the handle or of the words
    signal handleTapped(string handle)       // Next, with the handle as it was typed
    signal typeTapped()                      // the keys are wanted for the words
    signal wordsTyped(string words)          // Done, with the words as they were typed
    signal sendTapped()
    signal againTapped()                     // say it, or say it again
    signal backTapped()

    readonly property bool naming: phase === "handle"
    readonly property bool writing: phase === "typing"
    readonly property bool keyed: naming || writing
    readonly property bool over: phase === "sent" || phase === "saved"
    readonly property bool composing: phase !== "" && !keyed && !over
    readonly property bool has: phase === "ready" || phase === "sending"     // there are words in the field
    readonly property color warm: "#ffb4a8"  // what went wrong is said in this
    readonly property color faint: Qt.rgba(1, 1, 1, 0.6)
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
        anchors.horizontalCenter: parent.horizontalCenter; y: page.naming ? 146 : 132
        text: page.naming ? "Report a problem" : "What went wrong?"; size: 38; weight: 600
    }
    Type {
        objectName: "asked"
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 200
        text: page.told && page.words !== "" ? page.words : "Type your Telegram handle, so we can reply"
        size: 27; weight: 500; color: page.told && page.words !== "" ? page.warm : Qt.rgba(1, 1, 1, 0.9)
    }
    // The handle, with the sign Telegram writes before one. One typed with the sign has it once.
    Rectangle {
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 244
        width: 560; height: 72; radius: 36
        color: Qt.rgba(1, 1, 1, 0.1); border.width: 2; border.color: Qt.rgba(1, 1, 1, 0.28)
        Item {
            anchors.fill: parent; anchors.leftMargin: 32; anchors.rightMargin: 32
            clip: true
            Row {
                anchors.verticalCenter: parent.verticalCenter
                x: Math.min((parent.width - width) / 2, parent.width - width)     // of one too long, its end
                spacing: 4
                Type { text: "@"; size: 34; weight: 500; color: Qt.rgba(1, 1, 1, 0.45) }
                Type { objectName: "name"; text: keys.text.replace(/^@+/, ""); size: 34; weight: 500; textFormat: Text.PlainText }
                Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 3; height: 40; radius: 1.5; color: Qt.rgba(1, 1, 1, 0.8) }
            }
        }
    }
    // The words, on three lines; of more than three, the last three, which are what is being typed.
    Rectangle {
        visible: page.writing
        anchors.horizontalCenter: parent.horizontalCenter; y: 190
        width: 560; height: 128; radius: 36
        color: Qt.rgba(1, 1, 1, 0.1); border.width: 2; border.color: Qt.rgba(1, 1, 1, 0.28)
        Type { id: hand; visible: false; size: 30; weight: 500 }      // the type the words are written in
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
                color: "white"; font: hand.font
                cursorVisible: page.writing; cursorPosition: length
                cursorDelegate: Rectangle { width: 3; radius: 1.5; color: Qt.rgba(1, 1, 1, 0.8) }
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
        text: "Report a problem"; size: 42; weight: 600
    }
    // The words, in a field of their own, as large as they fit. Until there are words, what the page is doing.
    Rectangle {
        objectName: "said"
        visible: page.composing
        anchors.horizontalCenter: parent.horizontalCenter; y: 212
        width: 620; height: 196; radius: 36
        color: Qt.rgba(0, 0, 0, 0.38); border.width: 2; border.color: Qt.rgba(1, 1, 1, page.has ? 0.45 : 0.2)
        Type {
            objectName: "saidWords"
            anchors.fill: parent; anchors.margins: 22; anchors.leftMargin: 32; anchors.rightMargin: 32
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            wrapMode: Text.WordWrap; elide: Text.ElideRight
            fontSizeMode: Text.Fit; minimumPixelSize: 24
            text: page.has ? page.words
                : page.phase === "missed" ? "I didn't hear that."
                : page.muted ? "The microphone is muted." : "Say what went wrong"
            size: 38; weight: 500; textFormat: Text.PlainText
            color: page.has ? "white" : page.faint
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
            : page.muted ? "It can be typed" : "Listening"
        size: 26; color: page.faint; textFormat: Text.PlainText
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
        text: page.phase === "sent" ? "Sent. Thank you." : "Saved. It will be sent when the device is online."
        size: 44; weight: 500
    }
    GlassRow {
        objectName: "send"
        visible: page.phase === "ready"
        x: 180; y: 476; height: 108
        backdrop: page.backdrop; icon: "send"; label: "Send"; lit: true
        onTapped: page.sendTapped()
    }
    // Under Send, side by side: say it again, or put it right with the keys. With nothing to send they are
    // where Send would be, and while the page listens the keys alone are offered, as wide as Send.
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
        x: page.phase === "listening" ? 180 : 548; y: page.phase === "ready" ? 600 : 476
        width: page.phase === "listening" ? 720 : 352; height: 108
        backdrop: page.backdrop; icon: "keyboard"
        label: page.phase === "listening" ? "Type it instead" : page.phase === "ready" ? "Edit" : "Type"
        onTapped: page.typeTapped()
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: page.keyed ? 764 : 820
        backdrop: page.backdrop; icon: "chevron-left"; size: page.keyed ? 104 : 120
        onTapped: page.backTapped()
    }
}
