// She started without something she needs: Whisper, and she cannot hear, or the LLM, and she cannot answer.
// A page of the face (Face.qml), opened by the line that stands under the clock for as long as she runs so.
// It says what she said once aloud after that start, and has the one thing that puts it right: starting
// her again, which is counted down on the face as any restart is, where a tap calls it off. The Wi-Fi page,
// the update and the report are where they always are, in the settings.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string title: ""                // what she cannot do, as the line under the clock has it
    property string says: ""                 // and in a sentence
    signal restartTapped()
    signal backTapped()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 176
        objectName: "title"
        text: page.title; display: true; size: Look.head
    }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter; y: 300; spacing: 28
        Type {
            objectName: "says"
            // A sentence to a line where there are two, and narrower than the row under it: no line ends
            // with the first word of what comes next.
            anchors.horizontalCenter: parent.horizontalCenter
            width: 580; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; lineHeight: 1.2
            text: page.says.replace(". ", ".\n"); textFormat: Text.PlainText
        }
        Type {
            objectName: "then"
            width: 640; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
            text: "Starting me again may put it right."; size: Look.note; color: Look.dim
        }
        Item { width: 640; height: 12 }
        GlassRow {
            objectName: "restart"
            backdrop: page.backdrop; icon: "rotate-cw"; label: "Restart"; lit: true
            width: 640; height: 100
            onTapped: page.restartTapped()
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
