// A report: the user types their Telegram handle, says what went wrong, reads the
// words back, and sends them. A page of the face (Face.qml), which the settings
// open. It draws what it is told.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop
    property string phase: ""               // handle, listening, ready, missed, sent, saved
    property string words: ""               // what was heard, once it has been, or why a handle was not taken
    property bool muted: false
    signal handleTapped(string handle)
    signal sendTapped()
    signal againTapped()
    signal backTapped()

    readonly property bool typing: phase === "handle"
    readonly property string prompt: {
        if (page.phase === "handle") return page.words !== "" ? page.words : "Your Telegram handle"
        if (page.phase === "sending") return "Sending."
        if (page.phase === "sent") return "Sent."
        if (page.phase === "saved") return "Saved. I'll send it when we're online."
        if (page.phase === "missed") return "I didn't hear that."
        if (page.muted) return "The microphone is muted."
        if (page.phase === "ready") return page.words
        return "Listening"
    }

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: page.typing ? 120 : 150
        text: "Report a problem"; size: page.typing ? 40 : 48; weight: 600
    }
    Type {
        width: 760; anchors.horizontalCenter: parent.horizontalCenter; y: page.typing ? 180 : 220
        text: page.prompt; size: page.phase === "ready" ? 36 : page.typing ? 28 : 40; weight: 500
        wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
        maximumLineCount: 4; elide: Text.ElideRight
        visible: !page.typing || page.words !== ""
    }
    Rectangle {
        visible: page.typing
        anchors.horizontalCenter: parent.horizontalCenter; y: 230
        width: 560; height: 72; radius: 36
        color: Qt.rgba(1, 1, 1, 0.1); border.width: 2; border.color: Qt.rgba(1, 1, 1, 0.28)
        Item {
            anchors.fill: parent; anchors.leftMargin: 32; anchors.rightMargin: 32; clip: true
            Type {
                anchors.verticalCenter: parent.verticalCenter
                anchors.horizontalCenter: parent.horizontalCenter
                text: keys.text; size: 34; weight: 500; textFormat: Text.PlainText
            }
        }
    }
    Keyboard {
        id: keys
        visible: page.typing
        anchors.horizontalCenter: parent.horizontalCenter; y: 320
        enter: "Next"
        ready: text.replace("@", "").length >= 5
        onEntered: page.handleTapped(text)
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
        anchors.horizontalCenter: parent.horizontalCenter; y: page.typing ? 764 : 820
        backdrop: page.backdrop; icon: "chevron-left"; size: page.typing ? 104 : 120
        onTapped: page.backTapped()
    }
}
