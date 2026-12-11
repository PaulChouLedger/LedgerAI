// The name: Aura's wordmark (AuraLogo.png), in any colour.
//     Mark { wide: 440; color: "white" }
import QtQuick
import QtQuick.Effects

Item {
    id: mark
    property real wide: 440
    property color color: "white"
    width: wide; height: wide * 245 / 1842  // the picture's own shape

    Image {
        id: picture
        anchors.fill: parent
        source: Qt.resolvedUrl("AuraLogo.png")
        mipmap: true
        visible: false
    }
    MultiEffect { anchors.fill: parent; source: picture; brightness: 1; colorization: 1; colorizationColor: mark.color }
}
