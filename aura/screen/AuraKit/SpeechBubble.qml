// A bubble of glass that fits the words it is given. It is as wide as the words up to `widest`; then the words
// go on more lines; then the type shrinks, down to `smallest`. Of words that still do not fit inside `tallest`
// the latest are shown, as many as fit, after an ellipsis: what was said last is what the user is waiting to see.
// (With `keepsTheEnd` off it is the first that are shown, before an ellipsis: a sentence Aura is saying is read
// from its beginning.) So the bubble never grows past `widest` by `tallest`, whatever it is given.
// Without words it shows three dots that move: the words are still to come. With `eases` it goes to a new size
// smoothly, and its words are seen as the glass reaches them.
//     SpeechBubble { backdrop: field; words: "Who is the plumber?"; pale: true; x: 130; y: 318 }
import QtQuick
import LiquidGlass

GlassSurface {
    id: bubble
    property string words
    readonly property string shown: type.text    // the words as they are shown: all, or some and an ellipsis
    property bool pale: false                // pale glass with dark type, for what the user said
    property bool keepsTheEnd: true          // which words are shown when not all fit
    property real t: 0                       // seconds, for the dots
    property real size: Look.title           // the type's size when the words fit
    property real smallest: 30               // the least it shrinks to before words are left out
    property real widest: 716                // the most the bubble grows to, its padding included
    property real tallest: 250
    readonly property real padding: 48       // left and right of the words
    readonly property real paddingAbove: 28  // above and below them
    readonly property bool waiting: words === ""
    readonly property real least: 112        // as high as one line of words makes it
    property bool eases: false               // to a new size smoothly, not at once (a list's rows)
    // The size its words make it; with `eases` the bubble gets there in a moment.
    readonly property real fitsWidth: waiting ? 220 : Math.ceil(type.contentWidth) + 2 * padding
    readonly property real fitsHeight: waiting ? least : Math.max(least, Math.ceil(type.contentHeight) + 2 * paddingAbove)
    readonly property color ink: pale ? Look.dark : Look.ink
    dark: !pale
    backdropColor: "black"
    radius: least / 2                        // round at its ends when it is one line; the face's limits for it count on that
    width: fitsWidth
    height: fitsHeight
    Behavior on width { enabled: bubble.eases; NumberAnimation { duration: 350; easing.type: Easing.InOutCubic } }
    Behavior on height { enabled: bubble.eases; NumberAnimation { duration: 350; easing.type: Easing.InOutCubic } }
    Row {
        visible: bubble.waiting
        anchors.centerIn: parent; spacing: 18
        Repeater {
            model: 3
            Rectangle {
                required property int index
                width: 22; height: 22; radius: 11
                color: Qt.alpha(bubble.ink, 0.4 + 0.6 * Math.max(0, Math.sin(bubble.t * 5 - index * 0.9)))
            }
        }
    }
    // The words stand where they will be when the bubble has its size, and are not drawn past the glass meanwhile.
    Item {
        anchors.fill: parent
        clip: bubble.eases
        Type {
            id: type
            visible: !bubble.waiting
            // The room the words may take; the bubble is drawn round what they do take.
            x: bubble.padding; y: (bubble.fitsHeight - contentHeight) / 2
            width: bubble.widest - 2 * bubble.padding; height: bubble.tallest - 2 * bubble.paddingAbove
            onWidthChanged: if (bubble.ready) bubble.fit()      // the room has changed, and with it what fits
            onHeightChanged: if (bubble.ready) bubble.fit()
            size: bubble.size; weight: Look.strong
            color: bubble.ink
            wrapMode: Text.Wrap; elide: Text.ElideRight
            fontSizeMode: Text.Fit; minimumPixelSize: bubble.smallest
        }
    }

    // Which words are shown when not all fit is worked out here, not left to Qt, which cuts a text of more
    // than one line at its end only and does not say where: the type says whether a text fits (`truncated`)
    // as soon as it is given one, so the longest piece that fits beside an ellipsis is found by halving.
    function fit() {
        type.text = words
        if (!type.truncated)
            return
        const piece = keepsTheEnd ? n => "…" + words.slice(words.length - n) : n => words.slice(0, n) + "…"
        let fits = 0
        for (let tooLong = words.length; tooLong - fits > 1; ) {
            const n = (fits + tooLong) >> 1
            type.text = piece(n)
            if (type.truncated) tooLong = n; else fits = n
        }
        // Whole words, when there is one whole: the piece begins with one, or ends with one.
        if (keepsTheEnd) {
            const from = words.length - fits
            const space = words[from - 1] === " " ? from - 1 : words.indexOf(" ", from)
            type.text = "…" + ((space < 0 ? "" : words.slice(space).trim()) || words.slice(from))
        } else {
            const space = words[fits] === " " ? fits : words.lastIndexOf(" ", fits - 1)
            type.text = ((space < 0 ? "" : words.slice(0, space).trim()) || words.slice(0, fits)) + "…"
        }
    }
    property bool ready: false
    Component.onCompleted: { ready = true; fit() }
    onWordsChanged: if (ready) fit()
    onKeepsTheEndChanged: if (ready) fit()
}
