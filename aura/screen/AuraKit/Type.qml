// Text in the typeface of the screens (Inter, in fonts/).
//     Type { text: "9:41"; size: 230; weight: 300 }
import QtQuick

Text {
    id: type
    property real size: Look.body
    property int weight: Look.plain    // 100 thin to 900 black
    FontLoader { id: inter; source: Qt.resolvedUrl("fonts/InterVariable.ttf") }
    color: Look.ink
    font.family: inter.name
    font.pixelSize: size
    font.weight: weight
    font.variableAxes: ({ "wght": weight })    // on the board the weight alone is not applied to this font
    // Qt draws small text from a texture of the letters, which goes ragged in big sizes; big text is drawn as curves.
    renderType: size >= 64 ? Text.CurveRendering : Text.QtRendering
}
