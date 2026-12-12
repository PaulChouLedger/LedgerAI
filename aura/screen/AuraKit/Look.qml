// What the screens have in common, said once: the sizes and weights of type, the tones of what is written
// and of lines, how round a thing is, and how a thing moves. A page takes these and has no numbers of its
// own for them, so the pages stay of a piece.
//     Type { text: "Settings"; size: Look.title; weight: Look.strong }
//     Rectangle { radius: Look.medium; color: Look.field; border.width: 2; border.color: Look.edge }
// The face is a dark dial, and the one thing on it with colour is the ring. (The clock and the seconds are
// not of these sizes: they are the dial's numerals, large and thin.)
pragma Singleton
import QtQuick

QtObject {
    // Type: three sizes and two weights.
    readonly property real title: 44         // what a page is, and what she and the user say
    readonly property real body: 34          // what is tapped, typed and read
    readonly property real note: 28          // what is said about it; nothing is written smaller
    readonly property int plain: 400
    readonly property int strong: 500

    // What is written: white and two tones under it, the one colour for what went wrong, and the ink on
    // light glass.
    readonly property color ink: "white"
    readonly property color dim: Qt.rgba(1, 1, 1, 0.6)       // said about something
    readonly property color faint: Qt.rgba(1, 1, 1, 0.4)     // a sign beside it, or not there yet
    readonly property color warm: "#ffb4a8"
    readonly property color dark: "#101326"
    // What is lit (the thing that is on, the thing to do next) is of one light tone on the dark dial: the
    // switch that is on, the volume as far as its level, the key that enters. Glass that is lit is of it
    // too, whatever is under it: `lit` is the same tone, as a GlassSurface's `tint` takes one.
    readonly property color light: "#f0f1f4"
    readonly property var lit: [0.94, 0.945, 0.957, 0.92]

    // What is typed in, and the lines: between two rows, round a thing that is shown, round one that is typed in.
    readonly property color field: Qt.rgba(1, 1, 1, 0.1)
    readonly property color line: Qt.rgba(1, 1, 1, 0.1)
    readonly property color rim: Qt.rgba(1, 1, 1, 0.16)
    readonly property color edge: Qt.rgba(1, 1, 1, 0.28)

    // How round a thing is goes by its size. What is round altogether (a control, the switch) says so itself.
    readonly property real small: 16         // a key, a digit
    readonly property real medium: 24        // a field
    readonly property real large: 40         // a row, a list

    // An icon beside words, and the round control that goes back or to another page.
    readonly property real icon: 44
    readonly property real control: 104

    // How a thing moves: quickly away and slowly to rest (for `easing.bezierCurve`, with Easing.BezierSpline).
    readonly property var settles: [0.22, 1, 0.36, 1, 1, 1]
}
