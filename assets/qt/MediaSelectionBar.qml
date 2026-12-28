pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Both galleries act on the loaded items and keep the count in view at snap widths.
Card {
    id: bar
    required property var library
    required property string prefix
    required property bool canRecycle
    property string lockReason: ""
    property bool waiting: false
    signal recycleRequested()
    readonly property bool compact: width < 530
    objectName: prefix + "SelectionBar"
    Layout.fillWidth: true
    visible: !!library && library.selectionMode
    border.color: Theme.accentLine
    implicitHeight: actions.implicitHeight + 2 * Theme.gapSmall

    component Action: FlatButton {
        compact: bar.compact
        leftPadding: bar.compact ? 6 : bar.width < 750 ? Theme.gapSmall : Theme.gapLarge
        focusPolicy: Qt.TabFocus
        tone: "ghost"
    }
    RowLayout {
        id: actions
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: bar.compact ? Theme.gapSmall : Theme.gapLarge
        anchors.rightMargin: Theme.gapSmall
        spacing: Theme.gapTiny
        Label {
            id: count
            objectName: bar.prefix + "SelectionCount"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: !bar.library ? "" : bar.library.selectedCount.toLocaleString() + "개 선택"
                + (bar.waiting && bar.library.selectedCount > 0 ? " · 작업이 끝나면 휴지통으로 이동할 수 있습니다" : "")
            font.bold: true
            font.pixelSize: bar.compact ? Theme.fontSmall : Theme.fontBody
            elide: Text.ElideRight
            HoverHandler { id: countHover }
            ToolTip.delay: 500
            ToolTip.visible: countHover.hovered && truncated
            ToolTip.text: text
        }
        Action {
            objectName: bar.prefix + "SelectLoaded"
            text: "불러온 항목 선택"
            tip: "지금 불러온 항목을 모두 선택 (Ctrl+A)"
            onClicked: bar.library.selectLoaded()
        }
        Action {
            objectName: bar.prefix + "InvertSelection"
            text: "선택 반전"
            tip: "불러온 항목 중 고르지 않은 것만 선택 (Ctrl+I)"
            onClicked: bar.library.invertSelection()
        }
        Action {
            objectName: bar.prefix + "SelectionClear"
            text: "선택 해제"
            onClicked: bar.library.clearSelection()
        }
        Action {
            objectName: bar.prefix + "RecycleSelected"
            Layout.leftMargin: bar.compact ? 0 : Theme.gapSmall
            tone: "danger"
            text: "휴지통으로"
            enabled: bar.canRecycle && !!bar.library && bar.library.selectedCount > 0
            tip: bar.lockReason
            onClicked: bar.recycleRequested()
        }
    }
}
