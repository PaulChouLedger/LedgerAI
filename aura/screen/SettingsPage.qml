// The settings: how loud she speaks, and shutting her down. A page of the face (Face.qml), which shows it in
// place of the clock and the conversation, gives it what it shows, and passes on what is done on it.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property int volume: 0                   // how loud the loudspeaker is set, 0 to 100
    signal volumeMoved(int level)
    signal shutDownTapped()
    signal backTapped()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 196
        text: "Settings"; size: 48; weight: 600
    }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter; y: 330; spacing: 28
        GlassSlider {
            objectName: "volume"
            backdrop: page.backdrop; icon: "volume-2"; level: page.volume
            onMoved: (level) => page.volumeMoved(level)
        }
        GlassRow {
            objectName: "shutdown"
            backdrop: page.backdrop; icon: "power"; label: "Shut down"
            onTapped: page.shutDownTapped()
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 770
        backdrop: page.backdrop; icon: "chevron-left"; size: 120
        onTapped: page.backTapped()
    }
}
