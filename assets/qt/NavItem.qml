import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Button {
    id: control
    property string glyph
    property string badge: ""
    property string tip: text
    property bool compact: false
    property bool narrow: false
    readonly property string tone: "nav"
    readonly property bool lit: checked
    readonly property color ink: !enabled ? Theme.textDisabled : checked ? Theme.accentText : Theme.text
    focusPolicy: Qt.TabFocus
    implicitHeight: Theme.inputHeight + 2
    Layout.fillWidth: true
    leftPadding: compact ? 0 : narrow ? 8 : 14
    rightPadding: leftPadding
    hoverEnabled: true
    readonly property string description: badge ? text + " " + badge + "개" : text
    Accessible.name: description
    Accessible.description: tip === text ? "" : tip
    ToolTip.visible: hovered && !pressed && tip.length > 0 && (compact || tip !== text)
    ToolTip.delay: 500
    ToolTip.text: (compact || badge) && tip !== text ? description + " · " + tip : tip
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) click() }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) click() }
    background: Rectangle {
        radius: Theme.radiusControl
        color: control.down ? Theme.raisedPressed
            : control.checked ? (control.hovered ? Theme.accentSoftHover : Theme.accentSoft)
            : control.hovered ? Theme.hover : "transparent"
        border.width: control.visualFocus ? 2 : 0
        border.color: Theme.focus
    }
    contentItem: RowLayout {
        spacing: control.narrow ? Theme.gapSmall : control.badge ? Theme.gap : Theme.gapLarge
        Label {
            text: control.glyph
            color: control.ink
            font.family: Theme.iconFamily
            font.pixelSize: Theme.fontHeading
            Layout.fillWidth: control.compact
            horizontalAlignment: Text.AlignHCenter
        }
        Label {
            text: control.text
            textFormat: Text.PlainText
            color: control.ink
            font.bold: control.checked
            font.pixelSize: control.narrow ? Theme.fontBody : Theme.fontSection
            visible: !control.compact
            Layout.fillWidth: true
            elide: Text.ElideRight
        }
        Label {
            visible: !control.compact && text.length > 0
            text: control.badge
            color: control.checked ? Theme.accentText : Theme.textMuted
            font.pixelSize: Theme.fontCaption
        }
    }
}
