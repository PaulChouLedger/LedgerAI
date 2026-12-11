// A bubble of glass that fits the words it is given. It is as wide as the words up to `widest`; then the words
// go on more lines; then the type shrinks, down to `smallest`; and words that still do not fit inside `tallest`
// are cut, with an ellipsis. So the bubble never grows past `widest` by `tallest`, whatever it is given.
//     SpeechBubble { backdrop: field; words: "Who is the plumber?"; light: true; x: 950 - width; y: 318 }
import QtQuick
import LiquidGlass

GlassSurface {
    id: bubble
    property string words
    property bool light: false               // light glass with dark type, for what the user said
    property real size: 44                   // the type's size when the words fit
    property real smallest: 30               // the least it shrinks to before words are cut
    property real widest: 716                // the most the bubble grows to, its padding included
    property real tallest: 250
    readonly property real padding: 48       // left and right of the words
    readonly property real paddingAbove: 28  // above and below them
    dark: !light
    backdropColor: "black"
    radius: 56
    width: Math.ceil(type.contentWidth) + 2 * padding
    height: Math.max(2 * radius, Math.ceil(type.contentHeight) + 2 * paddingAbove)
    Type {
        id: type
        // The room the words may take; the bubble is drawn round what they do take.
        x: bubble.padding; y: (bubble.height - contentHeight) / 2
        width: bubble.widest - 2 * bubble.padding; height: bubble.tallest - 2 * bubble.paddingAbove
        text: bubble.words
        size: bubble.size; weight: bubble.light ? 600 : 500
        color: bubble.light ? "#101326" : "white"
        wrapMode: Text.Wrap; elide: Text.ElideRight
        fontSizeMode: Text.Fit; minimumPixelSize: bubble.smallest
    }
}
