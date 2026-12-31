// A bubble of glass that fits the words it is given. It is as wide as the words up to `widest`; then the words
// go on more lines; then the type shrinks, down to `smallest`. Of words that still do not fit inside `tallest`
// the latest are shown, as many as fit, after an ellipsis: what was said last is what the user is waiting to see.
// (With `keepsTheEnd` off it is the first that are shown, before an ellipsis: a sentence Aura is saying is read
// from its beginning.) So the bubble never grows past `widest` by `tallest`, whatever it is given.
// With `keepsTheEnd` off a bubble that is full can be read on: `forward()` begins it a line further on, `back()` a
// line further back, and what is before its first line is then an ellipsis too (`from`, `more`).
// Without words it shows three dots that move: the words are still to come.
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
    property int from: 0                     // where in the words it begins: 0, or a line's beginning it was read on to
    property bool more: false                // there are words after what it shows
    property var starts: []                  // where it began before each step forward, for the steps back
    readonly property bool waiting: words === ""
    readonly property real least: 112        // as high as one line of words makes it
    readonly property color ink: pale ? Look.dark : Look.ink
    dark: !pale
    backdropColor: "black"
    radius: least / 2                        // round at its ends when it is one line; the face's limits for it count on that
    width: waiting ? 220 : Math.ceil(type.contentWidth) + 2 * padding
    height: waiting ? least : Math.max(least, Math.ceil(type.contentHeight) + 2 * paddingAbove)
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
    Type {
        // The same words on lines of the same width, with nothing left out: where its second line begins.
        id: lines
        visible: false
        width: type.width
        size: type.size; weight: Look.strong
        wrapMode: Text.Wrap
    }
    Type {
        id: type
        visible: !bubble.waiting
        // The room the words may take; the bubble is drawn round what they do take.
        x: bubble.padding; y: (bubble.height - contentHeight) / 2
        width: bubble.widest - 2 * bubble.padding; height: bubble.tallest - 2 * bubble.paddingAbove
        onWidthChanged: if (bubble.ready) bubble.fit()      // the room has changed, and with it what fits
        onHeightChanged: if (bubble.ready) bubble.fit()
        size: bubble.size; weight: Look.strong
        color: bubble.ink
        wrapMode: Text.Wrap; elide: Text.ElideRight
        fontSizeMode: Text.Fit; minimumPixelSize: bubble.smallest
    }

    // Which words are shown when not all fit is worked out here, not left to Qt, which cuts a text of more
    // than one line at its end only and does not say where: the type says whether a text fits (`truncated`)
    // as soon as it is given one, so the longest piece that fits beside an ellipsis is found by halving.
    function fit() {
        if (from >= words.length) { from = 0; starts = [] }
        const all = keepsTheEnd || from === 0 ? words : "…" + words.slice(from)
        type.text = all
        more = false
        if (!type.truncated)
            return
        more = !keepsTheEnd
        const piece = keepsTheEnd ? n => "…" + all.slice(all.length - n) : n => all.slice(0, n) + "…"
        let fits = 0
        for (let tooLong = words.length; tooLong - fits > 1; ) {
            const n = (fits + tooLong) >> 1
            type.text = piece(n)
            if (type.truncated) tooLong = n; else fits = n
        }
        // Whole words, when there is one whole: the piece begins with one, or ends with one.
        if (keepsTheEnd) {
            const begins = all.length - fits
            const space = all[begins - 1] === " " ? begins - 1 : all.indexOf(" ", begins)
            type.text = "…" + ((space < 0 ? "" : all.slice(space).trim()) || all.slice(begins))
        } else {
            const space = all[fits] === " " ? fits : all.lastIndexOf(" ", fits - 1)
            type.text = ((space < 0 ? "" : all.slice(0, space).trim()) || all.slice(0, fits)) + "…"
        }
    }

    // A line further on: it begins where its second line begins now.
    function forward() {
        if (!more)
            return
        const shown = from === 0 ? words : "…" + words.slice(from)
        const offset = from === 0 ? 0 : from - 1        // where in the words the shown text's first letter is
        let one = 1
        for (let tooLong = shown.length; tooLong - one > 1; ) {
            const n = (one + tooLong) >> 1
            lines.text = shown.slice(0, n)
            if (lines.lineCount > 1) tooLong = n; else one = n
        }
        // The second line begins with the word the first could not take whole, or straight after a space.
        let next = one
        if (shown[next] !== " " && shown[next - 1] !== " ") {
            const space = shown.lastIndexOf(" ", next - 1)
            if (space > 0) next = space + 1
        }
        while (shown[next] === " ") next++
        if (offset + next <= from || offset + next >= words.length)
            return
        starts = starts.concat([from])
        from = offset + next
        fit()
    }
    // A line further back: where it began before the last step forward.
    function back() {
        if (starts.length === 0)
            return
        from = starts[starts.length - 1]
        starts = starts.slice(0, -1)
        fit()
    }
    readonly property real line: lines.font.pixelSize * 1.2     // about the height of a line, for a finger's steps
    property bool ready: false
    Component.onCompleted: { ready = true; fit() }
    onWordsChanged: if (ready) fit()
    onKeepsTheEndChanged: if (ready) fit()
}
