// General: the puck's name, an update that is ready, and a report of something wrong. A page of the face
// (Face.qml), which the settings open; the face gives it what it shows and passes on what is done on it.
//
// The name's row shows the name. ".local" is the address on the files page, not part of the name. Tapping
// the row brings the keys up in the place of the rows; Done keeps the name when it is one a browser can be
// given. While she is set up for the first time (`setup`) the page is the keys alone, and the control at
// its foot goes on without a name.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string update: ""               // the commit of a pack that is ready, or none
    property string puck: ""                 // the name; "" until one is set
    property bool naming: false              // the keys are up, for that name
    property string nameWhy: ""              // why the one that was typed was not taken
    property bool setup: false               // she is being set up: the name is asked for, and may be left out
    property alias typed: keys.text          // what has been typed of the name
    signal reportTapped()
    signal updateTapped()
    signal nameTapped()
    signal puckNamed(string name)
    signal backTapped()
    signal nextTapped()
    signal touched()

    // What would be kept of what was typed: lower case, and a space is a hyphen.
    readonly property string called: keys.text.toLowerCase().trim().replace(/\s+/g, "-")
    readonly property bool nameFits: /^[a-z][a-z0-9-]{0,22}[a-z0-9]$/.test(called)
    // Why it was not taken is shown from when Done is tapped until the next key.
    property bool told: false
    onNamingChanged: {
        if (naming)
            keys.text = page.puck
        keys.signs = false
        keys.capital = false
        told = false
    }

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: page.naming ? 140 : 176
        text: page.naming ? "Name" : "General"; display: true; size: Look.head
    }
    Type {
        objectName: "asked"
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 204
        text: page.told && page.nameWhy !== "" ? page.nameWhy : page.setup ? "What this Aura is called on the network" : "Letters, numbers and a hyphen"
        size: Look.note; color: page.told && page.nameWhy !== "" ? Look.warm : Look.dim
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
                    text: page.called; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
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
        ready: page.nameFits
        onEntered: {
            page.told = true
            page.puckNamed(keys.text)
        }
        onTextChanged: {
            page.told = false
            page.touched()
        }
    }

    Column {
        visible: !page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 288; spacing: 10
        GlassRow {
            objectName: "name"
            backdrop: page.backdrop; icon: "house"; label: "Name"; opens: true
            width: 640; height: 100
            detail: page.puck !== "" ? page.puck : "Not set"
            onTapped: page.nameTapped()
        }
        GlassRow {
            objectName: "update"
            backdrop: page.backdrop; icon: "upload"; label: "Update"
            width: 640; height: 100
            lit: page.update !== ""
            detail: page.update !== "" ? page.update : "Up to date"
            onTapped: page.updateTapped()
        }
        GlassRow {
            objectName: "report"
            backdrop: page.backdrop; icon: "mic"; label: "Report a problem"; opens: true
            width: 640; height: 100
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
