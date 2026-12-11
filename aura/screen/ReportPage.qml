// A report: the user says what went wrong, reads the words back, and sends them.
// A page of the face (Face.qml), which the settings open. It draws what it is told.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop
    property string phase: ""               // listening, ready, missed, sent, saved
    property string words: ""               // what was heard, once it has been
    property bool muted: false
    signal sendTapped()
    signal againTapped()
    signal backTapped()

    readonly property string prompt: {
        if (page.phase === "sending") return "Sending."
        if (page.phase === "sent") return "Sent."
        if (page.phase === "saved") return "Saved. I'll send it when we're online."
        if (page.phase === "missed") return "I didn't hear that."
        if (page.muted) return "The microphone is muted."
        if (page.phase === "ready") return page.words
        return "Listening"
    }

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 150
        text: "Report a problem"; size: 48; weight: 600
    }
    Type {
        width: 760; anchors.horizontalCenter: parent.horizontalCenter; y: 220
        text: page.prompt; size: page.phase === "ready" ? 36 : 40; weight: 500
        wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
        maximumLineCount: 4; elide: Text.ElideRight
    }
    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 420
        visible: page.phase === "listening" || page.phase === "ready" || page.phase === "missed"
        text: "This leaves the device, with the recent log."; size: 28
        color: Qt.rgba(1, 1, 1, 0.6)
    }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter; y: 470; spacing: 20
        GlassRow {
            objectName: "send"
            visible: page.phase === "ready"
            backdrop: page.backdrop; icon: "check"; label: "Send"
            onTapped: page.sendTapped()
        }
        GlassRow {
            objectName: "again"
            visible: page.phase === "ready" || page.phase === "missed" || page.phase === "sent" || page.phase === "saved"
            backdrop: page.backdrop; icon: "mic"; label: "Say it again"
            onTapped: page.againTapped()
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 760
        backdrop: page.backdrop; icon: "chevron-left"; size: 120
        onTapped: page.backTapped()
    }
}
