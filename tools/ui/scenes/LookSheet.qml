// Look 6, "Sheet": the lower half is a sheet of glass for the words and the controls; the time has the upper half.
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: face
    width: 1080; height: 1080
    property real t: 0
    property bool moving: true
    property string mode: "idle"             // idle, listening
    property string clock: "9:41"
    property string day: "Thursday 10 December"
    property string heard: "Who is the plumber?"
    property string answer: "The plumber is Dev Okafor. His number is 555 0177."
    readonly property bool awake: mode !== "idle"
    property real wake: awake ? 1 : 0
    Behavior on wake { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
    NumberAnimation on t { running: face.moving; from: 0; to: 3600; duration: 3600000; loops: Animation.Infinite }

    Rectangle { anchors.fill: parent; color: "black" }
    Item {
        id: backdrop
        anchors.fill: parent
        ColourField { anchors.fill: parent; t: face.t; strength: 0.8 + 0.2 * face.wake }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 96; text: face.clock; size: 230; weight: 300; font.letterSpacing: -7 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 378; text: face.day; size: 38; weight: 500; color: Qt.rgba(1, 1, 1, 0.72) }

    GlassSurface {
        id: sheet
        objectName: "sheet"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 80
        x: -90; y: 500; width: 1260; height: 640
        // The words: Aura's last answer at rest, what she hears while she listens.
        Row {
            anchors.horizontalCenter: parent.horizontalCenter; y: 56; spacing: 14
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter; width: 16; height: 16; radius: 8
                color: face.awake ? "#ff4f8b" : Qt.rgba(1, 1, 1, 0.45)
            }
            Type { text: face.awake ? "LISTENING" : "AURA"; size: 24; weight: 600; font.letterSpacing: 3; color: Qt.rgba(1, 1, 1, 0.65) }
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 108
            width: 800; height: 190; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            text: face.awake ? "“" + face.heard + "”" : face.answer
            size: face.awake ? 58 : 48; weight: face.awake ? 600 : 500; color: Qt.rgba(1, 1, 1, face.awake ? 1 : 0.86)
        }
        Rectangle { anchors.horizontalCenter: parent.horizontalCenter; y: 318; width: 620; height: 2; color: Qt.rgba(1, 1, 1, 0.14) }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter; y: 344; spacing: 44
            Repeater {
                model: [{ icon: "folder-open", size: 100, word: "" }, { icon: "mic-off", size: 150, word: "MUTE" }, { icon: "settings", size: 100, word: "" }]
                Rectangle {
                    required property var modelData
                    anchors.verticalCenter: parent.verticalCenter
                    width: modelData.size; height: modelData.size; radius: modelData.size / 2; color: Qt.rgba(1, 1, 1, 0.13)
                    Icon {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: parent.modelData.word ? parent.height * 0.2 : (parent.height - size) / 2
                        name: parent.modelData.icon; size: parent.modelData.word ? 54 : 44
                    }
                    Type {
                        visible: parent.modelData.word !== ""
                        anchors.horizontalCenter: parent.horizontalCenter; y: parent.height * 0.63
                        text: parent.modelData.word; size: 18; weight: 600; font.letterSpacing: 1.5; color: Qt.rgba(1, 1, 1, 0.75)
                    }
                }
            }
        }
    }
    RoundScreen {}
}
