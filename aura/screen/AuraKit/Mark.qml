// AuraVision's mark: the psi in its ring (AuraVisionMark.png, the website's own picture of it).
//     Mark { size: 200 }
import QtQuick

Image {
    property real size: 200
    width: size; height: size
    source: Qt.resolvedUrl("AuraVisionMark.png")
    sourceSize: Qt.size(512, 512)
    mipmap: true; smooth: true
}
