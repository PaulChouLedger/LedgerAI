// How loud she speaks: one upright piece of glass, light as far up as the level. A page of the face
// (Face.qml), which the loudspeaker's control opens; it closes by itself a few seconds after it was last
// moved (face.py).
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property int volume: 0                   // how loud the loudspeaker is set, 0 to 100
    signal volumeMoved(int level)
    signal backTapped()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 150
        text: "Sound"; display: true; size: Look.head
    }
    GlassSlider {
        objectName: "volume"
        anchors.horizontalCenter: parent.horizontalCenter; y: 232
        backdrop: page.backdrop; icon: "volume-2"; level: page.volume
        onMoved: (level) => page.volumeMoved(level)
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
