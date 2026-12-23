import QtQuick
import QtQuick.Controls

// Keep the action outside the photo. F acts on the current tile without
// adding a tab stop for every photo in the grid.
AbstractButton {
    id: control
    required property bool favorite
    required property bool highlighted
    width: 30
    height: width
    focusPolicy: Qt.NoFocus
    hoverEnabled: true
    visible: favorite || highlighted || hovered
    Accessible.name: favorite ? "즐겨찾기 해제" : "즐겨찾기 추가"
    ToolTip.visible: hovered && !pressed
    ToolTip.delay: 450
    ToolTip.text: Accessible.name + " (F)"
    HoverHandler { cursorShape: control.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
    background: Rectangle {
        color: control.hovered ? Theme.hover : "transparent"
        radius: Theme.radiusSmall
    }
    contentItem: Label {
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        text: control.favorite ? "\uE735" : "\uE734"
        font.family: Theme.iconFamily
        font.pixelSize: Theme.fontSection
        color: control.favorite ? Theme.star : Theme.textMuted
    }
}
