// A round piece of glass with an icon on it, and a word under the icon if one is given (the word is of the
// smallest size there is, so a control with a word is a large one). `tapped` when a finger, or the mouse,
// comes down on it and is lifted again inside it.
//     GlassButton { backdrop: field; icon: "mic-off"; size: 132; lit: true; onTapped: ... }
// `mark` puts a small light on its upper right, inside the rim: something that is reached through it is
// waiting for the user. `busy` puts a small wheel in the light's place, turning by `turn`: something reached
// through it is under way. Neither says more, and a tap is the control's as ever.
import QtQuick
import QtQuick.Shapes
import LiquidGlass

GlassSurface {
    id: button
    property string icon
    property string label: ""
    property real size: 132
    property bool lit: false                 // light glass with a dark icon: the thing that is on
    property bool mark: false                // a small light on it: something behind it waits for the user
    property bool busy: false                // a small wheel in its place: something behind it is under way
    property real turn: 0                    // how far the wheel has turned, in degrees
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
        id: mark
        objectName: "mark"
        readonly property real across: Math.round(button.size * 0.17)
        // On the line from the middle to the upper right, its own width inside the edge.
        readonly property real out: (button.size / 2 - across) * Math.SQRT1_2
        width: across; height: across; radius: height / 2
        x: button.size / 2 + out - across / 2; y: button.size / 2 - out - across / 2
        color: Look.light
        visible: button.mark && !button.busy
    }
    // In the light's place, on its middle and a third wider (as small as the light, it read as a "C"):
    // three quarters of a circle, turning. Still inside the rim.
    Shape {
        id: wheelShape
        objectName: "busy"
        readonly property real across: Math.round(mark.across * 4 / 3)
        visible: button.busy
        x: mark.x + (mark.across - across) / 2; y: mark.y + (mark.across - across) / 2
        width: across; height: across
        rotation: button.turn
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            id: wheel
            readonly property real stroke: Math.max(2, Math.round(wheelShape.across / 8))
            strokeColor: Look.light; strokeWidth: stroke
            fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: wheelShape.across / 2; centerY: wheelShape.across / 2
                radiusX: (wheelShape.across - wheel.stroke) / 2; radiusY: radiusX
                startAngle: 0; sweepAngle: 270
            }
        }
    }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.ReleaseWithinBounds
        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
        onTapped: button.tapped()
    }
}
