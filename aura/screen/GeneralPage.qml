// General: the puck's name, the user's, whether she answers her owner's voice only, the time zone, how it
// stands with an update, and a report of something wrong. A page of the face (Face.qml), which the settings open; the face gives it what it shows
// and passes on what is done on it.
//
// The name's row shows the name. ".local" is the address on the files page, not part of the name. Tapping
// the row brings the keys up in the place of the rows; Done keeps the name when it is one a browser can be
// given. "Your name" is the user's, which she is told with every question and the upload page shows: it
// is kept as it is typed, capitals and all, and a word begins with one by itself; Done with nothing typed
// takes the name away. While she is set up for the first time (`setup`) the page is the keys alone, for
// the one name and then the other, and the control at its foot goes on without a name.
//
// The time zone's row is there once the app has said which zone the board is in (`zone`): a device whose
// app sets none has four rows, as tall as they were. With it there are five, each a little lower, so that
// the fifth ends above the control that goes back. Each row has its place in numbers: glass in a Column
// that grows is moved without being told (GlassRow.qml).
//
// "Only your voice" is the voice gate (the user, 16 December: "I would like to get voice gating activated.
// this should also be a toggel in settings menu, myabe under general?"): on, what is said to her while she
// is open is held to the voice she learned. The row is there once the lock has said how that stands
// (`gated`): an app whose lock has no such setting has no row. Its switch moves under the finger (face.py),
// and if the lock says nothing of it the switch goes back and the line under the page's name says "Not
// changed". A device that has learned no voice has nothing to hold anything to: the row says "Not
// recorded", as the Security page's Voice row does, and has no switch. With it and the time zone's there
// are six rows, lower again.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string update: ""               // the commit of a pack that is ready, or none
    property string updateSays: ""           // how it stands with the update, in a word or two
    property bool finish: false              // the last pack holds from the next start: the row opens the Power page
    property bool busy: false                // a pack is being fetched or put in place: the row's ring turns
    property real turn: 0                    // and how far, in degrees
    property string puck: ""                 // the name; "" until one is set
    property string user: ""                 // the user's name; "" until one is set
    property bool naming: false              // the keys are up, for a name
    property string whose: "puck"            // which: the puck's, or the user's
    readonly property bool yours: whose === "user"
    property string nameWhy: ""              // why the one that was typed was not taken
    property bool setup: false               // she is being set up: the name is asked for, and may be left out
    property string zone: ""                 // the place of the time zone the board is in ("Chicago"); "" until the app has said
    readonly property bool zoned: zone !== ""
    property bool gated: false               // the lock has said whether she answers her owner's voice only: there is a row for it
    property bool ownerOnly: false           // and she does
    property bool voiced: false              // she has learned a voice: without one there is nothing to switch
    property string ownerWhy: ""             // what came of the last tap on that row when nothing did
    readonly property int rows: 4 + (zoned ? 1 : 0) + (gated ? 1 : 0)
    readonly property real tall: rows === 6 ? 78 : rows === 5 ? 88 : 100     // a row, and from one row's top to the next's
    readonly property real apart: tall + 10
    property alias typed: keys.text          // what has been typed of the name
    signal reportTapped()
    signal updateTapped()
    signal nameTapped()
    signal puckNamed(string name)
    signal userTapped()
    signal userNamed(string name)
    signal zoneTapped()
    signal ownerOnlyTapped()
    signal backTapped()
    signal nextTapped()
    signal touched()

    // What would be kept of what was typed: lower case, and a space is a hyphen.
    readonly property string called: keys.text.toLowerCase().trim().replace(/\s+/g, "-")
    readonly property bool nameFits: /^[a-z][a-z0-9-]{0,22}[a-z0-9]$/.test(called)
    // And of the user's name: as it was typed, with one blank between its words.
    readonly property string named: keys.text.trim().replace(/\s+/g, " ")
    // Why it was not taken is shown from when Done is tapped until the next key.
    property bool told: false
    // The keys begin with the name there is. (`whose` is read here, not `yours`: this runs as `whose`
    // changes, which may be before what follows from it has been worked out again.)
    function begin() {
        const user = whose === "user"
        keys.names = false
        if (naming)
            keys.text = user ? page.user : page.puck
        keys.signs = false
        keys.capital = false
        keys.names = naming && user
        told = false
    }
    onNamingChanged: begin()
    onWhoseChanged: begin()
    Component.onCompleted: begin()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: page.naming ? 140 : 176
        objectName: "head"
        text: !page.naming ? "General" : page.yours ? "Your name" : "Name"; display: true; size: Look.head
    }
    Type {
        objectName: "asked"
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 204
        text: page.told && page.nameWhy !== "" ? page.nameWhy
            : page.yours ? "Spelled as your documents spell it"
            : page.setup ? "What this Aura is called on the network" : "Letters, numbers and a hyphen"
        size: Look.note; color: page.told && page.nameWhy !== "" ? Look.warm : Look.dim
    }
    Type {
        objectName: "why"
        visible: !page.naming && page.ownerWhy !== ""
        anchors.horizontalCenter: parent.horizontalCenter; y: 234
        text: page.ownerWhy; size: Look.note; color: Look.warm
    }
    Rectangle {
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 248
        width: 640; height: 72; radius: Look.medium
        color: Look.field; border.width: 2; border.color: Look.edge
        Item {
            anchors.fill: parent; anchors.leftMargin: 28; anchors.rightMargin: 28
            clip: true
            Row {
                anchors.verticalCenter: parent.verticalCenter
                x: Math.min((parent.width - width) / 2, parent.width - width)
                spacing: 0
                Type {
                    objectName: "called"
                    text: page.yours ? keys.text : page.called; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
                }
                Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 3; height: 40; radius: 1.5; color: Look.ink }
            }
        }
    }
    Keyboard {
        id: keys
        objectName: "keys"
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 348
        enter: "Done"
        // The user's: any name of sixty characters at the most; none takes the one there is away.
        ready: page.yours ? page.named.length <= 60 && (page.named !== "" || (page.user !== "" && !page.setup)) : page.nameFits
        onEntered: {
            page.told = true
            if (page.yours)
                page.userNamed(page.named)
            else
                page.puckNamed(keys.text)
        }
        onTextChanged: {
            page.told = false
            page.touched()
        }
    }

    Item {
        visible: !page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 288; width: 640
        GlassRow {
            objectName: "name"
            backdrop: page.backdrop; icon: "house"; label: "Name"; opens: true
            width: 640; height: page.tall
            detail: page.puck !== "" ? page.puck : "Not set"
            onTapped: page.nameTapped()
        }
        GlassRow {
            objectName: "user"
            backdrop: page.backdrop; icon: "user"; label: "Your name"; opens: true
            y: page.apart; width: 640; height: page.tall
            detail: page.user !== "" ? page.user : "Not set"
            onTapped: page.userTapped()
        }
        GlassRow {
            objectName: "owner"
            visible: page.gated
            backdrop: page.backdrop; icon: "audio-lines"; label: "Only your voice"
            y: 2 * page.apart; width: 640; height: page.tall
            switches: page.voiced; on: page.ownerOnly
            detail: page.voiced ? "" : "Not recorded"
            onTapped: page.ownerOnlyTapped()
        }
        GlassRow {
            objectName: "zone"
            visible: page.zoned
            backdrop: page.backdrop; icon: "globe"; label: "Time zone"; opens: true
            y: (page.gated ? 3 : 2) * page.apart; width: 640; height: page.tall
            detail: page.zone
            onTapped: page.zoneTapped()
        }
        GlassRow {
            objectName: "update"
            backdrop: page.backdrop; icon: "upload"; label: "Update"
            y: (page.rows - 2) * page.apart; width: 640; height: page.tall
            lit: page.update !== "" || page.finish; opens: page.finish
            detail: page.updateSays; busy: page.busy; turn: page.turn
            onTapped: page.updateTapped()
        }
        GlassRow {
            objectName: "report"
            backdrop: page.backdrop; icon: "mic"; label: "Report a problem"; opens: true
            y: (page.rows - 1) * page.apart; width: 640; height: page.tall
            onTapped: page.reportTapped()
        }
    }
    GlassButton {
        objectName: "back"
        visible: !page.setup
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
    GlassButton {
        objectName: "next"
        visible: page.setup
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-right"; size: Look.control
        onTapped: page.nextTapped()
    }
}
