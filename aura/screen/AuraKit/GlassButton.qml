// A round piece of glass with an icon on it, and a word under the icon if one is given. `tapped` when a
// finger, or the mouse, comes down on it and is lifted again inside it.
//     GlassButton { backdrop: field; icon: "mic-off"; size: 132; lit: true; onTapped: ... }
import QtQuick
import LiquidGlass

GlassSurface {
    id: button
    property string icon
    property string label: ""
    property real size: 132
    property bool lit: false                 // light glass with a dark icon: the thing that is on
    property color ink: "white"
    signal tapped()
    width: size; height: size; radius: size / 2
    dark: !lit
    backdropColor: "black"
    Item {
        anchors.fill: parent
        opacity: touch.pressed ? 0.5 : 1     // what is on the glass dims while it is held
        Icon {
            anchors.horizontalCenter: parent.horizontalCenter
            y: button.label ? button.size * 0.22 : (button.size - size) / 2
            name: button.icon; size: button.size * (button.label ? 0.34 : 0.42)
            color: button.lit ? "#101326" : button.ink
        }
        Type {
            visible: button.label !== ""
            anchors.horizontalCenter: parent.horizontalCenter
            y: button.size * 0.62
            text: button.label; size: button.size * 0.115; weight: 600; font.letterSpacing: 1.5
            color: button.lit ? "#101326" : Qt.rgba(1, 1, 1, 0.75)
        }
    }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: button.tapped()
    }
}
