// A wide piece of glass with an icon and a few words on it. `tapped` when a finger, or the mouse, comes down
// on it and is lifted again inside it.
//     GlassRow { backdrop: field; icon: "power"; label: "Shut down"; onTapped: ... }
import QtQuick
import LiquidGlass

GlassSurface {
    id: row
    property string icon
    property string label
    signal tapped()
    width: 720; height: 120; radius: height / 2
    dark: true
    backdropColor: "black"
    Item {
        anchors.fill: parent
        opacity: touch.pressed ? 0.5 : 1     // what is on the glass dims while it is held
        Icon { x: 40; anchors.verticalCenter: parent.verticalCenter; name: row.icon; size: 52 }
        Type { x: 124; anchors.verticalCenter: parent.verticalCenter; text: row.label; size: 40; weight: 500 }
    }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: row.tapped()
    }
}
