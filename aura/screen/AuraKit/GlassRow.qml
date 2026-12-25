// A wide piece of glass with an icon and a few words on it. `tapped` when a finger, or the mouse, comes down
// on it and is lifted again inside it.
//     GlassRow { backdrop: field; icon: "power"; label: "Shut down"; onTapped: ... }
// A row that opens a page says so with an arrow at its right end, and may say how things stand there:
//     GlassRow { backdrop: field; icon: "wifi"; label: "Wi-Fi"; opens: true; detail: "Alder Home" }
// The one thing to do next on a page is light glass with dark ink, as a round button that is on is:
//     GlassRow { backdrop: field; icon: "send"; label: "Send"; lit: true }
// A row whose thing is under way and says no figure shows a ring that turns at its right end, by `turn`:
//     GlassRow { backdrop: field; icon: "upload"; label: "Update"; detail: "Getting ready"; busy: true; turn: face.t * 300 }
// A row that switches a thing on and off shows a switch at its right end, and is tapped anywhere:
//     GlassRow { backdrop: field; icon: "lock"; label: "Lock at start"; switches: true; on: true }
// Give it its place in numbers (x, y) or by anchors. In a Column or a Row that grows and moves as its rows
// appear, the glass is moved without being told, and goes on bending what was under it before.
import QtQuick
import QtQuick.Shapes
import LiquidGlass

GlassSurface {
    id: row
    property string icon
    property string label
    property bool opens: false               // it opens a page
    property string detail: ""               // how things stand on that page, in a word or two
    property bool lit: false                 // light glass with dark ink: the thing to do next
    property bool switches: false            // it switches a thing on and off
    property bool on: false                  // and that thing is on
    property bool busy: false                // its thing is under way: the ring turns
    property real turn: 0                    // how far the ring has turned, in degrees
    readonly property color ink: lit ? Look.dark : Look.ink
    signal tapped()
    width: 720; height: 120; radius: Math.min(Look.large, height / 2)
    dark: !lit
    tint: lit ? Look.lit : null
    backdropColor: "black"
    Item {
        anchors.fill: parent
        opacity: touch.pressed ? 0.5 : 1     // what is on the glass dims while it is held
        Icon { x: 40; anchors.verticalCenter: parent.verticalCenter; name: row.icon; size: Look.icon; color: row.ink }
        Type { id: words; x: 112; anchors.verticalCenter: parent.verticalCenter; text: row.label; size: Look.body; weight: Look.strong; color: row.ink }
        Icon {
            id: arrow
            visible: row.opens && !row.busy
            anchors.right: parent.right; anchors.rightMargin: 36; anchors.verticalCenter: parent.verticalCenter
            name: "chevron-right"; size: 32; color: Look.faint
        }
        // In the arrow's place: three quarters of a circle, turning.
        Shape {
            objectName: "busy"
            visible: row.busy
            anchors.centerIn: arrow
            width: 32; height: 32
            rotation: row.turn
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: row.lit ? Qt.alpha(Look.dark, 0.72) : Look.dim; strokeWidth: 4
                fillColor: "transparent"; capStyle: ShapePath.RoundCap
                PathAngleArc { centerX: 16; centerY: 16; radiusX: 13; radiusY: 13; startAngle: 0; sweepAngle: 270 }
            }
        }
        Toggle {
            objectName: "switch"
            visible: row.switches
            enabled: false                   // the row is what is tapped
            anchors.right: parent.right; anchors.rightMargin: 28; anchors.verticalCenter: parent.verticalCenter
            on: row.on
        }
        // As much of it as there is room for between the words and the arrow.
        Type {
            objectName: "detail"
            anchors.left: words.right; anchors.leftMargin: 32
            anchors.right: arrow.left; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight; elide: Text.ElideRight
            text: row.detail; size: Look.note; color: row.lit ? Qt.alpha(Look.dark, 0.72) : Look.dim; textFormat: Text.PlainText
        }
    }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.ReleaseWithinBounds
        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
        onTapped: row.tapped()
    }
}
