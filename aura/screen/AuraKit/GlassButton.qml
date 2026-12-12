// A round piece of glass with an icon on it, and a word under the icon if one is given (the word is of the
// smallest size there is, so a control with a word is a large one). `tapped` when a finger, or the mouse,
// comes down on it and is lifted again inside it.
//     GlassButton { backdrop: field; icon: "mic-off"; size: 132; lit: true; onTapped: ... }
import QtQuick
import LiquidGlass

GlassSurface {
    id: button
    property string icon
    property string label: ""
    property real size: 132
    property bool lit: false                 // light glass with a dark icon: the thing that is on
    property color ink: Look.ink
    signal tapped()
    width: size; height: size; radius: size / 2
    dark: !lit
    tint: lit ? Look.lit : null
    backdropColor: "black"
    Item {
        anchors.fill: parent
        opacity: touch.pressed ? 0.5 : 1     // what is on the glass dims while it is held
        Icon {
            anchors.horizontalCenter: parent.horizontalCenter
            y: button.label ? button.size * 0.22 : (button.size - size) / 2
            name: button.icon; size: button.size * (button.label ? 0.34 : 0.42)
            color: button.lit ? Look.dark : button.ink
        }
        Type {
            visible: button.label !== ""
            anchors.horizontalCenter: parent.horizontalCenter
            y: button.size * 0.6
            text: button.label; size: Look.note; weight: Look.strong
            color: button.lit ? Look.dark : Look.dim
        }
    }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: button.tapped()
    }
}
