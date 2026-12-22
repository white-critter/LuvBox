import QtQuick
import QtQuick.Controls

Button {
    id: control
    property string glyph
    property string tip: text
    implicitWidth: Theme.controlHeight
    implicitHeight: Theme.controlHeight
    focusPolicy: Qt.TabFocus
    Accessible.name: text
    ToolTip.visible: hovered && !pressed
    ToolTip.text: tip
    ToolTip.delay: 450
    hoverEnabled: true
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) click() }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) click() }
    background: Rectangle {
        radius: Theme.radiusControl
        color: control.down ? Theme.raisedPressed : control.hovered ? Theme.hover : "transparent"
        border.width: control.visualFocus ? 2 : 0
        border.color: Theme.focus
    }
    contentItem: Text {
        text: control.glyph
        font.family: Theme.iconFamily
        font.pixelSize: Theme.fontHeading
        color: control.enabled ? Theme.text : Theme.textDisabled
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
}
