// A wide piece of glass that is light from its left end as far as `level` of a hundred, with an icon and the
// level in figures on it. A finger that comes down on it, or is dragged along it, puts the level where the
// finger is, in steps of `step`, and `moved` says each level it comes to.
//     GlassSlider { backdrop: field; icon: "volume-2"; level: 75; onMoved: (level) => ... }
// It shows the level under the finger while the finger is on it, and the one it is told otherwise.
import QtQuick
import LiquidGlass

GlassSurface {
    id: slider
    property string icon
    property int level: 0                    // what it is told to show, 0 to 100
    property int step: 5
    property int shown: level                // what it shows
    signal moved(int level)
    onLevelChanged: if (!touch.pressed) shown = level
    width: 720; height: 120; radius: Math.min(Look.large, height / 2)
    dark: true
    backdropColor: "black"

    // What is on the glass: white on the dark part, dark on the light part.
    component Ink: Item {
        property color colour
        width: slider.width; height: slider.height
        Icon { x: 40; anchors.verticalCenter: parent.verticalCenter; name: slider.icon; size: Look.icon; color: parent.colour }
        Type {
            objectName: "figures"
            anchors.right: parent.right; anchors.rightMargin: 40; anchors.verticalCenter: parent.verticalCenter
            // Figures of one width each: they do not shift as the level is dragged.
            text: slider.shown + "%"; size: Look.body; weight: Look.strong; color: parent.colour; font.features: ({ "tnum": 1 })
        }
    }
    Ink { colour: Look.ink }
    Item {
        objectName: "light"
        clip: true
        width: slider.width * slider.shown / 100; height: slider.height
        Rectangle { width: slider.width; height: slider.height; radius: slider.radius; color: Look.light }
        Ink { colour: Look.dark }
    }
    MouseArea {
        id: touch
        anchors.fill: parent
        preventStealing: true
        function put(x) {
            const level = Math.max(0, Math.min(100, Math.round(100 * x / width / slider.step) * slider.step))
            if (level !== slider.shown) {
                slider.shown = level
                slider.moved(level)
            }
        }
        onPressed: (mouse) => put(mouse.x)
        onPositionChanged: (mouse) => { if (pressed) put(mouse.x) }
    }
}
