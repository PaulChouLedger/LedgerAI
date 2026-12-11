// A bubble of glass that fits the words it is given. It is as wide as the words up to `widest`; then the words
// go on more lines; then the type shrinks, down to `smallest`. Of words that still do not fit inside `tallest`
// the latest are shown, as many as fit, after an ellipsis: what was said last is what the user is waiting to see.
// So the bubble never grows past `widest` by `tallest`, whatever it is given.
//     SpeechBubble { backdrop: field; words: "Who is the plumber?"; light: true; x: 950 - width; y: 318 }
import QtQuick
import LiquidGlass

GlassSurface {
    id: bubble
    property string words
    readonly property string shown: type.text    // the words, or the last of them after an ellipsis
    property bool light: false               // light glass with dark type, for what the user said
    property real size: 44                   // the type's size when the words fit
    property real smallest: 30               // the least it shrinks to before words are left out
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
        size: bubble.size; weight: bubble.light ? 600 : 500
        color: bubble.light ? "#101326" : "white"
        wrapMode: Text.Wrap; elide: Text.ElideRight
        fontSizeMode: Text.Fit; minimumPixelSize: bubble.smallest
    }

    // Qt cuts text of more than one line at its end only, so what is left out at the beginning is worked out
    // here: the type says whether a text fits (`truncated`) as soon as it is given one.
    function fit() {
        type.text = words
        if (!type.truncated)
            return
        // The least that has to go from the beginning for the rest to fit behind an ellipsis.
        let fits = words.length
        for (let tooLong = 0; fits - tooLong > 1; ) {
            const from = (tooLong + fits) >> 1
            type.text = "…" + words.slice(from)
            if (type.truncated) tooLong = from; else fits = from
        }
        // Begin with a whole word, when there is one left to begin with.
        const space = words[fits - 1] === " " ? fits - 1 : words.indexOf(" ", fits)
        const rest = space < 0 ? "" : words.slice(space).trim()
        type.text = "…" + (rest || words.slice(fits))
    }
    property bool ready: false
    Component.onCompleted: { ready = true; fit() }
    onWordsChanged: if (ready) fit()
    onWidestChanged: if (ready) fit()
    onTallestChanged: if (ready) fit()
}
