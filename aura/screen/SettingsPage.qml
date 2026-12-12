// The settings: the puck's name, how loud she speaks, the Wi-Fi, a report of something wrong, and shutting
// her down. A page of the face (Face.qml), which shows it in place of the clock and the conversation, gives
// it what it shows, and passes on what is done on it.
//
// The name is what a computer types, before ".local". Tapping it brings the keys up in the place of the
// rows; Done keeps the name when it is one a browser can be given.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property int volume: 0                   // how loud the loudspeaker is set, 0 to 100
    property string network: ""              // the Wi-Fi network the device is on
    property bool looking: false             // which one is not known yet
    property bool radio: true                // the Wi-Fi is switched on
    property string update: ""               // the commit of a pack that is ready, or none
    property string puck: ""                 // the name, before ".local"; "" until one is set
    property bool naming: false              // the keys are up, for that name
    property string nameWhy: ""              // why the one that was typed was not taken
    property alias typed: keys.text          // what has been typed of the name
    signal volumeMoved(int level)
    signal wifiTapped()
    signal reportTapped()
    signal updateTapped()
    signal shutDownTapped()
    signal nameTapped()
    signal puckNamed(string name)
    signal backTapped()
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
        anchors.horizontalCenter: parent.horizontalCenter; y: page.naming ? 140 : 148
        visible: page.update === "" || page.naming
        text: page.naming ? "Name" : "Settings"; size: Look.title; weight: Look.strong
    }
    Type {
        objectName: "asked"
        visible: page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 204
        text: page.told && page.nameWhy !== "" ? page.nameWhy : "Letters, numbers and a hyphen"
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
                Type {
                    visible: page.nameFits
                    text: ".local"; size: Look.body; color: Look.dim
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

    GlassRow {
        objectName: "update"
        visible: page.update !== "" && !page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 148
        width: 440; height: 88
        backdrop: page.backdrop; icon: "upload"; label: "Update"; detail: page.update
        onTapped: page.updateTapped()
    }
    Column {
        visible: !page.naming
        anchors.horizontalCenter: parent.horizontalCenter; y: 348; spacing: 6
        GlassRow {
            objectName: "name"
            backdrop: page.backdrop; icon: "house"; label: "Name"; opens: true
            width: 640; height: 88
            detail: page.puck !== "" ? page.puck : "Not set"
            onTapped: page.nameTapped()
        }
        GlassSlider {
            objectName: "volume"
            backdrop: page.backdrop; icon: "volume-2"; level: page.volume
            width: 640; height: 88
            onMoved: (level) => page.volumeMoved(level)
        }
        GlassRow {
            objectName: "wifi"
            backdrop: page.backdrop; icon: "wifi"; label: "Wi-Fi"; opens: true
            width: 640; height: 88
            detail: !page.radio ? "Off" : page.network !== "" ? page.network : page.looking ? "" : "Not connected"
            onTapped: page.wifiTapped()
        }
        GlassRow {
            objectName: "report"
            backdrop: page.backdrop; icon: "mic"; label: "Report a problem"; opens: true
            width: 640; height: 88
            onTapped: page.reportTapped()
        }
        GlassRow {
            objectName: "shutdown"
            backdrop: page.backdrop; icon: "power"; label: "Shut down"
            width: 640; height: 88
            onTapped: page.shutDownTapped()
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
