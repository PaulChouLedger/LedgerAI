// Text in the typefaces of the screens (fonts/): Inter for what is read, and with `display` Michroma, the
// typeface of AuraVision's name, for the name, a page's title and the dial's numerals.
//     Type { text: "Who is the plumber?"; size: Look.title; weight: Look.strong }
//     Type { text: "Settings"; display: true; size: Look.head }
import QtQuick

Text {
    id: type
    property real size: Look.body
    property int weight: Look.plain    // 100 thin to 900 black; Michroma has the one weight
    property bool display: false
    FontLoader { id: inter; source: Qt.resolvedUrl("fonts/InterVariable.ttf") }
    FontLoader { id: michroma; source: Qt.resolvedUrl("fonts/Michroma-Regular.ttf") }
    color: Look.ink
    font.family: display ? michroma.name : inter.name
    font.pixelSize: size
    font.weight: display ? 400 : weight
    font.variableAxes: display ? ({}) : ({ "wght": weight })    // on the board the weight alone is not applied to Inter
    // Qt draws small text from a texture of the letters, which goes ragged in big sizes; big text is drawn as curves.
    renderType: size >= 64 ? Text.CurveRendering : Text.QtRendering
}
