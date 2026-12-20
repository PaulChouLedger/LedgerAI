// Security: whether she is locked when she starts, what opens her then (the owner's voice or a passcode),
// and giving her a new passcode or the voice anew. A page of the face (Face.qml), which the settings open;
// the face gives it what it shows and passes on what is done on it.
//
// Nothing here is changed by a tap alone. Whatever is tapped, she first asks for what opens her (`phase`
// "prove"): the passcode on the keypad, or a sentence in the owner's voice. Then the change is made, or
// she asks for what it needs: a new passcode ("new"), the same once more ("again"), or the voice ("voice",
// where the app says what to say). The control at the page's foot goes back: from one of those steps to
// the rows, and from the rows to the settings. While she is set up for the first time (`setup`) the rows
// have a control that goes on in its place.
//
// In that setup a passcode comes first and cannot be passed over (`first`: set up, and she has none):
// the keypad, with no control to go back or on, and should nothing come of it one row that asks for it
// again. The other rows, the voice's among them, come when she has one. In the settings too the voice's
// row says "Passcode first" on a device without one: the lock then asks for a passcode before the voice,
// with a line of its own, and the keypad's title is that of a first passcode.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property bool lock: false                // she is locked when she starts
    property string unlocks: "voice"         // what opens her then: "voice" or "passcode"
    property bool coded: false               // she has a passcode
    property bool voiced: false              // she has learned a voice
    property string phase: ""                // "" (the rows), "prove", "new", "again" or "voice"
    property string proves: "voice"          // what is asked for in "prove": "voice" or "passcode"
    property string prompt: ""               // what the app makes of what was said or typed
    property bool refused: false             // the prompt says why not
    property int attempt: 0
    property bool setup: false
    property string asleepAfter: "15 minutes"   // how long she stays open with nothing happening
    readonly property bool first: setup && !coded      // the setup's passcode: not passed over
    property real t: 0
    signal lockTapped()
    signal unlocksTapped()
    signal asleepAfterTapped()
    signal passcodeTapped()
    signal voiceTapped()
    signal codeEntered(string code)
    signal backTapped()
    signal nextTapped()
    signal touched()

    Item {
        anchors.fill: parent
        visible: page.phase === "" && page.first
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 176
            text: "Security"; display: true; size: Look.head
        }
        Type {
            objectName: "why first"
            anchors.horizontalCenter: parent.horizontalCenter; y: 320
            text: "A passcode opens this Aura when a voice does not"; size: Look.note; color: Look.dim
        }
        GlassRow {
            objectName: "first"
            x: 220; y: 400; width: 640; height: 100
            backdrop: page.backdrop; icon: "key-round"; label: "Choose a passcode"; lit: true
            onTapped: page.passcodeTapped()
        }
    }
    Item {
        anchors.fill: parent
        visible: page.phase === "" && !page.first
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 176
            text: "Security"; display: true; size: Look.head
        }
        Column {
            anchors.horizontalCenter: parent.horizontalCenter; y: 268; spacing: 8
            GlassRow {
                objectName: "lock"
                backdrop: page.backdrop; icon: "lock"; label: "Lock at start"; switches: true; on: page.lock
                width: 640; height: 88
                onTapped: page.lockTapped()
            }
            GlassRow {
                objectName: "unlocks"
                backdrop: page.backdrop; icon: "lock-open"; label: "Unlock with"
                width: 640; height: 88
                detail: page.unlocks === "passcode" ? "Passcode" : "Voice"
                onTapped: page.unlocksTapped()
            }
            // How long she stays open with nothing happening: then she sleeps, which locks her when the lock is
            // on. Each tap the next of the choices, as "Unlock with" is the other of its two. Not in the setup,
            // which keeps to what opens her: fifteen minutes until the settings say otherwise.
            GlassRow {
                objectName: "timeout"
                visible: !page.setup
                backdrop: page.backdrop; icon: "timer"; label: page.lock ? "Lock after" : "Sleep after"
                width: 640; height: 88
                detail: page.asleepAfter
                onTapped: page.asleepAfterTapped()
            }
            GlassRow {
                objectName: "passcode"
                backdrop: page.backdrop; icon: "key-round"; label: "Passcode"; opens: true
                width: 640; height: 88
                detail: page.coded ? "Change" : "Not set"
                onTapped: page.passcodeTapped()
            }
            GlassRow {
                objectName: "voice"
                backdrop: page.backdrop; icon: "audio-lines"; label: "Voice"; opens: true
                width: 640; height: 88
                detail: !page.coded ? "Passcode first" : page.voiced ? "Record again" : "Not recorded"
                onTapped: page.voiceTapped()
            }
        }
    }
    Proof {
        objectName: "proof"
        visible: page.phase !== ""
        by: page.phase === "voice" ? "voice" : page.phase === "prove" ? page.proves : "passcode"
        title: page.phase === "prove" ? (page.proves === "passcode" ? "Enter passcode" : "Say a sentence")
             : page.phase === "new" ? (page.coded ? "New passcode" : "Choose a passcode")
             : page.phase === "again" ? "Once more"
             : "Your voice"
        prompt: page.prompt !== "" ? page.prompt
              : page.phase === "prove" ? (page.proves === "passcode" ? "To change this" : "In your own voice, to change this")
              : page.phase === "new" ? (page.coded ? "Six digits" : "Six digits, to unlock this Aura")
              : page.phase === "again" ? "The same six digits"
              : ""
        refused: page.refused; attempt: page.attempt; t: page.t
        onEntered: (code) => page.codeEntered(code)
        onTouched: page.touched()
    }
    GlassButton {
        objectName: "back"
        visible: (!page.setup || page.phase !== "") && !page.first
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
    GlassButton {
        objectName: "next"
        visible: page.setup && page.phase === "" && !page.first
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-right"; size: Look.control
        onTapped: page.nextTapped()
    }
}
