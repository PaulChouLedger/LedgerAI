// An upright piece of glass that is light from its lower end as far up as `level` of a hundred, with the
// level in figures at its top and an icon at its foot. A finger that comes down on it, or is dragged along
// it, puts the level where the finger is, in steps of `step`, and `moved` says each level it comes to.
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
    width: 148; height: 520; radius: Math.min(Look.large, width / 2)
    dark: true
    backdropColor: "black"

    // What is on the glass: white on the dark part, dark on the light part.
    component Ink: Item {
        property color colour
        width: slider.width; height: slider.height
        Type {
            objectName: "figures"
            anchors.horizontalCenter: parent.horizontalCenter; y: 40
            // Figures of one width each: they do not shift as the level is dragged.
            text: slider.shown + "%"; size: Look.body; weight: Look.strong; color: parent.colour; font.features: ({ "tnum": 1 })
        }
        Icon {
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 40
            name: slider.icon; size: Look.icon; color: parent.colour
        }
    }
    Ink { colour: Look.ink }
    Item {
        objectName: "light"
        clip: true
        anchors.bottom: parent.bottom
        width: slider.width; height: slider.height * slider.shown / 100
        Item {
            anchors.bottom: parent.bottom
            width: slider.width; height: slider.height
            Rectangle { anchors.fill: parent; radius: slider.radius; color: Look.light }
            Ink { colour: Look.dark }
        }
    }
    MouseArea {
        id: touch
        anchors.fill: parent
        preventStealing: true
        function put(y) {
            const level = Math.max(0, Math.min(100, Math.round(100 * (height - y) / height / slider.step) * slider.step))
            if (level !== slider.shown) {
                slider.shown = level
                slider.moved(level)
            }
        }
        onPressed: (mouse) => put(mouse.y)
        onPositionChanged: (mouse) => { if (pressed) put(mouse.y) }
    }
}
