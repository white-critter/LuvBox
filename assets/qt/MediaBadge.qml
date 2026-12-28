import QtQuick
import QtQuick.Controls

// Keep the caption and selection check aligned even when there is no label.
Item {
    id: badge
    required property string kind
    visible: kind === "video" || kind === "animated_gif"
    width: visible ? label.implicitWidth + Theme.gap : 0
    height: 30

    Rectangle {
        anchors.centerIn: parent
        width: parent.width
        height: 21
        radius: Theme.radiusSmall
        color: Theme.accentSoft
        Label {
            id: label
            anchors.centerIn: parent
            text: badge.kind === "video" ? "영상" : "GIF"
            color: Theme.accentText
            font.pixelSize: Theme.fontTiny
            font.bold: true
        }
    }
}
