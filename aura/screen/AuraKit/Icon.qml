// One of the icons in icons/, in any colour and at any size.
//     Icon { name: "mic"; size: 44; color: "white" }
// The files are Lucide's, drawn with black lines; the effect turns the lines white and then the colour asked for.
import QtQuick
import QtQuick.Effects

Item {
    id: icon
    property string name
    property real size: 32
    property color color: Look.ink
    width: size; height: size

    Image {
        id: lines
        anchors.fill: parent
        source: icon.name ? Qt.resolvedUrl("icons/" + icon.name + ".svg") : ""
        sourceSize: Qt.size(2 * icon.size, 2 * icon.size)     // drawn at twice the size, for a smooth line
        visible: false
    }
    MultiEffect {
        anchors.fill: parent
        source: lines
        brightness: 1
        colorization: 1
        colorizationColor: icon.color
    }
}
