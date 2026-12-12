// What the screens have in common, said once: the sizes and weights of type, the tones of what is written
// and of lines, how round a thing is, and how a thing moves. A page takes these and has no numbers of its
// own for them, so the pages stay of a piece.
//     Type { text: "Settings"; display: true; size: Look.head }
//     Rectangle { radius: Look.medium; color: Look.field; border.width: 2; border.color: Look.edge }
// The look is AuraVision's, as its website has it (auravision.co): the room at night. A near-black ground,
// warm off-white ink, and one warm light, the ember of the ring, which is also the tone of what is lit.
// (The clock and the seconds are not of these sizes: they are the dial's numerals.)
pragma Singleton
import QtQuick

QtObject {
    // Type: three sizes and two weights, and one size for what is set in the name's typeface (Type's `display`).
    readonly property real title: 44         // what she and the user say, and a name that is shown alone
    readonly property real head: 30          // what a page is, in the name's typeface, which is wide
    readonly property real body: 34          // what is tapped, typed and read
    readonly property real note: 28          // what is said about it; nothing is written smaller
    readonly property int plain: 400
    readonly property int strong: 500

    // What is written: the warm white of the ground's ink and two tones under it, the one colour for what
    // went wrong, and the ink on what is lit.
    readonly property color ink: "#ece6de"
    readonly property color dim: "#a79f93"                   // said about something
    readonly property color faint: "#6e675d"                 // a sign beside it, or not there yet
    readonly property color warm: "#ff8a70"
    readonly property color dark: "#171007"
    // The one warm light. The ring is of it (Halo), and so is what is lit (the thing that is on, the thing
    // to do next): the switch that is on, the volume as far as its level, the key that enters. Glass that
    // is lit is of it too, whatever is under it: `lit` is the same tone, as a GlassSurface's `tint` takes one.
    readonly property color light: "#f2a25c"
    readonly property var lit: [0.949, 0.635, 0.361, 0.94]
    // The ground, under everything, from its top to its bottom.
    readonly property color groundTop: "#0d0c10"
    readonly property color groundBottom: "#08070a"

    // What is typed in, and the lines: between two rows, round a thing that is shown, round one that is typed in.
    readonly property color field: Qt.rgba(0.925, 0.902, 0.871, 0.1)
    readonly property color line: Qt.rgba(0.925, 0.902, 0.871, 0.1)
    readonly property color rim: Qt.rgba(0.925, 0.902, 0.871, 0.16)
    readonly property color edge: Qt.rgba(0.925, 0.902, 0.871, 0.28)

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
