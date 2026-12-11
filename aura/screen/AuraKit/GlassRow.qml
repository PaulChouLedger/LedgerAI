// A wide piece of glass with an icon and a few words on it. `tapped` when a finger, or the mouse, comes down
// on it and is lifted again inside it.
//     GlassRow { backdrop: field; icon: "power"; label: "Shut down"; onTapped: ... }
// A row that opens a page says so with an arrow at its right end, and may say how things stand there:
//     GlassRow { backdrop: field; icon: "wifi"; label: "Wi-Fi"; opens: true; detail: "Alder Home" }
import QtQuick
import LiquidGlass

GlassSurface {
    id: row
    property string icon
    property string label
    property bool opens: false               // it opens a page
    property string detail: ""               // how things stand on that page, in a word or two
    signal tapped()
    width: 720; height: 120; radius: height / 2
    dark: true
    backdropColor: "black"
    Item {
        anchors.fill: parent
        opacity: touch.pressed ? 0.5 : 1     // what is on the glass dims while it is held
        Icon { x: 40; anchors.verticalCenter: parent.verticalCenter; name: row.icon; size: 52 }
        Type { id: words; x: 124; anchors.verticalCenter: parent.verticalCenter; text: row.label; size: 40; weight: 500 }
        Icon {
            id: arrow
            visible: row.opens
            anchors.right: parent.right; anchors.rightMargin: 32; anchors.verticalCenter: parent.verticalCenter
            name: "chevron-right"; size: 44; color: Qt.rgba(1, 1, 1, 0.5)
        }
        // As much of it as there is room for between the words and the arrow.
        Type {
            objectName: "detail"
            anchors.left: words.right; anchors.leftMargin: 32
            anchors.right: arrow.left; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight; elide: Text.ElideRight
            text: row.detail; size: 32; color: Qt.rgba(1, 1, 1, 0.6); textFormat: Text.PlainText
        }
    }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: row.tapped()
    }
}
