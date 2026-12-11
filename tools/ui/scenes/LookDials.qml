// Look 3, "Dials": the present face's layout, a centre and four dials at the rim, made of glass.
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
    property string heard: "Who is the plumber?"
    readonly property bool awake: mode !== "idle"
    property real wake: awake ? 1 : 0
    Behavior on wake { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
    NumberAnimation on t { running: face.moving; from: 0; to: 3600; duration: 3600000; loops: Animation.Infinite }

    Rectangle { anchors.fill: parent; color: "black" }
    Item {
        id: backdrop
        anchors.fill: parent
        ColourField { anchors.fill: parent; t: face.t; strength: 0.5 + 0.2 * face.wake; colours: ["#2f6bff", "#7a4bff", "#ff5d6c", "#18c6b8"] }
        Repeater {                           // the minute marks of a watch
            model: 60
            Item {
                required property int index
                anchors.fill: parent; rotation: index * 6
                Rectangle {
                    x: 540 - width / 2; y: 20
                    width: index % 5 === 0 ? 5 : 3; height: index % 5 === 0 ? 34 : 16; radius: width / 2
                    color: Qt.rgba(1, 1, 1, index % 5 === 0 ? 0.6 : 0.28)
                }
            }
        }
    }

    Halo { anchors.centerIn: parent; size: 470; thickness: 4 + 6 * face.wake; turn: face.t * 30; glow: 0.3 + 0.7 * face.wake }
    Halo { anchors.centerIn: parent; size: 400; thickness: 2; turn: -face.t * 18; glow: 0; opacity: 0.5 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 462; text: face.clock; size: 112; weight: 300; font.letterSpacing: -3 }
    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 596
        text: face.awake ? "LISTENING" : "THURSDAY 10"; size: 22; weight: 600; font.letterSpacing: 4
        color: Qt.rgba(1, 1, 1, face.awake ? 0.95 : 0.55)
    }

    GlassButton { objectName: "live"; backdrop: backdrop; x: 540 - 92; y: 78; size: 184; icon: "mic"; label: face.awake ? "LISTENING" : "LIVE"; lit: face.awake }
    GlassButton { objectName: "files"; backdrop: backdrop; x: 818; y: 540 - 92; size: 184; icon: "folder-open"; label: "FILES" }
    GlassButton { objectName: "volume"; backdrop: backdrop; x: 540 - 92; y: 818; size: 184; icon: "volume-2"; label: "VOLUME" }
    GlassButton { objectName: "settings"; backdrop: backdrop; x: 78; y: 540 - 92; size: 184; icon: "settings"; label: "SETTINGS" }
    RoundScreen {}
}
