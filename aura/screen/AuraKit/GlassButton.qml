// A round piece of glass with an icon on it, and a word under the icon if one is given (the word is of the
// smallest size there is, so a control with a word is a large one). `tapped` when a finger, or the mouse,
// comes down on it and is lifted again inside it.
//     GlassButton { backdrop: field; icon: "mic-off"; size: 132; lit: true; onTapped: ... }
// `mark` puts a small light on its upper right, inside the rim: something that is reached through it is
// under way. It says nothing more, and a tap is the control's as ever.
import QtQuick
import LiquidGlass

GlassSurface {
    id: button
    property string icon
    property string label: ""
    property real size: 132
    property bool lit: false                 // light glass with a dark icon: the thing that is on
    property bool mark: false                // a small light on it: something behind it is under way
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
    Rectangle {
        objectName: "mark"
        readonly property real across: Math.round(button.size * 0.17)
        // On the line from the middle to the upper right, its own width inside the edge.
        readonly property real out: (button.size / 2 - across) * Math.SQRT1_2
        width: across; height: across; radius: height / 2
        x: button.size / 2 + out - across / 2; y: button.size / 2 - out - across / 2
        color: Look.light
        visible: button.mark
    }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.ReleaseWithinBounds
        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
        onTapped: button.tapped()
    }
}
